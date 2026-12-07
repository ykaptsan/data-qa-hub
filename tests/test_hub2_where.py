"""Where-to-look prefix (hub2/where.py): verified market from config/markets.yaml, honest fallbacks, disambiguation."""
from hub2 import where


def issue(client, check, grain, title, platform="", campaign="", rows=None, evidence=None, key="k"):
    return {"issue_key": key, "client": client, "check": check, "grain": grain, "title": title, "platform": platform, "campaign": campaign,
            "observed": "", "evidence": {**(evidence or {}), "rows": rows or []}}


def test_market_comes_from_the_approved_mapping_only():
    assert where.market_for("Adventist Health", "fbvid_ahw_ncn_ahsh_na_orthopedics_movingagain_15_learnmore_na_eng") == "St. Helena"
    assert where.market_for("Adventist Health", "FBStatic_AHW_SCN_AHGL_NA_Brand_X_NA_NA_NA_ENG") == "Glendale"
    assert where.market_for("AdventHealth", "fbstatic_aho_rm_co_na_abdominalpainsufferers_edprec2_x_na_na_eng_na_na_na_na_na") == "Colorado"
    assert where.market_for("UCSF Health", "display_ucsf_ca_sf_na_cpl_walking_728x90_na_na_eng") == "San Francisco"
    assert where.market_for("UChicago Medicine", "display_ucm_il_chi_na_cancer_x_300x250_na_na_eng_na_na_na_na_na") == "Chicago"
    assert where.market_for("Cottage Health", "fbstatic_cot_ca_sb_na_brand_heather_na_na_na_eng") == "Santa Barbara"
    assert where.market_for("Adventist Health", "fbstatic_ahw_ccn_ccn_na_cancer_x_na_na_na_eng") is None      # 'ccn' is not an approved market token
    assert where.market_for("Adventist Health", "row-12-NC_MISSING") is None and where.market_for("Adventist Health", None) is None


def test_resolve_prefers_market_then_the_most_specific_context():
    r = where.resolve(issue("Adventist Health", "NK-NO-DELIVERY", {"platform": "Meta", "naming_key": "fbvid_ahw_ncn_ahsh_na_orthopedics_movingagain_15_learnmore_na_eng"}, "t", "Meta", "Orthopedic",
                            rows=[{"sheet": "s", "tab": "St. Helena", "row": 29}]))
    assert r == {"text": "St. Helena", "kind": "market", "label": "St. Helena", "detail": ""}
    r = where.resolve(issue("Adventist Health", "NK-NO-DELIVERY", {"platform": "Meta", "naming_key": "fbstatic_ahw_ccn_ccn_na_cancer_x_na_na_na_eng"}, "t", "Meta", "Cancer", rows=[{"sheet": "s", "tab": "CCN Network Wide", "row": 7}]))
    assert r["kind"] == "tab" and r["text"] == "CCN Network Wide tab" and "no approved market" in r["detail"]
    r = where.resolve(issue("Cottage Health", "NM-SHEET-BAD_DATE", {"sheet": "s", "tab": "Nursing", "row": 12, "detail": "x"}, "t", rows=[{"sheet": "s", "tab": "Nursing", "row": 12}]))
    assert r["text"] == "Nursing tab"
    r = where.resolve(issue("Cottage Health", "LP-NOT-APPROVED", {"host": "www.cottagehealth.org"}, "t"))
    assert r["text"] == "host www.cottagehealth.org" and r["kind"] == "host"
    r = where.resolve(issue("UCSF Health", "SP-PACING", {"campaign": "Dentistry", "channel_family": "DISPLAY"}, "t", campaign="Dentistry"))
    assert r["text"] == "Dentistry · DISPLAY" and r["kind"] == "campaign"
    r = where.resolve(issue("UChicago Medicine", "NK-CROSS-CLIENT", {"platform": "Programmatic Display", "dim_client": "University Of Chicago Ingalls", "group": True}, "t", "Programmatic Display"))
    assert r["text"] == "Programmatic Display, filed under University Of Chicago Ingalls"
    r = where.resolve(issue("AdventHealth", "PL-SISENSE-CUBE", {"cube": "BPD_MARKETING_MONITORING"}, "t"))
    assert r["text"] == "Sisense cube BPD_MARKETING_MONITORING"
    r = where.resolve(issue("Adventist Health", "FR-SHEET-EDIT", {"client": "Adventist Health"}, "t"))
    assert r == {"text": "account-wide", "kind": "account", "label": "", "detail": ""}
    r = where.resolve(issue("Adventist Health", "LP-BLANK", {"sheet": "s", "tab": "CCN South"}, "t"))
    assert r["text"] == "CCN South tab"


