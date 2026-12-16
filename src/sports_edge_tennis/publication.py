from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from collections.abc import Callable

import psycopg

from sports_edge_tennis.publication_control import load_publication_control_state


def _publication_recovery_epoch() -> datetime | None:
    """Read the operator-supplied restore boundary, fail closed if malformed."""
    raw = (os.environ.get("TENNIS_PUBLICATION_RECOVERY_EPOCH") or "").strip()
    if not raw:
        return None
    try:
        value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise PublicationError(
            "TENNIS_PUBLICATION_RECOVERY_EPOCH must be an ISO-8601 timestamp"
        ) from exc
    if value.tzinfo is None or value.utcoffset() is None:
        raise PublicationError(
            "TENNIS_PUBLICATION_RECOVERY_EPOCH must include an explicit timezone"
        )
    return value.astimezone(timezone.utc)


class PublicationError(RuntimeError):
    """Raised when a decision cannot cross the client publication boundary safely."""


class PublicationHalted(PublicationError):
    """An intentional publication-control rejection, never an authorization."""


def publish_new_bet_decision(
    conn: psycopg.Connection,
    *,
    decision_id: int,
    published_at: datetime | None = None,
    use_database_clock: bool = False,
    pending_review_fence: Callable[..., bool] | None = None,
) -> datetime:
    """Stamp a newly persisted final BET as client-published exactly once.

    Publication is intentionally narrower than decision persistence. Market has
    already validated price and freshness at ``decision.as_of``. This boundary
    checks new normalized observations and cutoff-visible raw suspension evidence.
    If availability or the exact advertised price changes, publication fails
    closed and requires a fresh decision rather than rewriting a stored one.

    This preserves point-in-time historical replay semantics: use the supplied
    publication timestamp, not today's wall clock. A newly issued offer cannot
    cross the existing policy's quote expiry even if no newer observation exists.

    This helper never converts NO_BET/VETOED rows, never rewrites an existing
    publication timestamp, and never backfills historical rows implicitly.
    """
    # Live publication must stamp the actual database clock at the publication
    # transaction boundary, not a Python timestamp captured before market
    # evaluation. Explicit timestamps remain supported for historical replay
    # and isolated tests. A caller cannot mix both silently.
    if use_database_clock:
        clock_row = conn.execute("SELECT clock_timestamp()").fetchone()
        if clock_row is None or clock_row[0] is None:
            raise PublicationError("database publication clock unavailable")
        published_at = clock_row[0]
    elif published_at is None:
        raise PublicationError("published_at must be provided")
    if published_at.tzinfo is None:
        raise PublicationError("published_at must be timezone-aware")

    state = conn.execute(
        """
        SELECT
            decision_status::text,
            published_at,
            as_of,
            match_id,
            selection_type::text,
            min_acceptable_odds,
            price_source_system,
            price_bookmaker_code,
            market_decimal_price,
            market_policy_version_id
        FROM decisions
        WHERE decision_id = %s
        """,
        (decision_id,),
    ).fetchone()
    if state is None:
        raise PublicationError("decision does not exist")

    (
        status,
        existing_published_at,
        decision_as_of,
        match_id,
        selection_type,
        min_acceptable_odds,
        price_source_system,
        price_bookmaker_code,
        decision_price,
        market_policy_version_id,
    ) = state

    if status != "BET":
        raise PublicationError("only final BET decisions can be published")
    from sports_edge_tennis.settlement.private_review import (
        unresolved_settlement_dispute_reason,
    )
    dispute = unresolved_settlement_dispute_reason(conn, match_id=int(match_id))
    if dispute is not None:
        raise PublicationError(
            "unresolved settlement dispute blocks publication: " + dispute
        )
    if existing_published_at is not None:
        # Safe no-op. The row already crossed the one-way publication boundary;
        # later market movement must not rewrite historical publication truth.
        return existing_published_at

    control = load_publication_control_state(
        conn, recovery_epoch=_publication_recovery_epoch()
    )
    if not control.enabled:
        if control.action is None:
            raise PublicationHalted(
                "publication halted by control state: control history is empty; "
                "an explicit operator ENABLE event is required"
            )
        if control.action == "ENABLE":
            raise PublicationHalted(
                "publication halted by control state: the latest ENABLE is older "
                "than the recovery epoch and is obsolete; record a new operator "
                "decision after recovery"
            )
        raise PublicationHalted(
            "publication halted by control state "
            f"source={control.source or 'UNKNOWN'} "
            f"since={control.created_at.isoformat() if control.created_at else '-'}"
        )

    if decision_as_of > published_at:
        raise PublicationError("published_at cannot precede decision as_of")
    if (
        selection_type is None
        or min_acceptable_odds is None
        or price_source_system is None
        or price_bookmaker_code is None
        or decision_price is None
    ):
        raise PublicationError("BET decision is missing publication price lineage")

    reference_rows = conn.execute(
        """SELECT l.snapshot_role::text, o.odds_snapshot_id, o.source_system,
                  o.bookmaker_code, o.selection_type::text, o.source_snapshot_id
           FROM decision_odds_snapshots l
           JOIN odds_snapshots o ON o.odds_snapshot_id=l.odds_snapshot_id
           WHERE l.decision_id=%s AND l.snapshot_role IN
               ('REFERENCE_PLAYER_1','REFERENCE_PLAYER_2')""",
        (decision_id,),
    ).fetchall()

    # Explicit isolated review dependency only. Use the exact source/book
    # identities from persisted lineage; do not guess provider aliases.
    # The callback must keep both scope locks in this transaction through commit.
    if pending_review_fence is not None:
        by_role = {r[0]: r for r in reference_rows}
        if len(reference_rows) != 2 or set(by_role) != {"REFERENCE_PLAYER_1","REFERENCE_PLAYER_2"}:
            raise PublicationError("pending review reference lineage missing")
        a,b = by_role["REFERENCE_PLAYER_1"],by_role["REFERENCE_PLAYER_2"]
        if a[2:4] != b[2:4] or a[5] != b[5] or (a[4],b[4]) != ("PLAYER_1","PLAYER_2"):
            raise PublicationError("pending review reference lineage inconsistent")
        if not pending_review_fence(conn, decision_id=decision_id, cutoff=published_at, match_id=match_id,
                offered_identity=(price_source_system,price_bookmaker_code),
                reference_identity=(a[2],a[3])):
            raise PublicationError("pending review market pair unavailable")

    # Market already validated snapshots for which BOTH source_observed_at and
    # as_of were <= decision_as_of. A snapshot is newly visible before publication
    # when either timestamp crossed that decision boundary and both are now within
    # the publication cutoff.
    newer_offered = conn.execute(
        """
        SELECT decimal_price, market_status::text
        FROM odds_snapshots
        WHERE match_id = %s
          AND market_type = 'MATCH_WINNER'
          AND selection_type::text = %s
          AND source_system = %s
          AND bookmaker_code = %s
          AND source_observed_at <= %s
          AND as_of <= %s
          AND (source_observed_at > %s OR as_of > %s)
        ORDER BY source_observed_at DESC, as_of DESC, odds_snapshot_id DESC
        LIMIT 1
        """,
        (
            match_id,
            selection_type,
            price_source_system,
            price_bookmaker_code,
            published_at,
            published_at,
            decision_as_of,
            decision_as_of,
        ),
    ).fetchone()

    if newer_offered is not None:
        decimal_price, market_status = newer_offered
        if market_status != "OPEN":
            raise PublicationError("offered market closed before publication")
        if decimal_price < min_acceptable_odds:
            raise PublicationError("offered price is below min_acceptable_odds at publication")
        if decimal_price != decision_price:
            raise PublicationError("offered price changed before publication; fresh decision required")

    # A provider can explicitly suspend a market without emitting a normalized
    # quote. Reuse the cutoff-bounded raw-lineage guard at publication, rather
    # than trusting the newer-normalized-row query alone. Do not rewrite history.
    from sports_edge_tennis.market.persistence import load_match_winner_odds

    current = [q for q in load_match_winner_odds(
        conn, match_id=match_id, decision_as_of=published_at,
    ) if q.selection_type == selection_type and q.source_system == price_source_system
        and q.bookmaker_code == price_bookmaker_code]
    if not current:
        raise PublicationError("offered price evidence missing at publication")
    latest = max(current, key=lambda q: (q.source_observed_at, q.as_of, q.odds_snapshot_id))
    if latest.market_status != "OPEN":
        raise PublicationError("offered market unavailable at publication")
    if latest.decimal_price != decision_price:
        raise PublicationError("offered price changed before publication; fresh decision required")

    # Keep the offered observation bound to the original decision, just as
    # for the reference pair. A same-price replacement is not evidence that
    # the original offered generation remained valid or continuously active.
    offered_rows = conn.execute(
        """SELECT o.odds_snapshot_id, o.match_id, o.market_type::text,
                  o.selection_type::text, o.source_system, o.bookmaker_code
           FROM decision_odds_snapshots l
           JOIN odds_snapshots o ON o.odds_snapshot_id=l.odds_snapshot_id
           WHERE l.decision_id=%s AND l.snapshot_role='OFFERED_SELECTION'""",
        (decision_id,),
    ).fetchall()
    if len(offered_rows) != 1 or tuple(offered_rows[0][1:]) != (
            match_id, "MATCH_WINNER", selection_type, price_source_system, price_bookmaker_code):
        raise PublicationError("offered price lineage inconsistent at publication")
    if offered_rows[0][0] != latest.odds_snapshot_id:
        raise PublicationError("offered observation changed before publication; fresh decision required")

    # The decision's reference pair is also part of the commercial evidence.
    # A new reference generation requires reassessment, even at equal prices:
    # never publish against a mixed or withdrawn pair.
    publication_quotes = load_match_winner_odds(
        conn, match_id=match_id, decision_as_of=published_at)
    validate_reference_at_publication(reference_rows, publication_quotes)

    # Reapply the persisted policy at the publication clock, not the earlier
    # decision clock. Match the customer deadline: expiry itself is unavailable.
    # An unchanged price or absence of a new observation cannot extend it.
    from sports_edge_tennis.market.persistence import load_market_policy_version
    policy = load_market_policy_version(conn, market_policy_version_id=market_policy_version_id)
    lifetime = timedelta(minutes=policy.odds_max_staleness_minutes)
    reference_ids = {row[1] for row in reference_rows}
    references = [q for q in publication_quotes if q.odds_snapshot_id in reference_ids]
    if published_at >= latest.source_observed_at + lifetime:
        raise PublicationError("offered quote expired before publication")
    if any(published_at >= q.source_observed_at + lifetime for q in references):
        raise PublicationError("reference quote expired before publication")

    # Opt-in policy contract (migration 0031): the offered book itself must be a
    # complete two-sided observation at the publication clock, not just the one
    # side this decision selected. Without this, a decision built from a single
    # selection row could publish as if a market existed. Reads the same persisted
    # rows; adds no new write path and cannot loosen any check above.
    if policy.odds_two_sided_required:
        from sports_edge_tennis.odds.offer_lifecycle import (
            load_match_quotes,
            prepublication_gate,
            select_offer,
        )

        side = 1 if selection_type == "PLAYER_1" else 2
        offered_quotes = [
            quote for quote in load_match_quotes(conn, match_id)
            if quote.source_system == price_source_system
            and quote.bookmaker_code == price_bookmaker_code
        ]
        two_sided = select_offer(
            offered_quotes, match_id=match_id, selected_side=side,
            decision_as_of=published_at,
            max_staleness_minutes=policy.odds_max_staleness_minutes,
        )
        gate = prepublication_gate(
            two_sided, publication_at=published_at,
            max_staleness_minutes=policy.odds_max_staleness_minutes,
        )
        if not gate.allowed:
            raise PublicationError(
                "two-sided offered offer unavailable at publication: " + gate.reason)

    # A material fixture revision invalidates a previously evaluated binding,
    # including when a subsequent version restores the original schedule.
    # Check immediately before the final control check and publication update.
    validate_fixture_at_publication(conn, match_id=match_id,
        decision_as_of=decision_as_of, published_at=published_at)

    # Preserve the runner's intentional HALT exception contract. A second
    # check narrows the validation window, but does not serialize all writers.
    control = load_publication_control_state(conn)
    if not control.enabled:
        raise PublicationHalted(
            "publication halted by control state during final verification"
        )

    row = conn.execute(
        """
        UPDATE decisions
        SET published_at = %s
        WHERE decision_id = %s
          AND decision_status = 'BET'
          AND published_at IS NULL
          AND as_of <= %s
        RETURNING published_at
        """,
        (published_at, decision_id, published_at),
    ).fetchone()
    if row is not None:
        return row[0]

    # The row was validated above, so reaching this point means the publication
    # transition was lost or blocked unexpectedly. Fail closed rather than
    # reporting a published BET without durable evidence.
    raise PublicationError("BET decision could not be published")


