"""Violet Gateway client: configuration, the cheap probe, retries and sanitised failures. No network."""
import os

import pytest

from hub import violet_client as vc


class Resp:
    def __init__(self, status=200, body=None, headers=None):
        self.status_code = status; self._body = body if body is not None else {}; self.headers = headers or {}

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeSession:
    def __init__(self, gets=None, posts=None):
        self.gets = list(gets or []); self.posts = list(posts or []); self.calls = []

    def get(self, url, **kw):
        self.calls.append(("GET", url, kw.get("headers") or {}))
        return self.gets.pop(0)

    def post(self, url, **kw):
        self.calls.append(("POST", url, kw.get("headers") or {}, kw.get("json")))
        return self.posts.pop(0)


@pytest.fixture
def env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("VIOLET_"):
            monkeypatch.delenv(k)
    monkeypatch.setenv("VIOLET_MODE", "gateway")
    monkeypatch.setenv("VIOLET_GATEWAY_KEY", "test-key-not-real")
    monkeypatch.setattr(vc.time, "sleep", lambda s: None)


def client(session, **kw):
    c = vc.VioletClient(mode="gateway", **kw)
    c._session = session
    return c


def test_dev_defaults_and_prod_requires_user(env, monkeypatch):
    c = vc.VioletClient()
    assert c.base_url == "https://dev-violet.bpdhealth.com/v1" and c.user_id == "eval_data_qa_hub"
    assert c.configured() == (True, "")
    monkeypatch.setenv("VIOLET_GATEWAY_ENV", "prod")
    p = vc.VioletClient()
    assert p.base_url == "https://violet.bpdhealth.com/v1" and not p.configured()[0] and "VIOLET_USER_ID" in p.configured()[1]
    monkeypatch.setenv("VIOLET_MODE", "stub")
    assert vc.VioletClient().available() is False


def test_probe_checks_model_and_key(env):
    models = Resp(200, {"data": [{"id": "thirdbase-prod-native"}, {"id": "bpd-title"}]})
    c = client(FakeSession(gets=[models, Resp(200, {"models": []})]))
    p = c.probe()
    assert p["reachable"] and p["model_ok"] and p["authenticated"] and p["reason"] == ""
    assert c.probe() is p   # cached for the run
    c2 = client(FakeSession(gets=[Resp(200, {"data": [{"id": "other"}]}), Resp(401)]))
    p2 = c2.probe()
    assert p2["reachable"] and not p2["model_ok"] and not p2["authenticated"] and "401" in p2["reason"]
    c3 = client(FakeSession(gets=[Resp(503)]))
    assert not c3.probe()["reachable"] and "not reachable" in c3.probe()["reason"]


def test_ask_sends_headers_and_returns_text(env):
    s = FakeSession(posts=[Resp(200, {"choices": [{"message": {"content": "  OK  "}}]})])
    c = client(s)
    assert c.ask("hi", conversation_id="conv-1") == "OK"
    m, url, headers, body = s.calls[0]
    assert url.endswith("/v1/chat/completions") and "/v1/v1" not in url
    assert headers["x-api-key"] == "test-key-not-real" and headers["x-user-id"] == "eval_data_qa_hub" and headers["x-conversation-id"] == "conv-1"
    assert body["model"] == "thirdbase-prod-native" and body["stream"] is False and body["messages"][-1]["content"] == "hi"


def test_503_retried_once_same_conversation(env):
    s = FakeSession(posts=[Resp(503, headers={"Retry-After": "1"}), Resp(200, {"choices": [{"message": {"content": "fine"}}]})])
    assert client(s).ask("q") == "fine"
    assert len(s.calls) == 2 and s.calls[0][2]["x-conversation-id"] == s.calls[1][2]["x-conversation-id"]
    s2 = FakeSession(posts=[Resp(503), Resp(503)])
    with pytest.raises(vc.VioletError, match="503"):
        client(s2).ask_or_raise("q")


def test_400_409_not_retried_and_sanitised(env):
    for code, word in ((400, "refused"), (409, "pinned"), (401, "rejected the key")):
        s = FakeSession(posts=[Resp(code, {"detail": "secret-ish upstream body"})])
        with pytest.raises(vc.VioletError) as e:
            client(s).ask_or_raise("q")
        assert word in str(e.value) and "secret-ish" not in str(e.value) and len(s.calls) == 1


