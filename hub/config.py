from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config"


def load(name: str) -> dict:
    with open(CONFIG / f"{name}.yaml") as f:
        return yaml.safe_load(f)


def sources() -> dict:
    return load("sources")


def naming_specs() -> dict:
    d = load("naming_specs")
    d.pop("_prefixes", None)
    return d


def table_map() -> dict:
    return load("table_map")
