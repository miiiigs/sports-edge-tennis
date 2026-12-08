"""The production runner must verify the owner-provisioned Type B ledger, never DDL."""
from __future__ import annotations

import pytest

from sports_edge_tennis.market import type_b_persistence as tb


class _FakeConn:
    """Minimal psycopg stand-in: records statements, answers catalog probes."""

    def __init__(self, *, tables=(), indexes=(), triggers=()):
        self.tables = set(tables)
        self.indexes = set(indexes)
        self.triggers = set(triggers)
        self.statements: list[str] = []
        self.rows: list[tuple[str]] = []

    def execute(self, statement, params=None):
        sql = statement if isinstance(statement, str) else str(statement)
        self.statements.append(sql)
        if "pg_index" in sql:
            self.rows = [(name,) for name in sorted(self.indexes)]
        elif "FROM pg_trigger" in sql:
            self.rows = [(name,) for name in sorted(self.triggers)]
        elif "FROM pg_class" in sql:
            self.rows = [(name,) for name in sorted(self.tables)]
        else:
            self.rows = []
        return self

    def fetchall(self):
        return self.rows

    def ddl_statements(self):
        return [sql for sql in self.statements
                if "CREATE TABLE" in sql.upper() or "CREATE INDEX" in sql.upper()]


def test_guard_verifies_without_ddl_when_ledger_is_provisioned():
    conn = _FakeConn(tables=tb._TYPE_B_TABLES,
                     indexes=tb._TYPE_B_INDEXES,
                     triggers=tb._TYPE_B_TRIGGERS)

    with tb.existing_type_b_schema_only():
        tb.ensure_type_b_ledger(conn)

    assert conn.ddl_statements() == []


def test_guard_fails_closed_when_ledger_is_missing():
    conn = _FakeConn()

    with tb.existing_type_b_schema_only():
        with pytest.raises(RuntimeError, match="not owner-provisioned"):
            tb.ensure_type_b_ledger(conn)

    assert conn.ddl_statements() == []


def test_explicit_setup_path_still_creates_the_ledger():
    conn = _FakeConn()
    tb.ensure_type_b_ledger(conn)
    assert any("CREATE TABLE IF NOT EXISTS type_b_scan_runs" in sql
               for sql in conn.statements)
