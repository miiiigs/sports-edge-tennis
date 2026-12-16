"""Research-only stricter entrypoint for the existing five-arm A2 comparison.

An external frozen ID register and original A1 records are required. Supplied
digests/references establish consistency only, not independent attestation.
"""
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
import json

from sports_edge_tennis.agents.abstain_reasons import AGENT_2_ABSTAIN_REASON_CODES
from sports_edge_tennis.validation.agent2_reviewed_manifest_batch import assemble
from sports_edge_tennis.validation.agent2_paired_experiment import PairedFixture, evaluate

@dataclass(frozen=True)
class OriginalA1:
    match_id: int
    prediction_id: int
    prediction_run_id: int
    player_1_id: int
    player_2_id: int
    cutoff: datetime
    created_at: datetime
    p1: Decimal
    model_version: str
    feature_version: str
    source_reference: str

def membership_digest(ids):
    return sha256(json.dumps(sorted(ids),separators=(",",":")).encode()).hexdigest()

def binding_reason(target, a1):
    if a1 is None:
        return "MISSING_ORIGINAL_A1_RECORD"
    if type(a1.prediction_id) is not int or a1.prediction_id <= 0 or a1.prediction_id==target.prediction_id:
        return "INVALID_A1_PREDICTION_ID"
    if (a1.match_id,a1.prediction_run_id,a1.player_1_id,a1.player_2_id,a1.cutoff)!=(
        target.match_id,target.prediction_run_id,target.player_1_id,target.player_2_id,target.cutoff):
        return "A1_ORIGINAL_RUN_OR_ORIENTATION_MISMATCH"
    if any(x.utcoffset() is None for x in (a1.cutoff,a1.created_at,target.match_start)) or not a1.cutoff<=a1.created_at<target.match_start:
        return "A1_ORIGINAL_TIMING_UNVERIFIED"
    if not all(isinstance(s,str) and s.strip() for s in (a1.model_version,a1.feature_version,a1.source_reference)):
        return "A1_ORIGINAL_PROVENANCE_MISSING"
    if not isinstance(a1.p1,Decimal) or not a1.p1.is_finite() or not 0<a1.p1<1:
        return "A1_ORIGINAL_PROBABILITY_INVALID"
    if target.a1_p1 is None or Decimal(str(target.a1_p1))!=a1.p1:
        return "A1_ORIGINAL_PROBABILITY_MISMATCH"
    return None

def original_a2_disposition(target):
    """Classify asserted stored A2 status, not reconstructed model support.

    Legacy abstentions may lack a reason; never infer a reason from newer data.
    The source reference is an operator assertion, not independent attestation.
    """
    if target is None:
        return "UNKNOWN", "MISSING_FIXTURE_ROW"
    if not isinstance(target.original_a2_source_reference, str) or not target.original_a2_source_reference.strip():
        return "UNKNOWN", "MISSING_ORIGINAL_A2_REFERENCE"
    if any(type(i) is not int or i <= 0 for i in (target.prediction_id, target.prediction_run_id)):
        return "UNKNOWN", "INVALID_ORIGINAL_A2_RECORD_ID"
    return _classify_a2_status(target.original_a2_status, target.original_a2_p1,
                               target.original_a2_abstain_reason)


def _classify_a2_status(status, p, reason):
    if status == "PREDICTED":
        # A stored endpoint probability still counts as participation, even
        # though the five-arm scorer rejects endpoints for log loss.
        if not isinstance(p, Decimal) or not p.is_finite() or not 0 <= p <= 1 or reason is not None:
            return "UNKNOWN", "INCONSISTENT_ORIGINAL_A2_PREDICTION"
        return "PREDICTED", None
    if status == "ABSTAINED":
        if p is not None:
            return "UNKNOWN", "INCONSISTENT_ORIGINAL_A2_ABSTENTION"
        if reason is None:
            return "ABSTAINED", "UNKNOWN_LEGACY_ABSTENTION_REASON"
        if not isinstance(reason, str) or reason not in AGENT_2_ABSTAIN_REASON_CODES:
            return "UNKNOWN", "INVALID_ORIGINAL_A2_ABSTENTION_REASON"
        return "ABSTAINED", reason
    return "UNKNOWN", "MISSING_OR_INVALID_ORIGINAL_A2_STATUS"


