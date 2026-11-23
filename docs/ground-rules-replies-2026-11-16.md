# Replies to Sarah's comments (paste into the doc), in the order they appear

Doc: https://docs.google.com/document/d/1e2ydh515TuS-sH0UHy8xjRXPdd8WmJjr-jCYNOZEqKU

**1. "Planned spend vs actual spend" (Scope, Reconciliation list)**
Planned is the total flight investment on the tracker (gross or net, whichever the sheet states). Actual is delivered spend from Snowflake. Pacing prorates the flight budget by how much of the flight has elapsed, so it doesn't read the monthly breakout at all. A month overwritten with actuals doesn't move the number. If we want month-level pacing later, we'd need the plan kept somewhere the actuals don't overwrite.

**2. "dips or increases in campaign performance" (Scope, Performance)**
Yes, but that lives in the pipeline layer, not performance. Today it flags "never delivered", "nothing from campaign X since date Y" (one stop date across many ads means the feed, not the ads), and a stale Sisense cube. The pipeline page shows the exact stage where an ad stops. I'll add a per-table latest-load check too.

**3. "Variant" (Traffic sheet vs Snowflake)**
Right. The hub currently checks part count and the ad-type prefix, not individual positions. To parse variant I need the position map per client (which slot holds variant, size, CTA, etc.). Can you send that for the five clients, or point me at where it's documented?

**4. "sheet" on Creative name (Traffic sheet vs Snowflake)**
Agreed, that's a gap. Today the hub checks that the naming convention exists in Snowflake, not that the creative name beside it matches. Adding: sheet creative name vs the creative mapped to that NC in DIM_ALL.

**5. "UTMs" (Traffic sheet vs Snowflake)**
Yes please. Today the hub only checks the UTMs on the sheet (empty utm_campaign, utm_medium off the client's pattern). With your mapping it can compare them to the Snowflake dimensions.

**6. "Spend." (Traffic sheet vs Snowflake)**
Same answer as the planned-vs-actual comment above: pacing uses the total flight budget prorated by time, so actualized months don't affect it.

**7. "Snowflake" on the lineage trace (Snowflake pipeline)**
Agreed. Every stage the hub reports is a Snowflake table or view, named in the table map we signed off on 11/11.

**8. "CTR for Meta and paid search, VTR for CTV…" (Performance)**
Good catch on reach. It isn't in the data and the Optimization column isn't loaded into Snowflake, so the hub can't tell awareness from conversion campaigns yet. Proposal: load the Optimization column, then awareness campaigns use impressions as the primary KPI with CTR secondary. Can you list which campaigns are awareness today so I can check the logic against them?

**9. "CTV" (same sentence)**
Yes. NextDoor is treated as social, so its KPI is CTR. I'll rewrite the sentence to list it: CTR for Meta, NextDoor, Reddit, Pinterest, LinkedIn and paid search.

**10. "Creative: too many creatives live…" (Performance)**
Yes, feasible. Snowflake has the first delivery date per creative, so a performance flag can say "two new creatives started the week of X". Adding it to the weekly check.

**11. "Daily: traffic sheet vs Snowflake checks…" (Cadence)**
Already built in. "Fresh" means delivery within the last 5 days, not yesterday, and nothing launched in the last 3 days is flagged. One thing I still need to confirm with whoever owns the loader: the grace period after launch date for the "never delivered" check.