def test_annotate_adds_a_creative_identifier_only_when_two_rows_read_alike():
    a = issue("AdventHealth", "DL-WHILE-PAUSED", {"platform": "Meta", "naming_key": "fbvid_aho_rm_co_na_abdominalpainsufferers_edprec2_paindemandscare_15_na_eng_na_na_na_na_na"}, "Paused, still delivering", "Meta", "RMR 2026 ED Precision 2.0", key="a")
    b = issue("AdventHealth", "DL-WHILE-PAUSED", {"platform": "Meta", "naming_key": "fbvid_aho_rm_co_na_abdominalpainsufferers_edprec2_stomachpainrisk_15_na_eng_na_na_na_na_na"}, "Paused, still delivering", "Meta", "RMR 2026 ED Precision 2.0", key="b")
    c = issue("AdventHealth", "NK-NO-DELIVERY", {"platform": "Meta", "naming_key": "fbvid_aho_rm_co_na_abdominalpainsufferers_edprec2_other_15_na_eng_na_na_na_na_na"}, "No delivery", "Meta", "RMR 2026 ED Precision 2.0", key="c")
    where.annotate([a, b, c])
    assert a["where"]["text"] == "Colorado · Meta · RMR 2026 ED Precision 2.0 · paindemandscare 15"
    assert b["where"]["text"] == "Colorado · Meta · RMR 2026 ED Precision 2.0 · stomachpainrisk 15"
    # display sizes of one creative are told apart by the size token; the campaign name is not repeated
    f = issue("Adventist Health", "NK-NO-DELIVERY", {"platform": "Programmatic Display", "naming_key": "displayanimated_ahw_gsn_ahro_na_accessgsn_access_728x90_na_na_eng"}, "No delivery", "Programmatic Display", "Access", key="f")
    g = issue("Adventist Health", "NK-NO-DELIVERY", {"platform": "Programmatic Display", "naming_key": "displayanimated_ahw_gsn_ahro_na_accessgsn_access_300x250_na_na_eng"}, "No delivery", "Programmatic Display", "Access", key="g")
    where.annotate([f, g])
    assert f["where"]["text"] == "Rideout · Programmatic Display · Access · 728x90" and g["where"]["text"] == "Rideout · Programmatic Display · Access · 300x250"
    assert c["where"]["text"] == "Colorado"                        # alone with its title: no identifier needed
    # the title the page shows (plain-English) decides sameness, not the stored title
    d = issue("Cottage Health", "NM-SHEET-BAD_DATE", {"sheet": "s", "tab": "Nursing", "row": 12, "detail": "x", "naming_key": "row-12-BAD_DATE"}, "A date cell", rows=[{"sheet": "s", "tab": "Nursing", "row": 12}], key="d")
    e = issue("Cottage Health", "NM-SHEET-BAD_DATE", {"sheet": "s", "tab": "Nursing", "row": 15, "detail": "x", "naming_key": "row-15-BAD_DATE"}, "A date cell", rows=[{"sheet": "s", "tab": "Nursing", "row": 15}], key="e")
    where.annotate([d, e], {"d": "Date cell unreadable", "e": "Date cell unreadable"})
    assert d["where"]["text"] == "Nursing tab · row 12" and e["where"]["text"] == "Nursing tab · row 15"
    assert where.matches(d, "nursing") and not where.matches(d, "glendale")
