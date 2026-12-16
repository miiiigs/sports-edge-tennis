"""Exercise the real 0022 -> 0026 upgrade on the isolated CI PostgreSQL DB.

No production DSN, external service, real data, or destructive production rollback.
"""
from datetime import UTC, datetime
from pathlib import Path
import json
import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[1]
_ALL = json.loads((ROOT / "db/migrations/manifest.json").read_text())["migrations"]
# This module exercises the historical 0022 -> 0026 evidence-foundation upgrade
# only. Later additive migrations (0027+) have their own upgrade acceptance in
# tests/test_private_evidence_migrations.py.
MIGRATIONS = [entry for entry in _ALL if entry["version"] <= "0026"][22:]
TABLES = (
    "prediction_feature_snapshots", "oddspapi_event_identity_history",
    "identity_resolution_provenance", "forward_originals",
)

def apply(db, entry, direction):
    db.execute((ROOT / entry[direction]).read_text(encoding="utf-8"))

def exists(db, table):
    return db.execute("SELECT to_regclass(%s) IS NOT NULL", ("public." + table,)).fetchone()[0]

def test_upgrade_from_0022_preserves_existing_player_and_blocks_evidence_loss(db):
    assert [entry["version"] for entry in MIGRATIONS] == ["0023", "0024", "0025", "0026"]
    removed = []
    try:
        for entry in reversed(MIGRATIONS):
            apply(db, entry, "down")
            removed.append(entry)
        assert not any(exists(db, name) for name in TABLES)
        created = datetime(2024, 1, 1, tzinfo=UTC)
        renamed = datetime(2025, 1, 1, tzinfo=UTC)
        player = db.execute(
            "INSERT INTO players (canonical_name, created_at, updated_at) "
            "VALUES (%s,%s,%s) RETURNING player_id",
            ("Pre-existing Name", created, renamed),
        ).fetchone()[0]
        while removed:
            entry = removed[-1]
            apply(db, entry, "up")
            removed.pop()
        assert all(exists(db, name) for name in TABLES)
        assert db.execute("SELECT canonical_name,created_at,updated_at FROM players WHERE player_id=%s",
                          (player,)).fetchone() == ("Pre-existing Name", created, renamed)
        assert db.execute("SELECT canonical_name, valid_from FROM player_name_versions WHERE player_id=%s",
                          (player,)).fetchall() == [("Pre-existing Name", renamed)]
        with pytest.raises(psycopg.errors.RaiseException, match="refusing to drop collected identity"):
            apply(db, MIGRATIONS[2], "down")
        db.rollback()
        assert exists(db, "identity_resolution_provenance")
        assert db.execute("SELECT count(*) FROM player_name_versions WHERE player_id=%s",
                          (player,)).fetchone()[0] == 1
    finally:
        # Restore the migrated test fixture even if an intermediate assertion fails.
        db.rollback()
        while removed:
            apply(db, removed[-1], "up")
            removed.pop()
