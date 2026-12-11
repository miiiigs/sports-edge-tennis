import json
from hashlib import sha256

import pytest

from sports_edge_tennis.validation.agent2_original_support_reconciliation import reconcile, main


def anchor(mid, label="OTHER", tour="CHALLENGER"):
    return dict(match_id=mid, prediction_id=mid+1000, prediction_run_id=42,
                player_1_id=1, player_2_id=2, model_version="archive-v1",
                feature_version="features-v1", config_version="config-v1",
                cutoff="2026-11-10T12:00:00+00:00", source_reference="synthetic-original",
                fixture_revision="revision-1", input_digest="a"*64,
                old_label=label, tour=tour)


def diagnostic(a, matches=5, serve=250, returns=250):
    return {**a, "evidence_checked": True, "review_reference": "synthetic-reviewed",
            "prediction_status": "PREDICTED",
            "locked_at": "2026-11-10T12:00:01+00:00",
            "actual_start": "2026-11-10T13:00:00+00:00", "payload": {
        f"player_{i}_{key}": value for i in (1, 2)
        for key, value in (("prior_usable_matches", matches),
                           ("overall_serve_points", serve),
                           ("overall_return_points", returns))}}


RULE = dict(model_version="archive-v1", config_version="config-v1",
            matches=5, service_points=250, return_points=250,
            source_reference="synthetic-archived-rule")


def run(roster, diagnostics, rules=(RULE,)):
    return reconcile(roster, diagnostics, list(rules), roster_reference="synthetic-roster")


def test_movements_and_both_players_and_unlocated():
    a, b, c, d = (anchor(1, "MET_OLD_MINIMUM"), anchor(2),
                  anchor(3, "UNKNOWN"), anchor(4, "OTHER", "ATP_MAIN"))
    bad = diagnostic(a)
    bad["payload"]["player_2_overall_return_points"] = 249
    r = run([a, b, c, d], [bad, diagnostic(b), diagnostic(c)])
    assert r["matrix"]["MET_OLD_MINIMUM"] == {"PASS": 0, "FAIL": 1, "UNKNOWN": 0}
    assert r["matrix"]["OTHER"] == {"PASS": 1, "FAIL": 0, "UNKNOWN": 1}
    assert r["matrix"]["UNKNOWN"]["PASS"] == 1
    assert r["by_tour"]["ATP_MAIN"]["OTHER"]["UNKNOWN"] == 1
    assert r["unlocated"] == 462 and r["old_group_unassigned"] == 1
    assert r["examples"] == {"old_pass_now_fail": 1, "old_other_now_pass": 2}
    assert r["rows"][0]["failed_fields"] == ["p2_return_points"]
    assert not r["original_membership_counts_complete"]
    assert not r["independent_provenance_verified"]


def test_missing_wrong_version_and_won_proxy_remain_unknown():
    a, b, c, d = [anchor(i) for i in range(1, 5)]
    wrong = diagnostic(a)
    wrong["cutoff"] = "2026-11-10T13:00:00+00:00"
    proxy = diagnostic(b)
    del proxy["payload"]["player_2_overall_return_points"]
    proxy["payload"]["player_2_return_points_won"] = 500
    c["config_version"] = "unregistered"
    r = run([a,b,c,d], [wrong, proxy, diagnostic(c), diagnostic(d)])
    assert r["reason_counts"] == {
        "ORIGINAL_DIAGNOSTIC_BINDING_MISMATCH": 1,
        "ORIGINAL_SUPPORT_COUNTS_INCOMPLETE": 1,
        "ARCHIVED_SUPPORT_RULE_MISSING": 1, "MEETS_ARCHIVED_MINIMUM": 1}
    assert r["matrix"]["OTHER"] == {"PASS": 1, "FAIL": 0, "UNKNOWN": 3}
    assert run([d], [diagnostic(d)], [])["matrix"]["OTHER"]["UNKNOWN"] == 1


