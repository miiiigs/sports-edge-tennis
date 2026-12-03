from datetime import UTC,datetime,timedelta
from pathlib import Path
import importlib.util

import psycopg
import pytest


def test_incident_audit_requires_read_only_connection(db,migrated_postgres):
    path=Path(__file__).resolve().parents[1]/"ops/validation/dec03_runner_incident_readonly.py"
    spec=importlib.util.spec_from_file_location("incident",path)
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    now=datetime.now(UTC)
    with pytest.raises(ValueError,match="read-only"):
        mod.inspect(db,since=now-timedelta(hours=1))
    with psycopg.connect(migrated_postgres,
            options="-c default_transaction_read_only=on -c statement_timeout=15000") as source:
        result=mod.inspect(source,since=now-timedelta(hours=1))
        assert result["read_only"]
        assert result["schema_markers"]["publication_control_events"]
        assert result["provider_calls"]==result["database_writes"]==0
        assert not result["root_cause_certified"]
        assert "recent_prediction_runs" in result
        with pytest.raises(ValueError,match="seven days"):
            mod.inspect(source,since=now-timedelta(days=8))
