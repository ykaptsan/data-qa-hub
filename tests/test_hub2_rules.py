"""hub2 rule behaviour on the synthetic fixtures (data/fixtures2) and small inline cases."""
from datetime import date
from pathlib import Path

import pytest

from hub2 import config
from hub2.engine import run_client
from hub2.ingest import load_dir
from hub2.rules import creative, delivery, freshness, naming_keys, performance, sheet, spend
from hub2.store import Store

ROOT = Path(__file__).resolve().parent.parent
AS_OF = date(2026, 11, 23)
C = "Cottage Health"


@pytest.fixture(scope="module")
def data():
    import subprocess, sys
    subprocess.run([sys.executable, str(ROOT / "scripts" / "make_fixtures2.py")], check=True, capture_output=True)
    return load_dir(ROOT / "data" / "fixtures2", as_of=AS_OF, synthetic=True).for_client(C)


def by_check(findings):
    out = {}
    for f in findings:
        out.setdefault(f.check, []).append(f)
    return out


def test_naming_keys_both_directions(data):
    fs, cov = naming_keys.run(data, C, AS_OF)
    b = by_check(fs)
    assert cov["complete"] and cov["matched"] >= 8
    assert any("Unmapped" in f.evidence["naming_convention_raw"] for f in b["NK-NO-MAPPING"])          # unmatched, mapping required
    assert any(f.evidence["dim_clients"] == ["Demo Other Client"] for f in b["NK-CROSS-CLIENT"])        # cross-client duplicate
    assert any(len(f.evidence["dim_bpd_keys"]) == 2 for f in b["NK-AMBIGUOUS"])                       # ambiguous map
    assert any("Twice" in f.observed for f in b["NK-SHEET-DUP"])                                       # duplicate sheet rows
    assert any("OnlyInSnowflake" in f.evidence["observed_key_raw"] for f in b["NK-MISSING-TRACKER"])  # reverse direction
    nd = {f.evidence["naming_convention_raw"].split("_")[6]: f for f in b["NK-NO-DELIVERY"]}
    assert nd["JustLaunched"].state == "pending" and "lag" in nd["JustLaunched"].observed            # 47 hours: pending
    assert nd["NeverDelivered"].state == "fail" and nd["NeverDelivered"].severity == "client_visible"   # 48h+ after verified refresh
    assert "Costume" not in nd or nd["Costume"].state == "unchecked"                                   # stale S3 refresh: never a fail
    nk_costume = [f for f in b.get("NK-NO-DELIVERY", []) if "Costume" in f.evidence["naming_convention_raw"]]
    assert nk_costume and nk_costume[0].state == "unchecked"
    # look-alike call-out, both directions (Yaniv, 2026-12-07): the GV name delivering is the SB sheet name with one token changed
    lk = nd["NeverDelivered"].evidence["lookalikes"]
    assert lk[0]["name"].startswith("FBStatic_COT_CA_GV_") and lk[0]["differs"] == {"kind": "one-token", "position": 4, "sheet_token": "SB", "data_token": "GV", "score": lk[0]["differs"]["score"]}
    assert "look-alike" in nd["NeverDelivered"].title and "GV in the data and SB on the sheet" in nd["NeverDelivered"].observed
    rev = [f for f in b["NK-MISSING-TRACKER"] if "_GV_" in f.evidence["observed_key_raw"]]
    assert rev and rev[0].evidence["lookalikes"][0]["name"].startswith("FBStatic_COT_CA_SB_") and rev[0].evidence["lookalikes"][0]["row"]
    only = [f for f in b["NK-MISSING-TRACKER"] if "OnlyInSnowflake" in f.evidence["observed_key_raw"]]
    assert only and "lookalikes" not in only[0].evidence


def test_stable_issue_keys_do_not_depend_on_run_date(data):
    fs1, _ = naming_keys.run(data, C, AS_OF)
    fs2, _ = naming_keys.run(data, C, AS_OF.replace(day=24))
    k1 = {f.issue_key for f in fs1 if f.state == "fail"}
    k2 = {f.issue_key for f in fs2 if f.state == "fail"}
    assert k1 <= k2   # a day later, the same issues keep their keys (pending ones may become fails)


def test_delivery_cases(data):
    fs, cov = delivery.run(data, C, AS_OF)
    b = by_check(fs)
    assert cov["complete"]
    assert any("ZeroImp" in f.evidence["naming_convention_raw"] for f in b["DL-ZERO"])
    assert any("Ended" in f.evidence["naming_convention_raw"] for f in b["DL-AFTER-END"])
    assert any("Paused" in f.evidence["naming_convention_raw"] for f in b["DL-WHILE-PAUSED"])
    assert any("NoDc" in f.evidence["naming_convention_raw"] for f in b["DL-DC-MISSING"])
    assert not any("JustLaunched" in f.evidence.get("naming_convention_raw", "") for f in b.get("DL-DC-MISSING", []))   # inside the lag
    bs = [f for f in b["DL-BS-BLANK"]]
    assert [f.evidence["naming_convention_raw"].split("_")[6] for f in bs] == ["NoBs"]   # delivering with Buyer Status blank; the no-data row goes to NK-NO-DELIVERY instead
    assert bs[0].severity == "internal" and "Media" in bs[0].explanation


