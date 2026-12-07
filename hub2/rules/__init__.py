"""Rule modules. Each exposes run(data, client, today) -> (findings, coverage) and a RULE_VERSION."""
from . import naming_keys, delivery, freshness, sheet, creative, pipeline, spend, performance, landing  # noqa: F401

ALL = [freshness, naming_keys, delivery, sheet, creative, pipeline, spend, performance, landing]
