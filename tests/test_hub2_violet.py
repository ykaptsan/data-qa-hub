"""Violet as a second reviewer: verdict parsing, who gets asked, what is stored, and that a disagreement never hides a flag."""
from datetime import date

import pytest

from hub2 import violet_check as vcx
from hub2.findings import Finding
from hub2.store import Store


def finding(key_bits, severity="client_visible", state="fail", title="Live and mapped, but no delivery record"):
    return Finding(client="C", check="NK-NO-DELIVERY", platform="Meta", campaign="K", grain=key_bits, window="launch", state=state,
                   severity=severity, title=title, expected="rows", observed="0 rows", evidence={}, source="t", rule_version="1.0", explanation="")


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "t.sqlite")


class FakeViolet:
    def __init__(self, answers):
        self.answers = list(answers); self.prompts = []

    def probe(self):
        return {"authenticated": True, "model_ok": True}

    def ask_or_raise(self, prompt, timeout=0):
        self.prompts.append(prompt)
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a


def test_parse_verdict():
    assert vcx.parse_verdict("AGREE\nI found 0 rows too.") == "agrees"
    assert vcx.parse_verdict("**Disagree** — 1,204 rows as of 2026-11-22") == "disagrees"
    assert vcx.parse_verdict("Cannot answer: no access") == "unanswered"
    assert vcx.parse_verdict("Here is what I found: nothing") == "unanswered"
    assert vcx.parse_verdict(None) == "unanswered"


def test_candidates_client_visible_failing_not_verified(store):
    cov = {"NK": {"complete": True}}
    store.reconcile("r1", "C", [finding({"k": "a"}), finding({"k": "b"}, severity="internal"), finding({"k": "c"}, state="unchecked")], cov)
    keys = {d["grain"]["k"]: d["issue_key"] for d in store.issues(["C"])}
    store.update_issue(keys["a"], "me", status="Verified")
    store.reconcile("r2", "C", [finding({"k": "a"}), finding({"k": "b"}, severity="internal"), finding({"k": "d"})], cov)
    c = store.violet_candidates(["C"], ["client_visible"], 24, 10)
    assert {d["grain"]["k"] for d in c} == {"d"}               # a stays Verified (never re-asked), d is new; b internal, c unchecked
    assert store.violet_candidates(["C"], ["client_visible", "internal"], 24, 10)[-1]["grain"]["k"] == "b"   # client-visible first


def test_run_stores_verdicts_and_never_hides(store, monkeypatch):
    monkeypatch.setattr(vcx.time, "sleep", lambda s: None)
    store.reconcile("r1", "C", [finding({"k": "a"}), finding({"k": "b"})], {"NK": {"complete": True}})
    from hub.violet_client import VioletError
    fake = FakeViolet(["DISAGREE\n1,204 rows in V_THIRDBASE_DAILY as of 2026-11-22.", VioletError("no answer within 240s")])
    res = vcx.run(store, ["C"], run_id="r1", client_obj=fake)
    assert res["asked"] == 2 and res["disagrees"] == 1 and res["unanswered"] == 1
    rows = sorted(store.issues(["C"]), key=lambda d: d["grain"]["k"])
    assert rows[0]["violet_verdict"] == "disagrees" and "1,204" in rows[0]["violet_text"] and rows[0]["violet_run_id"] == "r1"
    assert rows[0]["machine_state"] == "fail" and rows[0]["status"] == "Open"      # the flag stays
    assert rows[1]["violet_verdict"] == "unanswered" and "could not answer" in rows[1]["violet_text"]
    ev = store.issue(rows[0]["issue_key"])["events"]
    assert any(e["kind"] == "violet" and e["to_value"] == "disagrees" for e in ev)
    assert "Client: C." in fake.prompts[0] and "NK-NO-DELIVERY" not in fake.prompts[0] and "Live and mapped" in fake.prompts[0]
    # second pass: nothing new to ask (the unanswered one waits retry_unanswered_hours)
    assert vcx.run(store, ["C"], client_obj=FakeViolet([]))["asked"] == 0
    # a Verified issue stays Verified and is not asked again, even when the rule still detects it (Yaniv, 2026-12-08)
    store.update_issue(rows[0]["issue_key"], "me", status="Verified")
    store.reconcile("r2", "C", [finding({"k": "a"}), finding({"k": "b"})], {"NK": {"complete": True}})
    assert [d["grain"]["k"] for d in store.violet_candidates(["C"], ["client_visible"], 24, 10)] == []


def test_run_skips_cleanly_when_violet_down(store):
    store.reconcile("r1", "C", [finding({"k": "a"})], {"NK": {"complete": True}})
    class Down:
        def probe(self): return {"authenticated": False, "model_ok": False, "reason": "gateway not reachable"}
    res = vcx.run(store, ["C"], client_obj=Down())
    assert res["asked"] == 0 and res["skipped"] == 1 and "not reachable" in res["reason"]
    assert store.issues(["C"])[0]["violet_verdict"] is None
    assert vcx.run(store, ["C"], dry_run=True)["candidates"] == 1


def test_api_filters_by_violet(store):
    from fastapi.testclient import TestClient
    from hub2.app import make_app
    store.reconcile("r1", "C", [finding({"k": "a"}), finding({"k": "b"})], {"NK": {"complete": True}})
    a, b = sorted(store.issues(["C"]), key=lambda d: d["grain"]["k"])
    store.set_violet(a["issue_key"], "agrees", "AGREE")
    app = make_app(mode="fixture", store=store)
    import hub2.app as appmod
    appmod.config.user_scope = lambda u: {"user": "t", "name": "t", "clients": ["C"], "role": "dsa"}
    c = TestClient(app)
    assert {i["issue_key"] for i in c.get("/api/issues?client=C&violet=agrees").json()["issues"]} == {a["issue_key"]}
    assert {i["issue_key"] for i in c.get("/api/issues?client=C&violet=not_asked").json()["issues"]} == {b["issue_key"]}
    me = c.get("/api/me").json()
    assert me["check_labels"]["NK-NO-DELIVERY"] and me["violet"]["severities"] == ["client_visible"]
