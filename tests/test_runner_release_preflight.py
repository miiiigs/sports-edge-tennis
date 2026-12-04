from sports_edge_tennis.validation.runner_release_preflight import inspect_runner_schema
from sports_edge_tennis.live import production_batch as pb

def test_preflight_does_not_bootstrap_missing_policy_or_assume_halt(db):
    report=inspect_runner_schema(db)
    assert report["checks"]["strict_manager_v2"] is False
    assert report["sentinels_ready"] is False
    assert report["publication_control"] is None and not report["halt_confirmed"]
    assert db.execute("SELECT count(*) FROM manager_policy_versions").fetchone()[0]==0
    assert report["read_only"] and not report["release_authorized"]

def test_existing_schema_sentinels_and_missing_index(db):
    # Isolated test setup only. The checker itself never calls bootstrap.
    pb._ensure_strict_manager_v2_schema(db)
    report=inspect_runner_schema(db)
    assert all(report["checks"].values()), report
    assert not report["startup_ddl_free_verified"]
    # Transactional DDL in isolated test, rolled back after inspection.
    # Check the missing-index branch with a separate committed test change,
    # and restore immediately to avoid altering the session fixture schema.
    db.execute("DROP INDEX idx_oddspapi_request_ledger_month")
    try:
        report=inspect_runner_schema(db)
        assert not report["sentinels_ready"]
        assert report["ledger"]["missing_indexes"]==["idx_oddspapi_request_ledger_month"]
    finally:
        db.execute("CREATE INDEX idx_oddspapi_request_ledger_month ON oddspapi_request_ledger (billing_month)")
