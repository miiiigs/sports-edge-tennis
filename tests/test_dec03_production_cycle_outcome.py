"""Entry-point outcomes must distinguish skip, failure and return-zero."""
from types import SimpleNamespace

import pytest

from sports_edge_tennis.live import production_batch as pb


def _setup(monkeypatch, lock):
    monkeypatch.setattr(pb, "_db_dsn", lambda: "test-only")
    monkeypatch.setattr(pb.production_lock, "acquire_production_batch_lock", lambda dsn: lock)
    monkeypatch.setattr(pb.production_lock, "release_production_batch_lock", lambda lock: None)


def test_no_database_is_classified(monkeypatch, capsys):
    monkeypatch.setattr(pb, "_db_dsn", lambda: None)
    assert pb.main([]) == 2
    assert "status=FAILED stage=DATABASE_CONFIG exit=2" in capsys.readouterr().out


def test_lock_skip_does_not_execute_batch(monkeypatch, capsys):
    _setup(monkeypatch, None)
    def forbidden(*args):
        pytest.fail("lock skip must not run production")
    monkeypatch.setattr(pb, "_run_batch", forbidden)
    assert pb.main([]) == 0
    assert "status=SKIPPED_LOCK exit=0" in capsys.readouterr().out


@pytest.mark.parametrize("code,expected", [(0, "RETURNED_ZERO"), (2, "FAILED")])
def test_cycle_return_is_not_mislabelled_as_forecast_success(monkeypatch, capsys, code, expected):
    _setup(monkeypatch, SimpleNamespace(environment="test", owner="test", reentrant=False))
    monkeypatch.setattr(pb, "_run_batch", lambda *args: code)
    assert pb.main([]) == code
    assert f"status={expected} exit={code}" in capsys.readouterr().out


def test_exception_is_classified_without_message_and_lock_released(monkeypatch, capsys):
    lock = SimpleNamespace(environment="test", owner="test", reentrant=False)
    _setup(monkeypatch, lock)
    released = []
    monkeypatch.setattr(pb.production_lock, "release_production_batch_lock", released.append)
    def fail(*args):
        raise RuntimeError("SECRET_PAYLOAD")
    monkeypatch.setattr(pb, "_run_batch", fail)
    with pytest.raises(RuntimeError):
        pb.main([])
    assert released == [lock]
    out = capsys.readouterr().out
    assert "status=EXCEPTION error_type=RuntimeError" in out
    assert "SECRET_PAYLOAD" not in out
