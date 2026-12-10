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


def test_reference_preflight_detects_missing_policy_without_seeding(db):
    from sports_edge_tennis.market.persistence import ensure_market_policy_version_v2
    from sports_edge_tennis.market.contracts import MARKET_POLICY_KEY, MARKET_POLICY_CURRENT_VERSION
    count_sql="SELECT count(*) FROM market_policy_versions WHERE policy_key=%s AND policy_version=%s"
    args=(MARKET_POLICY_KEY,MARKET_POLICY_CURRENT_VERSION)
    # Establish the precondition explicitly. Other suites may have inserted a
    # non-canonical row for this key/version, and ensure_market_policy_version_v2
    # uses ON CONFLICT DO NOTHING, so the assertion below would otherwise measure
    # leftover fixture state instead of the preflight. The canonical row is
    # re-inserted by the call under test.
    db.execute("DELETE FROM market_policy_versions WHERE policy_key=%s AND policy_version=%s",args)
    before=db.execute(count_sql,args).fetchone()[0]
    report=inspect_runner_schema(db,require_oddspapi=False)
    assert report["reference_data"]["policy"]["present"] is bool(before)
    assert db.execute(count_sql,args).fetchone()[0]==before
    ensure_market_policy_version_v2(db)
    report=inspect_runner_schema(db,require_oddspapi=False)
    assert report["reference_data_ready"],report
    assert not report["release_authorized"]


def test_reference_preflight_rejects_future_mapping_and_duplicate_offered_identity(db):
    from sports_edge_tennis.market.persistence import ensure_market_policy_version_v2
    ensure_market_policy_version_v2(db)
    # Fresh test fixture; do not update immutable registry rows.
    for key,code,klass in (("pinnacle+30","PINNACLE","SHARP"),("1xbet","TEST_OFFER","OFFERED"),
                           ("bet365","TEST_OFFER","OFFERED")):
        db.execute("""INSERT INTO provider_bookmaker_mappings
            (provider_code,provider_bookmaker_key,mapping_version,bookmaker_code,normalization_class,effective_from)
            SELECT 'ODDSPAPI',%s,coalesce(max(mapping_version),0)+1,%s,%s,
                greatest(now(),coalesce(max(effective_from),now()))+interval '1 microsecond'
            FROM provider_bookmaker_mappings
            WHERE provider_code='ODDSPAPI' AND provider_bookmaker_key=%s""",(key,code,klass,key))
    # A subsequent transaction sees the appended synthetic mapping versions.
    before=inspect_runner_schema(db)["reference_data"]
    assert set(before["mappings"])=={"ODDSPAPI:pinnacle+30","ODDSPAPI:1xbet","ODDSPAPI:bet365"}
    assert before["mappings"]["ODDSPAPI:1xbet"]["identity"] == before["mappings"]["ODDSPAPI:bet365"]["identity"]
    assert not before["distinct_offered_books"]
    assert not before["ready"]
    db.execute("""INSERT INTO provider_bookmaker_mappings
        (provider_code,provider_bookmaker_key,mapping_version,bookmaker_code,normalization_class,effective_from)
        SELECT 'ODDSPAPI','pinnacle+30',coalesce(max(mapping_version),0)+1,'PINNACLE','SHARP',
               greatest(now(),coalesce(max(effective_from),now()))+interval '1 day'
        FROM provider_bookmaker_mappings WHERE provider_code='ODDSPAPI' AND provider_bookmaker_key='pinnacle+30'""")
    report=inspect_runner_schema(db)
    assert not report["reference_data"]["mappings"]["ODDSPAPI:pinnacle+30"]["effective"]
    assert not report["reference_data_ready"]
    assert not report["release_authorized"]


def test_reference_preflight_rejects_swapped_offered_codes(db):
    from sports_edge_tennis.market.persistence import ensure_market_policy_version_v2
    ensure_market_policy_version_v2(db)
    for key,code,klass in (("pinnacle+30","PINNACLE","SHARP"),("1xbet","BET365","OFFERED"),
                           ("bet365","1XBET","OFFERED")):
        db.execute("""INSERT INTO provider_bookmaker_mappings
            (provider_code,provider_bookmaker_key,mapping_version,bookmaker_code,normalization_class,effective_from)
            SELECT 'ODDSPAPI',%s,coalesce(max(mapping_version),0)+1,%s,%s,
                greatest(now(),coalesce(max(effective_from),now()))+interval '1 microsecond'
            FROM provider_bookmaker_mappings
            WHERE provider_code='ODDSPAPI' AND provider_bookmaker_key=%s""",(key,code,klass,key))
    ref=inspect_runner_schema(db)["reference_data"]
    assert ref["distinct_offered_books"]
    assert ref["mappings"]["ODDSPAPI:pinnacle+30"]["ready"]
    assert not ref["mappings"]["ODDSPAPI:1xbet"]["ready"]
    assert not ref["mappings"]["ODDSPAPI:bet365"]["ready"]
    assert not ref["ready"]


