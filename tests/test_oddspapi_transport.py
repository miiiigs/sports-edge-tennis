from __future__ import annotations

from datetime import UTC, datetime

import pytest

import sports_edge_tennis.live.oddspapi as oddspapi
from sports_edge_tennis.live.transport import TransportError


class _Response:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


def test_fixture_transport_uses_tennis_pregame_filters(monkeypatch):
    seen = {}

    def fake_get(url, params, timeout):
        seen.update(url=url, params=params, timeout=timeout)
        return _Response(200, [{"fixtureId": "f1"}])

    monkeypatch.setattr(oddspapi.requests, "get", fake_get)
    received_at, rows = oddspapi.fetch_oddspapi_tennis_fixtures(
        "secret-key",
        from_at=datetime(2026, 9, 21, tzinfo=UTC),
        to_at=datetime(2026, 9, 24, tzinfo=UTC),
        clock=lambda: datetime(2026, 9, 21, 1, tzinfo=UTC),
    )
    assert received_at == datetime(2026, 9, 21, 1, tzinfo=UTC)
    assert rows == [{"fixtureId": "f1"}]
    assert seen["url"].endswith("/v4/fixtures")
    assert seen["params"]["sportId"] == 12
    assert seen["params"]["statusId"] == 0
    assert seen["params"]["hasOdds"] == "true"
    assert seen["params"]["bookmakers"] == "pinnacle+30"
    assert seen["params"]["apiKey"] == "secret-key"


def test_tournament_odds_uses_single_bookmaker_and_enforces_limits(monkeypatch):
    calls = []

    def fake_get(url, params, timeout):
        calls.append((url, params))
        return _Response(200, [])

    monkeypatch.setattr(oddspapi.requests, "get", fake_get)
    oddspapi.fetch_oddspapi_tennis_odds_by_tournaments(
        "secret-key",
        tournament_ids=(3, 3, 7, 9),
        bookmaker="pinnacle+30",
    )
    assert len(calls) == 1
    assert calls[0][1]["tournamentIds"] == "3,7,9"
    assert calls[0][1]["bookmaker"] == "pinnacle+30"
    assert "bookmakers" not in calls[0][1]

    with pytest.raises(ValueError, match="at most"):
        oddspapi.fetch_oddspapi_tennis_odds_by_tournaments(
            "secret-key",
            tournament_ids=tuple(range(6)),
            bookmaker="pinnacle+30",
        )


def test_tournament_odds_for_books_loops_per_book_and_chunks(monkeypatch):
    calls = []

    def fake_get(url, params, timeout):
        calls.append(params)
        return _Response(200, [])

    monkeypatch.setattr(oddspapi.requests, "get", fake_get)
    monkeypatch.setattr(oddspapi.time, "sleep", lambda *_: None)
    _received, _rows, used = oddspapi.fetch_oddspapi_tennis_odds_for_books(
        "k",
        tournament_ids=(1, 2, 3, 4, 5, 6),
        bookmakers=("pinnacle+30", "1xbet"),
    )
    # 6 ids / 5 per request => 2 chunks per book * 2 books = 4 requests.
    assert used == 4
    assert [call["bookmaker"] for call in calls] == [
        "pinnacle+30",
        "pinnacle+30",
        "1xbet",
        "1xbet",
    ]


def test_rate_limited_request_retries(monkeypatch):
    attempts = {"n": 0}

    class _RateResponse:
        def __init__(self, status, payload):
            self.status_code = status
            self._payload = payload

        def json(self):
            return self._payload

    def fake_get(url, params, timeout):
        attempts["n"] += 1
        if attempts["n"] == 1:
            return _RateResponse(
                429,
                {
                    "error": {
                        "message": "rate limited",
                        "details": "Please wait 0.5 seconds before making another request",
                    }
                },
            )
        return _RateResponse(200, [{"fixtureId": "f1"}])

    monkeypatch.setattr(oddspapi.requests, "get", fake_get)
    monkeypatch.setattr(oddspapi.time, "sleep", lambda *_: None)
    _received, rows = oddspapi.fetch_oddspapi_tennis_fixtures(
        "k",
        from_at=datetime(2026, 9, 21, tzinfo=UTC),
        to_at=datetime(2026, 9, 22, tzinfo=UTC),
    )
    assert attempts["n"] == 2
    assert rows == [{"fixtureId": "f1"}]


