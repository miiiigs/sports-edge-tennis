"""Read-only catalog preflight for the evidence migrations, not deployment.

Run only against the intended authorized database. Does not inspect records,
emit connection strings, mutate tables or certify backup/restore readiness.
"""
from __future__ import annotations

import argparse
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import psycopg

CORE = ("players", "predictions", "prediction_runs", "match_versions",
        "raw_odds_observations", "decisions", "publication_control_events")
STAGES = {
    "0023": ("prediction_feature_snapshots",),
    "0024": ("oddspapi_event_identity_history",),
    "0025": ("player_name_versions", "player_alias_versions", "identity_resolution_provenance"),
    "0026": ("forward_experiment_freezes", "forward_originals", "forward_delivery_events",
             "forward_settlement_events", "forward_fixture_expectations"),
}


def classify(tables, *, invalid_indexes=0, blocked_sessions=0):
    present = set(tables)
    core_missing = sorted(set(CORE) - present)
    stages = {}
    for version, required in STAGES.items():
        found = set(required) & present
        stages[version] = {"present": sorted(found), "missing": sorted(set(required)-found),
                           "state": "PRESENT" if len(found)==len(required) else
                           "PARTIAL" if found else "ABSENT"}
    sequence = [row["state"] for row in stages.values()]
    prefix = []
    for v, stage in stages.items():
        if stage["state"] != "PRESENT":
            break
        prefix.append(v)
    reasons = []
    if core_missing:
        reasons.append("WRONG_OR_INCOMPLETE_CORE_DATABASE")
    if "PARTIAL" in sequence or any(s=="PRESENT" for s in sequence[len(prefix):]):
        reasons.append("INCONSISTENT_MIGRATION_TABLE_SEQUENCE")
    if invalid_indexes:
        reasons.append("INVALID_INDEXES_REQUIRE_REVIEW")
    if blocked_sessions:
        reasons.append("BLOCKED_SESSIONS_REQUIRE_REVIEW")
    # Catalog presence never proves migration ledger, constraints or rollback.
    return {"catalog_state":"BLOCKED" if reasons else "CONSISTENT_TABLE_PREFIX",
            "core_missing":core_missing,"evidence_stages":stages,
            "catalog_prefix":prefix,"invalid_indexes":invalid_indexes,
            "blocked_sessions":blocked_sessions,"reasons":reasons,
            "migration_ledger_verified":False,"backup_restore_verified":False,
            "owner_approval_verified":False,"can_apply_migrations":False}


def inspect_catalog(conn):
    if conn.execute("SHOW transaction_read_only").fetchone()[0] != "on":
        raise RuntimeError("read-only transaction required")
    rows=conn.execute("""SELECT tablename FROM pg_catalog.pg_tables
                         WHERE schemaname='public'""").fetchall()
    invalid=conn.execute("""SELECT count(*) FROM pg_index i
        JOIN pg_class c ON c.oid=i.indexrelid
        JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND NOT i.indisvalid""").fetchone()[0]
    blocked=conn.execute("""SELECT count(*) FROM pg_stat_activity
        WHERE datname=current_database() AND cardinality(pg_blocking_pids(pid))>0""").fetchone()[0]
    return {**classify([r[0] for r in rows],invalid_indexes=invalid,blocked_sessions=blocked),
            "server_version_num":int(conn.execute("SHOW server_version_num").fetchone()[0]),
            "database_size_bytes":conn.execute("SELECT pg_database_size(current_database())").fetchone()[0]}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",required=True,type=Path)
    args=p.parse_args()
    with psycopg.connect(os.environ["TENNIS_DATABASE_URL"],autocommit=True,
                          options="-c default_transaction_read_only=on -c statement_timeout=10000",
                          connect_timeout=10) as conn:
        with conn.transaction():
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            result=inspect_catalog(conn)
    result.update(measured_at=datetime.now(UTC).isoformat(),provider_calls=0,database_writes=0)
    # No record content; still treat operator evidence as private.
    fd=os.open(args.output,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,"w",encoding="utf-8") as f:
        json.dump(result,f,indent=2,allow_nan=False)
    print(json.dumps({"catalog_state":result["catalog_state"],
                      "can_apply_migrations":False,"reasons":result["reasons"]}))


if __name__=="__main__":
    main()
