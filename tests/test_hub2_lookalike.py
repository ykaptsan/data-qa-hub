"""Look-alike names: the pairs from product-mgt#1441, the siblings that must NOT pair, and the wording on the flag."""
from hub2 import lookalike, plain

GSN = "DisplayAnimated_AHW_GSN_AHRO_NA_AccessGSN_Access_728x90_NA_NA_ENG"
NCN = "DisplayAnimated_AHW_NCN_AHRO_NA_AccessGSN_Access_728x90_NA_NA_ENG"


def test_one_token_difference_names_the_position():
    d = lookalike.compare(GSN, NCN)
    assert d["kind"] == "one-token" and d["position"] == 3 and (d["sheet_token"], d["data_token"]) == ("GSN", "NCN")
    d = lookalike.compare("LIVid_COT_CA_SB_NA_Nursing_Julia90_90_LearnMore_NA_ENG", "LIVid_COT_CA_SB_NA_Nursing_Julia90_90_NA_NA_ENG")
    assert d["kind"] == "one-token" and d["position"] == 9


def test_sizes_and_durations_are_different_ads_not_lookalikes():
    assert lookalike.compare(GSN, GSN.replace("728x90", "300x250")) is None
    assert lookalike.compare("PVid_AHW_GSN_AHRO_NA_AccessGSN_Access_15_NA_NA_ENG", "PVid_AHW_GSN_AHRO_NA_AccessGSN_Access_30_NA_NA_ENG") is None
    assert lookalike.compare(GSN, GSN) is None
    assert lookalike.compare(GSN, "FBVid_COT_CA_SB_NA_Brand_Brand30_30_NA_NA_ENG") is None


def test_hand_typed_variants_and_free_text_posts():
    assert lookalike.compare("BPost_AHW_SCN_AHGL_NA_Reputation_AHGLBreastCancerAniKanian_NA_NA_NA_ENG",
                             "BPost_AHW_SCR_Gdl_NA_Rep_AHGL Breast Cancer Ani Kanian_NA_NA_N A_Eng")["kind"] == "similar"
    assert lookalike.compare("BPost_AHW_GSN_AHLM_NA_Reputation_AHLMUroBlogBoostPost_NA_NA_NA_ENG", "AHLM Uro Blog Boost Post")["kind"] == "creative"
    assert lookalike.compare("BPost_AHW_CSN_AHSL_NA_Reputation_LungCancerDinner_NA_NA_NA_ENG", "Sierra Vista and Twin Cities - Lung Cancer Dinner Post")["kind"] == "creative"


def test_find_ranks_the_exact_size_first_and_caps_the_list():
    pool = [{"naming_convention": GSN.replace("GSN", "NCN").replace("728x90", s), "impressions": 10} for s in ("300x250", "160x600", "320x50")]
    pool.append({"naming_convention": NCN, "impressions": 5})
    out = lookalike.find(GSN, pool)
    assert out and out[0]["naming_convention"] == NCN and len(out) <= lookalike.MAX_MATCHES
    assert all(m["differs"]["kind"] == "one-token" for m in out) and len(out) == 1   # the other sizes are different ads


def test_flag_wording_asks_whether_the_two_are_one_ad():
    i = {"check": "NK-NO-DELIVERY", "platform": "Programmatic Display", "campaign": "Access", "machine_state": "fail",
         "evidence": {"naming_convention_raw": GSN, "launch_date": "2026-11-13",
                      "lookalikes": [{"name": NCN, "impressions": 156570, "first_delivery": "2026-11-16", "last_delivery": "2026-12-05", "sources": "1P",
                                      "differs": {"kind": "one-token", "position": 3, "sheet_token": "GSN", "data_token": "NCN", "score": 0.96},
                                      "note": lookalike.describe(GSN, {"differs": {"kind": "one-token", "position": 3, "sheet_token": "GSN", "data_token": "NCN"}})}]}}
    d = plain.describe(i)
    assert "look-alike" in d["title"] and "Are these the same ad?" in d["summary"] and "NCN in the data and GSN on the sheet" in d["summary"]
    assert any("New Naming Convention" in f for f in d["fix"]) and d["lookalikes"][0]["name"] == NCN
    assert ["Look-alike name", NCN] in d["facts"]
    # without a look-alike the wording is unchanged
    i["evidence"].pop("lookalikes")
    d2 = plain.describe(i)
    assert "look-alike" not in d2["title"] and d2["lookalikes"] == []
