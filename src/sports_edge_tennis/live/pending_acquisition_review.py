"""Review-only pending acquisition boundary.

Uses the isolated proposal tables, never creates them. No normal runner
activation, no provider-generation assertion and no automatic disposition.
Caller must supply an independent autocommit connection to a test database.
"""
from collections.abc import Mapping, Sequence
from contextlib import contextmanager
from uuid import UUID, uuid4


class PendingScopeBusy(RuntimeError):
    pass


def require_idle(conn):
    if not conn.autocommit or conn.info.transaction_status.name != "IDLE":
        raise PendingScopeBusy("pending hold requires an independent idle autocommit connection")


def lock_book_scope(conn, book):
    conn.execute("""INSERT INTO pending_book_scope_prototype(bookmaker,generation,state)
        VALUES (%s,0,'IDLE') ON CONFLICT (bookmaker) DO NOTHING""",(book,))
    return conn.execute("""SELECT generation,state FROM pending_book_scope_prototype
        WHERE bookmaker=%s FOR UPDATE""",(book,)).fetchone()


def begin_broad_many(conn, books):
    """Atomically invalidate all prior approvals and hold the declared books."""
    require_idle(conn)
    books = tuple(books)
    if not books or len(set(books)) != len(books) or any(not b for b in books):
        raise ValueError("nonempty unique book scope required")
    tokens = {}
    scope_id = uuid4()
    with conn.transaction():
        for book in sorted(books):
            _, state = lock_book_scope(conn, book)
            if state == "PENDING" or conn.execute("""SELECT 1 FROM pending_market_gate_prototype
                WHERE bookmaker=%s AND state='PENDING' LIMIT 1""",(book,)).fetchone():
                raise PendingScopeBusy("book scope already pending")
        for book in sorted(books):
            conn.execute("""UPDATE pending_market_gate_prototype
                SET state='HELD',evidence_ref=NULL WHERE bookmaker=%s""",(book,))
            row = conn.execute("""UPDATE pending_book_scope_prototype SET generation=generation+1,
                state='PENDING',scope_id=%s WHERE bookmaker=%s RETURNING generation""",(scope_id,book)).fetchone()
            tokens[book] = row[0]
    return tokens


