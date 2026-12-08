"""Store and API: dedupe on rerun, workflow edits survive reruns, regression, agendas, client isolation."""
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from hub2.app import make_app
from hub2.findings import Finding
from hub2.store import Store

AS_OF = date(2026, 11, 23)


def fnd(client="Cottage Health", check="NK-NO-DELIVERY", key="abc", state="fail", sev="client_visible"):
    return Finding(client=client, check=check, grain={"platform": "Meta", "naming_key": key}, window="launch", state=state, severity=sev,
                   title=f"t {key}", expected="e", observed="o", evidence={"naming_convention_raw": key}, source="s", rule_version="1.0", platform="Meta")


def test_rerun_dedupes_and_keeps_human_edits(tmp_path):
    st = Store(tmp_path / "a.sqlite")
    st.start_run("r1", "Cottage Health", "fixture", AS_OF.isoformat())
    c1 = st.reconcile("r1", "Cottage Health", [fnd(key="a"), fnd(key="b")], {"NK": {"complete": True}})
    assert c1["new"] == 2
    key = fnd(key="a").issue_key
    st.update_issue(key, actor="Yaniv", status="Investigating", owner="Media", note="looking")
    st.start_run("r2", "Cottage Health", "fixture", AS_OF.isoformat())
    c2 = st.reconcile("r2", "Cottage Health", [fnd(key="a")], {"NK": {"complete": True}})
    assert c2["repeat"] == 1 and c2["new"] == 0 and c2["passing"] == 1
    i = st.issue(key)
    assert i["status"] == "Investigating" and i["owner"] == "Media" and i["last_run_id"] == "r2" and i["first_seen"] != ""
    assert any(e["note"] == "looking" for e in i["events"])   # a note sent with a status change rides on the status event
    b = st.issue(fnd(key="b").issue_key)
    assert b["machine_state"] == "pass" and b["status"] == "Open"          # no longer detected, workflow untouched
    # a run with incomplete coverage must not claim a pass
    st.start_run("r3", "Cottage Health", "fixture", AS_OF.isoformat())
    st.reconcile("r3", "Cottage Health", [], {"NK": {"complete": False}})
    assert st.issue(key)["machine_state"] == "unknown"


def test_verified_stays_verified_when_still_detected(tmp_path):
    """Yaniv, 2026-12-08: once a person marks an issue Verified it does not come back up on its own."""
    st = Store(tmp_path / "b.sqlite")
    st.start_run("r1", "C", "fixture", AS_OF.isoformat())
    st.reconcile("r1", "C", [fnd(client="C", key="z")], {"NK": {"complete": True}})
    key = fnd(client="C", key="z").issue_key
    st.update_issue(key, actor="DS&A", status="Ready for verification")
    st.update_issue(key, actor="DS&A", status="Verified", owner="Media")
    st.start_run("r2", "C", "fixture", AS_OF.isoformat())
    c = st.reconcile("r2", "C", [fnd(client="C", key="z")], {"NK": {"complete": True}})
    i = st.issue(key)
    assert c["regressed"] == 0 and c["still_detected"] == 1 and i["status"] == "Verified" and not i["regressed"] and i["owner"] == "Media"
    assert i["machine_state"] == "fail"                                   # the machine view is honest, the human status is kept
    kinds = [e["kind"] for e in i["events"]]
    assert kinds.count("still_detected") == 1 and "regressed" not in kinds
    assert [e["to_value"] for e in i["events"] if e["kind"] == "status"] == ["Ready for verification", "Verified"]
    st.start_run("r3", "C", "fixture", AS_OF.isoformat())
    st.reconcile("r3", "C", [fnd(client="C", key="z")], {"NK": {"complete": True}})
    assert [e["kind"] for e in st.issue(key)["events"]].count("still_detected") == 1   # one line per Verified stretch, not per run


def test_status_transitions_are_validated(tmp_path):
    st = Store(tmp_path / "c.sqlite")
    st.start_run("r1", "C", "fixture", AS_OF.isoformat())
    st.reconcile("r1", "C", [fnd(client="C", key="q")], {})
    with pytest.raises(ValueError):
        st.update_issue(fnd(client="C", key="q").issue_key, actor="x", status="Closed")