def test_401_rereads_key_from_ssm_once(env, monkeypatch):
    monkeypatch.delenv("VIOLET_GATEWAY_KEY")
    c = client(FakeSession(posts=[Resp(401), Resp(200, {"choices": [{"message": {"content": "ok"}}]})]))
    c._key, c._key_at = "old-key", vc.time.time()
    def resolve(force=False):
        if force:
            c._key = "new-key"   # SSM handed out the rotated key
        return c._key
    monkeypatch.setattr(c, "_resolve_key", resolve)
    assert c.ask("q") == "ok"
    assert c._session.calls[0][2]["x-api-key"] == "old-key" and c._session.calls[1][2]["x-api-key"] == "new-key"


def test_ssm_failure_is_sanitised(env, monkeypatch):
    monkeypatch.delenv("VIOLET_GATEWAY_KEY")
    monkeypatch.setenv("VIOLET_GATEWAY_SSM_PARAM", "/violet/dev/STRATEGIST_API_KEY")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "x"); monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "y")
    import boto3
    class Boom:
        def get_parameter(self, **kw):
            raise RuntimeError("AccessDenied: arn:aws:... super secret detail")
    monkeypatch.setattr(boto3, "client", lambda *a, **k: Boom())
    c = client(FakeSession())
    assert c.ask("q") is None
    with pytest.raises(vc.VioletError) as e:
        c.ask_or_raise("q")
    assert "SSM" in str(e.value) and "super secret" not in str(e.value)


def test_cross_check_is_advisory(env):
    s = FakeSession(posts=[Resp(200, {"choices": [{"message": {"content": "$12,345.67 gross, data as of 2026-11-22 from V_THIRDBASE_DAILY"}}]})])
    out = client(s).cross_check("Cottage Health", "MTD 10", "Meta", "2026-10-01", "2026-10-31")
    assert out["figure"] == 12345.67 and "V_THIRDBASE_DAILY" in out["text"]
    s2 = FakeSession(posts=[Resp(200, {"choices": [{"message": {"content": "I could not find that."}}]})])
    assert client(s2).cross_check("c", "k", "m", "a", "b")["figure"] is None


def test_stub_mode_never_calls_out(env, monkeypatch):
    monkeypatch.setenv("VIOLET_MODE", "stub")
    s = FakeSession()
    c = client(s)
    assert c.ask("q") is None and c.probe()["reason"] and s.calls == []


def test_retry_after_date_and_timeout_budget(env, monkeypatch):
    waits = []
    monkeypatch.setattr(vc.time, "sleep", lambda s: waits.append(s))
    s = FakeSession(posts=[Resp(503, headers={"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}), Resp(200, {"choices": [{"message": {"content": "ok"}}]})])
    assert client(s).ask("q", timeout=120) == "ok" and waits == [3.0]
    assert s.calls[1][2]["x-conversation-id"] == s.calls[0][2]["x-conversation-id"]
    now = [1000.0]                                     # a fake clock: sleeping advances it
    monkeypatch.setattr(vc.time, "time", lambda: now[0])
    monkeypatch.setattr(vc.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))
    s2 = FakeSession(posts=[Resp(503, headers={"Retry-After": "999"})])
    with pytest.raises(vc.VioletError, match="within 2s"):
        client(s2).ask_or_raise("q", timeout=2)        # the wait is capped at the deadline, then it gives up
    assert len(s2.calls) == 1


def test_non_string_content_is_a_clean_failure(env):
    assert client(FakeSession(posts=[Resp(200, {"choices": [{"message": {"content": {"odd": 1}}}]})])).ask("q") is None
    parts = Resp(200, {"choices": [{"message": {"content": [{"type": "text", "text": "a"}, {"type": "text", "text": "b"}]}}]})
    assert client(FakeSession(posts=[parts])).ask("q") == "ab"


def test_probe_rereads_key_on_401(env, monkeypatch):
    monkeypatch.delenv("VIOLET_GATEWAY_KEY")
    monkeypatch.setenv("VIOLET_GATEWAY_SSM_PARAM", "/x")
    models = Resp(200, {"data": [{"id": "thirdbase-prod-native"}]})
    c = client(FakeSession(gets=[models, Resp(401), Resp(200, {"models": []})]))
    c._key, c._key_at = "old", vc.time.time()
    monkeypatch.setattr(c, "_resolve_key", lambda force=False: setattr(c, "_key", "new" if force else c._key) or c._key)
    p = c.probe()
    assert p["authenticated"] and c._session.calls[-1][2]["x-api-key"] == "new"
