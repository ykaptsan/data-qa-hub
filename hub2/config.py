"""Configuration for hub2: config/hub2.yaml plus the registries the current hub already keeps."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config"
DATA = ROOT / "data"


def _load(name: str) -> dict:
    with open(CONFIG / f"{name}.yaml") as f:
        return yaml.safe_load(f) or {}


@lru_cache(maxsize=None)
def hub2() -> dict:
    return _load("hub2")


@lru_cache(maxsize=None)
def sources() -> dict:
    return _load("sources")


@lru_cache(maxsize=None)
def naming_specs() -> dict:
    d = _load("naming_specs")
    d.pop("_prefixes", None)
    return d


@lru_cache(maxsize=None)
def aliases() -> list[dict]:
    return _load("aliases").get("aliases") or []


@lru_cache(maxsize=None)
def utm_mappings() -> list[dict]:
    return [m for m in (_load("utm_mappings").get("mappings") or []) if m.get("approved_by")]


def clients() -> list[str]:
    return list(hub2()["clients"])


def client_spec_key(client: str) -> str:
    return (sources()["clients"].get(client) or {}).get("naming_spec", "")


def delivery_client(client: str) -> str:
    return (sources()["clients"].get(client) or {}).get("delivery_client", client)


def delivery_clients(client: str) -> list[str]:
    """Every Snowflake CLIENT value that belongs to this hub client: the delivery name plus any sub-clients."""
    src = sources()["clients"].get(client) or {}
    return [src.get("delivery_client", client), *(src.get("sub_clients") or [])]


def platform_for(channel: str) -> dict | None:
    return (hub2().get("platforms") or {}).get(channel or "")


def naming_positions(client: str) -> dict | None:
    return (hub2().get("naming_positions") or {}).get(client_spec_key(client))


def user_scope(user: str | None) -> dict:
    """Which clients a user may see. Unknown users see nothing."""
    cfg = hub2()
    u = (cfg.get("users") or {}).get(user or cfg.get("default_user") or "")
    if not u:
        return {"user": user, "name": "Unknown", "clients": [], "role": None}
    allowed = clients() if u.get("clients") == "all" else [c for c in (u.get("clients") or []) if c in clients()]
    return {"user": user or cfg.get("default_user"), "name": u.get("name"), "clients": allowed, "role": u.get("role")}