def test_api_client_isolation_and_agenda(tmp_path, monkeypatch):
    from hub2 import config as cfg
    cfg.hub2.cache_clear()
    monkeypatch.setattr(cfg, "hub2", lambda: {**cfg._load("hub2"), "users": {"review": {"name": "Review", "clients": "all", "role": "dsa"},
                                                                                "cottage_only": {"name": "Cottage AM", "clients": ["Cottage Health"], "role": "am"}}})
    st = Store(tmp_path / "api.sqlite")
    app = make_app(mode="fixture", data_path=str(Path(__file__).resolve().parent.parent / "data" / "fixtures2"), store=st)
    st.start_run("r1", "Cottage Health", "fixture", AS_OF.isoformat())
    st.reconcile("r1", "Cottage Health", [fnd(key="k1")], {"NK": {"complete": True}})
    st.start_run("r2", "UCSF Health", "fixture", AS_OF.isoformat())
    st.reconcile("r2", "UCSF Health", [fnd(client="UCSF Health", key="k2")], {"NK": {"complete": True}})
    cl = TestClient(app)
    H = {"X-Hub-User": "cottage_only"}
    assert cl.get("/api/issues", headers=H).json()["total"] == 1
    assert cl.get("/api/clients/UCSF%20Health/summary", headers=H).status_code == 404
    assert cl.get(f"/api/issues/{fnd(client='UCSF Health', key='k2').issue_key}", headers=H).status_code == 404
    assert cl.get("/api/issues", headers={"X-Hub-User": "review"}).json()["total"] == 2
    assert cl.get("/api/issues", headers={"X-Hub-User": "nobody"}).json()["total"] == 0
    # issue update persists across "sessions" (new client, same store) with history
    key = fnd(key="k1").issue_key
    r = cl.post(f"/api/issues/{key}", json={"status": "Waiting on confirmation", "owner": "AM", "note": "asked the client"}, headers=H)
    assert r.status_code == 200
    i = TestClient(app).get(f"/api/issues/{key}", headers={"X-Hub-User": "review"}).json()
    assert i["status"] == "Waiting on confirmation" and i["owner"] == "AM" and any(e["note"] == "asked the client" for e in i["events"])
    # agenda per client and week, edits saved, issue brought in by reference
    a = cl.get("/api/clients/Cottage%20Health/agenda/2026-11-25", headers=H).json()
    assert a["week"] == "2026-11-23" and any(s["key"] == "launching" and "Demo Launch" in s["prefill"] for s in a["sections"])
    assert any(s["key"] == "rotations" and "Next Wave" in s["prefill"] for s in a["sections"])
    assert cl.put("/api/clients/Cottage%20Health/agenda/2026-11-25/sections/market", json={"text": "- Competitor launched TV"}, headers=H).status_code == 200
    assert cl.post("/api/clients/Cottage%20Health/agenda/2026-11-25/items", json={"issue_key": key}, headers=H).status_code == 200
    a2 = cl.get("/api/clients/Cottage%20Health/agenda/2026-11-23", headers=H).json()
    assert "Competitor launched TV" in a2["markdown"] and a2["issues"][0]["issue_key"] == key and "Waiting on confirmation" in a2["markdown"]
    other = cl.get("/api/clients/Cottage%20Health/agenda/2026-11-30", headers=H).json()
    assert "Competitor launched TV" not in other["markdown"]
    assert cl.get("/api/clients/UCSF%20Health/agenda/2026-11-25", headers=H).status_code == 404


def test_notes_can_be_edited_and_keep_who_and_when(tmp_path):
    st = Store(tmp_path / "n.sqlite")
    st.start_run("r1", "Cottage Health", "fixture", AS_OF.isoformat())
    st.reconcile("r1", "Cottage Health", [fnd(key="n")], {"NK": {"complete": True}})
    key = fnd(key="n").issue_key
    i = st.update_issue(key, actor="Yaniv", status="Investigating", note="looked at the platform")
    ev = next(e for e in i["events"] if e["kind"] == "status")
    i = st.update_note(key, ev["id"], actor="Yaniv", note="looked at the platform; asked Varia to confirm")
    ev2 = next(e for e in i["events"] if e["id"] == ev["id"])
    assert ev2["note"].endswith("confirm") and ev2["edited_by"] == "Yaniv" and ev2["edited_at"]
    import pytest
    with pytest.raises(KeyError):
        st.update_note(key, 999999, actor="Yaniv", note="x")


def test_issue_list_puts_failing_first_and_no_longer_detected_last(tmp_path):
    st = Store(tmp_path / "s.sqlite")
    st.start_run("r1", "Cottage Health", "fixture", AS_OF.isoformat())
    st.reconcile("r1", "Cottage Health", [fnd(key="old-fixed"), fnd(key="still-failing"), fnd(key="verified")], {"NK": {"complete": True}})
    st.update_issue(fnd(key="verified").issue_key, actor="Yaniv", status="Verified")
    st.start_run("r2", "Cottage Health", "fixture", AS_OF.isoformat())
    st.reconcile("r2", "Cottage Health", [fnd(key="still-failing"), fnd(key="verified"), fnd(key="new-warning", sev="warning")], {"NK": {"complete": True}})
    keys = [i["grain"]["naming_key"] for i in st.issues(["Cottage Health"])]
    # severity blocks first (all client-visible, then warning); inside a block: still failing, then no longer detected, Verified last
    assert keys == ["still-failing", "old-fixed", "verified", "new-warning"]
