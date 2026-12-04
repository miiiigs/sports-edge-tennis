"""Review-only pending acquisition boundary.

Uses the isolated proposal tables, never creates them. No normal runner
activation, no provider-generation assertion and no automatic disposition.
Caller must supply an independent autocommit connection to a test database.
"""
from collections.abc import Sequence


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
                state='PENDING' WHERE bookmaker=%s RETURNING generation""",(book,)).fetchone()
            tokens[book] = row[0]
    return tokens


class ReviewPendingAcquisition:
    """One explicit review-cycle scope; verifies ownership before every attempt.

    The local token only represents work ownership. An operator must not
    dispose while any request is in flight. No completion or reopening
    method is provided here.
    """

    def __init__(self, conn, books: Sequence[str]):
        require_idle(conn)
        self._conn = conn
        self._books = tuple(books)
        self._tokens = {}

    @property
    def tokens(self):
        return dict(self._tokens)

    def before_attempt(self):
        require_idle(self._conn)
        if not self._tokens:
            self._tokens = begin_broad_many(self._conn, self._books)
        rows = self._conn.execute("""SELECT bookmaker,generation,state
            FROM pending_book_scope_prototype WHERE bookmaker = ANY(%s)""",
            (list(self._books),)).fetchall()
        actual = {book: (generation,state) for book,generation,state in rows}
        if actual != {book:(token,"PENDING") for book,token in self._tokens.items()}:
            raise PendingScopeBusy("pending acquisition ownership lost")
