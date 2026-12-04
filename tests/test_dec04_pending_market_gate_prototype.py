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
        db.execute("DROP TABLE pending_market_gate_prototype")

def begin(conn, match_id, book):
    assert conn.autocommit and conn.info.transaction_status.name=="IDLE"
    return conn.execute("""INSERT INTO pending_market_gate_prototype
      (match_id,bookmaker,generation,state) VALUES (%s,%s,1,'PENDING')
      ON CONFLICT (match_id,bookmaker) DO UPDATE SET
        generation=pending_market_gate_prototype.generation+1,
        state='PENDING',evidence_ref=NULL
      RETURNING generation""",(match_id,book)).fetchone()[0]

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
    rows=conn.execute("""SELECT state FROM pending_market_gate_prototype
      WHERE (match_id,bookmaker) IN ((%s,%s),(%s,%s))""",(*keys[0],*keys[1])).fetchall()
    return len(rows)==2 and all(r[0]=="VERIFIED" for r in rows)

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
        new=begin(reader,1,"offered")
        assert new>old
        assert not finish(writer,1,"offered",old,verified=True,ref="synthetic-old")
        assert not allowed(reader,keys)
        with writer.transaction():
            assert finish(writer,1,"offered",new,verified=True,ref="synthetic-new")
            assert not allowed(reader,keys)
        assert allowed(reader,keys)
    assert not allowed(reader,[(1,"offered"),(2,"reference")])