def test_merge_odds_books_combines_book_payloads():
    fixture = {
        "fixtureId": "f1",
        "sportId": 12,
        "participant1Name": "A",
        "participant2Name": "B",
    }
    row_a = {"fixtureId": "f1", "bookmakerOdds": {"pinnacle+30": {"markets": {}}}}
    row_b = {"fixtureId": "f1", "bookmakerOdds": {"1xbet": {"markets": {}}}}
    merged = oddspapi.merge_oddspapi_odds_books([fixture], [row_a, row_b])
    assert len(merged) == 1
    assert set(merged[0]["bookmakerOdds"]) == {"pinnacle+30", "1xbet"}


def test_transport_errors_never_include_api_key(monkeypatch):
    monkeypatch.setattr(
        oddspapi.requests,
        "get",
        lambda *a, **k: _Response(401, {}),
    )
    with pytest.raises(TransportError) as exc:
        oddspapi.fetch_oddspapi_tennis_fixtures(
            "super-secret-key",
            from_at=datetime(2026, 9, 21, tzinfo=UTC),
            to_at=datetime(2026, 9, 22, tzinfo=UTC),
        )
    assert "super-secret-key" not in str(exc.value)


def _trusted_board_row(fixture_id: str = "f1") -> dict:
    return {
        "fixtureId": fixture_id,
        "sportId": 12,
        "tournamentId": 44,
        "participant1Id": 101,
        "participant1Name": "Player One",
        "participant2Id": 202,
        "participant2Name": "Player Two",
        "startTime": "2026-09-21T13:00:00Z",
        "bookmakerOdds": {"pinnacle+30": {"markets": {}}},
    }


def test_merge_retains_board_rows_for_trusted_cached_identity():
    rows = oddspapi.merge_oddspapi_odds_books(
        [],
        [_trusted_board_row("f1")],
        trusted_fixture_ids=("f1",),
    )
    assert len(rows) == 1
    assert rows[0]["fixtureId"] == "f1"
    assert rows[0]["participant1Id"] == 101
    assert rows[0]["participant2Id"] == 202
    assert rows[0]["bookmakerOdds"] == {"pinnacle+30": {"markets": {}}}


def test_merge_drops_board_rows_without_trusted_identity():
    rows = oddspapi.merge_oddspapi_odds_books(
        [],
        [_trusted_board_row("f1")],
        trusted_fixture_ids=(),
    )
    assert rows == []


def test_merge_trusted_identity_only_retains_known_fixtures():
    rows = oddspapi.merge_oddspapi_odds_books(
        [],
        [_trusted_board_row("f1"), _trusted_board_row("f2")],
        trusted_fixture_ids=("f1",),
    )
    assert [row["fixtureId"] for row in rows] == ["f1"]


def test_merge_repeated_board_snapshot_stays_single_row():
    rows = oddspapi.merge_oddspapi_odds_books(
        [],
        [_trusted_board_row("f1"), _trusted_board_row("f1")],
        trusted_fixture_ids=("f1",),
    )
    assert len(rows) == 1
    assert set(rows[0]["bookmakerOdds"]) == {"pinnacle+30"}


def _fallback_fake(routes):
    calls = []

    class _R:
        def __init__(self, status, payload):
            self.status_code = status
            self._payload = payload
            self.headers = {}
            self.text = ""

        def json(self):
            return self._payload

    def fake_get(url, params, timeout):
        calls.append(dict(params))
        key = (params.get("tournamentIds"), params.get("bookmaker"))
        status, payload = routes.get(key, (404, {"error": {"message": "not found"}}))
        return _R(status, payload)

    return fake_get, calls


