"""SQLite schema contract shared by the builder and the app.

Bump ``SCHEMA_VERSION`` when ``data/schema/schema.sql`` or the normalized
product shape changes. ``connect()`` auto-rebuilds a database whose
``meta.schema_version`` does not match, so users never run against a stale
schema after an upgrade.
"""

SCHEMA_VERSION = "1"
