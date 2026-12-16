"""Synthetic checks for the private original-time replay report; no production data."""
from datetime import UTC, datetime
from decimal import Decimal as D
import importlib.util
from pathlib import Path
from types import SimpleNamespace

def load_replay():
    path=Path(__file__).resolve().parents[1]/"ops/validation/brian_dec02_decision_replay_20261201.py"
    spec=importlib.util.spec_from_file_location("dec02_replay_contract",path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

def test_frozen_register_and_first_case():
    replay=load_replay()
    assert len(replay.FROZEN)==len(replay.EXPECTED)==15
    assert set(replay.FROZEN)==set(replay.EXPECTED)
    assert replay.FROZEN[11923]==86477
    assert replay.EXPECTED[11923]==(131038,"BET")
    assert sum(status=="BET" for _,status in replay.EXPECTED.values())==7
    assert len({mid for mid,_ in replay.EXPECTED.values()})==7

def test_exact_linked_prices_do_not_use_other_fixture_quotes():
    replay=load_replay()
    t=datetime(2026,9,26,1,4,tzinfo=UTC)
    def quote(sid,price,book,side):
        return SimpleNamespace(odds_snapshot_id=sid,decimal_price=D(price),
            bookmaker_code=book,source_system="SHARP" if book=="PINNACLE" else "OFFERED",
            selection_type=side,source_observed_at=t,as_of=t)
    truth=SimpleNamespace(lineage=(("REFERENCE_PLAYER_1",1),("REFERENCE_PLAYER_2",2),("OFFERED_SELECTION",86477)))
    evidence=replay.linked_price_evidence(truth,[quote(1,"1.80","PINNACLE","PLAYER_1"),
        quote(2,"2.10","PINNACLE","PLAYER_2"),quote(86477,"1.90","BET365","PLAYER_1"),
        quote(99,"9.99","BET365","PLAYER_1")])
    assert evidence["REFERENCE_PLAYER_1"]["price"]==D("1.80")
    assert evidence["REFERENCE_PLAYER_2"]["price"]==D("2.10")
    assert evidence["OFFERED_SELECTION"]["price"]==D("1.90")
    assert evidence["OFFERED_SELECTION"]["snapshot_id"]==86477
    missing=replay.linked_price_evidence(truth,[])
    assert all(not row["available_by_cutoff"] and row["price"] is None for row in missing.values())
