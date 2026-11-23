"""The check register: statuses per client, and the reverse (Snowflake -> sheet) check."""
from datetime import date

from hub import checks, registry


def _snap(flags, **kw):
    base = {"clients": ["C"], "flags": flags, "sisense_available": True, "violet_available": True,
            "sources": {"C": {"sheet_list": [{"label": "Core", "loaded": True}], "dashboard_list": [{"id": "x", "label": "Dash"}]}},
            "check_context": {"failed_sections": [], "by_client": {"C": {"ads_rows": 10, "stage_rows": 5, "gap_rows": 2, "pacing_rows": 1, "kpi_series": 3, "data_as_of": "2026-11-21"}}}}
    base.update(kw)
    return base


def test_every_emitted_kind_maps_to_a_check():
    reg = registry.load()
    emitted = {"NC_MISSING", "NC_EMPTY_POSITION", "NC_POSITION_COUNT", "AD_TYPE_MISMATCH", "UTM_EMPTY", "UTM_MEDIUM_OFF_PATTERN",
               "DATA_CONFIRMATION_BLANK", "STATUS_STALE", "STATUS_CONFLICT", "END_BEFORE_LAUNCH", "STOPS_AT_DIM_ALL", "STOPS_AT_FACTS",
               "STOPS_AT_PLACEMENT", "STOPS_AT_THIRDBASE", "SHOULD_BE_LIVE_NOT_DELIVERING", "GROUP_SHOULD_BE_LIVE_NOT_DELIVERING",
               "DELIVERING_AFTER_END", "DELIVERING_WHILE_STOPPED", "KPI_BREAK", "SETTLING_SWING", "CUBE_STALE", "UNSHEETED", "GROUP_UNSHEETED",
               "SHEET_BAD_DATE", "SHEET_NO_AD_NAME", "SHEET_AD_NAME_SHAPE", "SHEET_END_BEFORE_LAUNCH", "SHEET_BAD_MONEY", "SHEET_LIVE_AFTER_END"}
    missing = emitted - set(reg["by_kind"])
    assert not missing, missing


def test_statuses_pass_fail_blocked_na_not_built():
    f_open = {"id": "f1", "client": "C", "kind": "NC_MISSING", "severity": "internal", "state": "open"}
    f_done = {"id": "f2", "client": "C", "kind": "NC_MISSING", "severity": "internal", "state": "done"}
    f_cv = {"id": "f3", "client": "C", "kind": "SHOULD_BE_LIVE_NOT_DELIVERING", "severity": "client_visible", "state": "open"}
    ev = registry.evaluate(_snap([f_open, f_done, f_cv]), today=date(2026, 11, 23))
    rows = {r["id"]: r for r in ev["by_client"]["C"]}
    assert rows["REC-01"]["status"] == "fail" and rows["REC-01"]["open"] == 1 and rows["REC-01"]["resolved"] == 1
    assert rows["PIPE-05"]["status"] == "fail" and rows["PIPE-05"]["severity"] == "client_visible"
    assert rows["REC-02"]["status"] == "pass" and rows["REC-02"]["checked"] == 10
    assert rows["REC-05"]["status"] == "not_built" and rows["REC-05"]["note"]
    assert rows["COV-02"]["status"] == "pass"
    assert ev["flag_check"] == {"f1": "REC-01", "f2": "REC-01", "f3": "PIPE-05"}


def test_blocked_when_data_could_not_be_read_and_na_without_dashboards():
    snap = _snap([])
    snap["check_context"]["failed_sections"] = ["stages"]
    snap["sources"]["C"]["dashboard_list"] = []
    rows = {r["id"]: r for r in registry.evaluate(snap, today=date(2026, 11, 23))["by_client"]["C"]}
    assert rows["PIPE-01"]["status"] == "blocked"
    assert rows["PIPE-05"]["status"] == "pass"            # gaps were read
    assert rows["PIPE-10"]["status"] == "na"              # no dashboards
    assert rows["COV-01"]["status"] == "pass"


def test_coverage_checks_report_unloaded_sheets_and_stale_data():
    snap = _snap([])
    snap["sources"]["C"]["sheet_list"].append({"label": "WFD 2026", "loaded": False})
    snap["check_context"]["by_client"]["C"]["data_as_of"] = "2026-11-10"
    rows = {r["id"]: r for r in registry.evaluate(snap, today=date(2026, 11, 23))["by_client"]["C"]}
    assert rows["COV-01"]["status"] == "fail" and "WFD 2026" in rows["COV-01"]["note"]
    assert rows["COV-02"]["status"] == "fail" and "13 days" in rows["COV-02"]["note"]


def test_unsheeted_groups_by_campaign_and_maps_client_names():
    rows = [{"client": "University Of Chicago Medicine", "campaign": "Cancer", "naming_convention": f"Display_UCM_x_x_x_x_Ad{i}_300x250_NA_ENG_NA_NA_NA_NA_NA_NA",
             "first_delivery": "2026-10-01", "last_delivery": "2026-11-20", "impressions": 1000 * (i + 1), "cost": 5.0, "sources": "BRKTHRU"} for i in range(3)]
    rows.append({"client": "Cottage Health", "campaign": "Brand", "naming_convention": "FBStatic_COT_x_x_x_Brand_Solo_NA_NA_NA_ENG",
                 "first_delivery": "2026-11-01", "last_delivery": "2026-11-20", "impressions": 500, "cost": 1.0, "sources": "SM"})
    out = checks.check_unsheeted(rows, {"University Of Chicago Medicine": "UChicago Medicine", "Cottage Health": "Cottage Health"})
    kinds = {(f.client, f.kind): f for f in out}
    g = kinds[("UChicago Medicine", "GROUP_UNSHEETED")]
    assert g.title == "3 Cancer ads are delivering but are on no traffic sheet" and len(g.items) == 3
    assert g.evidence["impressions_30d"] == 6000
    s = kinds[("Cottage Health", "UNSHEETED")]
    assert "Solo (Brand) is delivering but is on no traffic sheet" == s.title
