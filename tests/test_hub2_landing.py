"""Landing-page check (hub2/landing.py, hub2/rules/landing.py) and traffic-sheet row links (hub2/sheetlink.py).

A local HTTP server plays every outcome the brief lists: a working page, a redirect, a broken link, an ambiguous or
blocked answer, a redirect loop, a non-web-page, and no link at all. Nothing here reaches the internet.
"""
from __future__ import annotations

import json
import threading
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from hub2 import landing, sheetlink
from hub2.ingest import Data, load_dir, merge_sheet_rows
from hub2.rules import landing as lp_rule
from hub2.store import Store

ROOT = Path(__file__).resolve().parent.parent
HITS: list[str] = []


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # quiet
        pass

    def do_GET(self):  # noqa: N802
        HITS.append(self.path)
        p = self.path.split("?")[0]
        if p == "/ok":
            body = b"<html><head><title>  Demo  Landing &amp; Page </title></head><body>hi</body></html>"
            self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
        elif p == "/redir":
            self.send_response(302); self.send_header("Location", "/ok?from=redir"); self.end_headers()
        elif p == "/relative":
            self.send_response(301); self.send_header("Location", "ok"); self.end_headers()
        elif p == "/loop":
            self.send_response(302); self.send_header("Location", "/loop2"); self.end_headers()
        elif p == "/loop2":
            self.send_response(302); self.send_header("Location", "/loop"); self.end_headers()
        elif p == "/away":
            self.send_response(302); self.send_header("Location", "https://elsewhere.invalid/landing"); self.end_headers()
        elif p == "/egnyte":
            self.send_response(302); self.send_header("Location", "https://bpdadvertising.egnyte.com/navigate/folder/x"); self.end_headers()
        elif p == "/notarget":
            self.send_response(302); self.end_headers()
        elif p == "/pdf":
            self.send_response(200); self.send_header("Content-Type", "application/pdf"); self.end_headers(); self.wfile.write(b"%PDF-1.4")
        elif p == "/notype":
            self.send_response(200); self.end_headers(); self.wfile.write(b"<html></html>")
        elif p == "/blocked":
            self.send_response(403); self.end_headers()
        elif p == "/busy":
            self.send_response(429); self.send_header("Retry-After", "120"); self.end_headers()
        elif p == "/down":
            self.send_response(503); self.end_headers()
        elif p == "/challenge":
            self.send_response(403); self.send_header("cf-mitigated", "challenge"); self.send_header("Content-Type", "text/html"); self.end_headers(); self.wfile.write(b"<html>checking</html>")
        elif p == "/teapot":
            self.send_response(418); self.end_headers()
        else:
            self.send_response(404); self.send_header("Content-Type", "text/html"); self.end_headers(); self.wfile.write(b"<html><title>Not found</title></html>")


@pytest.fixture(scope="module")
def server():
    srv = HTTPServer(("127.0.0.1", 0), Handler)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


@pytest.fixture
def s(server):
    host = server.split("//")[1].split(":")[0]
    return {**landing.DEFAULTS, "enabled": True, "approved_hosts": [host], "deny_hosts": [".egnyte.com"], "per_host_seconds": 0, "allow_any_port": True, "timeout_seconds": 5}


def chk(url, s):
    return landing.check(url, s, allow_private=True)


