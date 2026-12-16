"""Prototype: independent committed hold, CAS completion, no implicit expiry.

No production route calls these helpers. VERIFIED means a synthetic approved
completion for this test only, not an OddsPapi generation contract.
"""
from pathlib import Path
import psycopg
import pytest

SQL = Path(__file__).resolve().parents[1]/"ops/validation/proposals/pending_market_gate.sql"

@pytest.fixture
def gate(db, postgres_dsn):
    db.execute(SQL.read_text(encoding="utf-8"))
    try:
        yield db,postgres_dsn
    finally:
        # The shared db fixture does not reset the request ledger. Remove only
        # this isolated fixture's synthetic rows, even on assertion failure.
        db.execute("DELETE FROM oddspapi_request_ledger WHERE correlation_id = %s",
                   ("synthetic-pending-transport",))
        db.execute("DROP TABLE pending_market_gate_prototype")
        db.execute("DROP TABLE pending_book_scope_prototype")

from sports_edge_tennis.live.pending_acquisition_review import (
    PendingScopeBusy, ReviewPendingAcquisition, begin_broad_many, lock_book_scope,
)


def begin_broad(conn, book):
    return begin_broad_many(conn,[book])[book]


def dispose_broad(conn, book, generation):
    # Call only after independently establishing the request is no longer in
    # flight. This disposition never verifies or reopens a fixture.
    return conn.execute("""UPDATE pending_book_scope_prototype SET state='IDLE'
        WHERE bookmaker=%s AND generation=%s AND state='PENDING'
        RETURNING generation""",(book,generation)).fetchone() is not None


def begin_many(conn, keys):
    # Conservative serialization: no new work for a still-pending key.
    # Either the complete declared scope is held before work, or none is.
    assert conn.autocommit and conn.info.transaction_status.name=="IDLE"
    keys=list(keys)
    if not keys or len(set(keys))!=len(keys):
        raise ValueError("nonempty unique market scope required")
    tokens={}
    with conn.transaction():
        # Common lock order with broad requests; serialize the whole book scope
        # before touching per-match state (all-or-nothing on any collision).
        for book in sorted({book for _,book in keys}):
            if lock_book_scope(conn,book)[1]!="IDLE":
                raise PendingScopeBusy("broad book scope pending")
        for match_id,book in sorted(keys):
            row=conn.execute("""INSERT INTO pending_market_gate_prototype
              (match_id,bookmaker,generation,state) VALUES (%s,%s,1,'PENDING')
              ON CONFLICT (match_id,bookmaker) DO UPDATE SET
                generation=pending_market_gate_prototype.generation+1,
                state='PENDING',evidence_ref=NULL
              WHERE pending_market_gate_prototype.state <> 'PENDING'
              RETURNING generation""",(match_id,book)).fetchone()
            if row is None:
                raise PendingScopeBusy("declared market scope already pending")
            tokens[match_id,book]=row[0]
    return tokens


def begin(conn, match_id, book):
    return begin_many(conn,[(match_id,book)])[match_id,book]

def finish(conn, match_id, book, generation, *, verified=False, ref=None):
    # Prototype completion is bound to the exact pending token, and is meant
    # to share the future observation persistence transaction.
    return conn.execute("""UPDATE pending_market_gate_prototype
       SET state=%s,evidence_ref=%s WHERE match_id=%s AND bookmaker=%s
         AND generation=%s AND state='PENDING' RETURNING generation""",
       ("VERIFIED" if verified else "HELD",ref,match_id,book,generation)).fetchone() is not None

def allowed(conn, keys):
    # Both offered and reference keys are mandatory. Missing rows fail closed.
    if len(keys)!=2 or len(set(keys))!=2 or keys[0][0]!=keys[1][0]:
        return False
    rows=conn.execute("""SELECT g.state,b.state FROM pending_market_gate_prototype g
      JOIN pending_book_scope_prototype b USING(bookmaker)
      WHERE (g.match_id,g.bookmaker) IN ((%s,%s),(%s,%s))""",(*keys[0],*keys[1])).fetchall()
    return len(rows)==2 and all(r==("VERIFIED","IDLE") for r in rows)

