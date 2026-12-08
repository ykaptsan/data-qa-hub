"""The internal status sheet as an agenda source: header detection, carried-down columns, cell citations, matching to
traffic-sheet campaigns, pause dates, and the merge into the drafted agenda."""
from datetime import date

from hub2 import status_sheet as ss

RAW = {"client": "Demo Client", "title": "INTERNAL Demo Status Sheet", "tab": "Performance Marketing", "pulled_at": "2026-12-08T20:00:00+00:00",
       "values": [[], ["", "", "", "", "", "Performance Marketing Internal Status Sheet"], [],
                  ["", "PROGRAM AREA", "PROJECT #", "PROJECT NAME", "DELIVERABLES/ITEMS", "PROJECT STATUS", "NEXT STEPS", "UPCOMING MILESTONES", "AM LEAD"],
                  ["", "Media Campaigns", "26-001", "Service Lines - Media", "SEM", "In-Market", "Auto set to pause 12/18"],
                  ["", "", "", "", "SEM Budget Recos", "On Hold"],
                  ["", "", "26-084", "Interim Brand - Media", "Interim Brand", "In Progress", "Plan approved\nBrkThru live 12/7\nAwaiting LinkedIn creative", "Campaign Flight: 12/10 - Jan"],
                  ["", "", "26-099", "Ancillary Paid Media Support", "Ortho La Grange Memo", "w/ UCM", "approved waiting on creative"],
                  ["", "", "26-066", "Digestive Diseases and Transplant - Media", "Media Buying/Optimization", "In Progress", "Transplant plan by 12/7 to launch"],
                  [],
                  ["", "Reporting", "26-052", "Analytics & Reporting", "Dashboard", "In Progress", "Cheat Sheet: 12/9 glossary feedback", "12/15 QA\n12/18 training"],
                  ["", "", "", "", "Quarterly Report - Q3", "Completed"]]}
ADS = [{"campaign_name": "Interim Brand", "channel": "Programmatic Display", "channel_family": "DISPLAY", "launch_date": "2026-12-07", "expected_state": "SHOULD_BE_LIVE"},
       {"campaign_name": "Transplant", "channel": "Linkedin", "channel_family": "SOCIAL", "launch_date": "2026-12-02", "expected_state": "SHOULD_BE_LIVE"},
       {"campaign_name": "Ortho Joint", "channel": "Meta", "channel_family": "SOCIAL", "launch_date": "2026-07-01", "expected_state": "ENDED"},
       {"campaign_name": "Cancer GI", "channel": "Programmatic Display", "channel_family": "DISPLAY", "launch_date": "2026-07-06", "expected_state": "ENDED"},
       {"campaign_name": "Neuro MS", "channel": "SEM", "channel_family": "SEARCH", "launch_date": "2026-07-01", "expected_state": "SHOULD_BE_LIVE"}]


def test_parse_keeps_sheet_rows_and_carries_columns_down():
    sh = ss.parse(RAW)
    rows = {r["deliverable"]: r for r in sh["rows"]}
    assert rows["SEM"]["row"] == 5 and rows["SEM"]["cells"]["next_steps"] == "G5" and rows["SEM"]["cells"]["status"] == "F5"
    assert rows["SEM Budget Recos"]["program_area"] == "Media Campaigns" and rows["SEM Budget Recos"]["project"] == "Service Lines - Media"
    assert rows["Media Buying/Optimization"]["project"] == "Digestive Diseases and Transplant - Media"
    assert rows["Dashboard"]["program_area"] == "Reporting" and rows["Dashboard"]["cells"]["milestones"] == "H11"


def test_campaign_rows_skip_done_on_hold_and_deliverables_about_a_campaign():
    sh = ss.parse(RAW)
    names = [r["deliverable"] for r in ss.campaign_rows(sh["rows"])]
    assert names == ["SEM", "Interim Brand", "Media Buying/Optimization"]       # no On Hold, no memo, no Completed


def test_matching_needs_the_whole_campaign_name_or_two_words():
    sh = ss.parse(RAW)
    rows = {r["deliverable"]: r for r in sh["rows"]}
    assert ss.match_campaigns(rows["Interim Brand"], ADS) == ["Interim Brand"]
    assert ss.match_campaigns(rows["Media Buying/Optimization"], ADS) == ["Transplant"]     # from the project name
    assert ss.match_campaigns(rows["Ortho La Grange Memo"], ADS) == []                        # 'Ortho' alone is not 'Ortho Joint'
    assert ss.is_sem(rows["SEM"]) and "1 SEM row" in ss.sem_summary(ADS)


def test_draft_routes_pauses_to_ending_and_cites_cells():
    sh = ss.parse(RAW)
    d = ss.draft(sh, ADS, date(2026, 12, 7), date(2026, 12, 8))
    assert [e["name"] for e in d["ending"]] == ["SEM"] and "12/18 is outside the 10-day window" in d["ending"][0]["ask"]
    assert "Performance Marketing F5:G5" in d["ending"][0]["sources"]
    ib = next(e for e in d["launching"] if e["name"] == "Interim Brand")
    assert ib["camps"] == ["Interim Brand"] and "BrkThru live 12/7" in ib["said"] and "Programmatic Display from 12/7" in ib["traffic"]
    assert [e["name"] for e in d["flags"]] == ["Dashboard"] and "12/15 QA" in d["flags"][0]["said"]
    assert ss.bullet(d["flags"][0]).startswith("Dashboard: In Progress: Cheat Sheet")


def test_dates_roll_to_next_year_when_the_month_is_behind():
    assert ss.dates_in("tell client 12/17 and 1/14", date(2026, 12, 8)) == [date(2026, 12, 17), date(2027, 1, 14)]
