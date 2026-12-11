from __future__ import annotations

from datetime import UTC, datetime

import psycopg
import pytest

from sports_edge_tennis.publication_control import (
    enable_publication,
    halt_publication,
    load_publication_control_state,
)


def test_publication_control_defaults_disabled_fail_closed(db: psycopg.Connection):
    state = load_publication_control_state(db)

    assert state.enabled is False
    assert state.action is None
    assert state.source is None


def test_obsolete_enable_before_recovery_epoch_is_not_authorization(db: psycopg.Connection):
    enable_publication(
        db,
        actor="release-operator",
        reason="pre-restore authorization",
        created_at=datetime(2026, 9, 18, 16, 0, tzinfo=UTC),
    )
    assert load_publication_control_state(db).enabled is True

    recovery_epoch = datetime(2026, 9, 18, 17, 0, tzinfo=UTC)
    obsolete = load_publication_control_state(db, recovery_epoch=recovery_epoch)
    assert obsolete.enabled is False
    assert obsolete.action == "ENABLE"

    halt_publication(
        db,
        source="OPERATOR",
        actor="release-operator",
        reason="post-restore halt",
        created_at=datetime(2026, 9, 18, 17, 1, tzinfo=UTC),
    )
    assert load_publication_control_state(db, recovery_epoch=recovery_epoch).enabled is False

    enable_publication(
        db,
        actor="release-operator",
        reason="post-restore explicit enable",
        created_at=datetime(2026, 9, 18, 17, 2, tzinfo=UTC),
    )
    assert load_publication_control_state(db, recovery_epoch=recovery_epoch).enabled is True


def test_publication_control_halt_then_manual_enable(db: psycopg.Connection):
    halted = halt_publication(
        db,
        source="SYSTEM",
        reason="operator drill",
        created_at=datetime(2026, 9, 18, 17, 0, tzinfo=UTC),
    )

    assert halted.enabled is False
    assert halted.action == "HALT"
    assert halted.source == "SYSTEM"

    enabled = enable_publication(
        db,
        actor="qa-operator",
        reason="drill complete",
        created_at=datetime(2026, 9, 18, 17, 5, tzinfo=UTC),
    )

    assert enabled.enabled is True
    assert enabled.action == "ENABLE"
    assert enabled.source == "OPERATOR"
    assert enabled.actor == "qa-operator"


def test_operator_halt_requires_actor(db: psycopg.Connection):
    with pytest.raises(ValueError, match="requires actor"):
        halt_publication(
            db,
            source="OPERATOR",
            reason="manual pause",
        )


def test_publication_control_events_are_append_only(db: psycopg.Connection):
    halt_publication(
        db,
        source="SYSTEM",
        reason="append-only test",
    )
    event_id = db.execute(
        "SELECT publication_control_event_id FROM publication_control_events"
    ).fetchone()[0]

    with pytest.raises(psycopg.Error):
        db.execute(
            "UPDATE publication_control_events SET reason = 'rewritten' "
            "WHERE publication_control_event_id = %s",
            (event_id,),
        )

    with pytest.raises(psycopg.Error):
        db.execute(
            "DELETE FROM publication_control_events "
            "WHERE publication_control_event_id = %s",
            (event_id,),
        )


def test_restricted_runtime_can_halt_but_cannot_enable_or_impersonate_operator(db):
    """Isolated database only: test the real helper and direct SQL bypasses."""
    from uuid import uuid4
    from psycopg import sql

    role = sql.Identifier("halt_review_" + uuid4().hex)
    # Roll back the disposable role, grants, and control rows together.
    with db.transaction(force_rollback=True):
        db.execute(sql.SQL("CREATE ROLE {} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE").format(role))
        db.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(role))
        db.execute(sql.SQL("GRANT SELECT ON public.publication_control_events TO {}").format(role))
        db.execute(sql.SQL("GRANT INSERT (action, source, reason, created_at) ON public.publication_control_events TO {}").format(role))
        db.execute(sql.SQL("GRANT USAGE ON SEQUENCE public.publication_control_events_publication_control_event_id_seq TO {}").format(role))
        db.execute(sql.SQL("SET LOCAL ROLE {}").format(role))
        for source in ("SYSTEM", "CLV_STOP", "DRAWDOWN_STOP"):
            state = halt_publication(db, source=source, reason="isolated automatic stop")
            assert not state.enabled and state.source == source and state.actor is None
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with db.transaction():
                enable_publication(db, actor="unauthorized", reason="must fail")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with db.transaction():
                halt_publication(db, source="OPERATOR", actor="unauthorized", reason="must fail")
        for action, source in (("ENABLE", "SYSTEM"), ("ENABLE", "OPERATOR"), ("HALT", "OPERATOR")):
            with pytest.raises(psycopg.errors.CheckViolation):
                with db.transaction():
                    db.execute("INSERT INTO public.publication_control_events (action,source,reason) VALUES (%s,%s,'must fail')",
                               (action, source))
        assert db.execute("SELECT count(*) FROM public.publication_control_events WHERE action='ENABLE'").fetchone()[0] == 0
        assert not load_publication_control_state(db).enabled


def test_environment_recovery_epoch_applies_to_every_reader(db, monkeypatch):
    enable_publication(
        db,
        actor="release-operator",
        reason="pre-restore authorization",
        created_at=datetime(2026, 9, 18, 16, 0, tzinfo=UTC),
    )
    monkeypatch.setenv("TENNIS_PUBLICATION_RECOVERY_EPOCH", "2026-09-18T17:00:00Z")
    state = load_publication_control_state(db)
    assert state.action == "ENABLE"
    assert state.enabled is False


def test_malformed_environment_recovery_epoch_fails_closed(db, monkeypatch):
    monkeypatch.setenv("TENNIS_PUBLICATION_RECOVERY_EPOCH", "not-a-time")
    with pytest.raises(ValueError, match="ISO-8601"):
        load_publication_control_state(db)