def test_every_outcome_is_classified(server, s):
    r = chk(server + "/ok?utm_campaign=x&utm_source=y", s)
    assert r["status"] == "works" and r["title"] == "Demo Landing & Page" and r["http_status"] == 200 and r["hops"] == 0
    assert HITS[-1] == "/ok?utm_campaign=x&utm_source=y"            # the URL is sent exactly as given, UTMs and all
    r = chk(server + "/redir", s)
    assert r["status"] == "works" and r["hops"] == 1 and r["final_url"].endswith("/ok?from=redir")
    assert chk(server + "/relative", s)["final_url"].endswith("/ok")   # relative Location resolved against the current URL
    r = chk(server + "/missing", s)
    assert r["status"] == "broken" and r["reason"] == "not found (404)"
    r = chk(server + "/loop", s)
    assert r["status"] == "broken" and r["reason"] == "redirect loop"
    r = chk(server + "/pdf", s)
    assert r["status"] == "broken" and "not a web page" in r["reason"]
    assert chk(server + "/teapot", s)["status"] == "broken"
    r = chk(server + "/away", s)
    assert r["status"] == "redirect" and r["final_url"] == "https://elsewhere.invalid/landing" and "elsewhere.invalid" in r["reason"]
    assert not any("elsewhere" in h for h in HITS)                     # the off-list host was never opened
    assert chk(server + "/egnyte", s)["status"] == "redirect"           # deny list beats everything; not followed
    for path, word in (("/blocked", "blocked"), ("/busy", "rate-limited"), ("/down", "server error"), ("/notype", "no content type"),
                       ("/challenge", "bot challenge"), ("/notarget", "without a target")):
        r = chk(server + path, s)
        assert r["status"] == "unverified" and word in r["reason"], (path, r)
    assert "retry after 120" in chk(server + "/busy", s)["reason"]
    r = chk("http://127.0.0.1:1/closed", s)
    assert r["status"] == "unverified" and "connection failed" in r["reason"]


def test_policy_never_fetches_what_is_not_approved(server, s):
    before = len(HITS)
    assert landing.policy("", s) == ("broken", "blank")
    assert landing.policy("not a url", s)[0] == "broken"
    assert landing.policy("ftp://example.org/x", s)[0] == "broken"
    assert landing.policy("https://user:pw@127.0.0.1/x", s)[0] == "broken"
    assert landing.policy("https://www.example.org/x", s) == ("not_approved", "www.example.org is not on the approved list of landing-page hosts")
    assert landing.policy("https://files.egnyte.com/x", s)[0] == "not_approved"
    assert chk("https://www.example.org/x", s)["status"] == "not_approved"
    assert len(HITS) == before
    sub = {**s, "approved_hosts": [".example.org"]}
    assert landing.policy("https://info.example.org/x", sub)[0] == "fetch" and landing.policy("https://example.org/x", sub)[0] == "fetch"
    assert landing.policy("https://example.org.evil.net/x", sub)[0] == "not_approved"
    # the hub never opens private or loopback addresses unless a test says so
    assert landing.check(server + "/ok", s)["status"] == "not_approved"


def test_cache_reuses_identical_urls_and_retries_failures_sooner(server, s, tmp_path):
    st = Store(tmp_path / "lp.sqlite")
    ads = [{"expected_state": "SHOULD_BE_LIVE", "landing_url": server + "/ok?a=1"}, {"expected_state": "SHOULD_BE_LIVE", "landing_url": server + "/ok?a=1"},
           {"expected_state": "SHOULD_BE_LIVE", "landing_url": server + "/down"}, {"expected_state": "ENDED", "landing_url": server + "/missing"},
           {"expected_state": "SHOULD_BE_LIVE", "landing_url": "https://www.example.org/not-approved"}]
    before = len(HITS)
    dry = landing.refresh(st, ads, dry_run=True, s=s)
    assert dry["urls"] == 3 and dry["fetchable"] == 2 and dry["to_fetch"] == 2 and dry["not_approved"] == 1 and len(HITS) == before
    res = landing.refresh(st, ads, run_id="r1", s={**s, "allow_private_test": True}) if False else None
    # refresh() resolves hosts; loopback is refused unless allowed, so exercise the cache through check() + landing_put directly
    for u in (server + "/ok?a=1", server + "/down"):
        st.landing_put({**chk(u, s), "run_id": "r1"})
    n = len(HITS)
    c = st.landing_get([server + "/ok?a=1", server + "/down", server + "/never"])
    assert set(c) == {server + "/ok?a=1", server + "/down"} and c[server + "/ok?a=1"]["status"] == "works"
    assert landing.fresh(c[server + "/ok?a=1"], s) and landing.fresh(c[server + "/down"], s)
    later = datetime.now(timezone.utc) + timedelta(hours=7)
    assert landing.fresh(c[server + "/ok?a=1"], s, now=later) and not landing.fresh(c[server + "/down"], s, now=later)   # unverified retried after retry_hours
    assert not landing.fresh(c[server + "/ok?a=1"], s, now=later + timedelta(hours=20))
    assert len(HITS) == n                                              # reading the cache made no request