def _rows(fixture_id):
    return [{"fixtureId": fixture_id, "tournamentId": int(fixture_id)}]


def test_odds_batch_200_does_not_fall_back(monkeypatch):
    fake, calls = _fallback_fake({
        ("1,2", "pinnacle+30"): (200, _rows("1")),
    })
    monkeypatch.setattr(oddspapi.requests, "get", fake)
    monkeypatch.setattr(oddspapi.time, "sleep", lambda *_: None)
    stats = {}
    _recv, rows, used = oddspapi.fetch_oddspapi_tennis_odds_for_books(
        "k", tournament_ids=(1, 2), bookmakers=("pinnacle+30",), fallback_budget=5, fallback_stats=stats
    )
    assert used == 1
    assert [row["fixtureId"] for row in rows] == ["1"]
    assert stats["batch_404"] == 0
    assert stats["fallback_requests"] == 0
    assert len(calls) == 1


def test_odds_batch_404_falls_back_and_retains_good_ids(monkeypatch):
    fake, calls = _fallback_fake({
        ("1,2", "pinnacle+30"): (404, {"error": {"message": "not found"}}),
        ("1", "pinnacle+30"): (200, _rows("1")),
        ("2", "pinnacle+30"): (404, {"error": {"message": "not found"}}),
    })
    monkeypatch.setattr(oddspapi.requests, "get", fake)
    monkeypatch.setattr(oddspapi.time, "sleep", lambda *_: None)
    stats = {}
    _recv, rows, used = oddspapi.fetch_oddspapi_tennis_odds_for_books(
        "k", tournament_ids=(1, 2), bookmakers=("pinnacle+30",), fallback_budget=5, fallback_stats=stats
    )
    assert [row["fixtureId"] for row in rows] == ["1"]
    assert used == 3
    assert stats["batch_404"] == 1
    assert stats["fallback_ok"] == 1
    assert stats["fallback_404"] == 1


def test_odds_batch_all_stale_returns_clean_empty(monkeypatch):
    fake, _calls = _fallback_fake({
        ("1,2", "pinnacle+30"): (404, {"error": {"message": "not found"}}),
        ("1", "pinnacle+30"): (404, {"error": {"message": "not found"}}),
        ("2", "pinnacle+30"): (404, {"error": {"message": "not found"}}),
    })
    monkeypatch.setattr(oddspapi.requests, "get", fake)
    monkeypatch.setattr(oddspapi.time, "sleep", lambda *_: None)
    stats = {}
    _recv, rows, used = oddspapi.fetch_oddspapi_tennis_odds_for_books(
        "k", tournament_ids=(1, 2), bookmakers=("pinnacle+30",), fallback_budget=5, fallback_stats=stats
    )
    assert rows == []
    assert used == 3
    assert stats["fallback_404"] == 2


def test_odds_fallback_respects_budget(monkeypatch):
    fake, _calls = _fallback_fake({
        ("1,2,3,4,5", "pinnacle+30"): (404, {"error": {"message": "not found"}}),
        ("1", "pinnacle+30"): (200, _rows("1")),
    })
    monkeypatch.setattr(oddspapi.requests, "get", fake)
    monkeypatch.setattr(oddspapi.time, "sleep", lambda *_: None)
    stats = {}
    _recv, rows, used = oddspapi.fetch_oddspapi_tennis_odds_for_books(
        "k", tournament_ids=(1, 2, 3, 4, 5), bookmakers=("pinnacle+30",), fallback_budget=1, fallback_stats=stats
    )
    assert [row["fixtureId"] for row in rows] == ["1"]
    assert used == 2
    assert stats["fallback_requests"] == 1
    assert stats["fallback_budget_exhausted"] == 4