def test_no_delivery_with_blank_buyer_status_asks_media_and_am(data):
    fs, _ = naming_keys.run(data, C, AS_OF)
    f = next(x for x in fs if x.check == "NK-NO-DELIVERY" and "NoBsNoData" in x.evidence["naming_convention_raw"])
    assert f.state == "fail" and f.title.startswith("Launched on the sheet with Buyer Status blank")
    assert "ask Media and the AM" in f.explanation


def test_freshness_stale_source(data):
    fs, _ = freshness.run(data, C, AS_OF)
    stale = [f for f in fs if f.check == "FR-SOURCE-STALE" and f.state == "fail"]
    assert [f.grain["source"] for f in stale] == ["S3"]


def test_creative_name_and_variants(data):
    fs, _ = creative.run(data, C, AS_OF)
    b = by_check(fs)
    names = [f for f in b["CR-NAME"]]
    assert any(f.evidence.get("traffic_sheet") == "Heard to the ER" and f.evidence.get("dim_all_creative") == "Head To The ER" and f.evidence.get("naming_convention_token") == "HeadToTheER" for f in names)
    assert any(f.state == "unchecked" and "Unmapped" in f.evidence.get("naming_convention_raw", "") for f in names)   # unmapped live ad: not compared, not dropped
    variants = [f for f in b["CR-VARIANT"] if f.state == "fail"]
    assert any(f.evidence.get("sheet_variant") == "V2" and f.evidence.get("dim_variant") == "V1" for f in variants)
    assert not any("Grandfather" in (f.evidence.get("naming_convention_raw") or "") for f in b["CR-VARIANT"])  # optional, absent: skipped
    assert any(f.check == "CR-ROTATION" and f.state == "unchecked" for f in fs)


def test_utm_missing_mapping_vs_mismatch(data, monkeypatch):
    fs, _ = sheet.run(data, C, AS_OF)
    assert any(f.check == "NM-UTM-MAPPING" and f.state == "unchecked" and f.platform == "Meta" for f in fs)   # no mapping: Unchecked
    monkeypatch.setattr(config, "utm_mappings", lambda: [{"client": C, "platform": "Meta", "field": "utm_medium", "dimension": "CHANNEL", "expected": "social-paid",
                                                           "approved_by": "Demo approver", "approved_on": "2026-11-23"}])
    fs, _ = sheet.run(data, C, AS_OF)
    mm = [f for f in fs if f.check == "NM-UTM-MISMATCH"]
    assert len(mm) == 1 and mm[0].evidence["sheet_value"] == "social" and "feed agrees" in mm[0].observed       # mismatch despite source agreement
    assert not any(f.check == "NM-UTM-MAPPING" and f.platform == "Meta" for f in fs)


def test_pacing_with_and_without_plan_to_date(data, tmp_path):
    st = Store(tmp_path / "t.sqlite")
    fs, _ = spend.run(data, C, AS_OF, store=st, run_id="r1")
    by = {f.campaign: f for f in fs if f.check == "SP-PACING"}
    assert by["Demo Heart"].state == "info" and "% of plan to date" in by["Demo Heart"].title
    assert by["Demo Peds"].state == "unchecked" and "plan-to-date not available" in by["Demo Peds"].title
    assert st.plan_history(C, "Demo Heart | SOCIAL")[0]["gross_budget"] == 90000.0


def test_performance_needs_verification_and_reach(data):
    fs, _ = performance.run(data, C, AS_OF)
    breaks = [f for f in fs if f.check == "PF-KPI-BREAK"]
    assert breaks and breaks[0].needs_team_input and breaks[0].title.startswith("Needs verification")
    ucsf = data
    ucsf.ads = [{**a, "client": "UCSF Health", "optimization": "Awareness"} for a in data.ads[:2]]
    fs2, _ = performance.run(ucsf, "UCSF Health", AS_OF)
    assert any(f.check == "PF-REACH" and "not available" in f.title for f in fs2)


def test_full_fixture_run_persists(tmp_path):
    d = load_dir(ROOT / "data" / "fixtures2", as_of=AS_OF, synthetic=True)
    st = Store(tmp_path / "f.sqlite")
    r = run_client(st, d, C, today=AS_OF)
    assert r["status"] == "success" and r["counts"]["new"] > 15
    assert all(v["complete"] for k, v in r["coverage"].items() if k != "PL" and not k.startswith("LP"))
    assert not r["coverage"]["LP"]["complete"] and "not approved" in r["coverage"]["LP"]["reason"]   # fixtures: demo.invalid is never fetched, so nothing passes