def test_complete_466_counts_and_overlapping_subsets():
    roster = [anchor(i, "MET_OLD_MINIMUM" if i <= 257 else "OTHER")
              for i in range(1, 467)]
    for i, a in enumerate(roster):
        a.update(old_strong=i < 82, old_strong_disagreement=i < 35)
    r = run(roster, [diagnostic(a) for a in roster])
    assert r["located"] == 466 and r["unlocated"] == 0
    assert r["original_membership_counts_complete"]
    assert r["matrix"]["MET_OLD_MINIMUM"]["PASS"] == 257
    assert r["matrix"]["OTHER"]["PASS"] == 209
    assert r["original_strong"]["located_true"] == 82
    assert r["original_strong_disagreement"]["located_true"] == 35
    assert not r["production_promotion"]
    roster[-1]["old_label"] = "UNKNOWN"
    assert not run(roster, [])["original_membership_counts_complete"]


def test_reject_duplicate_unknown_diagnostic_and_inflated_groups():
    a = anchor(1)
    with pytest.raises(ValueError):
        run([a, a], [])
    with pytest.raises(ValueError):
        run([a], [diagnostic(a), diagnostic(a)])
    with pytest.raises(ValueError):
        run([a], [diagnostic(anchor(2))])
    with pytest.raises(ValueError):
        run([anchor(i) for i in range(1, 211)], [])


def test_cli_digest_and_nonoverwrite(tmp_path, capsys):
    a = anchor(1)
    files = [tmp_path / name for name in ("roster.json", "diagnostics.json", "rules.json")]
    for path, value in zip(files, ([a], [diagnostic(a)], [RULE])):
        path.write_text(json.dumps(value), encoding="utf-8")
    output = tmp_path / "private.json"
    args = ["--roster", str(files[0]), "--roster-sha256", sha256(files[0].read_bytes()).hexdigest(),
            "--roster-reference", "synthetic", "--diagnostics", str(files[1]),
            "--rules", str(files[2]), "--private-output", str(output)]
    assert main(args) == 0
    assert json.loads(output.read_text())["rows"][0]["corrected"] == "PASS"
    assert "rows" not in json.loads(capsys.readouterr().out)
    with pytest.raises(SystemExit):
        main(args)
    output.unlink()
    args[3] = "bad-digest"
    with pytest.raises(SystemExit):
        main(args)
    assert not output.exists()


def test_unreviewed_late_lock_and_input_digest_are_unknown():
    a, b, c = [anchor(i) for i in range(1, 4)]
    unreviewed = {**diagnostic(a), "evidence_checked": False}
    late = {**diagnostic(b), "locked_at": "2026-11-10T13:00:00+00:00"}
    wrong = {**diagnostic(c), "input_digest": "b"*64}
    r = run([a, b, c], [unreviewed, late, wrong])
    assert r["matrix"]["OTHER"]["UNKNOWN"] == 3
    assert r["reason_counts"] == {
        "ORIGINAL_INPUT_VISIBILITY_OR_DEDUP_UNREVIEWED": 1,
        "ORIGINAL_LOCK_OR_START_UNVERIFIED": 1,
        "ORIGINAL_DIAGNOSTIC_BINDING_MISMATCH": 1}


def test_original_abstention_cannot_count_as_paired_forecast():
    a = anchor(1)
    d = {**diagnostic(a), "prediction_status": "ABSTAINED"}
    r = run([a], [d])
    assert r["matrix"]["OTHER"]["UNKNOWN"] == 1
    assert r["rows"][0]["reason"] == "ORIGINAL_A2_NOT_PREDICTED"
    assert r["rows"][0]["input_digest"] == a["input_digest"]


def test_duplicate_json_keys_rejected():
    from sports_edge_tennis.validation.agent2_original_support_reconciliation import _strict_json
    with pytest.raises(ValueError, match="duplicate JSON key"):
        _strict_json(b'{"prediction_id": 1, "prediction_id": 2}')
