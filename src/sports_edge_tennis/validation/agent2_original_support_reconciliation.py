"""Read-only December 10 support reconciliation from original archived records.

No reconstruction, database access or model promotion. A digest binds the supplied
roster bytes, not their independent provenance. Partial original membership stays
explicitly unlocated; missing labels never get allocated to match aggregate counts.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path

from sports_edge_tennis.validation.agent2_specialist_audit import locked_diagnostic_support

EXPECTED = {"MET_OLD_MINIMUM": 257, "OTHER": 209}
TOTAL = sum(EXPECTED.values())
GROUPS = (*EXPECTED, "UNKNOWN")
OUTCOMES = ("PASS", "FAIL", "UNKNOWN")
TOURS = ("ATP_MAIN", "CHALLENGER", "UNKNOWN")
IDENTITY = ("match_id", "prediction_id", "prediction_run_id", "player_1_id",
            "player_2_id", "model_version", "feature_version", "config_version", "cutoff",
            "fixture_revision", "input_digest")


def _positive_int(value):
    return type(value) is int and value > 0


def _ref(value):
    return isinstance(value, str) and bool(value.strip())


def _clock(value):
    try:
        dt = datetime.fromisoformat(value)
        return dt if dt.utcoffset() is not None else None
    except (TypeError, ValueError):
        return None


def _key(row):
    return tuple(row.get(k) for k in IDENTITY)


def _valid_identity(row):
    return (all(_positive_int(row.get(k)) for k in IDENTITY[:5])
            and row["player_1_id"] != row["player_2_id"]
            and all(_ref(row.get(k)) for k in IDENTITY[5:8])
            and _clock(row.get("cutoff")) is not None
            and _ref(row.get("fixture_revision"))
            and isinstance(row.get("input_digest"), str)
            and len(row["input_digest"]) == 64
            and all(c in "0123456789abcdef" for c in row["input_digest"]))


def reconcile(roster, diagnostics, rules, *, roster_reference):
    """Classify original support using the archived rule for each model/config.

    All references are assertions supplied by the restricted operator. Only
    explicitly bound original diagnostic counts are admitted; no current
    defaults, won-points proxies, or reconstructed histories substitute.
    """
    if not _ref(roster_reference):
        raise ValueError("original roster reference required")
    if not isinstance(roster, list) or not isinstance(diagnostics, list) or not isinstance(rules, list):
        raise ValueError("roster, diagnostics and rules must be lists")
    if len(roster) > TOTAL:
        raise ValueError("original roster exceeds 466")
    if any(not _positive_int(r.get("match_id")) for r in roster):
        raise ValueError("invalid original fixture ID")
    if len({r["match_id"] for r in roster}) != len(roster):
        raise ValueError("duplicate original fixture ID")
    prediction_ids = [r["prediction_id"] for r in roster if _positive_int(r.get("prediction_id"))]
    if len(set(prediction_ids)) != len(prediction_ids):
        raise ValueError("duplicate original prediction ID")
    registered = set(prediction_ids)
    by_prediction = {}
    for d in diagnostics:
        pid = d.get("prediction_id")
        if not _positive_int(pid) or pid not in registered or pid in by_prediction:
            raise ValueError("duplicate or unregistered diagnostic prediction")
        by_prediction[pid] = d
    by_rule = {}
    for rule in rules:
        key = (rule.get("model_version"), rule.get("config_version"))
        minima = tuple(rule.get(k) for k in ("matches", "service_points", "return_points"))
        if (not all(_ref(k) for k in key) or not _ref(rule.get("source_reference"))
                or not all(_positive_int(v) for v in minima) or key in by_rule):
            raise ValueError("invalid or duplicate archived support rule")
        by_rule[key] = (minima, rule["source_reference"])

    def matrix():
        return {g: dict.fromkeys(OUTCOMES, 0) for g in GROUPS}

    all_counts = matrix()
    by_tour = {t: matrix() for t in TOURS}
    rows = []
    old_counts = Counter()
    reasons = Counter()
    for anchor in sorted(roster, key=lambda r: r["match_id"]):
        group = anchor.get("old_label", "UNKNOWN")
        if group not in GROUPS:
            raise ValueError("invalid original label")
        old_counts[group] += 1
        tour = anchor.get("tour", "UNKNOWN")
        if tour not in TOURS:
            raise ValueError("invalid original tour")
        status, reason, counts = "UNKNOWN", None, locked_diagnostic_support(None)
        failed = []
        d = by_prediction.get(anchor.get("prediction_id"))
        rule = None
        if not _valid_identity(anchor) or not _ref(anchor.get("source_reference")):
            reason = "ORIGINAL_ANCHOR_INCOMPLETE"
        elif d is None:
            reason = "ORIGINAL_DIAGNOSTICS_MISSING"
        elif _key(d) != _key(anchor) or not _ref(d.get("source_reference")):
            reason = "ORIGINAL_DIAGNOSTIC_BINDING_MISMATCH"
        elif d.get("prediction_status") != "PREDICTED":
            reason = "ORIGINAL_A2_NOT_PREDICTED"
        elif d.get("evidence_checked") is not True or not _ref(d.get("review_reference")):
            reason = "ORIGINAL_INPUT_VISIBILITY_OR_DEDUP_UNREVIEWED"
        elif (lock := _clock(d.get("locked_at"))) is None or (start := _clock(d.get("actual_start"))) is None or not _clock(anchor["cutoff"]) <= lock < start:
            reason = "ORIGINAL_LOCK_OR_START_UNVERIFIED"
        elif (rule := by_rule.get((anchor["model_version"], anchor["config_version"]))) is None:
            reason = "ARCHIVED_SUPPORT_RULE_MISSING"
        else:
            counts = locked_diagnostic_support(d.get("payload"))
            if any(v is None for v in counts.values()):
                reason = "ORIGINAL_SUPPORT_COUNTS_INCOMPLETE"
            else:
                for i in (1, 2):
                    for name, minimum in zip(("matches", "service_points", "return_points"), rule[0]):
                        field = f"p{i}_{name}"
                        if counts[field] < minimum:
                            failed.append(field)
                status = "FAIL" if failed else "PASS"
                reason = "BELOW_ARCHIVED_MINIMUM" if failed else "MEETS_ARCHIVED_MINIMUM"
        all_counts[group][status] += 1
        by_tour[tour][group][status] += 1
        reasons[reason] += 1
        rows.append({**{k: anchor.get(k) for k in IDENTITY},
                     "original_source_reference": anchor.get("source_reference"),
                     "diagnostic_source_reference": d.get("source_reference") if d else None,
                     "diagnostic_review_reference": d.get("review_reference") if d else None,
                     "archived_rule_reference": rule[1] if rule else None,
                     "old_label": group, "tour": tour, "corrected": status, "reason": reason,
                     "counts": counts, "failed_fields": failed,
                     "old_strong": anchor.get("old_strong"),
                     "old_strong_disagreement": anchor.get("old_strong_disagreement")})
    if any(old_counts[g] > n for g, n in EXPECTED.items()):
        raise ValueError("original group exceeds archived aggregate")
    for row in rows:
        for name in ("old_strong", "old_strong_disagreement"):
            if row[name] is not None and type(row[name]) is not bool:
                raise ValueError("invalid original subset flag")
        if row["old_strong_disagreement"] is True and row["old_strong"] is not True:
            raise ValueError("strong disagreement must be within verified strong subset")
    strong = sum(r["old_strong"] is True for r in rows)
    disagreement = sum(r["old_strong_disagreement"] is True for r in rows)
    if strong > 82 or disagreement > 35:
        raise ValueError("original subset exceeds archived aggregate")
    return {"expected_total": TOTAL, "located": len(rows), "unlocated": TOTAL-len(rows),
            "expected_old_groups": EXPECTED, "old_group_unassigned": old_counts["UNKNOWN"],
            "matrix": all_counts, "by_tour": by_tour, "reason_counts": dict(reasons),
            "original_strong": {"located_true": strong, "expected": 82,
                                "unknown_flags": sum(r["old_strong"] is None for r in rows)},
            "original_strong_disagreement": {"located_true": disagreement, "expected": 35,
                                             "unknown_flags": sum(r["old_strong_disagreement"] is None for r in rows)},
            "examples": {
                "old_pass_now_fail": next((r["match_id"] for r in rows if r["old_label"] == "MET_OLD_MINIMUM" and r["corrected"] == "FAIL"), None),
                "old_other_now_pass": next((r["match_id"] for r in rows if r["old_label"] == "OTHER" and r["corrected"] == "PASS"), None)},
            "original_membership_counts_complete": len(rows) == TOTAL and all(old_counts[g] == n for g, n in EXPECTED.items()),
            "independent_provenance_verified": False, "production_promotion": False,
            "roster_reference": roster_reference, "rows": rows}


def _strict_json(raw):
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("duplicate JSON key")
        return result
    return json.loads(raw, object_pairs_hook=unique)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--roster", type=Path, required=True)
    parser.add_argument("--roster-sha256", required=True)
    parser.add_argument("--roster-reference", required=True)
    parser.add_argument("--diagnostics", type=Path, required=True)
    parser.add_argument("--rules", type=Path, required=True)
    parser.add_argument("--private-output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        raw = args.roster.read_bytes()
        if sha256(raw).hexdigest() != args.roster_sha256:
            raise ValueError("roster digest mismatch")
        diagnostic_raw = args.diagnostics.read_bytes()
        rule_raw = args.rules.read_bytes()
        result = reconcile(_strict_json(raw), _strict_json(diagnostic_raw),
                           _strict_json(rule_raw), roster_reference=args.roster_reference)
        result.update(roster_sha256=args.roster_sha256,
                      diagnostics_sha256=sha256(diagnostic_raw).hexdigest(),
                      rules_sha256=sha256(rule_raw).hexdigest())
        with args.private_output.open("x", encoding="utf-8") as out:
            json.dump(result, out, sort_keys=True, indent=2)
            out.write("\n")
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        parser.error("reconciliation failed; inspect private inputs locally")
    print(json.dumps({k: result[k] for k in ("expected_total", "located", "unlocated",
          "matrix", "original_membership_counts_complete", "independent_provenance_verified")}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