def test_odds_fallback_single_id_429_then_success(monkeypatch):
    attempts = {"n": 0}

    class _R:
        def __init__(self, status, payload):
            self.status_code = status
            self._payload = payload
            self.headers = {}
            self.text = ""

        def json(self):
            return self._payload

    def fake_get(url, params, timeout):
        attempts["n"] += 1
        if attempts["n"] == 1:
            return _R(429, {"error": {"details": "Please wait 0.5 seconds before making another request"}})
        return _R(200, _rows("7"))

    monkeypatch.setattr(oddspapi.requests, "get", fake_get)
    monkeypatch.setattr(oddspapi.time, "sleep", lambda *_: None)
    _recv, rows, used = oddspapi.fetch_oddspapi_tennis_odds_for_books(
        "k", tournament_ids=(7,), bookmakers=("pinnacle+30",)
    )
    assert [row["fixtureId"] for row in rows] == ["7"]
    assert used == 1
    assert attempts["n"] == 2


def test_odds_fallback_rows_survive_warm_cache_merge(monkeypatch):
    fixture = {
        "fixtureId": "1",
        "sportId": 12,
        "tournamentId": 1,
        "participant1Id": 101,
        "participant1Name": "A",
        "participant2Id": 202,
        "participant2Name": "B",
        "startTime": "2026-09-21T13:00:00Z",
    }
    board = {"fixtureId": "1", "tournamentId": 1, "bookmakerOdds": {"pinnacle+30": {"markets": {}}}}
    fake, _calls = _fallback_fake({
        ("1,2", "pinnacle+30"): (404, {"error": {"message": "not found"}}),
        ("1", "pinnacle+30"): (200, [board]),
        ("2", "pinnacle+30"): (404, {"error": {"message": "not found"}}),
    })
    monkeypatch.setattr(oddspapi.requests, "get", fake)
    monkeypatch.setattr(oddspapi.time, "sleep", lambda *_: None)
    _recv, rows, _used = oddspapi.fetch_oddspapi_tennis_odds_for_books(
        "k", tournament_ids=(1, 2), bookmakers=("pinnacle+30",), fallback_budget=5
    )
    merged = oddspapi.merge_oddspapi_odds_books([], rows, trusted_fixture_ids=("1",))
    assert len(merged) == 1
    assert merged[0]["fixtureId"] == "1"


def test_merge_board_prices_preserves_fixture_discovery_identity():
    fixture = {
        "fixtureId": "f1",
        "sportId": 12,
        "tournamentId": 44,
        "participant1Id": 101,
        "participant1Name": "Player One",
        "participant2Id": 202,
        "participant2Name": "Player Two",
        "startTime": "2026-09-21T13:00:00Z",
        "externalProviders": {"betradarId": 98765},
        "hasOdds": True,
    }
    # Tournament-board rows are allowed to be price-centric and omit names,
    # sport, start time, and external provider links.
    board = {
        "fixtureId": "f1",
        "tournamentId": 44,
        "bookmakerOdds": {"pinnacle+30": {"markets": {}}},
    }
    rows = oddspapi.merge_oddspapi_fixture_odds([fixture], [board])
    assert len(rows) == 1
    merged = rows[0]
    assert merged["participant1Name"] == "Player One"
    assert merged["participant2Name"] == "Player Two"
    assert merged["sportId"] == 12
    assert merged["startTime"] == "2026-09-21T13:00:00Z"
    assert merged["externalProviders"]["betradarId"] == 98765
    assert "bookmakerOdds" in merged


def test_merge_drops_board_rows_outside_discovered_fixture_scope():
    rows = oddspapi.merge_oddspapi_fixture_odds(
        [{"fixtureId": "f1"}],
        [{"fixtureId": "f2", "bookmakerOdds": {}}],
    )
    assert rows == []