def test_rule_findings_and_coverage(server, s, tmp_path, monkeypatch):
    monkeypatch.setattr(landing, "settings", lambda: s)
    st = Store(tmp_path / "rule.sqlite")
    sheet = "DEMO sheet"
    def ad(row, url, state="SHOULD_BE_LIVE", tab="Demo", channel="Meta"):
        return {"client": "Cottage Health", "sheet": sheet, "tab": tab, "row_num": row, "ad_seq": 1, "channel": channel, "campaign_name": "Demo",
                "naming_convention": f"FBStatic_Row{row}", "naming_key": f"fbstatic_row{row}", "expected_state": state, "landing_url": url}
    ads = [ad(5, server + "/ok"), ad(6, server + "/missing"), ad(7, server + "/away"), ad(8, server + "/blocked"), ad(9, ""), ad(10, "https://www.example.org/p"),
           ad(11, "nonsense url"), ad(12, server + "/ok", state="ENDED"), ad(13, server + "/notchecked")]
    for u in (server + "/ok", server + "/missing", server + "/away", server + "/blocked"):
        st.landing_put({**chk(u, s), "run_id": "r1"})
    d = Data(mode="from_dir", as_of=date(2026, 12, 7), label="t", ads=ads)
    fs, cov = lp_rule.run(d, "Cottage Health", date(2026, 12, 7), store=st)
    by = {}
    for f in fs:
        by.setdefault(f.check, []).append(f)
    assert cov["evaluated"] == 8 and cov["urls"] == 7 and cov["fetchable"] == 5
    assert not cov["complete"] and cov["reason"].startswith("2 live URLs could not be verified")   # rows 8 and 13: never a pass
    assert not cov["checks"]["LP-BROKEN"]["complete"] and cov["checks"]["LP-BLANK"]["complete"]
    broken = {f.evidence["rows"][0]["row"]: f for f in by["LP-BROKEN"]}
    assert set(broken) == {6, 11} and broken[6].state == "fail" and broken[6].severity == "internal" and "not found" in broken[6].title
    assert "invalid" in broken[11].observed
    assert len(by["LP-REDIRECT"]) == 1 and by["LP-REDIRECT"][0].needs_team_input and by["LP-REDIRECT"][0].severity == "warning"
    unv = by["LP-UNVERIFIED"][0]
    assert unv.state == "unchecked" and {r["row"] for r in unv.evidence["rows"]} == {8, 13} and "blocked (403)" in unv.evidence["reasons"]
    na = by["LP-NOT-APPROVED"][0]
    assert na.state == "unchecked" and na.grain == {"host": "www.example.org"} and na.needs_team_input
    blank = by["LP-BLANK"][0]
    assert blank.state == "info" and blank.evidence["rows"][0]["row"] == 9 and "no Landing Page URL" in blank.title
    assert not any(f.evidence.get("rows", [{}])[0].get("row") == 5 for f in fs)                      # a working page raises nothing
    assert not any(f.evidence.get("rows", [{}])[0].get("row") == 12 for f in fs)                     # ended rows are not judged
    # stable keys: the same row judged again gives the same issue key
    fs2, _ = lp_rule.run(d, "Cottage Health", date(2026, 12, 8), store=st)
    assert {f.issue_key for f in fs} == {f.issue_key for f in fs2}
    # off: coverage says so and nothing counts as a pass
    monkeypatch.setattr(landing, "settings", lambda: {**s, "enabled": False})
    _, cov_off = lp_rule.run(d, "Cottage Health", date(2026, 12, 7), store=st)
    assert not cov_off["complete"] and "off" in cov_off["reason"]