class ReviewPendingAcquisition:
    """One explicit review-cycle scope; verifies ownership before every attempt.

    The local token only represents work ownership. An operator must not
    dispose while any request is in flight. Explicit terminal disposition
    can release ownership only while keeping all market evidence held.
    """

    def __init__(self, conn, books: Sequence[str]):
        require_idle(conn)
        self._conn = conn
        self._books = tuple(books)
        self._tokens = {}
        self._closed = False

    @property
    def books(self):
        return self._books

    @property
    def tokens(self):
        return dict(self._tokens)

    def before_attempt(self):
        if self._closed:
            raise PendingScopeBusy("pending acquisition already disposed")
        require_idle(self._conn)
        if not self._tokens:
            self._tokens = begin_broad_many(self._conn, self._books)
        rows = self._conn.execute("""SELECT bookmaker,generation,state
            FROM pending_book_scope_prototype WHERE bookmaker = ANY(%s)""",
            (list(self._books),)).fetchall()
        actual = {book: (generation,state) for book,generation,state in rows}
        if actual != {book:(token,"PENDING") for book,token in self._tokens.items()}:
            raise PendingScopeBusy("pending acquisition ownership lost")


    def persist_held_observations(self, *, payload_rows, received_at,
                                  candidate_match_ids, response_id, max_start_delta_minutes=None,
                                  warm_omission_holds=()):
        """Review-only writer: bind persistence to the committed owner token.

        No provider-generation inference, positive completion, or reopening.
        The entire represented scope must belong to the current owner. Locks
        stay held through the actual ingestion commit, so terminal disposition
        cannot race persistence. Missing/unknown evidence remains held.
        """
        from sports_edge_tennis.live.oddspapi_odds import ingest_oddspapi_tennis_odds

        require_idle(self._conn)
        if self._closed or not self._tokens:
            raise PendingScopeBusy("no active review ownership")
        rows = tuple(payload_rows)
        if not isinstance(response_id, str) or not response_id.strip():
            raise ValueError("explicit response identity required")
        if received_at.tzinfo is None or received_at.utcoffset() is None:
            raise ValueError("aware receipt required")
        for row in rows:
            books = row.get("bookmakerOdds") if isinstance(row, Mapping) else None
            if not isinstance(books, Mapping) or not set(books).issubset(self._tokens):
                raise PendingScopeBusy("response contains unowned bookmaker scope")
        holds = tuple(warm_omission_holds)
        if any(hold.bookmaker not in self._tokens for hold in holds):
            raise PendingScopeBusy("warm omission contains unowned bookmaker scope")
        with self.locked_writer() as conn:
            return ingest_oddspapi_tennis_odds(conn, payload_rows=rows,
                received_at=received_at, candidate_match_ids=tuple(candidate_match_ids),
                response_id=response_id, max_start_delta_minutes=max_start_delta_minutes,
                warm_omission_holds=holds)

    @contextmanager
    def locked_writer(self):
        """Hold the exact review generation for synchronous database work.

        Used for identity-cache writes and odds ingestion. No network calls
        or positive market verification may be made inside this boundary.
        """
        require_idle(self._conn)
        if self._closed or not self._tokens:
            raise PendingScopeBusy("no active review ownership")
        with self._conn.transaction():
            for book in sorted(self._tokens):
                actual = self._conn.execute("""SELECT generation,state
                    FROM pending_book_scope_prototype WHERE bookmaker=%s FOR UPDATE""",
                    (book,)).fetchone()
                if actual != (self._tokens[book], "PENDING"):
                    raise PendingScopeBusy("pending acquisition ownership lost")
                if self._conn.execute("""SELECT 1 FROM pending_market_gate_prototype
                    WHERE bookmaker=%s AND state <> 'HELD' LIMIT 1""",(book,)).fetchone():
                    raise PendingScopeBusy("unexpected market state during persistence")
            yield self._conn

    def close_as_held(self, *, transport_joined: bool, evidence_ref: str):
        """Explicit review disposition after the owner has joined ALL work.

        The caller's assertion is not proof of supplier ordering or worker
        death. Do not invoke from a timer, HTTP success, or unknown process.
        Only a matching generation can be disposed; all previously verified
        markets remain HELD. A subsequent cycle must acquire a new token.
        """
        require_idle(self._conn)
        if self._closed or not self._tokens:
            raise PendingScopeBusy("no active review ownership")
        if transport_joined is not True or not isinstance(evidence_ref,str) or not evidence_ref.strip():
            raise ValueError("joined transport and terminal evidence reference required")
        result = _dispose_broad_as_held(self._conn, self._tokens, evidence_ref=evidence_ref)
        self._closed=True
        return result


def list_pending_broad_scopes(conn):
    """Read durable review scope identities after a process restart.

    A scope ID is a local acquisition identity, not a supplier generation.
    A pending scope alone is never evidence that the previous worker stopped.
    """
    require_idle(conn)
    rows = conn.execute("""SELECT scope_id,bookmaker,generation
        FROM pending_book_scope_prototype WHERE state='PENDING'
        ORDER BY scope_id,bookmaker""").fetchall()
    scopes = {}
    for scope_id, book, generation in rows:
        scopes.setdefault(scope_id, {})[book] = generation
    return scopes


