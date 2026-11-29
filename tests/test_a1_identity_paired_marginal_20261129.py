"""Recalculate paired outcomes and exact marginal membership from immutable exports."""
import csv
import json
from datetime import datetime
from pathlib import Path
import pytest

ROOT=Path(__file__).resolve().parents[1]/"docs/research/evidence"

def test_identity_paired_and_marginal_actual_export():
    with (ROOT/"a1_selective_population_20261126.csv").open(newline="") as f:
        rows=list(csv.DictReader(f))
    expected=json.loads((ROOT/"a1_identity_paired_marginal_20261129.json").read_text())
    parse=datetime.fromisoformat
    for k,rs in {"all":rows,
                 "prestart":[r for r in rows if parse(r["as_of"])<parse(r["match_start_at"])],
                 "prestart_created":[r for r in rows if parse(r["as_of"])<parse(r["match_start_at"]) and parse(r["prediction_created_at"])<parse(r["match_start_at"])]}.items():
        p=expected["groups"][k]["paired"]
        assert sum(r["correct_original"]=="0" and r["correct_corrected"]=="1" for r in rs)==p["loss_to_win"]
        assert sum(r["correct_original"]=="1" and r["correct_corrected"]=="0" for r in rs)==p["win_to_loss"]
        for arm in ("original","corrected"):
            assert sum(int(r["correct_"+arm]) for r in rs)==p[arm]["wins"]
            assert sum((float(r["p1_"+arm])-int(r["y"]))**2 for r in rs)/len(rs)==pytest.approx(p[arm]["brier"])
        for percent in (35,40,45,50):
            n=len(rs)*percent//100
            result=expected["groups"][k]["coverage"][str(percent)]
            for ranking in ("original","corrected"):
                selected=sorted(rs,key=lambda r:(-float(r["confidence_"+ranking]),int(r["prediction_id"]),int(r["match_id"])))[:n]
                for pred in ("original","corrected"):
                    assert sum(int(r["correct_"+pred]) for r in selected)==result[ranking+"_rank_"+pred+"_prediction"]
    nov=[r for r in rows if "2026-11-01"<=r["date"]<="2026-11-25"]
    sets=[{r["match_id"] for r in nov if float(r["confidence_corrected"])>=t-1e-12} for t in (.683286,.668060,.648708)]
    assert sets[0]<sets[1]<sets[2]
    marginal=[r for r in nov if r["match_id"] in sets[2]-sets[0]]
    assert len(marginal)==101
    assert sum(int(r["correct_corrected"]) for r in marginal)==59
    assert expected["can_promote"] is False