def test_independent_fixture_discovery_does_not_filter_unpriced_matches(monkeypatch):
    seen = {}
    def fake_get(url, params, timeout):
        seen.update(params)
        return _Response(200, [{"fixtureId":"f1","hasOdds":False},
                               {"fixtureId":"f2","hasOdds":True}])
    monkeypatch.setattr(oddspapi.requests, "get", fake_get)
    _, rows = oddspapi.fetch_oddspapi_tennis_fixtures(
        "test-key", from_at=datetime(2026,9,21,tzinfo=UTC),
        to_at=datetime(2026,9,24,tzinfo=UTC), require_odds=False,
    )
    assert len(rows) == 2
    assert "hasOdds" not in seen
    assert "bookmakers" not in seen
    assert seen["sportId"] == 12
    assert seen["statusId"] == 0


def test_identity_discovery_does_not_require_existing_odds(monkeypatch):
    seen = {}
    fixture = {"fixtureId":"unpriced-fixture","hasOdds":False}
    def fake_get(url, params, timeout):
        seen.update(url=url, params=params)
        return _Response(200,[fixture])
    monkeypatch.setattr(oddspapi.requests,"get",fake_get)
    received, rows = oddspapi.fetch_oddspapi_tennis_fixtures(
        "synthetic-key",from_at=datetime(2026,12,7,tzinfo=UTC),
        to_at=datetime(2026,12,8,tzinfo=UTC),bookmakers=None)
    assert rows == [fixture]
    assert seen["params"]["sportId"] == 12 and seen["params"]["statusId"] == 0
    assert "hasOdds" not in seen["params"] and "bookmakers" not in seen["params"]


@pytest.mark.parametrize("payload,expected_success", [([], True), (ValueError("bad JSON"), False)])
def test_http_200_ledger_outcome_includes_decode_status(monkeypatch, payload, expected_success):
    class Ledger:
        def __init__(self):
            self.reservations = []
            self.outcomes = []
        def reserve(self, **kwargs):
            self.reservations.append(kwargs)
            return 77
        def record(self, ledger_id, **kwargs):
            self.outcomes.append((ledger_id, kwargs))
    ledger = Ledger()
    monkeypatch.setattr(oddspapi.requests, "get", lambda *a, **k: _Response(200, payload))
    kwargs = dict(params={}, timeout=1, label="synthetic-fixtures", ledger=ledger)
    if expected_success:
        assert oddspapi._get_json("https://example.invalid", **kwargs) == []
    else:
        with pytest.raises(TransportError) as exc:
            oddspapi._get_json("https://example.invalid", **kwargs)
        assert exc.value.kind == "PARSE"
    assert len(ledger.reservations) == len(ledger.outcomes) == 1
    expected = dict(success=expected_success, http_status=200, retry_sequence=0)
    if not expected_success:
        expected["error_kind"] = "PARSE"
    assert ledger.outcomes == [(77, expected)]


@pytest.mark.parametrize("payload,accepted", [([{"fixtureId":"f1"}],True),
    ([{"fixtureId":"f1"},42],False), ({"unexpected":[]},False)])


