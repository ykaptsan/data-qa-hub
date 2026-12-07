"""Landing-page check: does the Landing Page URL on a traffic-sheet row reach a web page?

Scope and limits, decided 2026-12-07:
  - Only hosts on the approved list in config/hub2.yaml `landing_pages.approved_hosts` are ever fetched.
    Everything else (private links, Egnyte, Zoom, Google Docs, unknown hosts) is reported as "not checked:
    host not on the approved list" and never opened. The deny list wins over the approved list.
  - One cookie-free GET per distinct URL, no JavaScript, no forms, no credentials, at most 256 KB read, a
    10-second timeout, at most 5 redirect hops, each hop checked against the same lists, one request per
    two seconds per host, and a time budget per run so the delivery rules are never delayed.
  - The URL is sent exactly as the sheet has it (UTMs included); nothing is repaired or rewritten.
  - A 2xx HTML answer means the page was reached as HTML; it does not prove the page renders or that
    attribution fires. That is said as "Works", not "verified".
  - Results are cached by the exact URL string (data/hub2/<mode>.sqlite, table landing_checks) and reused
    for `cache_hours`; temporary failures are retried sooner (`retry_hours`).

Status vocabulary (also used by hub2/rules/landing.py and the page):
  works        2xx text/html, final URL and <title> recorded
  broken       invalid URL, 404/410, other 4xx error page, redirect loop, or not a web page (PDF, image, ...)
  unverified   blocked (401/403), rate-limited (429), server error (5xx), bot challenge, timeout, connection
               error, redirect hops exhausted, or no content type: could not verify, never a pass
  redirect     the page redirects to a host that is not approved: flagged for review, not followed
  not_approved never fetched: the host is not on the approved list (or is on the deny list)
"""
from __future__ import annotations

import html as htmllib
import ipaddress
import logging
import os
import re
import socket
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin, urlsplit

from . import config

log = logging.getLogger("hub2.landing")

USER_AGENT = "BPD-DataQAHub-LinkCheck/1 (+landing page check; no cookies, no scripts)"
REDIRECTS = (301, 302, 303, 307, 308)
TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
DEFAULTS = {"enabled": True, "approved_hosts": [], "deny_hosts": ["bpdadvertising.egnyte.com", "zoom.us", "docs.google.com", "drive.google.com"],
            "timeout_seconds": 10, "max_redirects": 5, "max_bytes": 262144, "per_host_seconds": 2.0, "cache_hours": 24,
            "retry_hours": 6, "max_per_run": 300, "max_seconds": 240}


