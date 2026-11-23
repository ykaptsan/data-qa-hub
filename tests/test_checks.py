"""The real flags found in the UCSF, RMR, Cottage and WFD sheets, as tests."""
from datetime import date

from hub import checks

SPECS = {"ucsf": {"positions": [11], "prefix_adtype": {"FBAnimated": "Animation", "FBStatic": "Static"},
                  "utm_medium_allowed": {"meta-bpd": ["social-paid"]}},
         "adventhealth": {"positions": [15], "prefix_adtype": {"FBAnimated": "Animation", "FBStatic": "Static"}},
         "cottage": {"positions": [11], "prefix_adtype": {"FBStatic": "Static"}}}
CS = {"UCSF Health": "ucsf", "AdventHealth": "adventhealth", "Cottage Health": "cottage"}
TODAY = date(2026, 11, 11)


def row(**kw):
    base = dict(client="UCSF Health", sheet="FY27 tracker", tab="Dentistry", row_num=12, campaign_name="Dentistry (ODC)",
                channel="Meta", ad_type="Animation", naming_convention="FBAnimated_UCSF_CA_SF_NA_ODC_AniScheduling_NA_NA_V2_ENG",
                launch_date="2026-11-02", end_date="2027-09-13", buyer_status_raw="Live", data_confirmation_raw="",
                expected_state="SHOULD_BE_LIVE", landing_url="https://x?utm_source=meta-bpd&utm_medium=social-paid&utm_campaign=odc_de",
                utm_source="meta-bpd", utm_medium="social-paid", utm_campaign="odc_de", notes="")
    base.update(kw)
    return base


def kinds(rows):
    return sorted(f.kind for f in checks.check_ad_rows(rows, SPECS, CS, TODAY))


def test_dentistry_live_without_confirmation():
    assert "DATA_CONFIRMATION_BLANK" in kinds([row()])


def test_stale_troubleshooting_note():
    r = row(data_confirmation_raw="Troubleshooting", notes="Needs to be added to DIM UCSF, this has been done on 10/16")
    assert "STATUS_STALE" in kinds([r])


def test_rmr_ad_type_vs_name():
    r = row(client="AdventHealth", ad_type="Static", naming_convention="FBAnimated_AHF_FL_CFD_NA_ER_GlucoseTroubleNow_NA_NA_NA_ENG_NA_NA_NA_NA")
    assert "AD_TYPE_MISMATCH" in kinds([r])


def test_cottage_empty_position_and_status_conflict():
    r = row(client="Cottage Health", ad_type="Static", naming_convention="FBStatic_Cot_CA__NA_Heart_CoupleCar_NA_NA_NA_ENG",
            buyer_status_raw="Live", data_confirmation_raw="Data Ended")
    k = kinds([r])
    assert "NC_EMPTY_POSITION" in k and "STATUS_CONFLICT" in k


def test_utm_medium_off_pattern_and_empty_campaign():
    r = row(utm_medium="social", landing_url="https://x?utm_source=meta-bpd&utm_medium=social&utm_campaign=")
    k = kinds([r])
    assert "UTM_MEDIUM_OFF_PATTERN" in k and "UTM_EMPTY" in k


def test_end_before_launch():
    assert "END_BEFORE_LAUNCH" in kinds([row(launch_date="2026-11-29", end_date="2026-11-10")])


def test_gap_grouping_collapses_a_stalled_source():
    gaps = [dict(client="UCSF Health", campaign_name="Cancer Preference Local", channel_family="DISPLAY",
                 gap="SHOULD_BE_LIVE_NOT_DELIVERING", last_delivery="2026-10-31", launch_date="2026-10-22",
                 naming_convention=f"DisplayAnimated_UCSF_CA_SF_NA_CPL_X{i}_300x250_NA_Retargeting_ENG",
                 impressions_in_flight=100, datasources="BrkThru") for i in range(14)]
    gaps.append(dict(client="Cottage Health", campaign_name="Brand", channel_family="OTT_CTV", gap="SHOULD_BE_LIVE_NOT_DELIVERING",
                     last_delivery=None, launch_date="2026-09-17", naming_convention="PauseAd_COT_CA_SB_NA_Brand_X_1920x1080_NA_NA_ENG"))
    out = checks.check_gaps(gaps)
    assert len(out) == 2
    grouped = next(f for f in out if f.kind.startswith("GROUP_"))
    assert len(grouped.items) == 14 and "since 10/31" in grouped.title