def test_api_shows_row_links_and_landing_results(server, s, tmp_path, monkeypatch):
    """The issue endpoint resolves rows to links and attaches the cached landing result; the client summary counts them."""
    from fastapi.testclient import TestClient
    from hub2.app import make_app
    from hub2.engine import run_client
    import subprocess, sys
    subprocess.run([sys.executable, str(ROOT / "scripts" / "make_fixtures2.py")], check=True, capture_output=True)
    monkeypatch.setattr(landing, "settings", lambda: {**s, "approved_hosts": []})
    st = Store(tmp_path / "api.sqlite")
    data = load_dir(ROOT / "data" / "fixtures2", as_of=date(2026, 11, 23), synthetic=True)
    assert all(a.get("file_id") and a.get("landing_url") for a in data.ads)
    r = run_client(st, data, "Cottage Health", today=date(2026, 11, 23))
    assert r["status"] == "success" and r["counts"]["landing"] == {"skipped": "synthetic data: nothing is fetched for fixtures"}
    assert "LP" in r["coverage"]
    app = make_app(mode="fixture", data_path=str(ROOT / "data" / "fixtures2"), store=st)
    t = TestClient(app)
    nd = next(i for i in t.get("/api/issues", params={"check": "NK-NO-DELIVERY", "state": "fail"}).json()["issues"])
    i = t.get(f"/api/issues/{nd['issue_key']}").json()
    assert i["sheet_rows"], "the issue has sheet rows"
    row = i["sheet_rows"][0]
    assert row["resolution"] == "workbook" and row["url"] == "https://docs.google.com/spreadsheets/d/DEMOFILEID00000000000000000000000000/edit" and not row["exact"]
    assert "pick the tab named \"Demo\"" in row["note"] and row["loaded"] == "DEMO-LOAD"
    assert row["landing"][0]["status"] == "not_approved" and "demo.invalid" in row["landing"][0]["detail"] and row["landing"][0]["url"].startswith("https://demo.invalid/")
    summ = t.get("/api/clients/Cottage%20Health/summary").json()["landing_pages"]
    assert summ["counts"]["not_approved"] == summ["live_rows"] - summ["counts"]["blank"] and summ["counts"]["works"] == 0 and summ["approved_hosts"] == []
    na = t.get("/api/issues", params={"check": "LP-NOT-APPROVED"}).json()["issues"]
    assert na and na[0]["machine_state"] == "unchecked" and na[0]["plain"]["fix"]
    # with the tab id on file the link opens the exact row
    table = {"DEMOFILEID00000000000000000000000000": {"title": "demo", "client": "Cottage Health", "tabs": {"demo": 123}}}
    rows = sheetlink.resolve_rows(i["evidence"]["rows"], data.ads, table)
    assert rows[0]["exact"] and rows[0]["url"].endswith(f"/edit?gid=123#gid=123&range={rows[0]['row']}:{rows[0]['row']}")


