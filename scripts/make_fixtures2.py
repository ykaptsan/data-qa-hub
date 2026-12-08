"""Synthetic demo data for hub2 (data/fixtures2). Clearly labelled, no real rows, no identifiers.

Covers the acceptance cases: matching and unmatched names, a cross-client duplicate, an ambiguous map,
a missing UTM mapping, a UTM mismatch despite source agreement, optional and required variants,
a pending delivery at 47 hours, an eligible missing delivery at 48+ hours after a verified refresh,
a stale refresh at 48+ hours, explicit zero impressions, a full-campaign budget without a plan-to-date,
creative timing, and missing reach.

    python scripts/make_fixtures2.py        # writes data/fixtures2/*.json, as_of 2026-11-23
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "fixtures2"
AS_OF = date(2026, 11, 23)
D = lambda n: (AS_OF - timedelta(days=n)).isoformat()   # noqa: E731

SHEET = "DEMO Cottage - Campaign Tracker (synthetic)"
C = "Cottage Health"


def ad(row, nc, channel, campaign, creative, launch, end=None, state="SHOULD_BE_LIVE", dc="Data Flowing", bs="Live", td="Launch", utm=None, rotation="Even", opt=None):
    return {"client": C, "sheet": SHEET, "sheet_kind": "INTERNAL", "tab": "Demo", "row_num": row, "ad_seq": 1, "campaign_name": campaign, "channel": channel,
            "channel_family": "SOCIAL" if channel in ("Meta", "Nextdoor") else "DISPLAY", "optimization": opt, "ad_type": "Static Banner" if channel != "Meta" else "Static",
            "traffic_direction": td.upper(), "buyer_status": bs.upper(), "data_confirmation": (dc or "").upper().replace("DATA ", "") or None,
            "buyer_status_raw": bs, "data_confirmation_raw": dc, "launch_date": launch, "end_date": end, "expected_state": state, "rotation": rotation,
            "creative_name": creative, "naming_convention": nc, "naming_key": nc.lower(), "utm_source": (utm or {}).get("source", "meta-bpd"),
            "utm_medium": (utm or {}).get("medium", "social-paid"), "utm_campaign": (utm or {}).get("campaign", campaign.lower().replace(" ", "-")),
            "utm_content": None, "sf_campaign_id": None, "load_id": "DEMO-LOAD",
            "file_id": "DEMOFILEID00000000000000000000000000", "landing_url": f"https://demo.invalid/{campaign.lower().replace(' ', '-')}?utm_campaign={campaign.lower().replace(' ', '-')}"}


def fk(nc, dim_nc=None, source="SM", first=None, last=None, rows=0, imp=0, cost=0.0, imp7=0, dim_client=C, creative=None, variant="NA", campaign=None):
    dim_nc = dim_nc if dim_nc is not None else nc
    return {"client": C, "naming_key": nc.lower(), "dim_bpd_key": dim_nc, "namingconvention": dim_nc, "dim_client": dim_client, "dim_campaign": campaign,
            "dim_creative": creative, "dim_variant": variant, "data_source": source if rows else None, "first_date": first, "last_date": last, "fact_rows": rows,
            "impressions": imp if rows else None, "cost": cost if rows else None, "impressions_last_7d": imp7, "zero_impression_rows": 1 if not rows else 0, "last_load": D(0) if rows else None}


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    ads, facts = [], []
    # 1. matching name, delivering (passes everywhere)
    nc = "FBStatic_COT_CA_SB_NA_DemoHeart_Grandfather_1200x1200_LearnMore_NA_ENG"
    ads.append(ad(5, nc, "Meta", "Demo Heart", "Grandfather", D(40)))
    facts.append(fk(nc, first=D(39), last=D(1), rows=38, imp=120000, cost=900.0, imp7=21000, creative="Grandfather", campaign="Demo Heart"))
    # 2. unmatched: live on the sheet, no DIM_ALL mapping (NK-NO-MAPPING)
    nc = "FBStatic_COT_CA_SB_NA_DemoHeart_Unmapped_1200x1200_LearnMore_NA_ENG"
    ads.append(ad(6, nc, "Meta", "Demo Heart", "Unmapped", D(10)))
    facts.append(fk(nc, dim_nc=None))
    facts[-1].update({"dim_bpd_key": None, "namingconvention": None, "dim_client": None, "dim_creative": None, "dim_variant": None})
    # 3. cross-client duplicate: mapped under another client in DIM_ALL (NK-CROSS-CLIENT)
    nc = "FBStatic_COT_CA_SB_NA_DemoHeart_Shared_1200x1200_LearnMore_NA_ENG"
    ads.append(ad(7, nc, "Meta", "Demo Heart", "Shared", D(20)))
    facts.append(fk(nc, first=D(19), last=D(1), rows=18, imp=50000, imp7=9000, dim_client="Demo Other Client", creative="Shared", campaign="Demo Heart"))
    # 4. ambiguous map: one sheet key -> two DIM keys (case variants) (NK-AMBIGUOUS)
    nc = "FBStatic_COT_CA_SB_NA_DemoHeart_Ambiguous_1200x1200_LearnMore_NA_ENG"
    ads.append(ad(8, nc, "Meta", "Demo Heart", "Ambiguous", D(20)))
    facts.append(fk(nc, dim_nc=nc, first=D(19), last=D(1), rows=10, imp=20000, imp7=3000, creative="Ambiguous", campaign="Demo Heart"))
    facts.append(fk(nc, dim_nc=nc.replace("Ambiguous", "AMBIGUOUS"), first=D(19), last=D(1), rows=10, imp=20000, imp7=3000, creative="Ambiguous", campaign="Demo Heart"))
    # 5. pending delivery at 47 hours (NK-NO-DELIVERY pending)
    nc = "FBStatic_COT_CA_SB_NA_DemoHeart_JustLaunched_1200x1200_LearnMore_NA_ENG"
    ads.append(ad(9, nc, "Meta", "Demo Heart", "Just Launched", D(1)))
    facts.append(fk(nc, creative="Just Launched", campaign="Demo Heart"))
    # 6. eligible missing delivery: launched 4 days ago, refresh verified through yesterday (NK-NO-DELIVERY fail)
    nc = "FBStatic_COT_CA_SB_NA_DemoHeart_NeverDelivered_1200x1200_LearnMore_NA_ENG"
    ads.append(ad(10, nc, "Meta", "Demo Heart", "Never Delivered", D(4)))
    facts.append(fk(nc, creative="Never Delivered", campaign="Demo Heart"))
    # 7. stale refresh at 48+ hours: Nextdoor (S3 feed) last loaded 3 days ago -> FR-SOURCE-STALE and Nextdoor missing delivery Unchecked
    nc = "NextDoor_COT_CA_SB_NA_DemoPeds_Costume_NA_NA_NA_ENG"
    ads.append(ad(11, nc, "Nextdoor", "Demo Peds", "Costume", D(6)))
    facts.append(fk(nc, creative="Costume", campaign="Demo Peds"))
    # 8. explicit zero impressions (DL-ZERO)
    nc = "FBStatic_COT_CA_SB_NA_DemoHeart_ZeroImp_1200x1200_LearnMore_NA_ENG"
    ads.append(ad(12, nc, "Meta", "Demo Heart", "Zero Imp", D(12)))
    facts.append(fk(nc, first=D(11), last=D(1), rows=11, imp=0, imp7=0, creative="Zero Imp", campaign="Demo Heart"))
    # 9. optional variant absent (skip) and required/present variant mismatch (CR-VARIANT)
    nc = "FBStatic_COT_CA_SB_NA_DemoHeart_VariantB_1200x1200_LearnMore_V2_ENG"
    ads.append(ad(13, nc, "Meta", "Demo Heart", "Variant B", D(15)))
    facts.append(fk(nc, first=D(14), last=D(1), rows=14, imp=30000, imp7=5000, creative="Variant B", variant="V1", campaign="Demo Heart"))
    # 10. creative name differs three ways (CR-NAME) with sheet typo
    nc = "FBStatic_COT_CA_SB_NA_DemoHeart_HeadToTheER_1200x1200_LearnMore_NA_ENG"
    ads.append(ad(14, nc, "Meta", "Demo Heart", "Heard to the ER", D(15)))
    facts.append(fk(nc, first=D(14), last=D(1), rows=14, imp=30000, imp7=5000, creative="Head To The ER", campaign="Demo Heart"))
    # 11. UTM: Meta has an approved mapping in the demo (see tests), utm_medium 'social' wrong although the feed agrees
    nc = "FBStatic_COT_CA_SB_NA_DemoHeart_BadUtm_1200x1200_LearnMore_NA_ENG"
    ads.append(ad(15, nc, "Meta", "Demo Heart", "Bad Utm", D(15), utm={"medium": "social"}))
    facts.append(fk(nc, first=D(14), last=D(1), rows=14, imp=30000, imp7=5000, creative="Bad Utm", campaign="Demo Heart"))
    lead_utms = [{"client": C, "naming_key": nc.lower(), "utm_source": "meta-bpd", "utm_medium": "social", "utm_campaign": "demo-heart"}]
    # 12. Nextdoor row with UTMs and no mapping (NM-UTM-MAPPING unchecked), reach/awareness optimization (PF-REACH on UCSF only)
    # 13. delivery after end date (DL-AFTER-END), paused but delivering (DL-WHILE-PAUSED), Data Confirmation blank (DL-DC-MISSING)
    nc = "FBStatic_COT_CA_SB_NA_DemoHeart_Ended_1200x1200_LearnMore_NA_ENG"
    ads.append(ad(16, nc, "Meta", "Demo Heart", "Ended", D(60), end=D(10), state="ENDED", dc="Data Ended", bs="Ended", td="End"))
    facts.append(fk(nc, first=D(59), last=D(1), rows=58, imp=200000, imp7=4000, creative="Ended", campaign="Demo Heart"))
    nc = "FBStatic_COT_CA_SB_NA_DemoHeart_Paused_1200x1200_LearnMore_NA_ENG"
    ads.append(ad(17, nc, "Meta", "Demo Heart", "Paused", D(30), state="PAUSED", bs="Paused", td="Pause"))
    facts.append(fk(nc, first=D(29), last=D(1), rows=28, imp=90000, imp7=2500, creative="Paused", campaign="Demo Heart"))
    nc = "FBStatic_COT_CA_SB_NA_DemoHeart_NoDc_1200x1200_LearnMore_NA_ENG"
    ads.append(ad(18, nc, "Meta", "Demo Heart", "No Dc", D(5), dc=None))
    facts.append(fk(nc, first=D(4), last=D(1), rows=4, imp=8000, imp7=8000, creative="No Dc", campaign="Demo Heart"))
    nc = "FBStatic_COT_CA_SB_NA_DemoHeart_NoBs_1200x1200_LearnMore_NA_ENG"
    ads.append(ad(23, nc, "Meta", "Demo Heart", "No Bs", D(6), bs=""))                     # delivering, Buyer Status blank (DL-BS-BLANK)
    facts.append(fk(nc, first=D(5), last=D(1), rows=5, imp=9000, imp7=9000, creative="No Bs", campaign="Demo Heart"))
    nc = "FBStatic_COT_CA_SB_NA_DemoHeart_NoBsNoData_1200x1200_LearnMore_NA_ENG"
    ads.append(ad(24, nc, "Meta", "Demo Heart", "No Bs No Data", D(6), bs=""))             # Buyer Status blank and nothing delivered (NK-NO-DELIVERY, ask Media and AM)
    facts.append(fk(nc, creative="No Bs No Data", campaign="Demo Heart"))
    for sz in ("300x250", "728x90", "160x600"):                                           # 13b. one sheet row, three sizes, none delivering: one grouped flag
        nc = f"Display_COT_CA_SB_NA_DemoHeart_Trio_{sz}_NA_NA_ENG"
        ads.append(ad(25, nc, "Programmatic Display", "Demo Heart", "Trio", D(20)))
        facts.append(fk(nc, creative="Trio", campaign="Demo Heart"))
    # 14. creative rotation: new creative inside a running campaign in the next 30 days (agenda prefill) and a launch
    nc = "FBStatic_COT_CA_SB_NA_DemoHeart_NextWave_1200x1200_LearnMore_NA_ENG"
    ads.append(ad(19, nc, "Meta", "Demo Heart", "Next Wave", (AS_OF + timedelta(days=9)).isoformat(), state="SCHEDULED", bs="Pending", dc=None))
    facts.append(fk(nc, creative="Next Wave", campaign="Demo Heart"))
    ads.append(ad(20, "Display_COT_CA_SB_NA_DemoLaunch_Hello_300x250_NA_NA_ENG", "Programmatic Display", "Demo Launch", "Hello", (AS_OF + timedelta(days=12)).isoformat(), end=(AS_OF + timedelta(days=60)).isoformat(), state="SCHEDULED", bs="Pending", dc=None))
    # 15. duplicate sheet rows for one key (NK-SHEET-DUP)
    nc = "FBStatic_COT_CA_SB_NA_DemoHeart_Twice_1200x1200_LearnMore_NA_ENG"
    ads.append(ad(21, nc, "Meta", "Demo Heart", "Twice", D(20)))
    ads.append(ad(22, nc, "Meta", "Demo Heart", "Twice", D(20)))
    facts.append(fk(nc, first=D(19), last=D(1), rows=18, imp=40000, imp7=6000, creative="Twice", campaign="Demo Heart"))

    # reverse direction: a key delivering with no sheet row (NK-MISSING-TRACKER)
    unsheeted = [{"client": C, "campaign": "Demo Heart", "naming_convention": "FBStatic_COT_CA_SB_NA_DemoHeart_OnlyInSnowflake_1200x1200_LearnMore_NA_ENG",
                  "first_delivery": D(20), "last_delivery": D(1), "impressions": 55000, "cost": 410.0, "sources": "SM"},
                 # a look-alike of the NeverDelivered sheet ad: trafficked with market GV instead of SB (ticket product-mgt#1441 shape)
                 {"client": C, "campaign": "Demo Heart", "naming_convention": "FBStatic_COT_CA_GV_NA_DemoHeart_NeverDelivered_1200x1200_LearnMore_NA_ENG",
                  "first_delivery": D(9), "last_delivery": D(1), "impressions": 12345, "cost": 99.0, "sources": "SM"}]
    stages = [{"client": C, "campaign_name": "Demo Heart", "channel_family": "SOCIAL", "tab": "Demo", "naming_convention": a["naming_convention"],
               "in_dim_all": True, "in_facts": True, "last_facts": D(1), "in_placement": True, "in_dashboard_view": a["creative_name"] != "Grandfather", "last_delivery": D(1), "fresh": True}
              for a in ads if a["expected_state"] == "SHOULD_BE_LIVE"][:4]
    pacing = [  # one with a plan-to-date, one with only a total budget
        {"client": C, "campaign_name": "Demo Heart", "campaign_code": "DH", "channel_family": "SOCIAL", "vendors": "Meta", "launch_date": D(40), "end_date": (AS_OF + timedelta(days=50)).isoformat(),
         "gross_budget": 90000.0, "net_budget": 76500.0, "compare_basis": "GROSS", "budget": 90000.0, "delivered": 41000.0, "last_delivery": D(1), "flight_elapsed": 0.44, "expected_to_date": 39600.0, "pace_pct": 103.5},
        {"client": C, "campaign_name": "Demo Peds", "campaign_code": "DP", "channel_family": "SOCIAL", "vendors": "Nextdoor", "launch_date": None, "end_date": None,
         "gross_budget": 12000.0, "net_budget": None, "compare_basis": "GROSS", "budget": 12000.0, "delivered": 3100.0, "last_delivery": D(2), "flight_elapsed": None, "expected_to_date": None, "pace_pct": None},
    ]
    weeks = []
    for w in range(10, 0, -1):
        wk = AS_OF - timedelta(days=AS_OF.weekday() + 7 * w)
        ctr = 0.012 if w > 1 else 0.004   # a break in the last complete week
        weeks.append({"client": C, "campaign": "Demo Heart", "channel": "Meta", "datasource": "Meta", "week": wk.isoformat(), "impressions": 50000, "clicks": int(50000 * ctr), "gross": 900.0, "completes": 0, "views": 0})
    refresh = {"as_of": AS_OF.isoformat(), "source": "synthetic", "rows": [
        {"data_source": "SM", "last_load": D(0), "last_date": D(1), "load_days_60d": 60, "rows_loaded_today": 100},
        {"data_source": "S3", "last_load": D(3), "last_date": D(4), "load_days_60d": 57, "rows_loaded_today": 0},
        {"data_source": "1P", "last_load": D(0), "last_date": D(1), "load_days_60d": 60, "rows_loaded_today": 100},
        {"data_source": "BRKTHRU", "last_load": D(0), "last_date": D(2), "load_days_60d": 60, "rows_loaded_today": 100}]}
    sheet_refresh = {"load_id": "DEMO-LOAD", "load_status": "COMPLETE", "finished_at": D(0) + "T12:03:00Z", "sources_ok": 1, "sources_failed": 0,
                     "sheets": [{"client": C, "label": SHEET, "kind": "INTERNAL", "partner": None, "sheet_modified_at": D(2) + " 18:00:00", "status": "OK"}]}
    for name, rows in [("ads", ads), ("facts_by_sheet_key", facts), ("unsheeted", unsheeted), ("stages", stages), ("pacing", pacing), ("weekly_kpi", weeks),
                       ("loader_issues", [{"client": C, "sheet": SHEET, "tab": "Demo", "row_num": 5, "severity": "warn", "code": "DATE_CLAMPED", "detail": "end_date: '4/31/27' read as 2027-04-30"}]),
                       ("lead_utms", lead_utms), ("facts_refresh", refresh), ("sheet_refresh", sheet_refresh)]:
        (OUT / f"{name}.json").write_text(json.dumps(rows, indent=1))
    (OUT / "README.md").write_text("# Synthetic demo data for hub2\n\nGenerated by scripts/make_fixtures2.py. Nothing here is real: one made-up client sheet, made-up naming conventions, made-up delivery. Used by `python -m hub2.jobs run --mode fixture` and by the tests.\n")
    print(f"wrote {OUT}: {len(ads)} ads, {len(facts)} facts rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
