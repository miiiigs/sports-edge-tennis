"""Acceptance regressions for explicit cache provisioning, not full runner startup."""
from datetime import datetime, timezone
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql

from sports_edge_tennis.runner import live_model_cache as cache


def _write_and_read(conn, key):
    args = dict(checkpoint_key=key, model_version="review", feature_version="review")
    assert cache.load_checkpoint(conn, **args) is None
    cache.save_checkpoint(
        conn, **args,
        checkpoint_cutoff=datetime(2026, 12, 6, tzinfo=timezone.utc),
        observation_count=1, payload=b"review-only",
    )
    loaded = cache.load_checkpoint(conn, **args)
    assert loaded is not None and loaded.payload == b"review-only"
    cache.save_checkpoint(
        conn, **args,
        checkpoint_cutoff=datetime(2026, 12, 6, 1, tzinfo=timezone.utc),
        observation_count=2, payload=b"review-warm",
    )
    loaded = cache.load_checkpoint(conn, **args)
    assert loaded is not None and loaded.payload == b"review-warm"


def test_checkpoint_cold_and_warm_paths_do_not_invoke_provisioning(db, monkeypatch):
    def unexpected_ddl(*args, **kwargs):
        pytest.fail("checkpoint access attempted schema provisioning")

    monkeypatch.setattr(cache, "ensure_live_model_checkpoint_table", unexpected_ddl)
    with db.transaction(force_rollback=True):
        _write_and_read(db, f"review-{uuid4().hex}")


def test_checkpoint_access_under_role_without_schema_create(db):
    # Role and grants are confined to a transaction in the disposable test database.
    role = sql.Identifier(f"cache_review_{uuid4().hex}")
    with db.transaction(force_rollback=True):
        db.execute(sql.SQL("CREATE ROLE {} NOLOGIN").format(role))
        db.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(role))
        db.execute(sql.SQL(
            "GRANT SELECT, INSERT, UPDATE ON public.live_model_state_checkpoints TO {}"
        ).format(role))
        db.execute(sql.SQL("SET LOCAL ROLE {}").format(role))
        assert not db.execute(
            "SELECT has_schema_privilege(current_user, 'public', 'CREATE')"
        ).fetchone()[0]
        _write_and_read(db, f"review-{uuid4().hex}")


def test_missing_checkpoint_schema_fails_without_implicit_creation(db):
    with db.transaction(force_rollback=True):
        db.execute("CREATE SCHEMA cache_review_empty")
        db.execute("SET LOCAL search_path TO cache_review_empty")
        args = dict(checkpoint_key="missing", model_version="review", feature_version="review")
        with pytest.raises(psycopg.errors.UndefinedTable):
            with db.transaction():
                cache.load_checkpoint(db, **args)
        with pytest.raises(psycopg.errors.UndefinedTable):
            with db.transaction():
                cache.save_checkpoint(
                    db, **args,
                    checkpoint_cutoff=datetime(2026, 12, 6, tzinfo=timezone.utc),
                    observation_count=0, payload=b"review",
                )
        assert db.execute(
            "SELECT to_regclass('cache_review_empty.live_model_state_checkpoints')"
        ).fetchone()[0] is None