def seed(conn):
    for book in ("offered","reference"):
        token=begin(conn,1,book)
        assert finish(conn,1,book,token,verified=True,ref="synthetic-approved")

@pytest.mark.parametrize("book",["offered","reference"])
def test_pending_and_rollback_keep_customer_unavailable(gate,book):
    reader,dsn=gate
    keys=[(1,"offered"),(1,"reference")]
    assert not allowed(reader,keys)
    seed(reader)
    assert allowed(reader,keys)
    with psycopg.connect(dsn,autocommit=True) as writer:
        token=begin(writer,1,book)
        assert not allowed(reader,keys)
        with pytest.raises(RuntimeError):
            with writer.transaction():
                assert finish(writer,1,book,token,verified=True,ref="synthetic")
                assert not allowed(reader,keys)
                raise RuntimeError("simulated persistence failure")
        assert not allowed(reader,keys)
    # Connection closes; no lease expiry or implicit release.
    assert not allowed(reader,keys)
    assert finish(reader,1,book,token,verified=False)
    assert not allowed(reader,keys)
    assert not finish(reader,1,book,token,verified=True,ref="delayed")

def test_stale_completion_cannot_clear_newer_hold(gate):
    reader,dsn=gate
    keys=[(1,"offered"),(1,"reference")]
    seed(reader)
    with psycopg.connect(dsn,autocommit=True) as writer:
        old=begin(writer,1,"offered")
        with pytest.raises(PendingScopeBusy):
            begin(reader,1,"offered")
        assert not allowed(reader,keys)
        # Explicit held disposition, not expiry or automatic retry.
        assert finish(writer,1,"offered",old,verified=False)
        new=begin(reader,1,"offered")
        assert new>old
        assert not finish(writer,1,"offered",old,verified=True,ref="synthetic-old")
        assert not allowed(reader,keys)
        with writer.transaction():
            assert finish(writer,1,"offered",new,verified=True,ref="synthetic-new")
            assert not allowed(reader,keys)
        assert allowed(reader,keys)
    assert not allowed(reader,[(1,"offered"),(2,"reference")])


def test_complete_scope_hold_is_atomic_when_one_key_already_pending(gate):
    reader,dsn=gate
    seed(reader)
    with psycopg.connect(dsn,autocommit=True) as writer:
        token=begin(writer,1,"reference")
        with pytest.raises(PendingScopeBusy):
            begin_many(reader,[(1,"offered"),(1,"reference")])
        assert reader.execute("""SELECT bookmaker,generation,state FROM pending_market_gate_prototype
            ORDER BY bookmaker""").fetchall()==[("offered",1,"VERIFIED"),("reference",token,"PENDING")]
        assert not allowed(reader,[(1,"offered"),(1,"reference")])
        assert finish(writer,1,"reference",token,verified=False)
        tokens=begin_many(reader,[(1,"offered"),(1,"reference")])
        assert tokens=={(1,"offered"):2,(1,"reference"):3}
        assert not allowed(writer,[(1,"offered"),(1,"reference")])


@pytest.mark.parametrize("book",["offered","reference"])
def test_unknown_scope_invalidates_all_existing_pairs_and_blocks_new_work(gate,book):
    reader,dsn=gate
    seed(reader)
    for b in ("offered","reference"):
        assert finish(reader,2,b,begin(reader,2,b),verified=True,ref="synthetic")
    keys=lambda mid:[(mid,"offered"),(mid,"reference")]
    assert allowed(reader,keys(1)) and allowed(reader,keys(2))
    with psycopg.connect(dsn,autocommit=True) as writer:
        generation=begin_broad(writer,book)
        assert not allowed(reader,keys(1)) and not allowed(reader,keys(2))
        with pytest.raises(PendingScopeBusy):
            begin_many(reader,[(3,"offered"),(3,"reference")])
        with pytest.raises(PendingScopeBusy):
            begin_broad(reader,book)
        # Completion rollback must leave the independently committed hold.
        with pytest.raises(RuntimeError):
            with writer.transaction():
                assert dispose_broad(writer,book,generation)
                assert not allowed(reader,keys(1))
                raise RuntimeError("interrupted broad response")
        assert not allowed(reader,keys(1))
    # Connection loss cannot implicitly release the book.
    with pytest.raises(PendingScopeBusy):
        begin(reader,3,book)
    assert dispose_broad(reader,book,generation)
    assert not allowed(reader,keys(1)) and not allowed(reader,keys(2))
    newer=begin_broad(reader,book)
    assert newer>generation and not dispose_broad(reader,book,generation)
    assert dispose_broad(reader,book,newer)
    # Only independently verified NEW narrow evidence can restore a pair.
    assert finish(reader,1,book,begin(reader,1,book),verified=True,ref="synthetic-new")
    assert allowed(reader,keys(1)) and not allowed(reader,keys(2))