def _participation(target_by_match, expected):
    counts = Counter()
    abstain_reasons = Counter()
    unknown_reasons = Counter()
    fixture_status = {}
    for mid in expected:
        status, reason = original_a2_disposition(target_by_match.get(mid))
        counts[status] += 1
        target = target_by_match.get(mid)
        fixture_status[str(mid)] = {"status": status, "reason": reason,
                                    "prediction_id": target.prediction_id if target else None,
                                    "prediction_run_id": target.prediction_run_id if target else None}
        if status == "ABSTAINED":
            abstain_reasons[reason] += 1
        elif status == "UNKNOWN":
            unknown_reasons[reason] += 1
    return {"eligible": len(expected), "predicted": counts["PREDICTED"],
            "abstained": counts["ABSTAINED"], "unknown": counts["UNKNOWN"],
            "asserted_status_complete": counts["UNKNOWN"] == 0,
            "abstention_reasons": dict(abstain_reasons),
            "unknown_reasons": dict(unknown_reasons), "fixture_status": fixture_status,
            "independent_original_status_verified": False}


def run_bound(targets, reviewed_by_prediction_id, original_a1_by_match, *,
              expected_fixture_ids, expected_membership_sha256, freeze_reference):
    expected=tuple(expected_fixture_ids)
    if not expected or any(type(i) is not int or i<=0 for i in expected) or len(set(expected))!=len(expected):
        raise ValueError("invalid frozen fixture membership")
    if membership_digest(expected)!=expected_membership_sha256:
        raise ValueError("frozen fixture digest mismatch")
    if not isinstance(freeze_reference,str) or not freeze_reference.strip():
        raise ValueError("external freeze reference required")
    targets=list(targets)
    mids=[t.match_id for t in targets]
    ids=[t.prediction_id for t in targets]
    if len(set(mids))!=len(mids) or len(set(ids))!=len(ids) or set(mids)-set(expected):
        raise ValueError("duplicate or unregistered target")
    if set(reviewed_by_prediction_id)-set(ids) or set(original_a1_by_match)-set(expected):
        raise ValueError("unregistered evidence")
    a1_ids=[a.prediction_id for a in original_a1_by_match.values()]
    if len(set(a1_ids))!=len(a1_ids) or set(a1_ids)&set(ids):
        raise ValueError("ambiguous original A1 prediction IDs")
    participation = _participation({t.match_id: t for t in targets}, expected)
    rows=[]
    for t in targets:
        status, status_reason = original_a2_disposition(t)
        if status == "UNKNOWN":
            reason = status_reason
        elif status == "ABSTAINED":
            reason = "ORIGINAL_A2_ABSTAINED"
        else:
            reason = binding_reason(t,original_a1_by_match.get(t.match_id))
        if reason:
            rows.append(PairedFixture(t.match_id,t.tour,t.surface,t.winner_side,None,None,None,
                                      "UNVERIFIED",reason,t.uncertainty_block))
        else:
            rows.append(assemble(t,reviewed_by_prediction_id.get(t.prediction_id)))
    result=evaluate(rows,expected_fixture_ids=expected)
    result.update(original_a2_participation=participation,
                  frozen_membership_sha256=expected_membership_sha256,
                  freeze_reference=freeze_reference, external_freeze_verified=False,
                  original_a1_references_verified=False, production_promotion=False)
    return result


