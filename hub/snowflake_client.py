"""Snowflake access. Credentials come from the environment only.

Set: SNOWFLAKE_ACCOUNT, SNOWFLAKE_USER, SNOWFLAKE_WAREHOUSE, SNOWFLAKE_ROLE and one of
  SNOWFLAKE_PRIVATE_KEY_PATH   key-pair auth for the hub's service user (PKCS#8 .p8 file, kept
                               outside the repo, e.g. ~/.snowflake/qa-hub/rsa_key.p8); checked first
  SNOWFLAKE_PRIVATE_KEY        the same key as PEM text (for a container whose secrets are env vars only);
                               newlines may be literal or written as \n
  SNOWFLAKE_PASSWORD           password + MFA (the MFA approval is cached locally)
  SNOWFLAKE_AUTHENTICATOR      externalbrowser (SSO); not enabled on this account
"""
import os
from functools import lru_cache
from pathlib import Path

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"


def _connect():
    import snowflake.connector  # imported lazily so tests run without it

    kw = dict(
        account=os.environ["SNOWFLAKE_ACCOUNT"],
        user=os.environ["SNOWFLAKE_USER"],
        warehouse=os.environ.get("SNOWFLAKE_WAREHOUSE"),
        role=os.environ.get("SNOWFLAKE_ROLE"),
        database=os.environ.get("SNOWFLAKE_DATABASE", "DB_BPD_P_RAW"),
    )
    if os.environ.get("SNOWFLAKE_PRIVATE_KEY_PATH"):
        kw["private_key_file"] = os.path.expanduser(os.environ["SNOWFLAKE_PRIVATE_KEY_PATH"])
        if os.environ.get("SNOWFLAKE_PRIVATE_KEY_PASSPHRASE"):
            kw["private_key_file_pwd"] = os.environ["SNOWFLAKE_PRIVATE_KEY_PASSPHRASE"]
    elif os.environ.get("SNOWFLAKE_PRIVATE_KEY"):
        from cryptography.hazmat.primitives import serialization
        pem = os.environ["SNOWFLAKE_PRIVATE_KEY"].replace("\\n", "\n").strip().encode()
        pw = os.environ.get("SNOWFLAKE_PRIVATE_KEY_PASSPHRASE")
        key = serialization.load_pem_private_key(pem, password=pw.encode() if pw else None)
        kw["private_key"] = key.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    elif os.environ.get("SNOWFLAKE_AUTHENTICATOR"):
        kw["authenticator"] = os.environ["SNOWFLAKE_AUTHENTICATOR"]
    else:
        kw["password"] = os.environ["SNOWFLAKE_PASSWORD"]
        kw["client_request_mfa_token"] = True   # cache the Duo/MFA approval locally so the phone prompt is rare
    return snowflake.connector.connect(**kw)


@lru_cache(maxsize=1)
def conn():
    return _connect()


def query(sql: str, params: dict | None = None) -> list[dict]:
    cur = conn().cursor()
    try:
        cur.execute(sql, params or {})
        cols = [c[0].lower() for c in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]
    finally:
        cur.close()


def query_file(name: str, params: dict | None = None) -> list[dict]:
    return query((SQL_DIR / f"{name}.sql").read_text(), params)