def validate_fixture_at_publication(conn, *, match_id, decision_as_of, published_at):
    """Fence material fixture changes using the recorded decision and issue clocks.

    Preserve historical replay compatibility: the semantic clock guard also
    rejects changes recorded by a replay even if inserted today. Prefer the
    baseline that was actually stored by the decision cutoff when it exists.
    A newly persisted backdated version within the publication window is also
    evidence requiring review, not permission to reuse the earlier decision.
    This is not a transaction-commit visibility or concurrent-writer guarantee.
    """
    from sports_edge_tennis.data.fixture_identity_hold import (
        load_fixture_identity_holds, log_fixture_identity_holds,
    )
    holds = load_fixture_identity_holds(conn, match_ids=(match_id,), as_of=published_at)
    if holds:
        log_fixture_identity_holds(holds, boundary="NEW_PUBLICATION")
        raise PublicationError("fixture identity conflict remains unresolved before publication")
    row = conn.execute("""
        WITH baseline AS (
            SELECT player_1_id,player_2_id,match_start_at,match_status,
                   tour_scope,competition_tier,surface,round_code,best_of_sets,qualifying_flag,
                   as_of,source_observed_at,match_version_id
            FROM match_versions
            WHERE match_id=%s AND as_of<=%s AND source_observed_at<=%s
            ORDER BY (ingested_at<=%s AND created_at<=%s) DESC,
                     as_of DESC,source_observed_at DESC,match_version_id DESC
            LIMIT 1
        )
        SELECT b.match_start_at,b.match_status::text,
               EXISTS (
                   SELECT 1 FROM match_versions v
                   WHERE v.match_id=%s
                     AND v.as_of<=%s AND v.source_observed_at<=%s
                     AND (
                       (v.as_of>%s OR v.source_observed_at>%s)
                       OR (v.ingested_at<=%s AND v.created_at<=%s
                           AND (v.ingested_at>%s OR v.created_at>%s))
                     )
                     AND (v.player_1_id,v.player_2_id,v.match_start_at,v.match_status,
                          v.tour_scope,v.competition_tier,v.surface,v.round_code,v.best_of_sets,v.qualifying_flag)
                         IS DISTINCT FROM
                         (b.player_1_id,b.player_2_id,b.match_start_at,b.match_status,
                          b.tour_scope,b.competition_tier,b.surface,b.round_code,b.best_of_sets,b.qualifying_flag)
               )
        FROM baseline b
    """, (match_id,decision_as_of,decision_as_of,decision_as_of,decision_as_of,
          match_id,published_at,published_at,decision_as_of,decision_as_of,
          published_at,published_at,decision_as_of,decision_as_of)).fetchone()
    if row is None:
        raise PublicationError("fixture evidence missing before publication")
    start,status,changed = row
    if start is None or start<=published_at or status!="SCHEDULED":
        raise PublicationError("fixture not scheduled in the future at publication")
    if changed:
        raise PublicationError("material fixture revision before publication; fresh decision required")


def validate_reference_at_publication(rows, quotes):
    by_role = {r[0]:r for r in rows}
    if len(rows) != 2 or set(by_role) != {"REFERENCE_PLAYER_1", "REFERENCE_PLAYER_2"}:
        raise PublicationError("reference pair lineage missing at publication")
    a,b = (by_role["REFERENCE_PLAYER_1"],by_role["REFERENCE_PLAYER_2"])
    if a[2:4] != b[2:4] or a[5] != b[5] or (a[4],b[4]) != ("PLAYER_1","PLAYER_2"):
        raise PublicationError("reference pair lineage inconsistent at publication")
    for role in (a,b):
        candidates = [q for q in quotes if (q.source_system,q.bookmaker_code,q.selection_type)==tuple(role[2:5])]
        if not candidates:
            raise PublicationError("reference price evidence missing at publication")
        latest = max(candidates,key=lambda q:(q.source_observed_at,q.as_of,q.odds_snapshot_id))
        if latest.market_status != "OPEN":
            raise PublicationError("reference market unavailable at publication")
        if latest.odds_snapshot_id != role[1]:
            raise PublicationError("reference observation changed before publication; fresh decision required")


__all__ = ["PublicationError", "PublicationHalted", "publish_new_bet_decision"]
