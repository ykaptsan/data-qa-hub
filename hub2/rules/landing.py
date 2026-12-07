"""LP: the Landing Page URL on each live traffic-sheet row, judged from the cached fetch results (hub2/landing.py).

  LP-BROKEN        one row: the URL is invalid, not found, an error page, a redirect loop, or not a web page
  LP-REDIRECT      one row: the page redirects to a host that is not approved (for review, not followed)
  LP-UNVERIFIED    one per sheet tab: URLs that could not be verified (blocked, rate-limited, server error, timeout); never a pass
  LP-NOT-APPROVED  one per host: live rows pointing at a host that is not on the approved list; never fetched
  LP-BLANK         one per sheet tab: live rows with no Landing Page URL at all (kept apart from broken links)

Working pages raise nothing; their result is shown next to the row on the issue page and counted on the
client page. Nothing here fetches: the fetch happens in the refresh step, under the policy in config/hub2.yaml.
"""
from __future__ import annotations

from datetime import date

from .. import landing
from ..findings import Finding, norm_key
from .common import sheet_ref

RULE_VERSION = "1.0"
SRC = "TRACKER.V_TRACKER_TRAFFIC_ADS.landing_url + one cookie-free HTTP GET per URL (hub2/landing.py)"


def run(data, client: str, today: date, store=None, run_id: str = "") -> tuple[list[Finding], dict]:
    s = landing.settings()
    live = [a for a in data.ads if (a.get("expected_state") or "") == "SHOULD_BE_LIVE"]
    urls = landing.urls_in_scope(live)
    cache = store.landing_get(urls) if (store is not None and urls) else {}
    out: list[Finding] = []
    per_row: dict[tuple, Finding] = {}     # LP-BROKEN / LP-REDIRECT by issue identity: several rows with one ad and URL share one flag
    inconclusive = 0
    blank: dict[tuple, list] = {}
    unverified: dict[tuple, list] = {}
    not_approved: dict[str, list] = {}
    missing = 0
    for a in live:
        platform, camp = a.get("channel") or "", a.get("campaign_name") or ""
        k = norm_key(a.get("naming_key") or a.get("naming_convention"))
        u = (a.get("landing_url") or "").strip()
        ref = sheet_ref(a)
        if not u:
            blank.setdefault((a.get("sheet") or "", a.get("tab") or ""), []).append((a, ref))
            continue
        base = dict(client=client, platform=platform, campaign=camp, source=SRC, rule_version=RULE_VERSION)
        ev = {"naming_convention_raw": a.get("naming_convention"), "landing_url": u, "rows": [ref]}
        r = landing.judge(u, cache.get(u), s)
        grain = {"platform": platform, "naming_key": k, "url": u}
        key = (platform, k, u)
        if key in per_row:                       # the same ad and URL on another row: one flag, every row listed
            per_row[key].evidence["rows"].append(ref)
            continue
        if r["status"] == "not_approved":
            not_approved.setdefault(landing.host_of(u) or "(invalid)", []).append((a, ref, r["reason"]))
            continue
        if r["status"] == "works":
            continue
        ev.update({"checked_at": r.get("checked_at"), "http_status": r.get("http_status"), "final_url": r.get("final_url"), "hops": r.get("hops")})
        if r["status"] == "broken":
            if r.get("checked_at"):
                title, observed, why = f"Landing page is broken: {r.get('reason')}", f"{r.get('reason')} at {r.get('final_url') or u}, checked {r.get('checked_at')}.", "Clicks on this ad land on an error, so the spend behind it is wasted until the link is fixed."
            else:
                title, observed, why = "Landing page link is not a valid address", f"{r.get('reason')}: {u}", "The link on the sheet cannot be opened as written."
            per_row[key] = Finding(check="LP-BROKEN", grain=grain, window="flight", state="fail", severity="internal", title=title,
                                   expected="An http or https address that reaches a web page (2xx, HTML).", observed=observed, evidence={**ev, "reason": r.get("reason")},
                                   explanation=why, **base)
        elif r["status"] == "redirect":
            per_row[key] = Finding(check="LP-REDIRECT", grain=grain, window="flight", state="fail", severity="warning", needs_team_input=True,
                                   title=f"Landing page redirects off the approved hosts to {landing.host_of(r.get('final_url') or '')}",
                                   expected="The page stays on an approved host.", observed=f"{u} redirects to {r.get('final_url')} (not followed), checked {r.get('checked_at')}.",
                                   evidence={**ev, "reason": r.get("reason")}, explanation="A redirect to another site can be on purpose (a vendor page) or a hijacked or retired link; the team decides.", **base)
        else:   # unverified: blocked, rate-limited, timed out, stale, or not checked yet
            inconclusive += 1
            if not r.get("checked_at"):
                missing += 1
            unverified.setdefault((a.get("sheet") or "", a.get("tab") or ""), []).append((a, ref, r.get("reason") or "could not verify"))
    out.extend(per_row.values())
    for (sheet, tab), items in sorted(unverified.items()):
        reasons = sorted({x[2] for x in items})
        out.append(Finding(client=client, check="LP-UNVERIFIED", platform="", campaign="", grain={"sheet": sheet, "tab": tab}, window="flight", state="unchecked", severity="info",
                           title=f"{len(items)} landing page{'s' if len(items) != 1 else ''} on the {tab} tab could not be verified",
                           expected="Every live row's landing page reached as a web page.", observed=f"{len(items)} rows: " + "; ".join(reasons)[:300] + ".",
                           evidence={"rows": [x[1] for x in items[:50]], "reasons": reasons, "urls": sorted({x[0].get('landing_url') for x in items})[:50]},
                           source=SRC, rule_version=RULE_VERSION,
                           explanation="Blocked, rate-limited, timed out or not checked yet. Not a pass: open one of the links by hand if it matters today."))
    for host, items in sorted(not_approved.items()):
        out.append(Finding(client=client, check="LP-NOT-APPROVED", platform="", campaign="", grain={"host": host}, window="flight", state="unchecked", severity="info", needs_team_input=True,
                           title=f"{len(items)} live row{'s' if len(items) != 1 else ''} point at {host}, which is not on the approved list",
                           expected="Landing-page hosts approved in config/hub2.yaml (landing_pages.approved_hosts) are checked daily.",
                           observed=items[0][2] + f". {len(items)} rows, {len({x[0].get('landing_url') for x in items})} distinct URLs; none were opened.",
                           evidence={"host": host, "rows": [x[1] for x in items[:50]], "urls": sorted({x[0].get('landing_url') for x in items})[:50]},
                           source=SRC, rule_version=RULE_VERSION,
                           explanation="The hub only opens hosts the team has approved. Approve the host to have these links checked, or leave it if it is a private destination."))
    for (sheet, tab), items in sorted(blank.items()):
        out.append(Finding(client=client, check="LP-BLANK", platform="", campaign="", grain={"sheet": sheet, "tab": tab}, window="flight", state="info", severity="info",
                           title=f"{len(items)} live row{'s' if len(items) != 1 else ''} on the {tab} tab {'have' if len(items) != 1 else 'has'} no Landing Page URL",
                           expected="A Landing Page URL on every live row that sends people to a page.",
                           observed=f"Blank Landing Page URL cell on {len(items)} live row{'s' if len(items) != 1 else ''}: " + ", ".join(f"row {x[1].get('row')}" for x in items[:12]) + ("…" if len(items) > 12 else "") + ".",
                           evidence={"rows": [x[1] for x in items[:50]], "channels": sorted({x[0].get('channel') or '' for x in items})},
                           source=SRC, rule_version=RULE_VERSION,
                           explanation="Kept apart from broken links: a blank cell may be right for video or audio buys with no click-through."))
    fetchable = sum(1 for u in urls if landing.policy(u, s)[0] == "fetch")
    have_ads = "ads" not in data.missing
    # Coverage per check code (hub2/engine.py merges `checks` into the run's coverage). A per-row flag (LP-BROKEN, LP-REDIRECT)
    # may only turn into 'no longer detected' when every live URL got a conclusive answer this time: a link that now answers
    # 403, or whose host lost its approval, is 'not re-evaluated', never a pass. The grouped checks are complete whenever the
    # rows were read.
    conclusive = have_ads and s["enabled"] and inconclusive == 0 and not not_approved
    checks = {"LP-BROKEN": {"complete": conclusive}, "LP-REDIRECT": {"complete": conclusive},
              "LP-UNVERIFIED": {"complete": have_ads}, "LP-NOT-APPROVED": {"complete": have_ads}, "LP-BLANK": {"complete": have_ads}}
    reason = "" if conclusive else ("ads missing" if not have_ads else
             "landing-page checks are off (config landing_pages.enabled or HUB2_LANDING_ON_RUN=0)" if not s["enabled"] else
             f"{inconclusive} live URLs could not be verified" + (f", {sum(len(v) for v in not_approved.values())} rows point at hosts that are not approved" if not_approved else ""))
    return out, {"complete": conclusive, "evaluated": len(live), "urls": len(urls), "fetchable": fetchable, "inconclusive": inconclusive, "reason": reason, "checks": checks}
