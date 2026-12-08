from dataclasses import asdict, replace
from decimal import Decimal
from hashlib import sha256
import json

import pytest

from sports_edge_tennis.validation.agent2_original_a1_binding import OriginalA1, membership_digest
from sports_edge_tennis.validation.agent2_reviewed_experiment_cli import VERSION, evaluate_manifest, main
from test_dec03_research_evidence_readiness import inputs


def manifest():
    t, e = inputs()
    t = replace(t, original_a2_status="PREDICTED", original_a2_source_reference="private-ref")
    a1 = OriginalA1(999, 89, 10, 1, 2, t.cutoff, t.original_created_at,
                    Decimal(".6"), "model", "feature", "private-ref")
    return {"version": VERSION, "expected_fixture_ids": [999, 1000],
            "freeze_reference": "private-freeze", "targets": [asdict(t)],
            "original_a1": [asdict(a1)], "reviewed_inputs": [asdict(e)]}


def raw(doc):
    return json.dumps(doc, default=str).encode("utf-8")


def evaluate(doc):
    payload = raw(doc)
    return evaluate_manifest(payload, expected_sha256=sha256(payload).hexdigest(),
                             expected_membership_sha256=membership_digest([999, 1000]))


def test_cli_executes_existing_five_arms_and_only_emits_aggregates(tmp_path, capsys):
    doc = manifest()
    payload = raw(doc)
    path = tmp_path / "private.json"
    path.write_bytes(payload)
    assert main(["--manifest", str(path), "--sha256", sha256(payload).hexdigest(),
                 "--membership-sha256", membership_digest([999, 1000])]) == 0
    output = capsys.readouterr().out
    result = json.loads(output)
    assert result["eligible"] == 2 and result["paired_settled"] == 1
    assert len(result["arms"]) == 5
    assert result["exclusions"] == {"MISSING_FIXTURE_ROW": 1}
    assert result["original_a2_participation"]["predicted"] == 1
    assert "fixture_status" not in result["original_a2_participation"]
    assert "private-ref" not in output and "private-freeze" not in output
    assert not result["production_promotion"] and not result["source_rights_verified"]


def test_external_hashes_are_required():
    payload = raw(manifest())
    with pytest.raises(ValueError, match="manifest digest mismatch"):
        evaluate_manifest(payload, expected_sha256="0"*64,
                          expected_membership_sha256=membership_digest([999, 1000]))
    with pytest.raises(ValueError, match="fixture digest mismatch"):
        evaluate_manifest(payload, expected_sha256=sha256(payload).hexdigest(),
                          expected_membership_sha256=membership_digest([999]))


def test_missing_reviewed_evidence_does_not_substitute_control():
    doc = manifest()
    doc["reviewed_inputs"] = []
    result = evaluate(doc)
    assert result["paired_settled"] == 0
    assert result["exclusions"] == {"MISSING_REVIEWED_INPUT": 1, "MISSING_FIXTURE_ROW": 1}
    assert result["arms"]["A2_ADJUSTED"]["accuracy"] is None


@pytest.mark.parametrize("field", ["original_a1", "reviewed_inputs"])
def test_duplicate_manifest_records_are_rejected(field):
    doc = manifest()
    doc[field] *= 2
    with pytest.raises(ValueError, match="duplicate manifest record"):
        evaluate(doc)


def test_naive_clock_and_unknown_field_rejected():
    doc = manifest()
    doc["targets"][0]["cutoff"] = "2026-11-30T00:00:00"
    with pytest.raises(ValueError, match="timezone"):
        evaluate(doc)
    doc = manifest()
    doc["targets"][0]["invented_feature"] = 1
    with pytest.raises(ValueError, match="unknown manifest field"):
        evaluate(doc)


def test_duplicate_json_key_rejected_even_with_valid_hash():
    payload = b'{"version":"first","version":"second"}'
    with pytest.raises(ValueError, match="duplicate JSON key"):
        evaluate_manifest(payload, expected_sha256=sha256(payload).hexdigest(),
                          expected_membership_sha256=membership_digest([999]))