def test_sheetlink_never_guesses():
    table = {"FILEAAAAAAAAAAAAAAAAAAAAAAAAAA": {"title": "A", "client": "c", "tabs": {"heart": 7}}, "FILEBBBBBBBBBBBBBBBBBBBBBBBBBB": {"title": "A", "client": "c", "tabs": {}}}
    ads = [{"sheet": "A", "tab": "Heart", "row_num": 9, "ad_seq": 1, "file_id": "FILEAAAAAAAAAAAAAAAAAAAAAAAAAA", "naming_key": "k1", "landing_url": "https://x.invalid/1", "load_id": "L1"},
           {"sheet": "A", "tab": "Heart", "row_num": 9, "ad_seq": 2, "file_id": "FILEAAAAAAAAAAAAAAAAAAAAAAAAAA", "naming_key": "k2", "landing_url": "https://x.invalid/2", "load_id": "L1"},
           {"sheet": "Dup", "tab": "T", "row_num": 3, "ad_seq": 1, "file_id": "FILEAAAAAAAAAAAAAAAAAAAAAAAAAA"},
           {"sheet": "Dup", "tab": "T", "row_num": 4, "ad_seq": 1, "file_id": "FILEBBBBBBBBBBBBBBBBBBBBBBBBBB"}]
    idx, by_title = sheetlink.ads_index(ads), sheetlink.sheets_index(ads)
    exact = sheetlink.resolve({"sheet": "A", "tab": " heart ", "row": 9}, idx, by_title, table)      # tab titles compared loosely, ids exact
    assert exact["resolution"] == "row" and exact["exact"] and exact["gid"] == 7 and exact["url"].endswith("range=9:9") and len(exact["ads"]) == 2
    gone = sheetlink.resolve({"sheet": "A", "tab": "Heart", "row": 99}, idx, by_title, table)           # not in this load: workbook known from the title, row unverified
    assert gone["resolution"] == "row" and not gone["exact"] and "not in the latest load" in gone["note"]
    amb = sheetlink.resolve({"sheet": "Dup", "tab": "T", "row": 50}, idx, by_title, table)              # two workbooks share the title: no link
    assert amb["resolution"] == "ambiguous" and amb["url"] is None
    tab = sheetlink.resolve({"sheet": "Dup", "tab": "T", "row": 3}, idx, by_title, table)               # file id known from the row, gid not on file
    assert tab["resolution"] == "workbook" and tab["url"].endswith("/edit") and "row 3" in tab["note"]
    none = sheetlink.resolve({"sheet": "Nope", "tab": "T", "row": 1}, idx, by_title, table)
    assert none["resolution"] == "missing" and none["url"] is None
    assert sheetlink.resolve({"sheet": "A", "tab": "Heart", "row": None}, idx, by_title, table)["resolution"] == "none"
    odd = sheetlink.resolve({"sheet": "A", "tab": "Heart", "row": 2, "file_id": "../evil"}, idx, by_title, table)   # a bad id in evidence is ignored, never put in a link
    assert odd["file_id"] == "FILEAAAAAAAAAAAAAAAAAAAAAAAAAA" and not odd["exact"] and "evil" not in odd["url"]
    # the real config parses and holds every loaded workbook
    real = sheetlink.tabs()
    assert len(real) == 12 and sheetlink.tab_gid("10U3EBRcpcK8RL6vC6Kqzo-fECiqfVNhKUJGCcLC3MCw", "St. Helena") == 1833580206
    assert sheetlink.tab_gid("1zwg3w3y4TcvXkO_7jt-SUbsYlyQY_GGJcp-gc7K9eMQ", "Pediatrics") == 24146905      # trailing space in the workbook title


def test_judge_never_lets_an_unchecked_link_pass(server, s):
    now = datetime.now(timezone.utc)
    ok = {**chk(server + "/ok", s), "run_id": "r"}
    assert landing.judge(server + "/ok", ok, s, now)["status"] == "works"
    stale = landing.judge(server + "/ok", ok, s, now + timedelta(hours=25))
    assert stale["status"] == "unverified" and "older than 24 hours" in stale["reason"]
    assert landing.judge(server + "/ok", None, s, now)["reason"] == "not checked yet"
    assert landing.judge(server + "/ok", ok, {**s, "approved_hosts": []}, now)["status"] == "not_approved"     # approval re-checked before the cache
    moved = {**ok, "hops": 1, "final_url": "https://elsewhere.invalid/final"}                                   # success through a host that is not approved today
    assert landing.judge(server + "/ok", moved, s, now)["status"] == "redirect"
    assert landing.policy("https://127.0.0.1:abc/x", s) == ("broken", "invalid URL (bad port)")
    assert landing.policy("https://127.0.0.1:99999/x", s)[0] == "broken"


