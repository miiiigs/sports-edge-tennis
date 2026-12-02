"""Catalog preflight tests. Never target a production DSN."""
import importlib.util
from pathlib import Path
import pytest

p=Path(__file__).resolve().parents[1]/"ops/validation/december_migration_preflight_20261202.py"
spec=importlib.util.spec_from_file_location("migration_preflight",p)
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def test_old_core_only_reports_no_evidence_tables_and_no_release_authority():
    r=m.classify(m.CORE)
    assert r["catalog_state"]=="CONSISTENT_TABLE_PREFIX"
    assert r["catalog_prefix"]==[]
    assert all(x["state"]=="ABSENT" for x in r["evidence_stages"].values())
    assert not r["can_apply_migrations"]


def test_noncontiguous_or_partial_schema_blocks():
    r=m.classify((*m.CORE,"forward_originals"))
    assert r["catalog_state"]=="BLOCKED"
    assert "INCONSISTENT_MIGRATION_TABLE_SEQUENCE" in r["reasons"]
    assert m.classify((*m.CORE,*m.STAGES["0024"]))["catalog_state"]=="BLOCKED"


def test_empty_database_and_invalid_indexes_fail_closed():
    r=m.classify([],invalid_indexes=1,blocked_sessions=2)
    assert set(r["reasons"])=={"WRONG_OR_INCOMPLETE_CORE_DATABASE",
         "INVALID_INDEXES_REQUIRE_REVIEW","BLOCKED_SESSIONS_REQUIRE_REVIEW"}


def test_full_catalog_does_not_imply_ledger_or_backup_or_owner_approval():
    r=m.classify((*m.CORE,*(t for ts in m.STAGES.values() for t in ts)))
    assert r["catalog_prefix"]==list(m.STAGES)
    assert not r["migration_ledger_verified"]
    assert not r["backup_restore_verified"]
    assert not r["owner_approval_verified"]
    assert not r["can_apply_migrations"]


def test_real_ci_catalog_readonly_enforcement(db):
    with db.transaction():
        db.execute("SET TRANSACTION READ ONLY")
        result=m.inspect_catalog(db)
        assert result["catalog_prefix"]==list(m.STAGES)
        assert result["server_version_num"]>=160000
        assert not result["can_apply_migrations"]
    with db.transaction():
        db.execute("SET TRANSACTION READ WRITE")
        with pytest.raises(RuntimeError,match="read-only"):
            m.inspect_catalog(db)
