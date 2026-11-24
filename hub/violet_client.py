"""Violet, BPD's internal AI, through her Gateway API (apps/gateway in bpd-dsa/violet).

The gateway is OpenAI-compatible: POST {base}/chat/completions with the usual messages shape.
Wiki: github.com/bpd-dsa/violet/wiki/Gateway-API (read 2026-11-24). The parts that matter here:
  base URLs   dev  https://dev-violet.bpdhealth.com/v1   (every merge to main lands here; build against it first)
              prod https://violet.bpdhealth.com/v1
  auth        x-api-key: <key>   one shared key per environment, in AWS SSM (us-east-2):
              dev /violet/dev/STRATEGIST_API_KEY, prod /strategist/API_KEY. Treat it like a database password.
  x-user-id   who is asking: a real Violet user's Mongo _id. The user's groups pick the data policy
              (internal staff = Snowflake + Egnyte + Drive + web). Unknown ids get no data. On dev only,
              ids starting with eval_ map to the internal policy, which is what the hub uses there.
  x-conversation-id  a uuid per conversation; a conversation is pinned to its first turn's policy.
  model       thirdbase-prod-native (ThirdBase, the main assistant). GET /v1/models is unkeyed, /v1/about keyed.
  errors      400 unknown model or not allowed; 401 key; 409 conversation pinned elsewhere; 503 retry.
  cost        every run spends Bedrock and Snowflake money and can take a minute; keep calls few and plain.

Rules kept from the old LibreChat client: credentials stay server-side and are never printed, logged or
stored; her answers are context, never the check result; when she cannot be reached the dependent item
is reported as unchecked. The LibreChat email/password path is gone (git history has it).

Environment:
  VIOLET_MODE=gateway            anything else = stub (never calls out)
  VIOLET_GATEWAY_ENV=dev|prod    picks base URL and SSM parameter (config/sources.yaml `violet.environments`)
  VIOLET_GATEWAY_URL             override the base URL
  VIOLET_GATEWAY_KEY             the key itself (CI or a container with the secret injected) ...
  VIOLET_GATEWAY_SSM_PARAM       ... or the SSM parameter to read it from, with VIOLET_SSM_REGION (default us-east-2)
  VIOLET_USER_ID                 x-user-id. Required on prod. Defaults to eval_data_qa_hub on dev only.
  VIOLET_MODEL                   default thirdbase-prod-native
"""
from __future__ import annotations

import os
import re
import sys
import time
import uuid

MONEY = re.compile(r"\$\s?([\d,]+(?:\.\d+)?)")
DEFAULTS = {
    "dev": {"url": "https://dev-violet.bpdhealth.com/v1", "ssm_param": "/violet/dev/STRATEGIST_API_KEY"},
    "prod": {"url": "https://violet.bpdhealth.com/v1", "ssm_param": "/strategist/API_KEY"},
}
KEY_TTL = 60 * 60          # re-read the key from SSM after an hour (rotation without a restart)
CONNECT_TIMEOUT = 5
PROBE_TIMEOUT = (CONNECT_TIMEOUT, 15)


def _retry_after(value: str | None, deadline: float) -> float:
    """Seconds to wait before the one 503 retry: a numeric Retry-After, else 3; capped at 30 and at the deadline."""
    try:
        wait = float(value) if value is not None else 3.0
    except (TypeError, ValueError):            # an HTTP-date or junk: do not echo it, just use the default
        wait = 3.0
    return max(0.0, min(wait, 30.0, deadline - time.time() - 1))


class VioletError(RuntimeError):
    """A sanitised reason; never carries the key, headers or raw upstream bodies."""


