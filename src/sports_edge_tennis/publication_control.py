from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timezone

import psycopg


HALT_SOURCES = frozenset({"OPERATOR", "CLV_STOP", "DRAWDOWN_STOP", "SYSTEM"})


def publication_recovery_epoch_from_env() -> datetime | None:
    """Return the operator-supplied restore boundary, fail closed if malformed."""
    raw = (os.environ.get("TENNIS_PUBLICATION_RECOVERY_EPOCH") or "").strip()
    if not raw:
        return None
    try:
        value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(
            "TENNIS_PUBLICATION_RECOVERY_EPOCH must be an ISO-8601 timestamp"
        ) from exc
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(
            "TENNIS_PUBLICATION_RECOVERY_EPOCH must include an explicit timezone"
        )
    return value.astimezone(timezone.utc)


@dataclass(frozen=True)
class PublicationControlState:
    enabled: bool
    action: str | None
    source: str | None
    reason: str | None
    actor: str | None
    created_at: datetime | None


def load_publication_control_state(
    conn: psycopg.Connection,
    *,
    recovery_epoch: datetime | None = None,
) -> PublicationControlState:
    """Load the latest append-only control event.

    ``recovery_epoch`` is an externally witnessed clock set after a restore.
    Any ENABLE recorded before that epoch is obsolete: it describes a database
    state that no longer exists, so publication stays blocked until an operator
    records a new decision after recovery.
    """
    if recovery_epoch is None:
        recovery_epoch = publication_recovery_epoch_from_env()
    if recovery_epoch is not None:
        if recovery_epoch.tzinfo is None or recovery_epoch.utcoffset() is None:
            raise ValueError("publication recovery epoch must be timezone-aware")
    row = conn.execute(
        """
        SELECT action::text, source::text, reason, actor, created_at
        FROM publication_control_events
        ORDER BY created_at DESC, publication_control_event_id DESC
        LIMIT 1
        """
    ).fetchone()
    if row is None:
        # Fail closed. A newly created, restored, or truncated control history
        # has not recorded an operator decision, so publication is not
        # authorised. Publication requires an explicit append-only ENABLE event
        # recorded by an operator after review.
        return PublicationControlState(
            enabled=False,
            action=None,
            source=None,
            reason=None,
            actor=None,
            created_at=None,
        )
    action, source, reason, actor, created_at = row
    obsolete = bool(
        recovery_epoch is not None
        and created_at is not None
        and created_at < recovery_epoch
    )
    return PublicationControlState(
        enabled=action == "ENABLE" and not obsolete,
        action=str(action),
        source=str(source),
        reason=str(reason),
        actor=str(actor) if actor is not None else None,
        created_at=created_at,
    )


def halt_publication(
    conn: psycopg.Connection,
    *,
    source: str,
    reason: str,
    actor: str | None = None,
    created_at: datetime | None = None,
) -> PublicationControlState:
    normalized_source = source.strip().upper()
    normalized_reason = reason.strip()
    normalized_actor = actor.strip() if actor is not None else None
    if normalized_source not in HALT_SOURCES:
        raise ValueError(f"unsupported publication halt source: {source!r}")
    if not normalized_reason:
        raise ValueError("publication halt reason is required")
    if normalized_source == "OPERATOR" and not normalized_actor:
        raise ValueError("operator publication halt requires actor")
    event_at = created_at or datetime.now(timezone.utc)
    if event_at.tzinfo is None:
        raise ValueError("publication control created_at must be timezone-aware")

    # PostgreSQL checks INSERT privileges on every named column, even when
    # the supplied value is NULL. Automatic HALT must work with a restricted
    # runtime login that cannot write the operator-only actor column.
    # Existing database checks reject OPERATOR without an actor and ENABLE
    # without OPERATOR, including direct INSERT attempts with these grants.
    if normalized_actor is None:
        conn.execute(
            """
            INSERT INTO publication_control_events (action, source, reason, created_at)
            VALUES ('HALT', %s, %s, %s)
            """,
            (normalized_source, normalized_reason, event_at),
        )
    else:
        conn.execute(
            """
            INSERT INTO publication_control_events (
                action, source, reason, actor, created_at
            )
            VALUES ('HALT', %s, %s, %s, %s)
            """,
            (normalized_source, normalized_reason, normalized_actor, event_at),
        )
    return load_publication_control_state(conn)


def enable_publication(
    conn: psycopg.Connection,
    *,
    actor: str,
    reason: str,
    created_at: datetime | None = None,
) -> PublicationControlState:
    normalized_actor = actor.strip()
    normalized_reason = reason.strip()
    if not normalized_actor:
        raise ValueError("publication enable requires actor")
    if not normalized_reason:
        raise ValueError("publication enable reason is required")
    event_at = created_at or datetime.now(timezone.utc)
    if event_at.tzinfo is None:
        raise ValueError("publication control created_at must be timezone-aware")

    conn.execute(
        """
        INSERT INTO publication_control_events (
            action, source, reason, actor, created_at
        )
        VALUES ('ENABLE', 'OPERATOR', %s, %s, %s)
        """,
        (normalized_reason, normalized_actor, event_at),
    )
    return load_publication_control_state(conn)


__all__ = [
    "HALT_SOURCES",
    "PublicationControlState",
    "enable_publication",
    "halt_publication",
    "load_publication_control_state",
]
