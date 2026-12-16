"""The restricted-role runner must verify owner-provisioned ledgers, never DDL."""
from __future__ import annotations

import pytest

from sports_edge_tennis.clv import service as clv_service
from sports_edge_tennis.market import type_b_persistence as tb
from sports_edge_tennis.ops.runtime_schema_guard import existing_schema_only
from sports_edge_tennis.veto import service as veto_service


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
        upper = [sql.upper() for sql in self.statements]
        return [sql for sql in upper if "CREATE TABLE" in sql or "CREATE INDEX" in sql]


def test_type_b_guard_verifies_without_ddl_when_provisioned():
    conn = _FakeConn(tables=tb._TYPE_B_TABLES, indexes=tb._TYPE_B_INDEXES,
                     triggers=tb._TYPE_B_TRIGGERS)
    with existing_schema_only():
        tb.ensure_type_b_ledger(conn)
    assert conn.ddl_statements() == []


def test_type_b_guard_fails_closed_when_missing():
    conn = _FakeConn()
    with existing_schema_only():
        with pytest.raises(RuntimeError, match="not owner-provisioned"):
            tb.ensure_type_b_ledger(conn)
    assert conn.ddl_statements() == []


def test_clv_guard_verifies_without_ddl_when_provisioned():
    conn = _FakeConn(tables=("decision_close_evidence",),
                     indexes=("idx_decision_close_evidence_captured_at",
                              "idx_decision_close_evidence_status"))
    with existing_schema_only():
        clv_service.ensure_close_ledger(conn)
    assert conn.ddl_statements() == []


def test_clv_guard_fails_closed_when_missing():
    conn = _FakeConn()
    with existing_schema_only():
        with pytest.raises(RuntimeError, match="not owner-provisioned"):
            clv_service.ensure_close_ledger(conn)
    assert conn.ddl_statements() == []


def test_veto_guard_verifies_without_ddl_when_provisioned():
    conn = _FakeConn(tables=("decision_veto_audits",))
    with existing_schema_only():
        veto_service.ensure_veto_audit_ledger(conn)
    assert conn.ddl_statements() == []


def test_veto_guard_fails_closed_when_missing():
    conn = _FakeConn()
    with existing_schema_only():
        with pytest.raises(RuntimeError, match="not owner-provisioned"):
            veto_service.ensure_veto_audit_ledger(conn)
    assert conn.ddl_statements() == []


def test_explicit_setup_paths_still_create_their_ledgers():
    conn = _FakeConn()
    tb.ensure_type_b_ledger(conn)
    clv_service.ensure_close_ledger(conn)
    veto_service.ensure_veto_audit_ledger(conn)
    sql = " ".join(conn.statements).upper()
    for table in ("TYPE_B_SCAN_RUNS", "DECISION_CLOSE_EVIDENCE", "DECISION_VETO_AUDITS"):
        assert f"CREATE TABLE IF NOT EXISTS {table}" in sql
