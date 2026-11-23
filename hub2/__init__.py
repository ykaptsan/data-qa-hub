"""Data QA Hub, review version (hub2).

Isolated from the current hub: its own package, its own port (8788), its own SQLite store
(data/hub2/*.sqlite). Reads the same read-only Snowflake pulls (data/live) or fixtures.
"""
__version__ = "0.1.0"