def load_original_a2_records(conn, anchors):
    """Read exact same-run A2 rows for frozen A1 anchors; never choose a reissue.

    Anchors are (A1 prediction ID, match ID, run ID, as_of, created_at) tuples
    extracted from the hash-verified archive by the operator. The caller must
    use a read-only transaction. This census is not feature/rights/receipt proof.
    Raw stored probability and selection side are preserved, not reoriented.
    """
    anchors = list(anchors)
    if not anchors:
        raise ValueError("empty original A1 anchor register")
    for anchor in anchors:
        if (len(anchor) != 5 or any(type(i) is not int or i <= 0 for i in anchor[:3])
                or any(not isinstance(x, datetime) or x.utcoffset() is None for x in anchor[3:])
                or anchor[3] > anchor[4]):
            raise ValueError("invalid original A1 anchor")
    if any(len({a[i] for a in anchors}) != len(anchors) for i in (0, 1)):
        raise ValueError("duplicate original A1 prediction or fixture")
    if conn.execute("SHOW transaction_read_only").fetchone()[0] != "on":
        raise ValueError("original A2 extraction requires a read-only transaction")
    rows = conn.execute(
        """
        WITH anchors AS (
            SELECT * FROM unnest(%s::bigint[], %s::bigint[], %s::bigint[],
                                 %s::timestamptz[], %s::timestamptz[])
            AS f(a1_id, match_id, run_id, cutoff, a1_created_at)
        )
        SELECT f.match_id, f.a1_id, f.run_id, a1.prediction_id,
               a2.prediction_id, a2.prediction_status::text, a2.selection_side,
               a2.win_probability, a2.probability_representation,
               a2.abstain_reason_code, a2.as_of, a2.created_at,
               a2.model_version, a2.feature_version, a2.prediction_locked_at,
               a2.agent_config_version_id
        FROM anchors f
        LEFT JOIN public.predictions a1 ON a1.prediction_id = f.a1_id
            AND a1.match_id = f.match_id AND a1.prediction_run_id = f.run_id
            AND a1.as_of = f.cutoff AND a1.created_at = f.a1_created_at
            AND a1.agent_code = 'AGENT_1_SURFACE_ELO'
        LEFT JOIN public.predictions a2 ON a2.match_id = a1.match_id
            AND a2.prediction_run_id = a1.prediction_run_id
            AND a2.agent_code = 'AGENT_2_HIERARCHICAL_MARKOV'
        ORDER BY f.match_id
        """,
        tuple(list(column) for column in zip(*anchors)),
    ).fetchall()
    by_match = {a[1]: a for a in anchors}
    if (len(rows) != len(anchors) or {r[0] for r in rows} != set(by_match)):
        raise ValueError("original A2 join did not preserve frozen membership")
    counts = Counter()
    abstentions = Counter()
    unknowns = Counter()
    records = []
    for row in rows:
        (mid, a1_id, run_id, matched_a1, a2_id, status, side, probability,
         representation, reason, cutoff, created, model, feature, locked, config_id) = row
        if matched_a1 is None:
            disposition, failure = "UNKNOWN", "ORIGINAL_A1_ANCHOR_NOT_FOUND"
        elif a2_id is None:
            disposition, failure = "UNKNOWN", "ORIGINAL_A2_ROW_NOT_FOUND"
        elif cutoff != by_match[mid][3]:
            disposition, failure = "UNKNOWN", "ORIGINAL_A2_CUTOFF_MISMATCH"
        elif (status == "PREDICTED" and side not in (1, 2)) or (status == "ABSTAINED" and side is not None):
            disposition, failure = "UNKNOWN", "INCONSISTENT_ORIGINAL_A2_SELECTION"
        else:
            disposition, failure = _classify_a2_status(status, probability, reason)
        counts[disposition] += 1
        if disposition == "UNKNOWN":
            unknowns[failure] += 1
        elif disposition == "ABSTAINED":
            abstentions[failure] += 1
        records.append({"match_id": mid, "a1_prediction_id": a1_id,
                        "prediction_run_id": run_id, "a2_prediction_id": a2_id,
                        "status": disposition, "reason": failure, "stored_status": status,
                        "stored_selection_side": side, "stored_win_probability": probability,
                        "probability_representation": representation,
                        "stored_abstain_reason": reason, "as_of": cutoff,
                        "created_at": created, "prediction_locked_at": locked,
                        "model_version": model, "feature_version": feature,
                        "agent_config_version_id": config_id})
    return {"eligible": len(anchors), "predicted": counts["PREDICTED"],
            "abstained": counts["ABSTAINED"], "unknown": counts["UNKNOWN"],
            "abstention_reasons": dict(abstentions), "unknown_reasons": dict(unknowns),
            "frozen_membership_sha256": membership_digest(by_match),
            "records": records, "independent_original_status_verified": False,
            "production_promotion": False}


# Pinned historical A1 archive: census only, not an independently certified A2
# experiment register or original feature snapshot.
FROZEN_A1_ARCHIVE_SHA256 = "0b662ad741b6555f4f0a8aa34c248c3ab013f71dd5ef8783df66478cb5fe0d34"
FROZEN_A1_ARCHIVE_PATH = "docs/research/evidence/a1_selective_population_20261126.csv"


