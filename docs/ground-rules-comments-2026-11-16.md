# Sarah's comments on the Ground Rules doc, checked against the hub

Doc: https://docs.google.com/document/d/1e2ydh515TuS-sH0UHy8xjRXPdd8WmJjr-jCYNOZEqKU
Comments by Sarah Missimer, 2026-11-06. Checked against the hub on 2026-11-16.

## Already covered (answer in the doc, no code change)

**1. "Should we include NextDoor here" (on CTV in the KPI sentence).**
The hub treats NextDoor as social, so its KPI is CTR. The doc sentence should list it under CTR: "CTR for Meta, NextDoor, Reddit, Pinterest, LinkedIn and paid search". No change to the code.

**2. "Flag gaps in data from the platform or Snowflake not working."**
Yes, that is the pipeline layer, not performance. Three flags do it today: "N ads have never delivered", "Nothing from <campaign> <channel> since <date>" (one stop date across many ads = a feed problem), and CUBE_STALE when the Sisense cube hasn't rebuilt. The pipeline page shows where each ad stops (sheet → dimensions → Sisense data → placements → Violet's view). Missing: a per-table "latest load date" check from TRACKER.LOADS. Small, can add.

**3 and 11. Planned vs actual spend; monthly breakouts get actualized.**
Pacing does not use the monthly breakout. It takes the campaign's total flight budget (gross or net, whichever the tracker states), works out how much of the flight has elapsed by date, and compares delivered spend to that prorated plan. Example today: RMR 2026 ED Precision 2.0 social, $154,000 gross over 5/4/26–4/30/27, 52.9% elapsed, $82,281 delivered vs $81,481 expected, 101% pace. So a month whose plan cell was overwritten with actuals doesn't move the number. If the team wants month-level pacing later, we'd need the plan preserved somewhere the actuals don't overwrite.

**8. "Added stage would be in Snowflake."**
Agreed; every stage the hub reports is a Snowflake table or view, named in config/table_map.yaml (signed off 11/11).

**10. "Account for the 48-hour data delay."**
The hub already does. "Fresh" means delivery within the last 5 days, not yesterday. "Stopped delivering" flags only fire when a sheet-live ad has had nothing for longer than that window. One thing to confirm: the "never delivered" flag comes from the loader's V_TRACKER_AD_GAPS view, and I haven't seen its grace period after launch date. On today's data no ad launched within the last 3 days is flagged, so it looks right, but the loader owner should confirm.

## Gaps (work for the hub)

**4. Creative name should match the NC-mapped creative name and the sheet.**
Not done. Today the hub checks that the naming convention exists in Snowflake, not that the creative name beside it matches. Needs: compare sheet creative_name to the creative column in DIM_ALL for the same naming convention. About half a day once we know which DIM_ALL column is the creative name.

**5. Variant lives only in the NC; parse it out and check it against the tracker.**
Partly done. The hub checks part count and the ad-type prefix, not individual positions. To check variant (and any other position) it needs, per client, which slot holds what. config/naming_specs.yaml has a place for it. Needs the position map from the data team for each of the five clients.

**9. Call out when creatives rotated.**
Not done, feasible. V_TRACKER_AD_GAPS carries first_delivery per creative, so "two new creatives started the week of X" can be attached to a performance flag. Weekly, about a day.

## Needs Sarah

**6. UTM mapping rules (utm_x → dimensions).**
Yes please. Today the hub only checks UTMs on the sheet itself (empty utm_campaign, utm_medium off the client's pattern). To compare sheet UTMs with Snowflake dimensions it needs her mapping.

**7. Reach for awareness campaigns.**
Reach isn't in the data, and the sheet's Optimization column isn't loaded into TRACKER either, so the hub can't tell an awareness campaign from a conversion one. Proposal: load the Optimization column, and for awareness campaigns use impressions as the primary KPI with CTR secondary. Needs Sarah to confirm which campaigns count as awareness, and the loader owner to add the column.
