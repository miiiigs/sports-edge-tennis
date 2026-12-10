"""Shared runtime schema guard for the restricted-role production runner.

Lanes that historically provisioned their own tables with ``CREATE TABLE IF NOT
EXISTS`` cannot run as a least-privilege login: PostgreSQL checks ``CREATE`` on
the schema before it checks whether the relation already exists. Under this
guard the runner verifies that the owner has already provisioned the objects and
fails closed otherwise, while explicit setup tools keep the DDL path.

``shadow_strategy`` keeps its own historical guard for compatibility; new lanes
use this one.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar

_VERIFY_EXISTING = ContextVar("verify_existing_runtime_schema", default=False)


@contextmanager
def existing_schema_only():
    """Verify-only mode for the production runner; never issues DDL."""
    token = _VERIFY_EXISTING.set(True)
    try:
        yield
    finally:
        _VERIFY_EXISTING.reset(token)


def verify_existing() -> bool:
    return bool(_VERIFY_EXISTING.get())


def require_objects(
    conn,
    *,
    lane: str,
    tables: tuple[str, ...] = (),
    indexes: tuple[str, ...] = (),
    triggers: tuple[str, ...] = (),
) -> None:
    """Raise unless every named object exists and is usable."""
    present_tables = {r[0] for r in conn.execute(
        """SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
           WHERE n.nspname='public' AND c.relkind='r' AND c.relname = ANY(%s)""",
        (list(tables),)).fetchall()} if tables else set()
    present_indexes = {r[0] for r in conn.execute(
        """SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
           JOIN pg_index i ON i.indexrelid=c.oid
           WHERE n.nspname='public' AND c.relname = ANY(%s)
             AND i.indisvalid AND i.indisready""",
        (list(indexes),)).fetchall()} if indexes else set()
    present_triggers = {r[0] for r in conn.execute(
        """SELECT t.tgname FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
           JOIN pg_namespace n ON n.oid=c.relnamespace
           WHERE n.nspname='public' AND NOT t.tgisinternal AND t.tgname = ANY(%s)""",
        (list(triggers),)).fetchall()} if triggers else set()

    missing = (
        [f"table:{name}" for name in sorted(set(tables) - present_tables)]
        + [f"index:{name}" for name in sorted(set(indexes) - present_indexes)]
        + [f"trigger:{name}" for name in sorted(set(triggers) - present_triggers)]
    )
    if missing:
        raise RuntimeError(f"{lane} is not owner-provisioned: " + ", ".join(missing))