def load_frozen_a1_anchors(path):
    """Load the exact retained 3,223-row historical A1 archive, without a DB."""
    import csv
    import io
    from pathlib import Path

    raw = Path(path).read_bytes()
    if sha256(raw).hexdigest() != FROZEN_A1_ARCHIVE_SHA256:
        raise ValueError("frozen A1 archive digest mismatch")
    anchors = [
        (int(r["prediction_id"]), int(r["match_id"]), int(r["prediction_run_id"]),
         datetime.fromisoformat(r["as_of"]), datetime.fromisoformat(r["prediction_created_at"]))
        for r in csv.DictReader(io.StringIO(raw.decode("utf-8"), newline=""))
    ]
    if len(anchors) != 3223 or any(len({a[i] for a in anchors}) != 3223 for i in (0, 1)):
        raise ValueError("frozen A1 archive membership mismatch")
    if any(any(i <= 0 for i in a[:3]) or a[3].utcoffset() is None
           or a[4].utcoffset() is None or a[3] > a[4] for a in anchors):
        raise ValueError("invalid frozen A1 archive anchors")
    return anchors


def require_census_login(conn):
    """Necessary dedicated-login checks, not a full grant/role audit.

    An owner DSN inside a read-only transaction is not a restricted login.
    Reject elevated or substituted logins and write privileges on the
    evidence relation before the CLI reads any prediction rows.
    """
    row = conn.execute("""
        SELECT current_user = session_user, r.rolcanlogin,
               NOT (r.rolsuper OR r.rolbypassrls OR r.rolcreaterole
                    OR r.rolcreatedb OR r.rolreplication),
               NOT has_schema_privilege(current_user,'public','CREATE'),
               NOT has_database_privilege(current_user,current_database(),'CREATE'),
               has_table_privilege(current_user,'public.predictions','SELECT'),
               NOT has_table_privilege(current_user,'public.predictions',
                   'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER'),
               NOT has_any_column_privilege(current_user,'public.predictions',
                   'INSERT,UPDATE,REFERENCES')
        FROM pg_roles r WHERE r.rolname = session_user
    """).fetchone()
    if row is None or not all(row):
        raise ValueError("dedicated restricted census login required")
    return True


def main(argv=None):
    """Offline preflight by default; explicit local read-only execution only."""
    import argparse
    import os
    from pathlib import Path

    parser = argparse.ArgumentParser(description="Frozen historical A2 participation census (not a model experiment)")
    parser.add_argument("--archive", type=Path, default=Path(FROZEN_A1_ARCHIVE_PATH))
    parser.add_argument("--execute-read-only", action="store_true")
    parser.add_argument("--private-output", type=Path,
                        help="Optional new file in an access-controlled local directory; never upload row-level records")
    args = parser.parse_args(argv)
    if args.private_output and not args.execute_read_only:
        parser.error("--private-output requires --execute-read-only")
    try:
        anchors = load_frozen_a1_anchors(args.archive)
    except (OSError, ValueError, KeyError, TypeError):
        parser.error("frozen archive preflight failed")
    meta = {"archive_sha256": FROZEN_A1_ARCHIVE_SHA256, "eligible": len(anchors),
            "frozen_membership_sha256": membership_digest(a[1] for a in anchors),
            "independent_original_status_verified": False, "feature_visibility_verified": False,
            "source_rights_verified": False, "production_promotion": False}
    if not args.execute_read_only:
        print(json.dumps({**meta, "mode": "OFFLINE_PREFLIGHT", "database_accessed": False}, sort_keys=True))
        return 0
    dsn = os.environ.get("BRAZZY_A2_READONLY_DSN")
    if not dsn:
        parser.error("set the authorized BRAZZY_A2_READONLY_DSN securely in the local environment")
    if args.private_output and args.private_output.exists():
        parser.error("private output already exists")
    import psycopg

    try:
        with psycopg.connect(dsn, connect_timeout=10, autocommit=False) as conn:
            try:
                conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                conn.execute("SET LOCAL statement_timeout = '60s'")
                conn.execute("SET LOCAL lock_timeout = '5s'")
                require_census_login(conn)
                result = load_original_a2_records(conn, anchors)
            finally:
                conn.rollback()
    except (psycopg.Error, ValueError):
        # Avoid printing connection strings or private database diagnostics.
        parser.error("read-only extraction failed; inspect locally without exposing credentials")
    records = result.pop("records")
    result = {**meta, **result, "mode": "STORED_PARTICIPATION_CENSUS", "database_accessed": True,
              "database_writes": False, "restricted_census_login_sentinels_passed": True,
              "full_login_privilege_equivalence_verified": False}
    if args.private_output:
        try:
            # Exclusive creation; the operator must choose a private local directory.
            fd = os.open(args.private_output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as output:
                json.dump({**result, "records": records}, output, default=str, sort_keys=True)
                output.write("\n")
        except OSError:
            parser.error("could not create private output file")
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
