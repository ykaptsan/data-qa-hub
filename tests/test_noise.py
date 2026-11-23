"""Noise rules added after the first live run (2026-11-11)."""
from datetime import date

from hub import checks, performance
from hub.flags import Flag


def test_display_prefix_covers_static_and_animated_banners():
    assert checks._adtype_compatible("Banner", "Animated Banner")
    assert checks._adtype_compatible("Banner", "Static Banner")
    assert not checks._adtype_compatible("Banner", ":15 Video")
    assert checks._adtype_compatible("Static", "Social Display")      # a format any Meta ad can take
    assert checks._adtype_compatible("Pause Ad", "Pause Ad")
    assert not checks._adtype_compatible("Video", "Static")


def test_trickle_after_end_is_a_warning_not_client_visible():
    base = dict(client="C", campaign_name="Camp", channel_family="DISPLAY", end_date="2026-10-31",
                last_delivery="2026-11-05", naming_convention="Display_C_x_x_x_x_Ad_300x250_x_x_ENG", data_as_of="2026-11-11")
    small = checks.check_gaps([{**base, "gap": "DELIVERING_AFTER_END", "impressions_after_end": 3}])
    big = checks.check_gaps([{**base, "gap": "DELIVERING_AFTER_END", "impressions_after_end": 10_000}])
    assert small[0].severity == "warning" and "trickled 3 impressions" in small[0].title
    assert big[0].severity == "client_visible" and "still delivering after its end date" in big[0].title


def test_stopped_delivering_is_worded_as_stopped_not_nothing():
    g = {"client": "C", "campaign_name": "Camp", "channel_family": "SOCIAL", "gap": "SHOULD_BE_LIVE_NOT_DELIVERING",
         "last_delivery": "2026-10-22", "impressions_in_flight": 124636, "end_date": "2026-12-31", "data_as_of": "2026-11-11",
         "naming_convention": "RedditStatic_C_x_x_x_Neuro_LeadingNeurosurgeons_NA_NA_NA_ENG"}
    f = checks.check_gaps([g])[0]
    assert "stopped delivering on 10/22" in f.title
    f2 = checks.check_gaps([{**g, "last_delivery": None, "launch_date": "2026-09-21"}])[0]
    assert "has nothing in the dashboard data" in f2.title


def test_loader_duplicates_are_dropped_when_the_hub_flagged_the_same_row():
    hub = Flag(client="C", layer="reconciliation", kind="END_BEFORE_LAUNCH", severity="internal", title="t", why="w", sheet="s", tab="t", row=9)
    loader = Flag(client="C", layer="reconciliation", kind="SHEET_END_BEFORE_LAUNCH", severity="internal", title="t", why="w", sheet="s", tab="t", row=9)
    other = Flag(client="C", layer="reconciliation", kind="SHEET_END_BEFORE_LAUNCH", severity="internal", title="t", why="w", sheet="s", tab="t", row=10)
    kept = checks.drop_loader_duplicates([hub, loader, other])
    assert kept == [hub, other]


def test_loader_issues_on_non_ad_tabs_are_skipped():
    issues = [{"client": "C", "sheet": "s", "tab": "Media Change Log", "row_num": 3, "code": "BAD_DATE", "detail": "entry_date: 'Weekly'"},
              {"client": "C", "sheet": "s", "tab": "Heart", "row_num": 5, "code": "BAD_DATE", "detail": "launch_date: 'TBD'"}]
    out = checks.check_loader_issues(issues, ad_tabs={("C", "Heart")})
    assert [f.tab for f in out] == ["Heart"]


def test_row_flags_group_and_name_the_ad():
    rows = [{"client": "C", "sheet": "s", "tab": "Heart", "row_num": i, "naming_convention": f"FBStatic_C_x_x_x_Heart_Ad{i}_NA_NA_NA_ENG",
             "buyer_status_raw": "Live", "data_confirmation_raw": "Data Ended", "expected_state": "SHOULD_BE_LIVE",
             "launch_date": "2026-03-09", "end_date": "2025-03-25"} for i in range(3)]
    flags = checks.group_row_flags(checks.check_ad_rows(rows, {}, {}, today=date(2026, 11, 11)))
    kinds = {f.kind: f for f in flags}
    assert kinds["STATUS_CONFLICT"].title == "3 ads on Heart: buyer says Live, data team says Data Ended"
    assert kinds["STATUS_CONFLICT"].items[0].startswith("FBStatic_C")
    assert kinds["END_BEFORE_LAUNCH"].title == "3 ads on Heart have an end date before their launch date"
    assert "year typo" in kinds["END_BEFORE_LAUNCH"].why


def test_finished_campaigns_do_not_get_kpi_flags():
    weeks = [{"client": "C", "campaign": "Camp", "channel": "Meta", "week": w, "impressions": 10000, "clicks": c}
             for (w, c) in [("2026-07-06", 30), ("2026-07-13", 30), ("2026-07-20", 30), ("2026-07-27", 30), ("2026-08-03", 30), ("2026-08-10", 10)]]
    assert performance.check_weekly(weeks, lambda ch: "META", today=date(2026, 8, 18))      # last week complete: flagged
    assert not performance.check_weekly(weeks, lambda ch: "META", today=date(2026, 11, 11))  # ended in August: silent


def test_partial_current_week_is_not_judged():
    weeks = [{"client": "C", "campaign": "Camp", "channel": "Meta", "week": w, "impressions": 10000, "clicks": c}
             for (w, c) in [("2026-09-28", 30), ("2026-10-05", 30), ("2026-10-12", 30), ("2026-10-19", 30), ("2026-10-26", 30), ("2026-11-02", 30), ("2026-11-09", 5)]]
    assert not performance.check_weekly(weeks, lambda ch: "META", today=date(2026, 11, 11))   # 11/09 week has 3 days
    assert performance.check_weekly(weeks, lambda ch: "META", today=date(2026, 11, 17))       # now complete: flagged
