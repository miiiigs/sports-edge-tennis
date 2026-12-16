from pathlib import Path
import pytest
from sports_edge_tennis.validation.selective_cutoff_reaudit import frozen_rows, score

def test_frozen_selective_population_exact_legacy_counts():
    path=Path(__file__).resolve().parents[1]/"docs/research/evidence/a1_selective_population_20261126.csv"
    rows=frozen_rows(path)
    assert len(rows)==1593
    survivors=[r for r in rows if float(r["market_age_hours"])>=0]
    assert len(survivors)==501
    assert [score(rows,k)["wins"] for k in ("p1_original","p1_corrected","market_p1")]==[995,1074,1130]
    assert [score(survivors,k)["wins"] for k in ("p1_original","p1_corrected","market_p1")]==[300,327,347]

def test_modified_population_fails_closed(tmp_path):
    p=tmp_path/"changed.csv";p.write_text("prediction_id,match_id\n1,2\n")
    with pytest.raises(ValueError,match="hash mismatch"):frozen_rows(p)