class VioletClient:
    def __init__(self, environments: dict | None = None, mode: str = "stub", model: str = "thirdbase-prod-native", env: str = "dev"):
        envs = {**DEFAULTS, **(environments or {})}
        self.mode = os.environ.get("VIOLET_MODE", mode)
        self.env = os.environ.get("VIOLET_GATEWAY_ENV", env)
        e = envs.get(self.env) or {}
        self.base_url = (os.environ.get("VIOLET_GATEWAY_URL") or e.get("url") or "").rstrip("/")
        self.ssm_param = os.environ.get("VIOLET_GATEWAY_SSM_PARAM") or e.get("ssm_param") or ""
        self.ssm_region = os.environ.get("VIOLET_SSM_REGION", "us-east-2")
        self.model = os.environ.get("VIOLET_MODEL", model)
        self.user_id = os.environ.get("VIOLET_USER_ID") or ("eval_data_qa_hub" if self.env == "dev" else "")
        self._key: str | None = None
        self._key_at = 0.0
        self._session = None
        self._probe: dict | None = None

    # -- configuration ------------------------------------------------------
    def configured(self) -> tuple[bool, str]:
        """Is there enough configuration to try? (No network.)"""
        if self.mode != "gateway":
            return False, "VIOLET_MODE is not 'gateway'"
        if not self.base_url:
            return False, "no gateway URL for environment " + repr(self.env)
        if not (os.environ.get("VIOLET_GATEWAY_KEY") or self.ssm_param):
            return False, "no VIOLET_GATEWAY_KEY and no SSM parameter to read it from"
        if not self.user_id:
            return False, "VIOLET_USER_ID is required on " + self.env
        return True, ""

    def available(self) -> bool:
        return self.configured()[0]

    def _resolve_key(self, force: bool = False) -> str:
        if self._key and not force and time.time() - self._key_at < KEY_TTL:
            return self._key
        key = os.environ.get("VIOLET_GATEWAY_KEY")
        if not key:
            try:
                import boto3
                from botocore.config import Config
                ssm = boto3.client("ssm", region_name=self.ssm_region, config=Config(connect_timeout=5, read_timeout=10, retries={"max_attempts": 2}))
                key = ssm.get_parameter(Name=self.ssm_param, WithDecryption=True)["Parameter"]["Value"]
            except Exception as e:   # noqa: BLE001  (no key material in the message, only the exception class)
                raise VioletError(f"could not read the gateway key from SSM ({type(e).__name__}); check AWS credentials and ssm:GetParameter on {self.ssm_param}") from None
        if not key:
            raise VioletError("the gateway key is empty")
        self._key, self._key_at = key, time.time()
        return key

    def _sess(self):
        if self._session is None:
            import requests
            self._session = requests.Session()
        return self._session

    def _headers(self, conversation_id: str | None = None) -> dict:
        h = {"x-api-key": self._resolve_key(), "Content-Type": "application/json", "x-user-id": self.user_id}
        if conversation_id:
            h["x-conversation-id"] = conversation_id
        return h

    # -- reachability (cheap; no agent run) -----------------------------------
    def probe(self, use_cache: bool = True) -> dict:
        """{'reachable', 'authenticated', 'model_ok', 'reason', 'env', 'url'}: /models (unkeyed) then /about (keyed)."""
        if use_cache and self._probe:
            return self._probe
        out = {"reachable": False, "authenticated": False, "model_ok": False, "reason": "", "env": self.env, "url": self.base_url, "model": self.model}
        ok, why = self.configured()
        if not ok:
            out["reason"] = why
            self._probe = out
            return out
        try:
            r = self._sess().get(f"{self.base_url}/models", timeout=PROBE_TIMEOUT)
            r.raise_for_status()
            out["reachable"] = True
            ids = [m.get("id") for m in (r.json() or {}).get("data", [])]
            out["model_ok"] = self.model in ids
            if not out["model_ok"]:
                out["reason"] = f"model {self.model} is not listed by the gateway"
            r = self._sess().get(f"{self.base_url}/about", headers=self._headers(), timeout=PROBE_TIMEOUT)
            if r.status_code == 401 and not os.environ.get("VIOLET_GATEWAY_KEY"):
                self._resolve_key(force=True)        # rotated? read SSM once more
                r = self._sess().get(f"{self.base_url}/about", headers=self._headers(), timeout=PROBE_TIMEOUT)
            if r.status_code == 401:
                out["reason"] = "the gateway rejected the key (401)"
            else:
                r.raise_for_status()
                out["authenticated"] = True
        except VioletError as e:
            out["reason"] = str(e)
        except Exception as e:   # noqa: BLE001
            out["reason"] = out["reason"] or f"gateway not reachable ({type(e).__name__})"
        self._probe = out
        return out

    # -- chat -------------------------------------------------------------------
    def ask(self, prompt: str, timeout: int = 180, conversation_id: str | None = None) -> str | None:
        """One question, one fresh conversation, plain text back. None when she could not answer."""
        try:
            return self.ask_or_raise(prompt, timeout=timeout, conversation_id=conversation_id)
        except VioletError:
            return None

    def ask_or_raise(self, prompt: str, timeout: int = 180, conversation_id: str | None = None) -> str:
        ok, why = self.configured()
        if not ok:
            raise VioletError(why)
        conv = conversation_id or str(uuid.uuid4())
        body = {"model": self.model, "stream": False, "messages": [{"role": "user", "content": prompt}]}
        import requests
        retried_503 = rekeyed = False
        deadline = time.time() + timeout            # one budget for the whole ask, retries included
        while True:
            left = deadline - time.time()
            if left <= 1:
                raise VioletError(f"no answer within {timeout}s")
            try:
                r = self._sess().post(f"{self.base_url}/chat/completions", json=body, headers=self._headers(conv), timeout=(CONNECT_TIMEOUT, left))
            except requests.Timeout:
                raise VioletError(f"no answer within {timeout}s") from None
            except requests.RequestException as e:
                raise VioletError(f"gateway request failed ({type(e).__name__})") from None
            if r.status_code == 503 and not retried_503:
                retried_503 = True
                time.sleep(_retry_after(r.headers.get("Retry-After"), deadline))
                continue
            if r.status_code == 401 and not rekeyed and not os.environ.get("VIOLET_GATEWAY_KEY"):
                rekeyed = True
                self._resolve_key(force=True)      # the key may have rotated; read it once more
                continue
            if r.status_code == 401:
                raise VioletError("the gateway rejected the key (401)")
            if r.status_code == 400:
                raise VioletError("the gateway refused the request (400: unknown model, or this user may not use it)")
            if r.status_code == 409:
                raise VioletError("conversation pinned to another data policy (409)")
            if r.status_code >= 400:
                raise VioletError(f"gateway error {r.status_code}")
            try:
                content = r.json()["choices"][0]["message"]["content"]
                if isinstance(content, list):   # OpenAI content parts
                    content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
                text = (content or "").strip() if isinstance(content, str) else ""
            except (ValueError, KeyError, IndexError, TypeError, AttributeError):
                raise VioletError("the gateway returned no answer text") from None
            if not text:
                raise VioletError("the gateway returned an empty answer")
            return text

    # -- the three jobs (her words are context, never the check result) ------------
    def explain(self, client: str, campaign: str, channel: str, kpi: str, week: str, baseline: float, last: float) -> str | None:
        return self.ask(
            f"Client: {client}. Campaign: {campaign}. Channel: {channel}. "
            f"{kpi} for the week of {week} was {last:.2%} against a baseline of {baseline:.2%}. "
            "In two or three sentences, what in our data explains the move: impressions vs clicks, spend or pacing changes, "
            "creative rotations, or market context? Give the data-as-of date you used.")

    def cross_check(self, client: str, campaign: str, channel: str, start: str, end: str) -> dict | None:
        """Her figure for a gross investment, as advisory context: {'text', 'figure'}; figure is None if none was stated."""
        t = self.ask(f"What was the total gross investment for {client} {campaign} on {channel} from {start} to {end}? "
                     "Answer with the dollar figure first, then the data-as-of date and the table you read.")
        if not t:
            return None
        m = MONEY.search(t)
        return {"text": t, "figure": float(m.group(1).replace(",", "")) if m else None}

    def client_voice(self, flag_title: str, why: str) -> str | None:
        return self.ask(f"Rewrite for a client email, two sentences, no internal table names: {flag_title}. {why}")


def from_config(src: dict | None = None) -> VioletClient:
    """Build the client from config/sources.yaml `violet:` (env vars still win)."""
    v = (src or {}).get("violet") or {}
    return VioletClient(environments=v.get("environments"), mode=v.get("mode", "stub"), model=v.get("model", "thirdbase-prod-native"), env=v.get("environment", "dev"))


if __name__ == "__main__":   # python -m hub.violet_client probe | ask "question"
    import json
    from .config import sources
    c = from_config(sources())
    cmd = sys.argv[1] if len(sys.argv) > 1 else "probe"
    if cmd == "probe":
        print(json.dumps(c.probe(), indent=1))
    elif cmd == "ask":
        try:
            print(c.ask_or_raise(" ".join(sys.argv[2:]) or "Reply with the single word OK."))
        except VioletError as e:
            print("Violet could not answer:", e)
            sys.exit(1)
