"""Widget -> cube table -> Snowflake lineage, on a tiny cube shaped like the live API output."""
from hub.sisense_client import SisenseClient


class FakeSisense(SisenseClient):
    def __init__(self):
        super().__init__("https://example.invalid", "fake", {"V_FACTS_AD": "DB_X.REPORTING.V_FACTS_AD"})

    def datamodel(self, title):
        conn = {"name": "sf", "provider": "SnowflakeJDBC", "parameters": {"Database": "DB_X"}}
        return {"oid": "m1", "lastBuildTime": "2026-11-11T15:07:00Z", "datasets": [
            {"connection": conn, "schema": {"tables": [
                {"name": "V_FACTS_AD", "type": "base", "schemaName": "DB_X", "columns": [1, 2]},
                {"name": "DIM_ALL", "type": "base", "schemaName": "REPORTING", "columns": [1]},
                {"name": "V_DIM_CALENDAR", "type": "base", "schemaName": "REPORTING", "columns": [1]},
            ]}},
            {"connection": None, "schema": {"tables": [
                {"name": "FACTS_AD", "type": "custom", "expression": {"expression": "SELECT x.[A] AS a FROM [V_FACTS_AD] x"}, "columns": [1]},
                {"name": "Dim_Calendar", "type": "custom", "expression": {"expression": "SELECT * FROM [V_DIM_CALENDAR]"}, "columns": [1]},
            ]}},
        ]}

    def builds(self, oid, limit=10):
        return [{"created": "2026-11-10T15:00:00Z", "completed": "2026-11-10T15:07:00Z", "status": "done", "buildType": "full", "source": "scheduler"},
                {"created": "2026-11-11T15:00:00Z", "completed": "2026-11-11T15:07:00Z", "status": "done", "buildType": "full", "source": "scheduler"}]

    def dashboard(self, dashboard_id):
        return {"title": "INTERNAL - Test", "datasource": {"title": "CUBE"}, "filters": [{"jaql": {"dim": "[DIM_ALL.CLIENT]"}}]}

    def widgets(self, dashboard_id):
        ds = {"title": "CUBE"}
        return [
            {"title": "Title", "type": "richtexteditor", "datasource": ds, "metadata": {"panels": []}},
            {"title": "CTR by quarter", "type": "chart/column", "datasource": ds, "metadata": {"panels": [
                {"name": "categories", "items": [{"jaql": {"table": "DIM_Calendar", "column": "DATE", "dim": "[DIM_Calendar.DATE (Calendar)]"}}]},
                {"name": "values", "items": [{"jaql": {"formula": "SUM([a])/SUM([b])", "context": {
                    "[a]": {"table": "FACTS_AD", "column": "Ad_Clicks"}, "[b]": {"table": "FACTS_AD", "column": "Ad_Impressions"}}}}]},
            ]}},
            {"title": "By client", "type": "pivot2", "datasource": ds, "metadata": {"panels": [
                {"name": "rows", "items": [{"jaql": {"table": "DIM_All", "column": "CLIENT"}}]}]}},
        ]


def test_lineage_resolves_custom_tables_and_overrides():
    lin = FakeSisense().cube_lineage("CUBE")
    assert lin["tables"]["FACTS_AD"]["built_from"] == ["V_FACTS_AD"]
    assert lin["tables"]["FACTS_AD"]["snowflake"] == ["DB_X.REPORTING.V_FACTS_AD"]      # override wins over the wrong schema
    assert lin["tables"]["Dim_Calendar"]["snowflake"] == ["DB_X.REPORTING.V_DIM_CALENDAR"]
    assert lin["last_build"]["completed"] == "2026-11-11T15:07:00Z"                     # latest, not first
    assert "FACTS_AD" in lin["table_names"] and "facts_ad" not in lin["table_names"]


def test_widget_map_walks_formulas_and_ignores_text_widgets():
    s = FakeSisense()
    rows = s.widget_to_table_map("d1", s.cube_lineage("CUBE"))
    assert [r["has_query"] for r in rows] == [False, True, True]
    ctr = rows[1]
    assert ctr["tables"] == ["DIM_Calendar", "FACTS_AD"]
    assert "FACTS_AD.Ad_Clicks" in ctr["columns"] and "FACTS_AD.Ad_Impressions" in ctr["columns"]
    assert ctr["snowflake"] == ["DB_X.REPORTING.V_DIM_CALENDAR", "DB_X.REPORTING.V_FACTS_AD"]


def test_dashboard_map_merges_case_variants():
    m = FakeSisense().dashboard_table_map("d1")
    assert m["widgets"] == 3 and m["widgets_with_data"] == 2
    tables = {t["table"]: t for t in m["cube_tables"]}
    assert set(tables) == {"DIM_Calendar", "FACTS_AD", "DIM_All"}
    assert tables["DIM_All"]["snowflake"] == ["DB_X.REPORTING.DIM_ALL"]
    assert m["filters"] == ["[DIM_ALL.CLIENT]"]


def test_cube_freshness_flags_old_builds():
    f = FakeSisense().cube_freshness("CUBE", max_age_hours=30)
    assert f["completed"] == "2026-11-11T15:07:00Z"
    assert f["age_hours"] is not None
    assert f["stale"] == (f["age_hours"] > 30)