def test_broad_scope_cannot_bypass_outstanding_narrow_request(gate):
    reader,dsn=gate
    seed(reader)
    with psycopg.connect(dsn,autocommit=True) as writer:
        token=begin(writer,1,"offered")
        with pytest.raises(PendingScopeBusy):
            begin_broad(reader,"offered")
        assert not allowed(reader,[(1,"offered"),(1,"reference")])
        assert finish(writer,1,"offered",token,verified=False)
        assert begin_broad(reader,"offered")>0


@pytest.mark.parametrize("book",["offered","reference"])
def test_worker_process_kill_and_restart_preserves_committed_hold(gate,tmp_path,book):
    """Real process termination, not a production runner restart."""
    import os
    import subprocess
    import sys
    import time

    reader,dsn=gate
    seed(reader)
    keys=[(1,"offered"),(1,"reference")]
    assert allowed(reader,keys)
    ready=tmp_path/"committed-hold"
    code="""import os,runpy,time
from pathlib import Path
import psycopg
helpers=runpy.run_path(os.environ["PENDING_TEST_MODULE"])
with psycopg.connect(os.environ["PENDING_TEST_DSN"],autocommit=True) as conn:
    book=os.environ["PENDING_TEST_BOOK"]
    generation=helpers["begin"](conn,1,book)
    with conn.transaction():
        assert helpers["finish"](conn,1,book,generation,verified=True,ref="uncommitted-synthetic")
        Path(os.environ["PENDING_TEST_READY"]).write_text(str(generation))
        time.sleep(60)
"""
    env={**os.environ,"PENDING_TEST_MODULE":str(Path(__file__).resolve()),
         "PENDING_TEST_DSN":dsn,"PENDING_TEST_BOOK":book,"PENDING_TEST_READY":str(ready)}
    child=subprocess.Popen([sys.executable,"-c",code],env=env,
                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        deadline=time.monotonic()+15
        while not ready.exists() and child.poll() is None and time.monotonic()<deadline:
            time.sleep(.025)
        assert ready.exists(), "isolated writer failed to reach committed hold"
        generation=int(ready.read_text())
        assert not allowed(reader,keys)
    finally:
        if child.poll() is None:
            child.kill()
        child.wait(timeout=10)
    # A new process/session must not infer successful verification from the
    # interrupted worker. A committed hold survives the rollback of its finish.
    with psycopg.connect(dsn,autocommit=True) as restarted:
        assert not allowed(restarted,keys)
        row=restarted.execute("""SELECT generation,state FROM pending_market_gate_prototype
            WHERE match_id=1 AND bookmaker=%s""",(book,)).fetchone()
        assert row==(generation,"PENDING")
        with pytest.raises(PendingScopeBusy):
            begin(restarted,1,book)
        # Test operator knows child is dead; disposition holds, never reopens.
        assert finish(restarted,1,book,generation,verified=False)
        assert not allowed(restarted,keys)
        assert not finish(restarted,1,book,generation,verified=True,ref="late")


@pytest.mark.parametrize("outcome",["success","retry","fallback","timeout","collision","lost_ownership"])
def test_real_acquisition_transport_requires_committed_broad_hold(gate,monkeypatch,outcome):
    """Actual discovery/board helpers and ledger; HTTP transport is synthetic.

    Explicit review dependency through the actual ledger, no production activation.
    All three books are held across discovery, chunks, retries and fallback.
    Transport outcomes alone never verify or reopen any fixture.
    """
    from datetime import UTC, datetime, timedelta
    from types import SimpleNamespace
    import requests
    from sports_edge_tennis.live import oddspapi
    from sports_edge_tennis.live.oddspapi_ledger import (
        OddspapiLedgerBinding, OddspapiLedgerConfig,
    )
    from sports_edge_tennis.live.transport import TransportError

    reader,dsn=gate
    books=oddspapi.ODDSPAPI_PLAN_BOOKMAKERS
    assert set(books)=={"pinnacle+30","1xbet","bet365"}
    pairs=[[(mid,"bet365"),(mid,"pinnacle+30")] for mid in (1,2)]
    for mid in (1,2):
        for book in books:
            assert finish(reader,mid,book,begin(reader,mid,book),
                          verified=True,ref="synthetic-prior")
    assert all(allowed(reader,pair) for pair in pairs)
    if outcome=="collision":
        # Scope lock conflict on last sorted book; no partial invalidation.
        begin(reader,1,"pinnacle+30")

    seen=[]
    now=datetime(2026,12,4,9,tzinfo=UTC)
    with psycopg.connect(dsn,autocommit=True) as writer, psycopg.connect(dsn,autocommit=True) as guard:
        review=ReviewPendingAcquisition(guard,books)

        def fake_get(url,*,params,timeout):
            # The independent reader observes the committed hold BEFORE
            # every physical HTTP attempt (not merely after parsing).
            assert not any(allowed(reader,pair) for pair in pairs)
            states=reader.execute("""SELECT bookmaker,generation,state
                FROM pending_book_scope_prototype ORDER BY bookmaker""").fetchall()
            assert states==[(book,review.tokens[book],"PENDING") for book in sorted(books)]
            seen.append((url.rsplit("/",1)[-1],params.get("bookmaker"),params.get("tournamentIds")))
            if outcome=="lost_ownership" and len(seen)==1:
                # Simulate external ownership loss after this response. The next
                # attempt must stop rather than acquire a fresh generation.
                assert dispose_broad(reader,books[0],review.tokens[books[0]])
            if outcome=="timeout":
                raise requests.exceptions.Timeout("synthetic")
            if outcome=="retry" and len(seen)==1:
                return SimpleNamespace(status_code=500)
            if outcome=="fallback" and len(seen)==2:
                return SimpleNamespace(status_code=404)
            return SimpleNamespace(status_code=200,json=lambda: [])

        monkeypatch.setattr(oddspapi.requests,"get",fake_get)
        monkeypatch.setattr(oddspapi.time,"sleep",lambda _seconds: None)
        def ledger(purpose):
            return OddspapiLedgerBinding(conn=writer,config=OddspapiLedgerConfig(),
                before_attempt=review.before_attempt,
                request_purpose=purpose,classification="DIAGNOSTIC",
                correlation_id="synthetic-pending-transport")
        def acquire():
            oddspapi.fetch_oddspapi_tennis_fixtures("synthetic",
                from_at=now,to_at=now+timedelta(days=1),clock=lambda:now,
                ledger=ledger("DISCOVERY"))
            oddspapi.fetch_oddspapi_tennis_odds_for_books("synthetic",
                tournament_ids=(11,12),bookmakers=books,clock=lambda:now,
                ledger=ledger("QUALIFICATION"),fallback_budget=2)
        if outcome=="collision":
            with pytest.raises(PendingScopeBusy):
                acquire()
            assert not seen and not review.tokens
            assert reader.execute("""SELECT count(*) FROM oddspapi_request_ledger
                WHERE correlation_id='synthetic-pending-transport'""").fetchone()[0]==0
            assert allowed(reader,pairs[1])
            assert reader.execute("""SELECT count(*) FROM pending_book_scope_prototype
                WHERE state='PENDING'""").fetchone()[0]==0
            return
        if outcome=="lost_ownership":
            with pytest.raises(PendingScopeBusy,match="ownership lost"):
                acquire()
            assert len(seen)==1
            assert reader.execute("""SELECT count(*) FROM oddspapi_request_ledger
                WHERE correlation_id='synthetic-pending-transport'""").fetchone()[0]==1
            assert not any(allowed(reader,pair) for pair in pairs)
            return
        if outcome=="timeout":
            with pytest.raises(TransportError) as exc:
                acquire()
            assert exc.value.kind=="TIMEOUT"
        else:
            acquire()
        assert len(seen)=={"success":4,"retry":5,"fallback":6,"timeout":1}[outcome]
        assert reader.execute("""SELECT count(*) FROM oddspapi_request_ledger
            WHERE correlation_id='synthetic-pending-transport'""").fetchone()[0]==len(seen)
    # Closing both connections or obtaining HTTP 200 never clears the hold.
    with psycopg.connect(dsn,autocommit=True) as restarted:
        assert not any(allowed(restarted,pair) for pair in pairs)
        with pytest.raises(PendingScopeBusy):
            begin_broad_many(restarted,books)
        assert restarted.execute("""SELECT count(*) FROM pending_book_scope_prototype
            WHERE state='PENDING'""").fetchone()[0]==len(books)


def test_review_refuses_nested_transaction(gate):
    reader,_dsn=gate
    with reader.transaction():
        with pytest.raises(PendingScopeBusy,match="idle autocommit"):
            ReviewPendingAcquisition(reader,["bet365"])


def test_review_guard_blocks_missing_schema_before_reservation(db,postgres_dsn):
    from sports_edge_tennis.live.oddspapi_ledger import OddspapiLedgerBinding, OddspapiLedgerConfig
    with psycopg.connect(postgres_dsn,autocommit=True) as guard:
        review=ReviewPendingAcquisition(guard,["bet365"])
        ledger=OddspapiLedgerBinding(conn=db,config=OddspapiLedgerConfig(),
            request_purpose="DISCOVERY",classification="DIAGNOSTIC",
            correlation_id="synthetic-missing-pending-schema",before_attempt=review.before_attempt)
        with pytest.raises(psycopg.errors.UndefinedTable):
            ledger.reserve(endpoint="oddspapi fixtures")
        assert db.execute("""SELECT count(*) FROM oddspapi_request_ledger
            WHERE correlation_id='synthetic-missing-pending-schema'""").fetchone()[0]==0


@pytest.mark.parametrize("book",["offered","reference"])
def test_verified_pair_fence_serializes_pending_writer(gate,book):
    from sports_edge_tennis.live.pending_acquisition_review import lock_verified_pair
    reader,dsn=gate
    seed(reader)
    def check(conn):
        return lock_verified_pair(conn,match_id=1,offered_book="offered",
                                  reference_book="reference")
    with psycopg.connect(dsn,autocommit=True) as writer:
        writer.execute("SET lock_timeout = '200ms'")
        with reader.transaction():
            assert check(reader)
            # A real independent writer cannot commit its new pending state
            # between the reader's verification and protected transaction end.
            with pytest.raises(psycopg.errors.LockNotAvailable):
                begin_broad(writer,book)
            assert check(reader)
        token=begin_broad(writer,book)
        with reader.transaction():
            assert not check(reader)
        assert dispose_broad(writer,book,token)
        with reader.transaction():
            assert not check(reader)
        assert finish(writer,1,book,begin(writer,1,book),verified=True,ref="synthetic-new")
        with reader.transaction():
            assert check(reader)


def test_verified_pair_fence_refuses_missing_and_stale_transaction(gate):
    from sports_edge_tennis.live.pending_acquisition_review import lock_verified_pair
    reader,_dsn=gate
    def check():
        return lock_verified_pair(reader,match_id=1,offered_book="offered",
                                  reference_book="reference")
    with pytest.raises(PendingScopeBusy,match="active transaction"):
        check()
    with reader.transaction():
        assert not check()
    seed(reader)
    with reader.transaction():
        reader.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        with pytest.raises(PendingScopeBusy,match="read committed"):
            check()
    with reader.transaction():
        assert not lock_verified_pair(reader,match_id=1,offered_book="offered",
                                      reference_book="offered")


def test_explicit_joined_disposition_retains_hold_and_allows_new_generation(gate):
    reader,dsn=gate
    seed(reader)
    books=("offered","reference")
    keys=[(1,b) for b in books]
    with psycopg.connect(dsn,autocommit=True) as owner:
        review=ReviewPendingAcquisition(owner,books)
        review.before_attempt()
        tokens=review.tokens
        with pytest.raises(ValueError,match="joined transport"):
            review.close_as_held(transport_joined=False,evidence_ref="synthetic-terminal")
        assert not allowed(reader,keys)
        result=review.close_as_held(transport_joined=True,evidence_ref="synthetic-terminal")
        assert result=={"disposition":"HELD","tokens":tokens,
                        "evidence_ref":"synthetic-terminal","reopened_markets":0}
        assert reader.execute("""SELECT bookmaker,state,evidence_ref FROM pending_market_gate_prototype
            ORDER BY bookmaker""").fetchall()==[(b,"HELD","synthetic-terminal") for b in sorted(books)]
        assert not allowed(reader,keys)
        with pytest.raises(PendingScopeBusy,match="disposed"):
            review.before_attempt()
        new=ReviewPendingAcquisition(owner,books)
        new.before_attempt()
        assert new.tokens=={b:g+1 for b,g in tokens.items()}
        with pytest.raises(PendingScopeBusy,match="no active"):
            review.close_as_held(transport_joined=True,evidence_ref="stale")
        assert not allowed(reader,keys)


@pytest.mark.parametrize("conflict",["generation","unexpected_market_state"])
def test_terminal_disposition_is_atomic_on_conflicting_scope(gate,conflict):
    reader,dsn=gate
    seed(reader)
    books=("offered","reference")
    with psycopg.connect(dsn,autocommit=True) as owner:
        review=ReviewPendingAcquisition(owner,books)
        review.before_attempt()
        if conflict=="generation":
            reader.execute("""UPDATE pending_book_scope_prototype SET generation=generation+1
                WHERE bookmaker='reference'""")
        else:
            reader.execute("""UPDATE pending_market_gate_prototype SET state='PENDING'
                WHERE bookmaker='reference'""")
        before=reader.execute("""SELECT bookmaker,generation,state FROM pending_book_scope_prototype
            ORDER BY bookmaker""").fetchall()
        with pytest.raises(PendingScopeBusy):
            review.close_as_held(transport_joined=True,evidence_ref="synthetic-terminal")
        assert reader.execute("""SELECT bookmaker,generation,state FROM pending_book_scope_prototype
            ORDER BY bookmaker""").fetchall()==before
        assert all(r[2]=="PENDING" for r in before)
        assert not allowed(reader,[(1,"offered"),(1,"reference")])


@pytest.mark.parametrize("failure",["generation","market_state","writer_error"])
def test_held_writer_rejects_conflict_or_rolls_back(gate,monkeypatch,failure):
    from datetime import UTC,datetime
    from sports_edge_tennis.live import oddspapi_odds
    reader,dsn=gate
    seed(reader)
    books=("offered","reference")
    calls=[]
    with psycopg.connect(dsn,autocommit=True) as owner:
        review=ReviewPendingAcquisition(owner,books)
        review.before_attempt()
        if failure=="generation":
            reader.execute("""UPDATE pending_book_scope_prototype SET generation=generation+1
                WHERE bookmaker='reference'""")
        elif failure=="market_state":
            reader.execute("""UPDATE pending_market_gate_prototype SET state='PENDING'
                WHERE bookmaker='reference'""")
        def writer(conn,**kwargs):
            calls.append(kwargs)
            assert conn.info.transaction_status.name=="INTRANS"
            # A competing disposition cannot take the owner lock while
            # persistence is in progress, even from another connection.
            with psycopg.connect(dsn,autocommit=True) as rival:
                rival.execute("SET lock_timeout='200ms'")
                with pytest.raises(psycopg.errors.LockNotAvailable):
                    rival.execute("""UPDATE pending_book_scope_prototype SET state='IDLE'
                        WHERE bookmaker='reference'""")
            conn.execute("""UPDATE pending_market_gate_prototype
                SET evidence_ref='uncommitted' WHERE bookmaker='offered'""")
            raise RuntimeError("synthetic writer failure")
        monkeypatch.setattr(oddspapi_odds,"ingest_oddspapi_tennis_odds",writer)
        if failure=="writer_error":
            with pytest.raises(RuntimeError,match="synthetic writer failure"):
                review.persist_held_observations(payload_rows=[{"bookmakerOdds":{"offered":{}}}],
                    received_at=datetime.now(UTC),candidate_match_ids=(1,),response_id="synthetic")
            assert len(calls)==1
            assert reader.execute("""SELECT evidence_ref FROM pending_market_gate_prototype
                WHERE bookmaker='offered'""").fetchone()==(None,)
        else:
            with pytest.raises(PendingScopeBusy):
                review.persist_held_observations(payload_rows=[{"bookmakerOdds":{"offered":{}}}],
                    received_at=datetime.now(UTC),candidate_match_ids=(1,),response_id="synthetic")
            assert not calls
        assert not allowed(reader,[(1,"offered"),(1,"reference")])
        assert reader.execute("""SELECT count(*) FROM pending_book_scope_prototype
            WHERE state='PENDING'""").fetchone()[0]==2


def test_interrupted_broad_scope_recovery_is_exact_and_never_reopens(gate):
    """Separate sessions recover only a completely attested acquisition group."""
    from sports_edge_tennis.live.pending_acquisition_review import (
        list_pending_broad_scopes, recover_interrupted_broad_scope,
    )
    reader,dsn=gate
    seed(reader)
    books=("offered","reference")
    keys=[(1,b) for b in books]
    with psycopg.connect(dsn,autocommit=True) as owner:
        old=ReviewPendingAcquisition(owner,books)
        old.before_attempt()
        tokens=old.tokens
        scopes=list_pending_broad_scopes(reader)
        assert len(scopes)==1
        scope_id,found=next(iter(scopes.items()))
        assert found==tokens
        assert not allowed(reader,keys)
    # Synthetic worker is stopped; no HTTP work existed. Connection closure
    # by itself is deliberately NOT sufficient evidence for a real recovery.
    with psycopg.connect(dsn,autocommit=True) as restarted:
        def recover(expected, attested=True):
            return recover_interrupted_broad_scope(restarted,scope_id=scope_id,
                expected_tokens=expected,worker_stopped_and_transport_joined=attested,
                evidence_ref="synthetic-independent-stop")
        with pytest.raises(ValueError,match="stopped worker"):
            recover(tokens,False)
        with pytest.raises(PendingScopeBusy,match="incomplete"):
            recover({"offered":tokens["offered"]})
        with pytest.raises(PendingScopeBusy,match="ownership lost"):
            recover({**tokens,"reference":tokens["reference"]+1})
        assert list_pending_broad_scopes(restarted)=={scope_id:tokens}
        assert not allowed(reader,keys)
        result=recover(tokens)
        assert result["reopened_markets"]==0 and result["disposition"]=="HELD"
        assert list_pending_broad_scopes(restarted)=={}
        assert reader.execute("""SELECT state,evidence_ref FROM pending_market_gate_prototype
            ORDER BY bookmaker""").fetchall()==[("HELD","synthetic-independent-stop")]*2
        new=ReviewPendingAcquisition(restarted,books)
        new.before_attempt()
        assert new.tokens=={b:g+1 for b,g in tokens.items()}
        with pytest.raises(PendingScopeBusy,match="ownership lost"):
            recover(tokens)
        new_scopes=list_pending_broad_scopes(restarted)
        assert len(new_scopes)==1 and scope_id not in new_scopes
        assert not allowed(reader,keys)


def test_recovery_cannot_combine_two_independent_acquisition_groups(gate):
    from sports_edge_tennis.live.pending_acquisition_review import (
        list_pending_broad_scopes, recover_interrupted_broad_scope,
    )
    reader,dsn=gate
    seed(reader)
    with psycopg.connect(dsn,autocommit=True) as owner:
        offered=begin_broad_many(owner,["offered"])
        reference=begin_broad_many(owner,["reference"])
        scopes=list_pending_broad_scopes(owner)
        assert len(scopes)==2
        first=next(k for k,v in scopes.items() if v==offered)
        with pytest.raises(PendingScopeBusy,match="scope mismatch"):
            recover_interrupted_broad_scope(owner,scope_id=first,
                expected_tokens={**offered,**reference},
                worker_stopped_and_transport_joined=True,evidence_ref="synthetic")
        assert list_pending_broad_scopes(owner)==scopes
        assert not allowed(reader,[(1,"offered"),(1,"reference")])
