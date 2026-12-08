"""Plain-English wording: every check has words and a fix, and wording never breaks on thin data."""
from hub2 import plain
from hub2.app import CHECK_LABELS


def issue(check, **kw):
    base = {"check": check, "client": "Cottage Health", "platform": "Meta", "campaign": "Virtual Care", "title": "t", "expected": "e", "observed": "o",
            "explanation": "x", "machine_state": "fail", "severity": "client_visible", "grain": {"naming_key": "k"}, "regressed": False,
            "evidence": {"naming_convention_raw": "FBStatic_COT_CA_SB_NA_VirtualCare_Hero_NA_NA_NA_ENG", "launch_date": "2026-11-02", "end_date": "2026-12-31",
                         "last_delivery": "2026-11-23", "impressions_last_7d": 18172, "rows": [{"sheet": "2026 Campaign Tracker", "tab": "Virtual Care", "row": 14}]},
            "refresh": {"last_date": "2026-11-22"}}
    base.update(kw)
    return base


def test_every_known_check_has_a_fix():
    for code in CHECK_LABELS:
        d = plain.describe(issue(code))
        assert d["title"] and d["summary"] and d["fix"], code
        assert all(isinstance(f, str) and f for f in d["fix"]), code


def test_no_delivery_reads_plainly():
    d = plain.describe(issue("NK-NO-DELIVERY", evidence={**issue("NK-NO-DELIVERY")["evidence"], "buyer_status": "Live"}))
    assert d["title"] == "Live on the sheet, but no delivery in Snowflake"
    assert "Nov 2, 2026" in d["summary"] and "Nov 22, 2026" in d["summary"]
    assert d["where"] == ["2026 Campaign Tracker, Virtual Care tab, row 14"]
    assert ["Launch date", "Nov 2, 2026"] in d["facts"] and ["Impressions, last 7 days", "18,172"] in d["facts"]
    assert any("Naming Convention" in f for f in d["fix"])


def test_after_end_uses_latest_flight_date():
    d = plain.describe(issue("DL-AFTER-END", evidence={"end_date": "2026-03-31", "latest_end_date": "2026-06-30", "last_delivery": "2026-11-23", "impressions_last_7d": 5}))
    assert "Jun 30, 2026" in d["summary"] and "Mar 31" not in d["summary"]


def test_unchecked_and_regressed_wording():
    d = plain.describe(issue("DL-STOPPED", machine_state="unchecked", title="Stopped-delivery check not judged: refresh not verified"))
    assert d["title"].startswith("Stopped-delivery check not judged") and "not a pass" in d["why"]
    r = plain.describe(issue("DL-STOPPED", regressed=True))
    assert "Verified" in r["why"]


def test_never_raises_on_thin_data():
    for code in ["NK-NO-DELIVERY", "DL-AFTER-END", "NM-SHEET-BAD_DATE", "PL-STOP-DIM_ALL", "SP-PACING", "ZZ-UNKNOWN", ""]:
        d = plain.describe({"check": code, "title": "", "evidence": {}, "grain": {}})
        assert isinstance(d["fix"], list) and isinstance(d["facts"], list) and isinstance(d["title"], str)


def test_violet_answer_in_plain_words():
    raw = "**DISAGREE** In DB_BPD_P_RAW.SEMANTIC.V_THIRDBASE_DAILY, I found 67 rows under CLIENT = 'Cottage Health' (OTT, DATASOURCE = BRKTHRU) from 2026-09-17; the tracker (V_TRACKER_TRAFFIC_ADS) says live."
    d = plain.describe(issue("NK-NO-DELIVERY", violet_verdict="disagrees", violet_text=raw, violet_at="2026-11-24T18:00:00+00:00"))
    v = d["violet"]
    assert v["verdict"] == "disagrees" and v["lead"].startswith("Violet looked at the same data and reads it differently")
    assert "DISAGREE" not in v["text"] and "V_THIRDBASE" not in v["text"] and "DB_BPD" not in v["text"] and "**" not in v["text"]
    assert v["text"].startswith("In the delivery data, I found 67 rows under client \"Cottage Health\" (OTT, source BrkThru)")
    assert "the loaded traffic sheet" in v["text"]
    assert plain.describe(issue("NK-NO-DELIVERY"))["violet"] is None
    assert plain.violet_plain("AGREE\nI found 0 rows too.") == "I found 0 rows too."


def test_no_delivery_with_blank_buyer_status_asks_media_and_am():
    d = plain.describe(issue("NK-NO-DELIVERY", evidence={**issue("NK-NO-DELIVERY")["evidence"], "buyer_status": ""}))
    assert d["title"].startswith("Launched on the sheet with Buyer Status blank")
    assert "until Media updates the sheet" in d["summary"]
    assert d["fix"][0].startswith("Ask Media and the AM")


def test_delivering_with_blank_buyer_status_tells_media_to_update_the_sheet():
    d = plain.describe(issue("DL-BS-BLANK", evidence={**issue("NK-NO-DELIVERY")["evidence"], "buyer_status": "", "first_delivery": "2026-11-03"}))
    assert d["title"] == "Delivering, but Buyer Status on the sheet is blank"
    assert "Nov 3, 2026" in d["summary"] and d["fix"][0].startswith("Media: set Buyer Status")
