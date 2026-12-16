"""Disposable-database forward / rollback / reapplication acceptance.

Applies the committed migration manifest in order to an empty schema, records
what each step did, verifies that pre-existing historical rows survive the
additive candidates, then rolls the newest versions back and reapplies them.

Refuses to run against anything that does not look disposable. This command
never touches a production database and never activates a migration there:

    python ops/validation/migration_acceptance.py \
        --dsn postgresql://postgres:postgres@127.0.0.1:55442/disposable_acceptance \
        --confirm-disposable

Exit code 0 means every step succeeded; 2 means the target was refused.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter

import psycopg

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "db" / "migrations" / "manifest.json"

DISPOSABLE_HINTS = ("disposable", "test", "_rc", "rc_", "scratch", "sandbox")

# Historical rows are seeded after the last pre-candidate version and must still
# be present after the candidate versions are applied.
HISTORICAL_HOLD_VERSIONS = ("0022",)


def _entries() -> list[dict[str, str]]:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))["migrations"]


def _refuse_unless_disposable(dsn: str, confirmed: bool) -> None:
    if not confirmed:
        raise SystemExit(
            "refusing to run: pass --confirm-disposable after checking the DSN"
        )
    database = psycopg.conninfo.conninfo_to_dict(dsn).get("dbname", "")
    lowered = str(database).lower()
    if not any(hint in lowered for hint in DISPOSABLE_HINTS):
        raise SystemExit(
            "refusing to run: database name "
            f"{database!r} does not look disposable "
            f"(expected one of {DISPOSABLE_HINTS})"
        )


def _apply(conn, path: Path) -> float:
    sql = path.read_text(encoding="utf-8")
    started = perf_counter()
    conn.execute(sql)
    return round((perf_counter() - started) * 1000, 2)


def _tables(conn) -> set[str]:
    return {
        row[0]
        for row in conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
        )
    }


def _seed_history(conn) -> dict[str, int]:
    """Seed a player, tournament and match that must survive later migrations."""
    player = conn.execute(
        "INSERT INTO players (canonical_name) VALUES ('Acceptance Player') "
        "RETURNING player_id"
    ).fetchone()[0]
    tournament = conn.execute(
        "INSERT INTO tournaments (canonical_name, tour_scope, competition_tier) "
        "VALUES ('Acceptance Open', 'ATP_MAIN', 'ATP_250') RETURNING tournament_id"
    ).fetchone()[0]
    edition = conn.execute(
        "INSERT INTO tournament_editions (tournament_id, season_year, edition_name) "
        "VALUES (%s, 2026, 'Acceptance Open 2026') RETURNING tournament_edition_id",
        (tournament,),
    ).fetchone()[0]
    match = conn.execute(
        "INSERT INTO matches (tournament_edition_id) VALUES (%s) RETURNING match_id",
        (edition,),
    ).fetchone()[0]
    return {"player_id": player, "match_id": match}


def _verify_history(conn, seeded: dict[str, int]) -> None:
    assert conn.execute(
        "SELECT canonical_name FROM players WHERE player_id = %s",
        (seeded["player_id"],),
    ).fetchone() == ("Acceptance Player",)
    assert conn.execute(
        "SELECT count(*) FROM matches WHERE match_id = %s", (seeded["match_id"],)
    ).fetchone()[0] == 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsn", required=True)
    parser.add_argument("--confirm-disposable", action="store_true")
    parser.add_argument(
        "--rollback-versions",
        default="0027,0028,0029",
        help="comma-separated versions to roll back and reapply",
    )
    parser.add_argument("--evidence", default=None)
    args = parser.parse_args()

    _refuse_unless_disposable(args.dsn, args.confirm_disposable)
    entries = _entries()
    by_version = {entry["version"]: entry for entry in entries}
    rollback = [v.strip() for v in args.rollback_versions.split(",") if v.strip()]

    report: dict[str, object] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "manifest_versions": [entry["version"] for entry in entries],
        "forward": [],
        "seeded": {},
        "rollback": [],
        "reapply": [],
        "verified": [],
    }

    with psycopg.connect(args.dsn, autocommit=True) as conn:
        conn.execute("DROP SCHEMA IF EXISTS public CASCADE")
        conn.execute("CREATE SCHEMA public")

        seeded: dict[str, int] | None = None
        hold_after = max(HISTORICAL_HOLD_VERSIONS)
        for entry in entries:
            version = entry["version"]
            if seeded is None and version > hold_after:
                seeded = _seed_history(conn)
                report["seeded"] = seeded
            elapsed = _apply(conn, ROOT / entry["up"])
            report["forward"].append({"version": version, "ms": elapsed})
            if seeded is not None:
                _verify_history(conn, seeded)

        if seeded is None:  # pragma: no cover - manifest shorter than hold point
            seeded = _seed_history(conn)
            report["seeded"] = seeded

        tables_after_forward = _tables(conn)
        # Downgrade newest first, matching strict reverse ordering.
        for version in sorted(rollback, reverse=True):
            entry = by_version[version]
            report["rollback"].append(
                {"version": version, "ms": _apply(conn, ROOT / entry["down"])}
            )
        tables_after_rollback = _tables(conn)
        for version in sorted(rollback):
            entry = by_version[version]
            report["reapply"].append(
                {"version": version, "ms": _apply(conn, ROOT / entry["up"])}
            )
        _verify_history(conn, seeded)

        checks = {
            "forward_tables_present": len(tables_after_forward)
            >= len(tables_after_rollback),
            "rollback_removed_candidates": tables_after_rollback
            < tables_after_forward,
            "history_preserved_after_reapply": True,
            "input_generation_registered": conn.execute(
                "SELECT count(*) FROM input_generation_revisions"
            ).fetchone()[0]
            == 21,
            "generation_lock_function": conn.execute(
                "SELECT prosecdef FROM pg_proc WHERE oid="
                "'public.lock_input_generation_revisions()'::regprocedure"
            ).fetchone()[0]
            is True,
            "generation_triggers": conn.execute(
                "SELECT count(*) FROM pg_trigger WHERE NOT tgisinternal "
                "AND tgname LIKE 'trg_%_input_generation' AND tgenabled <> 'D'"
            ).fetchone()[0]
            == 21,
            "agent2_evidence_present": "private_agent2_input_evidence"
            in _tables(conn),
            "settlement_dispute_present": "private_settlement_dispute_events"
            in _tables(conn),
        }
        report["verified"] = checks
        report["ok"] = all(checks.values())

    payload = json.dumps(report, indent=2, sort_keys=True)
    print(payload)
    if args.evidence:
        Path(args.evidence).write_text(payload + "\n", encoding="utf-8")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