def _dispose_broad_as_held(conn, tokens, *, evidence_ref, expected_scope_id=None):
    require_idle(conn)
    tokens = dict(tokens)
    if not tokens or any(not isinstance(b,str) or not b.strip() or
                         type(g) is not int or g <= 0 for b,g in tokens.items()):
        raise ValueError("exact positive generation map required")
    if not isinstance(evidence_ref,str) or not evidence_ref.strip():
        raise ValueError("terminal evidence reference required")
    with conn.transaction():
        # Lock complete declared scope in the same order as the acquisition.
        # No disposition is allowed if any token is stale, missing, or belongs
        # to another acquisition. Reject partial group recovery as well.
        group = expected_scope_id
        for book in sorted(tokens):
            row=conn.execute("""SELECT generation,state,scope_id
                FROM pending_book_scope_prototype WHERE bookmaker=%s FOR UPDATE""",
                (book,)).fetchone()
            if row is None or row[:2]!=(tokens[book],"PENDING") or row[2] is None:
                raise PendingScopeBusy("pending acquisition ownership lost")
            if group is None:
                group = row[2]
            if row[2] != group:
                raise PendingScopeBusy("pending acquisition scope mismatch")
        members=conn.execute("""SELECT bookmaker,generation,state
            FROM pending_book_scope_prototype WHERE scope_id=%s ORDER BY bookmaker""",
            (group,)).fetchall()
        if members != [(b,tokens[b],"PENDING") for b in sorted(tokens)]:
            raise PendingScopeBusy("incomplete pending acquisition scope")
        for book in sorted(tokens):
            if conn.execute("""SELECT 1 FROM pending_market_gate_prototype
                WHERE bookmaker=%s AND state <> 'HELD' LIMIT 1""",(book,)).fetchone():
                raise PendingScopeBusy("unexpected market state during disposition")
        for book in sorted(tokens):
            conn.execute("""UPDATE pending_market_gate_prototype
                SET evidence_ref=%s WHERE bookmaker=%s AND state='HELD'""",(evidence_ref,book))
            row=conn.execute("""UPDATE pending_book_scope_prototype SET state='IDLE'
                WHERE bookmaker=%s AND generation=%s AND state='PENDING' AND scope_id=%s
                RETURNING generation""",(book,tokens[book],group)).fetchone()
            if row!=(tokens[book],):
                raise PendingScopeBusy("pending acquisition ownership lost")
    return {"disposition":"HELD","tokens":tokens,"evidence_ref":evidence_ref,
            "reopened_markets":0}


def recover_interrupted_broad_scope(conn, *, scope_id, expected_tokens,
                                    worker_stopped_and_transport_joined, evidence_ref):
    """Review-only operator recovery, never positive completion.

    The external attestation must cover the previous worker and all transport
    work; the database cannot establish that fact or supplier ordering.
    No timeout, connection death, or local receipt permits automatic recovery.
    """
    if worker_stopped_and_transport_joined is not True:
        raise ValueError("independently stopped worker and joined transport required")
    if not isinstance(scope_id, UUID):
        raise ValueError("explicit durable scope UUID required")
    return _dispose_broad_as_held(conn, expected_tokens, evidence_ref=evidence_ref,
                                  expected_scope_id=scope_id)



def lock_verified_pair(conn, *, match_id, offered_book, reference_book):
    """Review-only transaction fence for a two-book verified pair.

    Caller owns the outer READ COMMITTED transaction through its protected
    operation/commit. All review writers must acquire book scope locks first.
    Missing rows, missing evidence or pending/held states reject. The lock
    does not assert supplier generation, quote TTL, or delivery after commit.
    """
    if conn.info.transaction_status.name != "INTRANS":
        raise PendingScopeBusy("pair fence requires an active transaction")
    if conn.execute("SHOW transaction_isolation").fetchone()[0] != "read committed":
        raise PendingScopeBusy("pair fence requires read committed isolation")
    if not offered_book or not reference_book or offered_book == reference_book:
        return False
    books = sorted((offered_book, reference_book))
    # Never create a missing scope during a read. Lock existing scope rows in
    # the same order as acquisition. No new hold can commit through this fence.
    for book in books:
        row = conn.execute("""SELECT state FROM pending_book_scope_prototype
            WHERE bookmaker=%s FOR UPDATE""", (book,)).fetchone()
        if row != ("IDLE",):
            return False
    for book in books:
        row = conn.execute("""SELECT state,evidence_ref FROM pending_market_gate_prototype
            WHERE match_id=%s AND bookmaker=%s FOR UPDATE""",
            (match_id,book)).fetchone()
        if row is None or row[0] != "VERIFIED" or not row[1] or not row[1].strip():
            return False
    return True