def test_preflight_continuous_halt_requires_exact_event_and_no_enable(db):
    from datetime import datetime, UTC, timedelta
    from sports_edge_tennis.publication_control import halt_publication, enable_publication
    since=datetime.now(UTC)-timedelta(minutes=1)
    halt_publication(db,source="SYSTEM",reason="synthetic release review",created_at=since)
    report=inspect_runner_schema(db,require_oddspapi=False,expected_halt_since=since)
    assert report["halt_window"]["ready"]
    assert report["halt_window"]["publications_at_or_after_halt"]==0
    assert not inspect_runner_schema(db,require_oddspapi=False,
        expected_halt_since=since-timedelta(seconds=1))["halt_window"]["ready"]
    enable_publication(db,actor="synthetic-test",reason="isolated only",
                       created_at=since+timedelta(seconds=1))
    halt_publication(db,source="SYSTEM",reason="synthetic second halt",
                     created_at=since+timedelta(seconds=2))
    report=inspect_runner_schema(db,require_oddspapi=False,expected_halt_since=since)
    assert report["halt_confirmed"]
    assert report["halt_window"]["enable_events"]==1
    assert not report["halt_window"]["ready"]


def test_operator_cli_missing_dsn_fails_without_connection(monkeypatch,capsys):
    import json
    from sports_edge_tennis.validation.runner_release_preflight import main
    monkeypatch.delenv("TENNIS_DATABASE_URL",raising=False)
    assert main(["--odds-mode","ODDSPAPI_TENNIS","--halt-since","2026-12-02T12:51:06.838234Z"])==2
    report=json.loads(capsys.readouterr().out)
    assert report=={"review_prerequisites_ready":False,"release_authorized":False,"error_type":"ValueError"}


def test_checkpoint_preflight_detects_missing_table_without_repair(db):
    assert inspect_runner_schema(db)["checkpoint"]["ready"]
    db.execute("ALTER TABLE live_model_state_checkpoints RENAME TO checkpoint_review_saved")
    try:
        report = inspect_runner_schema(db)
        assert not report["checks"]["model_checkpoint"]
        assert not report["checkpoint"]["present"]
        assert not report["sentinels_ready"]
        assert db.execute("SELECT to_regclass('public.live_model_state_checkpoints')").fetchone()[0] is None
    finally:
        db.execute("ALTER TABLE checkpoint_review_saved RENAME TO live_model_state_checkpoints")


def test_checkpoint_preflight_detects_nullable_column(db):
    db.execute("ALTER TABLE live_model_state_checkpoints ALTER COLUMN payload DROP NOT NULL")
    try:
        report = inspect_runner_schema(db)
        assert not report["checks"]["model_checkpoint"]
        assert report["checkpoint"]["column_mismatches"] == ["payload"]
        assert not report["sentinels_ready"]
    finally:
        db.execute("ALTER TABLE live_model_state_checkpoints ALTER COLUMN payload SET NOT NULL")


def test_checkpoint_preflight_detects_shadowed_search_path(db):
    db.execute("CREATE SCHEMA checkpoint_review_shadow")
    try:
        db.execute("CREATE TABLE checkpoint_review_shadow.live_model_state_checkpoints (dummy int)")
        db.execute("SET search_path TO checkpoint_review_shadow, public")
        report = inspect_runner_schema(db)
        assert report["checkpoint"]["present"]
        assert not report["checkpoint"]["resolved_public"]
        assert not report["sentinels_ready"]
    finally:
        db.execute("RESET search_path")
        db.execute("DROP SCHEMA checkpoint_review_shadow CASCADE")


def test_runtime_role_preflight_distinguishes_restricted_set_role_from_login(db):
    import uuid
    from psycopg import sql
    from sports_edge_tennis.validation.runner_release_preflight import runtime_role_sentinels
    original=runtime_role_sentinels(db)
    # The isolated test database role can create/drop the temporary role.
    assert not original["ready"]
    assert not original["full_privilege_equivalence_verified"]
    name=sql.Identifier("preflight_review_"+uuid.uuid4().hex)
    db.execute(sql.SQL("CREATE ROLE {} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS").format(name))
    try:
        db.execute(sql.SQL("SET ROLE {}").format(name))
        restricted=runtime_role_sentinels(db)
        assert restricted["current_role_restricted"]
        assert not restricted["session_role_restricted"]
        assert not restricted["ready"]
    finally:
        db.execute("RESET ROLE")
        db.execute(sql.SQL("DROP ROLE {}").format(name))
    assert runtime_role_sentinels(db)==original