def settings() -> dict:
    s = {**DEFAULTS, **(config.hub2().get("landing_pages") or {})}
    s["enabled"] = bool(s.get("enabled", True)) and os.environ.get("HUB2_LANDING_ON_RUN", "1") not in ("0", "false", "no")
    s["approved_hosts"] = [h.lower().strip() for h in (s.get("approved_hosts") or []) if h]
    s["deny_hosts"] = [h.lower().strip() for h in (s.get("deny_hosts") or []) if h]
    return s


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------------------------------------- policy
def host_of(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower().rstrip(".")
    except ValueError:
        return ""


def _listed(host: str, hosts: list[str]) -> bool:
    """Exact host match, or a parent domain listed as '.example.com' (explicit opt-in for subdomains)."""
    for h in hosts:
        if h.startswith("."):
            if host == h[1:] or host.endswith(h):
                return True
        elif host == h:
            return True
    return False


def policy(url: str, s: dict | None = None) -> tuple[str, str]:
    """('fetch', '') when the URL may be fetched, else ('not_approved' | 'broken', reason)."""
    s = s or settings()
    u = (url or "").strip()
    if not u:
        return "broken", "blank"
    try:
        parts = urlsplit(u)
    except ValueError:
        return "broken", "invalid URL"
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        return "broken", "invalid URL (not an http or https address)"
    if parts.username or parts.password:
        return "broken", "invalid URL (carries credentials)"
    if " " in u:
        return "broken", "invalid URL (contains a space)"
    host = host_of(u)
    if _listed(host, s["deny_hosts"]):
        return "not_approved", f"{host} is a private or internal destination (deny list)"
    if not _listed(host, s["approved_hosts"]):
        return "not_approved", f"{host} is not on the approved list of landing-page hosts"
    try:
        port = parts.port
    except ValueError:
        return "broken", "invalid URL (bad port)"
    if port not in (None, 80, 443) and not s.get("allow_any_port"):
        return "not_approved", f"port {port} is not allowed"
    return "fetch", ""


def _public_address(host: str) -> str | None:
    """None when every address the host resolves to is public; else the reason to refuse."""
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return "host name does not resolve"
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            continue
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            return f"host resolves to a non-public address ({ip})"
    return None


# ----------------------------------------------------------------------------------------------- fetch
def _title(body: bytes, encoding: str | None) -> str:
    try:
        text = body.decode(encoding or "utf-8", errors="replace")
    except LookupError:
        text = body.decode("utf-8", errors="replace")
    m = TITLE.search(text)
    if not m:
        return ""
    return " ".join(htmllib.unescape(m.group(1)).split())[:120]


def check(url: str, s: dict | None = None, session=None, allow_private: bool = False) -> dict:
    """Fetch one URL under the policy and classify it. Never raises; every outcome is a result row."""
    import requests
    s = s or settings()
    res = {"url": url, "host": host_of(url), "status": "unverified", "reason": "", "final_url": None, "title": None, "http_status": None,
           "hops": 0, "content_type": None, "checked_at": now_iso()}
    kind, why = policy(url, s)
    if kind != "fetch":
        res.update({"status": kind, "reason": why})
        return res
    sess = session or requests.Session()
    sess.trust_env = False          # no proxies, no .netrc credentials
    sess.cookies.clear()
    headers = {"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.5", "Accept-Language": "en-US,en;q=0.8"}
    cur, seen = url, [url]
    deadline = time.monotonic() + s["timeout_seconds"] * 2
    try:
        for hop in range(s["max_redirects"] + 1):
            if time.monotonic() > deadline:
                res.update({"status": "unverified", "reason": "timed out across redirects"})
                return res
            if not allow_private:
                bad = _public_address(host_of(cur))
                if bad:
                    res.update({"status": "unverified" if "resolve" in bad and "non-public" not in bad else "not_approved", "reason": bad})
                    return res
            sess.cookies.clear()
            r = sess.get(cur, headers=headers, allow_redirects=False, timeout=(5, s["timeout_seconds"]), stream=True)
            try:
                res["http_status"] = r.status_code
                res["final_url"] = cur
                if r.status_code in REDIRECTS:
                    loc = r.headers.get("Location")
                    if not loc:
                        res.update({"status": "unverified", "reason": f"redirect ({r.status_code}) without a target"})
                        return res
                    nxt = urljoin(cur, loc.strip())
                    if nxt in seen:
                        res.update({"status": "broken", "reason": "redirect loop", "final_url": nxt, "hops": hop + 1})
                        return res
                    k2, why2 = policy(nxt, s)
                    if k2 == "broken":
                        res.update({"status": "broken", "reason": f"redirects to an invalid address ({why2})", "final_url": nxt, "hops": hop + 1})
                        return res
                    if k2 == "not_approved":
                        res.update({"status": "redirect", "reason": f"redirects off the approved hosts to {host_of(nxt)}", "final_url": nxt, "hops": hop + 1})
                        return res
                    seen.append(nxt)
                    cur = nxt
                    res["hops"] = hop + 1
                    time.sleep(min(s["per_host_seconds"], 1.0))
                    continue
                ctype = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                res["content_type"] = ctype or None
                if r.headers.get("cf-mitigated") or r.headers.get("x-sucuri-block"):
                    res.update({"status": "unverified", "reason": "bot challenge answered instead of the page"})
                    return res
                if 200 <= r.status_code < 300:
                    if not ctype:
                        res.update({"status": "unverified", "reason": "no content type on the answer"})
                        return res
                    if ctype not in ("text/html", "application/xhtml+xml"):
                        res.update({"status": "broken", "reason": f"not a web page ({ctype})"})
                        return res
                    body, got = b"", 0
                    for chunk in r.iter_content(chunk_size=16384):
                        body += chunk
                        got += len(chunk)
                        if got >= s["max_bytes"]:
                            break
                        if time.monotonic() > deadline:   # a server trickling bytes must not stall the run
                            res.update({"status": "unverified", "reason": "timed out while reading the page"})
                            return res
                    res.update({"status": "works", "reason": "", "title": _title(body, r.encoding) or None})
                    return res
                if r.status_code in (404, 410):
                    res.update({"status": "broken", "reason": f"not found ({r.status_code})"})
                elif r.status_code in (401, 403):
                    res.update({"status": "unverified", "reason": f"blocked ({r.status_code})"})
                elif r.status_code == 429:
                    res.update({"status": "unverified", "reason": "rate-limited (429)" + (f", retry after {r.headers.get('Retry-After')}" if r.headers.get("Retry-After") else "")})
                elif r.status_code >= 500:
                    res.update({"status": "unverified", "reason": f"server error ({r.status_code})"})
                elif 400 <= r.status_code < 500:
                    res.update({"status": "broken", "reason": f"error page ({r.status_code})"})
                else:
                    res.update({"status": "unverified", "reason": f"unexpected answer ({r.status_code})"})
                return res
            finally:
                r.close()
        res.update({"status": "unverified", "reason": f"more than {s['max_redirects']} redirects"})
        return res
    except requests.Timeout:
        res.update({"status": "unverified", "reason": "timed out"})
    except requests.RequestException as e:
        res.update({"status": "unverified", "reason": f"connection failed ({type(e).__name__})"})
    except Exception as e:  # noqa: BLE001  a checker bug is a 'could not verify', never a pass or a crash
        log.exception("landing check failed for a URL")
        res.update({"status": "unverified", "reason": f"check failed ({type(e).__name__})"})
    return res


# ----------------------------------------------------------------------------------------------- cache
def fresh(row: dict | None, s: dict, now: datetime | None = None) -> bool:
    if not row or not row.get("checked_at"):
        return False
    try:
        at = datetime.fromisoformat(str(row["checked_at"]).replace("Z", "+00:00"))
    except ValueError:
        return False
    hours = s["retry_hours"] if row.get("status") == "unverified" else s["cache_hours"]
    return (now or datetime.now(timezone.utc)) - at < timedelta(hours=hours)


def judge(url: str, r: dict | None, s: dict | None = None, now: datetime | None = None) -> dict:
    """A cached result read through today's policy and freshness: what the rule and the page may say about `url` now.
    Returns a result-shaped dict whose status is one of works / broken / unverified / redirect / not_approved.
    A stale success is 'unverified', a success whose final host is no longer approved is 'redirect', and a host taken
    off the approved list is 'not_approved' whatever the cache says. Nothing unchecked ever comes back as 'works'."""
    s = s or settings()
    kind, why = policy(url, s)
    if kind != "fetch":
        return {"url": url, "host": host_of(url), "status": kind, "reason": why, "checked_at": None}
    if not r:
        return {"url": url, "host": host_of(url), "status": "unverified", "reason": "not checked yet", "checked_at": None}
    if r.get("status") != "unverified" and not fresh(r, s, now):
        return {**r, "status": "unverified", "reason": f"last result ({r.get('status')}) is from {str(r.get('checked_at'))[:16]}, older than {s['cache_hours']} hours"}
    final = r.get("final_url") or ""
    if r.get("status") == "works" and final and host_of(final) != host_of(url):
        k2, _ = policy(final, s)
        if k2 != "fetch":
            return {**r, "status": "redirect", "reason": f"redirects off the approved hosts to {host_of(final)}"}
    return r


def urls_in_scope(ads: list[dict]) -> list[str]:
    """Distinct Landing Page URLs on rows that should be live (the rows the rule judges), in sheet order."""
    out, seen = [], set()
    for a in ads:
        if (a.get("expected_state") or "") != "SHOULD_BE_LIVE":
            continue
        u = (a.get("landing_url") or "").strip()
        if u and u not in seen:
            seen.add(u)
            out.append(u)
    return out


def refresh(store, ads: list[dict], run_id: str = "", limit: int | None = None, dry_run: bool = False, session=None, s: dict | None = None) -> dict:
    """Fetch what the cache lacks for the live rows in `ads`, under the policy, rate limits and time budget.
    Returns counts; never raises. Called from the run (hub2/engine.py) before the rules, or by `hub2.jobs landing`."""
    s = s or settings()
    urls = urls_in_scope(ads)
    out = {"urls": len(urls), "fetchable": 0, "cached": 0, "fetched": 0, "not_approved": 0, "skipped_budget": 0, "by_status": {}, "by_host_not_approved": {}}
    cache = store.landing_get(urls) if urls else {}
    todo = []
    for u in urls:
        kind, why = policy(u, s)
        if kind != "fetch":
            out["not_approved"] += 1
            h = host_of(u) or "(invalid)"
            out["by_host_not_approved"][h] = out["by_host_not_approved"].get(h, 0) + 1
            continue
        out["fetchable"] += 1
        if fresh(cache.get(u), s):
            out["cached"] += 1
        else:
            todo.append(u)
    out["to_fetch"] = len(todo)
    if dry_run or not s["enabled"]:
        out["dry_run"] = dry_run
        out["enabled"] = s["enabled"]
        return out
    cap = min(len(todo), limit if limit is not None else s["max_per_run"])
    t0 = time.monotonic()
    last_hit: dict[str, float] = {}
    for n, u in enumerate(todo):
        if n >= cap or time.monotonic() - t0 > s["max_seconds"]:
            out["skipped_budget"] = len(todo) - n
            break
        h = host_of(u)
        wait = s["per_host_seconds"] - (time.monotonic() - last_hit.get(h, -1e9))
        if wait > 0:
            time.sleep(wait)
        r = check(u, s, session=session)
        last_hit[h] = time.monotonic()
        r["run_id"] = run_id
        store.landing_put(r)
        out["fetched"] += 1
        out["by_status"][r["status"]] = out["by_status"].get(r["status"], 0) + 1
    return out
