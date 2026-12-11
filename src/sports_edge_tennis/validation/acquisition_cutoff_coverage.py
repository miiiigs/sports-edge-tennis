"""Offline two-cutoff coverage arithmetic over an authorised independent roster.

This consumes reviewed classifications, not raw prices. It cannot certify that
review references, receipt timing, source completeness or market rights are
genuine. Unknown is never interpreted as a confirmed miss.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime
from hashlib import sha256
from pathlib import Path
import argparse
import json

from sports_edge_tennis.validation.licensed_fixture_census import load_authorised_csv

STATES = ("YES", "NO", "UNKNOWN")
TOURS = ("ATP_MAIN", "CHALLENGER")
CUTOFFS = ("first_forecast", "manager_decision")


def _clock(value):
    try:
        dt = datetime.fromisoformat(value)
        return dt if dt.utcoffset() is not None else None
    except (TypeError, ValueError):
        return None


def _ref(value):
    return isinstance(value, str) and bool(value.strip())


def _classify(record, allowed_books):
    if record is None:
        return "UNKNOWN", "REVIEW_MISSING"
    cutoff = _clock(record.get("cutoff"))
    if cutoff is None or not _ref(record.get("cutoff_reference")):
        return "UNKNOWN", "ORIGINAL_CLOCK_MISSING"
    start = _clock(record.get("actual_start"))
    if start is None or cutoff >= start or not _ref(record.get("start_reference")):
        return "UNKNOWN", "PREMATCH_CLOCK_UNVERIFIED"
    if record.get("reviewed") is not True or not _ref(record.get("review_reference")):
        return "UNKNOWN", "INDEPENDENT_REVIEW_MISSING"
    if not _ref(record.get("fixture_revision")):
        return "UNKNOWN", "FIXTURE_REVISION_MISSING"
    if record.get("state") == "YES":
        pair = record.get("pair")
        if not isinstance(pair, dict):
            return "UNKNOWN", "PAIR_EVIDENCE_MISSING"
        visible = _clock(pair.get("visible_at"))
        observed = _clock(pair.get("observed_at"))
        if (pair.get("bookmaker") not in allowed_books
                or pair.get("fixture_revision") != record["fixture_revision"]
                or not _ref(pair.get("receipt_reference"))
                or not _ref(pair.get("freshness_rule_reference"))
                or not all(pair.get(k) is True for k in
                           ("both_sides_same_snapshot", "ordered_identity_verified",
                            "active", "fresh", "commit_visibility_reviewed",
                            "authorised_market_reviewed"))
                or observed is None or visible is None or not observed <= visible < cutoff):
            return "UNKNOWN", "PAIR_PROVENANCE_INCOMPLETE"
        return "YES", "REVIEWED_PAIR"
    if record.get("state") == "NO":
        books = record.get("checked_books")
        if (not isinstance(books, list) or not all(_ref(b) for b in books)
                or len(books) != len(set(books)) or set(books) != allowed_books
                or record.get("exhaustive_absence_reviewed") is not True
                or not _ref(record.get("absence_reference"))
                or not _ref(record.get("freshness_rule_reference"))):
            return "UNKNOWN", "ABSENCE_NOT_EXHAUSTIVELY_REVIEWED"
        return "NO", "REVIEWED_NO_PAIR"
    return "UNKNOWN", "UNRESOLVED"


def summarize(refs, reviewed, *, approved_books, source_declares_complete_window):
    """Keep each main-draw singles fixture once, including missing decisions."""
    books = list(approved_books)
    if not books or not all(_ref(b) for b in books) or len(set(books)) != len(books):
        raise ValueError("unique approved exact bookmaker codes required")
    allowed = set(books)
    if type(source_declares_complete_window) is not bool:
        raise ValueError("source completeness assertion must be boolean")
    roster = {}
    qualifiers = 0
    seen = set()
    for fixture in refs:
        fixture.validate()
        fid = fixture.source_match_id
        if fid in seen:
            raise ValueError("duplicate source fixture")
        seen.add(fid)
        if fixture.draw_stage != "MAIN":
            qualifiers += 1
        else:
            roster[fid] = fixture
    if not isinstance(reviewed, list):
        raise ValueError("reviewed evidence must be a list")
    by_id = {}
    for row in reviewed:
        fid = row.get("source_fixture_id")
        if fid not in roster or fid in by_id:
            raise ValueError("duplicate or out-of-roster review")
        by_id[fid] = row
    matrices = {tour: {a: dict.fromkeys(STATES, 0) for a in STATES} for tour in TOURS}
    details = []
    for fid, fixture in sorted(roster.items()):
        row = by_id.get(fid, {})
        first = row.get(CUTOFFS[0])
        manager = row.get(CUTOFFS[1])
        a, ar = _classify(first, allowed)
        b, br = _classify(manager, allowed)
        if first and manager:
            fc = _clock(first.get("cutoff"))
            mc = _clock(manager.get("cutoff"))
            if fc is not None and mc is not None and mc < fc:
                a = b = "UNKNOWN"
                ar = br = "CUTOFF_ORDER_CONFLICT"
        matrices[fixture.tour_scope][a][b] += 1
        details.append({"source_fixture_id": fid, "tour": fixture.tour_scope,
                        "first_forecast": a, "first_reason": ar,
                        "manager_decision": b, "manager_reason": br})
    result = {}
    for tour, matrix in matrices.items():
        total = sum(sum(row.values()) for row in matrix.values())
        first = {a: sum(matrix[a].values()) for a in STATES}
        manager = {b: sum(matrix[a][b] for a in STATES) for b in STATES}
        result[tour] = {"eligible_in_export": total, "matrix": matrix,
                        "first_forecast": first, "manager_decision": manager,
                        "both": matrix["YES"]["YES"],
                        "first_only_confirmed": matrix["YES"]["NO"],
                        "manager_only_confirmed": matrix["NO"]["YES"],
                        "neither_confirmed": matrix["NO"]["NO"],
                        "first_bounds_conditional_on_export": (
                            [first["YES"]/total, (first["YES"]+first["UNKNOWN"])/total]
                            if total and source_declares_complete_window else None),
                        "manager_bounds_conditional_on_export": (
                            [manager["YES"]/total, (manager["YES"]+manager["UNKNOWN"])/total]
                            if total and source_declares_complete_window else None)}
    return {"tours": result, "qualifying_excluded": qualifiers,
            "eligible_in_export": len(roster), "details": details,
            "source_declares_complete_window": source_declares_complete_window,
            "review_references_are_operator_assertions": True,
            "official_coverage_verified": False, "provider_calls": 0}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("csv", "manifest", "reviews", "reviews-sha256", "books", "private-output"):
        p.add_argument("--"+name, required=True)
    args = p.parse_args(argv)
    try:
        manifest, refs = load_authorised_csv(Path(args.csv), Path(args.manifest))
        raw = Path(args.reviews).read_bytes()
        if sha256(raw).hexdigest() != args.reviews_sha256:
            raise ValueError("review digest mismatch")
        def unique(pairs):
            obj = dict(pairs)
            if len(obj) != len(pairs):
                raise ValueError("duplicate JSON key")
            return obj
        result = summarize(refs, json.loads(raw, object_pairs_hook=unique),
                           approved_books=args.books.split(","),
                           source_declares_complete_window=manifest.provider_declares_complete_window)
        result.update(roster_sha256=manifest.file_sha256, reviews_sha256=args.reviews_sha256,
                      approved_books=args.books.split(","))
        with Path(args.private_output).open("x", encoding="utf-8") as handle:
            json.dump(result, handle, sort_keys=True, allow_nan=False, indent=2)
        print(json.dumps({k: v for k,v in result.items() if k != "details"}, sort_keys=True))
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        p.error("coverage review failed; inspect private inputs locally")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