def resolve_issued_pair(conn, *, decision_id, match_id, offered_identity, reference_identity, cutoff):
    """Resolve both exact provider keys from immutable normalized/raw lineage.

    Review-only, OddsPapi authority only. No code-to-slug guessing, no
    current mapping substituted for the one linked to the quote.
    """
    from sports_edge_tennis.market.inactive_book_guard import exact_feed

    rows = conn.execute("""
        SELECT l.snapshot_role::text, o.source_system, o.bookmaker_code,
               o.selection_type::text, o.source_snapshot_id,
               r.raw_odds_observation_id, r.payload_json, r.provider_event_id,
               r.provider_observation_key, r.observation_time,
               m.provider_bookmaker_key, m.bookmaker_code,
               m.normalization_class::text
        FROM decision_odds_snapshots l
        JOIN odds_snapshots o ON o.odds_snapshot_id=l.odds_snapshot_id
        JOIN raw_odds_observations r ON r.raw_odds_observation_id=o.raw_odds_observation_id
        JOIN provider_bookmaker_mappings m
          ON m.provider_bookmaker_mapping_id=o.provider_bookmaker_mapping_id
        WHERE l.decision_id=%s AND o.match_id=%s AND o.market_type='MATCH_WINNER'
          AND r.provider_code='ODDSPAPI' AND m.provider_code=r.provider_code
          AND o.source_observed_at<=%s AND o.as_of<=%s
          AND o.created_at<=%s AND o.ingested_at<=%s
          AND r.observation_time<=%s AND r.received_at<=%s AND r.created_at<=%s
          AND m.effective_from<=r.observation_time AND m.created_at<=%s
          AND l.snapshot_role IN ('OFFERED_SELECTION','REFERENCE_PLAYER_1','REFERENCE_PLAYER_2')
        """, (decision_id,match_id,*([cutoff]*8))).fetchall()
    by_role = {row[0]:row for row in rows}
    if len(rows)!=3 or set(by_role)!={"OFFERED_SELECTION","REFERENCE_PLAYER_1","REFERENCE_PLAYER_2"}:
        return None
    offered = by_role["OFFERED_SELECTION"]
    a,b = by_role["REFERENCE_PLAYER_1"],by_role["REFERENCE_PLAYER_2"]
    if tuple(offered[1:3])!=tuple(offered_identity) or any(
            tuple(row[1:3])!=tuple(reference_identity) for row in (a,b)):
        return None
    if (a[3],b[3])!=("PLAYER_1","PLAYER_2") or a[4:6]!=b[4:6]:
        return None
    if len({row[7] for row in rows})!=1:
        return None
    for row in rows:
        if row[1:3]!=(row[12],row[11]):
            return None
        if exact_feed(row[6],row[4],row[7],row[8],row[9])!=row[10]:
            return None
    if a[10]!=b[10] or offered[10]==a[10]:
        return None
    return offered[10],a[10]


def lock_issued_pair(conn, *, decision_id, match_id, offered_identity, reference_identity, cutoff):
    """Resolve the original linked keys before applying the shared fence."""
    pair = resolve_issued_pair(conn, decision_id=decision_id, match_id=match_id,
        offered_identity=offered_identity, reference_identity=reference_identity, cutoff=cutoff)
    if pair is None:
        return False
    return lock_verified_pair(conn,match_id=match_id,offered_book=pair[0],reference_book=pair[1])
