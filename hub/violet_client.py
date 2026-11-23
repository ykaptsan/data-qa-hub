"""Violet, BPD's internal AI (a LibreChat deployment at violet.bpdhealth.com).

Found by watching her web app on 2026-11-11:
  POST /api/auth/login   {email, password}  -> JWT access token (+ refresh cookie)
  POST /api/agents/chat/bpd                  -> starts a message on the "bpd" agents endpoint
  GET  /api/agents/chat/stream/<conversationId>  (SSE) -> streamed reply
  GET  /api/messages/<conversationId>        -> full messages once done
  spec = "bpd-ai-thirdbase"  (the agent that queries DB_BPD_P_RAW.SEMANTIC.V_THIRDBASE_DAILY)
Email/password login is enabled, so the hub uses a SERVICE ACCOUNT, never a
person's login. Create a user for the hub (e.g. qa-hub@bpdhealth.com) and set:
  VIOLET_MODE=service  VIOLET_EMAIL=...  VIOLET_PASSWORD=...  (or VIOLET_SECRET_NAME in AWS)
Three jobs: explain a performance flag, cross-check a Snowflake figure, draft
client wording. Her answers are context, never the check result. If she can't
be reached, the dependent item is reported as unchecked.
"""
from __future__ import annotations

import json
import os
import re
import time

MONEY = re.compile(r"\$\s?([\d,]+(?:\.\d+)?)")


class VioletClient:
    def __init__(self, base_url: str, mode: str = "stub", spec: str = "bpd-ai-thirdbase"):
        self.base_url = base_url.rstrip("/")
        self.mode = os.environ.get("VIOLET_MODE", mode)
        self.spec = os.environ.get("VIOLET_SPEC", spec)
        self._token: str | None = None
        self._token_at = 0.0
        self._session = None

    # -- auth -----------------------------------------------------------
    def _creds(self) -> tuple[str, str]:
        email, pw = os.environ.get("VIOLET_EMAIL"), os.environ.get("VIOLET_PASSWORD")
        if not (email and pw) and os.environ.get("VIOLET_SECRET_NAME"):
            import boto3
            raw = boto3.client("secretsmanager").get_secret_value(SecretId=os.environ["VIOLET_SECRET_NAME"])["SecretString"]
            d = json.loads(raw)
            email, pw = d.get("email") or d.get("username"), d.get("password")
        if not (email and pw):
            raise RuntimeError("Violet service account not configured (VIOLET_EMAIL/VIOLET_PASSWORD or VIOLET_SECRET_NAME)")
        return email, pw

    def _login(self):
        import requests
        self._session = requests.Session()
        email, pw = self._creds()
        r = self._session.post(f"{self.base_url}/api/auth/login", json={"email": email, "password": pw}, timeout=30)
        r.raise_for_status()
        self._token = r.json().get("token")
        if not self._token:
            raise RuntimeError("Violet login returned no token")
        self._token_at = time.time()

    def _headers(self):
        if not self._token or time.time() - self._token_at > 10 * 60:   # JWTs are short-lived
            self._login()
        return {"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"}

    def available(self) -> bool:
        if self.mode != "service":
            return False
        try:
            self._creds()
            return True
        except RuntimeError:
            return False

    # -- chat -----------------------------------------------------------
    def ask(self, prompt: str, timeout: int = 180) -> str | None:
        """Send one message on a fresh conversation and return the reply text."""
        if not self.available():
            return None
        import requests
        body = {"text": prompt, "endpoint": "bpd", "spec": self.spec, "conversationId": None,
                "parentMessageId": "00000000-0000-0000-0000-000000000000", "isContinued": False}
        r = self._session.post(f"{self.base_url}/api/agents/chat/bpd", json=body, headers=self._headers(), timeout=60)
        r.raise_for_status()
        conv = (r.json() or {}).get("conversationId") or (r.json() or {}).get("conversation", {}).get("conversationId")
        if not conv:
            # some builds return the id only through the stream; fall back to the newest conversation
            lst = self._session.get(f"{self.base_url}/api/convos?pageNumber=1", headers=self._headers(), timeout=30).json()
            conv = (lst.get("conversations") or [{}])[0].get("conversationId")
        deadline = time.time() + timeout
        while time.time() < deadline:
            msgs = self._session.get(f"{self.base_url}/api/messages/{conv}", headers=self._headers(), timeout=30).json()
            if isinstance(msgs, list):
                replies = [m for m in msgs if not m.get("isCreatedByUser") and m.get("text") and not m.get("unfinished")]
                if replies:
                    return replies[-1]["text"]
            time.sleep(3)
        return None

    # -- the three jobs ---------------------------------------------------
    def explain(self, client: str, campaign: str, channel: str, kpi: str, week: str, baseline: float, last: float) -> str | None:
        return self.ask(
            f"Client: {client}. Campaign: {campaign}. Channel: {channel}. "
            f"{kpi} for the week of {week} was {last:.2%} against a baseline of {baseline:.2%}. "
            "In two or three sentences, what in our data explains the move: impressions vs clicks, spend or pacing changes, "
            "creative rotations, or market context? Give the data-as-of date you used.")

    def cross_check(self, client: str, campaign: str, channel: str, start: str, end: str) -> float | None:
        """Ask for a gross figure and parse the first dollar amount in the answer."""
        t = self.ask(f"What was the total gross investment for {client} {campaign} on {channel} from {start} to {end}? "
                     "Answer with the dollar figure first.")
        if not t:
            return None
        m = MONEY.search(t)
        return float(m.group(1).replace(",", "")) if m else None

    def client_voice(self, flag_title: str, why: str) -> str | None:
        return self.ask(f"Rewrite for a client email, two sentences, no internal table names: {flag_title}. {why}")