def test_attempt_trace_precedes_parsing_and_does_not_retain_payload(monkeypatch,payload,accepted):
    from sports_edge_tennis.live.oddspapi_ledger import OddspapiLedgerBinding, OddspapiLedgerConfig
    from sports_edge_tennis.live import oddspapi_ledger
    trace=[]
    monkeypatch.setattr(oddspapi_ledger,"reserve_attempt",lambda *a,**k:7)
    outcomes=[]
    monkeypatch.setattr(oddspapi_ledger,"record_outcome",lambda *a,**k:outcomes.append(k))
    binding=OddspapiLedgerBinding(conn=None,config=OddspapiLedgerConfig(),
        request_purpose="QUALIFICATION",classification="PRODUCTION",
        correlation_id="synthetic-cycle",trace_sink=trace.append)
    now=datetime(2026,12,8,14,0,tzinfo=UTC)
    class Response(_Response):
        def json(self):
            assert [e["stage"] for e in trace]==["REQUEST_START","HTTP_RECEIPT"]
            return super().json()
    def get(*a,**k):
        assert [e["stage"] for e in trace]==["REQUEST_START"]
        return Response(200,payload)
    monkeypatch.setattr(oddspapi.requests,"get",get)
    call=lambda:oddspapi.fetch_oddspapi_tennis_odds_by_tournaments(
        "synthetic-key-not-in-evidence",tournament_ids=[12,34],bookmaker="1xbet",
        clock=lambda:now,ledger=binding)
    if accepted:
        received,rows=call()
        assert received==now and len(rows)==1
    else:
        with pytest.raises(TransportError,match="valid fixture JSON"):
            call()
    assert len(outcomes)==1 and outcomes[0]["success"] is accepted
    assert [e["stage"] for e in trace]==["REQUEST_START","HTTP_RECEIPT",
        "PARSE_ACCEPTED" if accepted else "PARSE_REJECTED"]
    assert trace[0]["scope"]=={"tournamentIds":"12,34","bookmaker":"1xbet"}
    assert all(e["ledger_id"]==7 and e["correlation_id"]=="synthetic-cycle" for e in trace)
    assert trace[1]["at"]==now.isoformat()
    assert "synthetic-key-not-in-evidence" not in str(trace) and "fixtureId" not in str(trace)


def test_rate_limited_code_honors_retry_ms_within_cap(monkeypatch):
    slept = []
    attempts = {"n": 0}

    class _R:
        def __init__(self, status, payload):
            self.status_code = status
            self._payload = payload
            self.headers = {}

        def json(self):
            return self._payload

    def fake_get(url, params, timeout):
        attempts["n"] += 1
        if attempts["n"] == 1:
            return _R(429, {"error": {"code": "RATE_LIMITED", "retryMs": 2500,
                                      "message": "rate limited"}})
        return _R(200, [{"fixtureId": "f1"}])

    monkeypatch.setattr(oddspapi.requests, "get", fake_get)
    monkeypatch.setattr(oddspapi.time, "sleep", lambda seconds: slept.append(seconds))
    _received, rows = oddspapi.fetch_oddspapi_tennis_fixtures(
        "k", from_at=datetime(2026, 9, 21, tzinfo=UTC),
        to_at=datetime(2026, 9, 22, tzinfo=UTC),
    )
    assert attempts["n"] == 2
    assert rows == [{"fixtureId": "f1"}]
    assert slept == [2.5]


def test_request_limit_exceeded_stops_immediately_without_retry_or_sleep(monkeypatch):
    class _R:
        def __init__(self, status, payload):
            self.status_code = status
            self._payload = payload
            self.headers = {}

        def json(self):
            return self._payload

    calls = []
    slept = []

    def fake_get(url, params, timeout):
        calls.append(1)
        return _R(429, {"error": {"code": "REQUEST_LIMIT_EXCEEDED",
                                  "retryMs": 1000,
                                  "message": "request limit exceeded"}})

    class Ledger:
        def __init__(self):
            self.outcomes = []

        def reserve(self, **kwargs):
            return 9

        def record(self, ledger_id, **kwargs):
            self.outcomes.append((ledger_id, kwargs))

    ledger = Ledger()
    monkeypatch.setattr(oddspapi.requests, "get", fake_get)
    monkeypatch.setattr(oddspapi.time, "sleep", lambda seconds: slept.append(seconds))
    with pytest.raises(TransportError) as exc:
        oddspapi.fetch_oddspapi_tennis_fixtures(
            "k", from_at=datetime(2026, 9, 21, tzinfo=UTC),
            to_at=datetime(2026, 9, 22, tzinfo=UTC), ledger=ledger,
        )
    assert exc.value.kind == "REQUEST_LIMIT_EXCEEDED"
    assert exc.value.category == "REQUEST_LIMIT_EXCEEDED"
    assert len(calls) == 1 and slept == []
    assert ledger.outcomes == [(9, {
        "success": False, "http_status": 429,
        "error_kind": "REQUEST_LIMIT_EXCEEDED", "retry_sequence": 0,
    })]
