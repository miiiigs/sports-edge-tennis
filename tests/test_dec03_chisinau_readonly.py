import importlib.util
from pathlib import Path
import psycopg
from psycopg.rows import dict_row
import pytest

P=Path(__file__).resolve().parents[1]/"ops/validation/dec03_chisinau_readonly.py"
S=importlib.util.spec_from_file_location("chisinau",P)
M=importlib.util.module_from_spec(S)
S.loader.exec_module(M)

def test_fixture_audit_readonly_empty(migrated_postgres):
    with psycopg.connect(migrated_postgres,row_factory=dict_row,
            options="-c default_transaction_read_only=on -c statement_timeout=15000") as conn:
        report=M.inspect(conn)
        assert len(report["fixtures"])==4
        assert report["read_only"]
        assert report["database_writes"]==report["provider_calls"]==0
        assert all(f["independent_archive"]=="UNVERIFIED" for f in report["fixtures"])
        assert report["database_temp_counters"]

def test_fixture_audit_refuses_writable_transaction(migrated_postgres):
    with psycopg.connect(migrated_postgres,row_factory=dict_row) as conn:
        with pytest.raises(ValueError,match="read-only"):
            M.inspect(conn)