def test_rule_coverage_blocks_a_pass_when_links_cannot_be_judged(server, s, tmp_path, monkeypatch):
    """A link that was broken and now answers 403 stays 'not re-evaluated', never 'no longer detected'."""
    monkeypatch.setattr(landing, "settings", lambda: s)
    from hub2.store import Store
    st = Store(tmp_path / "cov.sqlite")
    u = server + "/flaky"
    row = {"client": "Cottage Health", "sheet": "S", "tab": "T", "row_num": 5, "ad_seq": 1, "channel": "Meta", "campaign_name": "Demo", "naming_convention": "FBStatic_X", "naming_key": "fbstatic_x", "expected_state": "SHOULD_BE_LIVE", "landing_url": u}
    twin = {**row, "row_num": 6}
    d = Data(mode="from_dir", as_of=date(2026, 12, 7), label="t", ads=[row, twin])
    st.landing_put({**chk(server + "/missing", s), "url": u, "run_id": "r1"})
    fs, cov = lp_rule.run(d, "Cottage Health", date(2026, 12, 7), store=st)
    assert len(fs) == 1 and fs[0].check == "LP-BROKEN" and [r["row"] for r in fs[0].evidence["rows"]] == [5, 6]   # one flag, both rows
    assert cov["complete"] and cov["checks"]["LP-BROKEN"]["complete"]
    st.start_run("r1", "Cottage Health", "from_dir", "2026-12-07")
    from hub2.engine import run_client
    # the engine merges per-check coverage; simulate the second run through reconcile with the rule's coverage
    st.reconcile("r1", "Cottage Health", fs, {"LP": cov, **cov["checks"]})
    key = fs[0].issue_key
    st.landing_put({**chk(server + "/blocked", s), "url": u, "run_id": "r2"})
    fs2, cov2 = lp_rule.run(d, "Cottage Health", date(2026, 12, 8), store=st)
    assert [f.check for f in fs2] == ["LP-UNVERIFIED"] and not cov2["complete"] and not cov2["checks"]["LP-BROKEN"]["complete"] and cov2["checks"]["LP-UNVERIFIED"]["complete"]
    st.start_run("r2", "Cottage Health", "from_dir", "2026-12-08")
    st.reconcile("r2", "Cottage Health", fs2, {"LP": cov2, **cov2["checks"]})
    assert st.issue(key)["machine_state"] == "unknown"          # not re-evaluated, not a pass
    st.landing_put({**chk(server + "/ok", s), "url": u, "run_id": "r3"})
    fs3, cov3 = lp_rule.run(d, "Cottage Health", date(2026, 12, 9), store=st)
    st.start_run("r3", "Cottage Health", "from_dir", "2026-12-09")
    st.reconcile("r3", "Cottage Health", fs3, {"LP": cov3, **cov3["checks"]})
    assert not fs3 and st.issue(key)["machine_state"] == "pass"   # fixed and confirmed: no longer detected


def test_merge_sheet_rows_fills_older_pulls():
    ads = [{"sheet": "S", "tab": "T", "row_num": 5, "ad_seq": 0}, {"sheet": "S", "tab": "T", "row_num": 6, "ad_seq": 0, "landing_url": "keep"}]
    n = merge_sheet_rows(ads, [{"sheet": "S", "tab": "T", "row_num": 5, "ad_seq": 0, "file_id": "F", "landing_url": "u5"}, {"sheet": "S", "tab": "T", "row_num": 6, "ad_seq": 0, "file_id": "F", "landing_url": "other"}])
    assert n == 3 and ads[0]["file_id"] == "F" and ads[0]["landing_url"] == "u5" and ads[1]["landing_url"] == "keep" and ads[1]["file_id"] == "F"
