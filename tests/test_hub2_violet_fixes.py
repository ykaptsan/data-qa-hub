"""Rule fixes that came out of Violet's first pass (2026-11-24): sub-clients and multi-flight end dates."""
from datetime import date

from hub2 import config
from hub2.ingest import Data
from hub2.rules import delivery, naming_keys

AS_OF = date(2026, 11, 23)


def ad(key, channel="Meta", state="SHOULD_BE_LIVE", launch="2026-01-05", end="2026-03-31", client="UChicago Medicine", row=8):
    return {"client": client, "channel": channel, "naming_key": key, "naming_convention": key, "expected_state": state, "launch_date": launch,
            "end_date": end, "campaign_name": "Virtual Care", "sheet": "tracker", "tab": "VC", "row_num": row, "buyer_status_raw": "Live",
            "traffic_direction": "LAUNCH", "data_confirmation_raw": "Data Flowing"}


def fact(key, dim_client, data_source="SM", first="2026-01-06", last="2026-11-22", rows=100, imp=1000, imp7=500, client="UChicago Medicine"):
    return {"client": client, "naming_key": key, "namingconvention": key, "dim_bpd_key": key, "dim_client": dim_client, "data_source": data_source,
            "fact_rows": rows, "first_date": first, "last_date": last, "impressions": imp, "impressions_last_7d": imp7}


def data(ads, facts, client="UChicago Medicine"):
    return Data(mode="fixture", as_of=AS_OF, label="t", ads=ads, facts_keys=facts, synthetic=True,
                facts_refresh={"SM": {"data_source": "SM", "last_load": "2026-11-23", "last_date": "2026-11-22"}, "S3": {"data_source": "S3", "last_load": "2026-11-23", "last_date": "2026-11-22"}}).for_client(client)


def test_sub_clients_are_not_cross_client():
    assert "University Of Chicago Ingalls" in config.delivery_clients("UChicago Medicine")
    assert config.delivery_clients("Cottage Health") == ["Cottage Health"]
    k = "fbstatic_ucmci_mammography_x"
    d = data([ad(k)], [fact(k, "University Of Chicago Ingalls")])
    out, cov = naming_keys.run(d, "UChicago Medicine", AS_OF)
    assert not [f for f in out if f.check == "NK-CROSS-CLIENT"]
    d2 = data([ad(k)], [fact(k, "Somebody Else")])
    out2, _ = naming_keys.run(d2, "UChicago Medicine", AS_OF)
    assert [f for f in out2 if f.check == "NK-CROSS-CLIENT"]


def test_after_end_uses_latest_flight():
    k = "fbstatic_cot_virtualcare_x"
    f = fact(k, "Cottage Health", client="Cottage Health")
    # one ended flight, delivery continues: flagged
    d = data([ad(k, state="ENDED", client="Cottage Health")], [f], client="Cottage Health")
    out, _ = delivery.run(d, "Cottage Health", AS_OF)
    assert [x for x in out if x.check == "DL-AFTER-END"]
    # the same key has a second flight that should be live now: not 'after end'
    d2 = data([ad(k, state="ENDED", client="Cottage Health"), ad(k, launch="2026-11-10", end="2026-12-31", client="Cottage Health", row=14)], [f], client="Cottage Health")
    out2, _ = delivery.run(d2, "Cottage Health", AS_OF)
    assert not [x for x in out2 if x.check == "DL-AFTER-END"]
    # two ended flights, delivery past the later one: flagged against the later end date
    d3 = data([ad(k, state="ENDED", client="Cottage Health"), ad(k, state="ENDED", launch="2026-05-01", end="2026-06-30", client="Cottage Health", row=14)], [f], client="Cottage Health")
    out3, _ = delivery.run(d3, "Cottage Health", AS_OF)
    hit = [x for x in out3 if x.check == "DL-AFTER-END"]
    assert hit and "2026-06-30" in hit[0].expected and hit[0].evidence["flights"] == 2


def test_paused_flag_survives_the_end_date():
    """A pause request is not cleared by the end date (Yaniv, 2026-12-17): the same DL-WHILE-PAUSED key stays open while
    impressions continue, and DL-AFTER-END does not double-report it. Once a week passes with no impressions it closes."""
    k = "fbstatic_aho_rm_co_na_edprec2_x"
    def paused_ad(state, end):
        a = ad(k, state=state, launch="2026-11-17", end=end, client="AdventHealth")
        a["traffic_direction"] = "PAUSE"; a["buyer_status_raw"] = "Live"
        return a
    still = fact(k, "AdventHealth", last="2026-11-22", imp7=6789, client="AdventHealth")
    # before the end date: paused, delivering
    out, _ = delivery.run(data([paused_ad("PAUSED", "2026-11-25")], [still], client="AdventHealth"), "AdventHealth", AS_OF)
    before = [x for x in out if x.check == "DL-WHILE-PAUSED"]
    assert before and before[0].severity == "client_visible"
    # the day after the end date the view says ENDED: same flag, same key, says why it is still open; no after-end flag on top
    out2, _ = delivery.run(data([paused_ad("ENDED", "2026-11-20")], [still], client="AdventHealth"), "AdventHealth", AS_OF)
    after = [x for x in out2 if x.check == "DL-WHILE-PAUSED"]
    assert after and after[0].issue_key == before[0].issue_key and "end date 2026-11-20 has passed" in after[0].observed
    assert not [x for x in out2 if x.check == "DL-AFTER-END"]
    # a quiet week: the paused flag is gone; delivery that ran past the end date is still the after-end record
    quiet = fact(k, "AdventHealth", last="2026-11-23", imp7=0, client="AdventHealth")
    out3, _ = delivery.run(data([paused_ad("ENDED", "2026-11-10")], [quiet], client="AdventHealth"), "AdventHealth", AS_OF)
    assert not [x for x in out3 if x.check == "DL-WHILE-PAUSED"]
    assert [x for x in out3 if x.check == "DL-AFTER-END"]
    # an ended row that was never paused is unchanged: after-end only
    out4, _ = delivery.run(data([ad(k, state="ENDED", launch="2026-11-01", end="2026-11-10", client="AdventHealth")], [still], client="AdventHealth"), "AdventHealth", AS_OF)
    assert not [x for x in out4 if x.check == "DL-WHILE-PAUSED"] and [x for x in out4 if x.check == "DL-AFTER-END"]
