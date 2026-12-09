"""Read-only Dec9 frozen-source three-slot review. No supplier traffic or certification."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import UTC, datetime, timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import re

import psycopg
from psycopg.pq import TransactionStatus

from sports_edge_tennis.validation.licensed_fixture_census import load_authorised_csv
from sports_edge_tennis.validation.acquisition_book_evidence_reader import (
    BOOKS, MAX_KEYS, read_stored_rows,
)

VERSION = "DEC09_THREE_SLOT_STORED_REVIEW_V1"
STATES = {"COMPLETED", "FAILED", "MISSED", "UNKNOWN"}
MAX_FIXTURES = 300


def _utc(value):
    if not isinstance(value, str) or not value.endswith("Z"):
        raise ValueError("explicit UTC Z clock required")
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


def _unique_object(pairs):
    result = {}
    for k,v in pairs:
        if k in result:
            raise ValueError("duplicate manifest key")
        result[k] = v
    return result


def read_slots(path, expected_sha256):
    raw = Path(path).read_bytes()
    if sha256(raw).hexdigest() != expected_sha256:
        raise ValueError("slot manifest SHA256 mismatch")
    obj = json.loads(raw, object_pairs_hook=_unique_object)
    if set(obj) != {"version","source_csv_sha256","source_manifest_sha256","books","slots"} or obj["version"] != VERSION:
        raise ValueError("unsupported slot manifest")
    books = obj["books"]
    if not isinstance(books,list) or not books or not all(isinstance(b,str) and b in BOOKS for b in books) or len(set(books))!=len(books):
        raise ValueError("explicit unique supported exact feed keys required")
    slots = obj["slots"]
    if not isinstance(slots,list) or len(slots)!=3:
        raise ValueError("exactly three scheduled slots required")
    starts = []
    for s in slots:
        if set(s)!={"scheduled_at","state","cutoff","deployed_sha","execution_reference"} or s["state"] not in STATES:
            raise ValueError("invalid slot declaration")
        start = _utc(s["scheduled_at"])
        if start.minute or start.second or start.microsecond:
            raise ValueError("scheduled slot must be UTC hour boundary")
        starts.append(start)
        if s["state"] in {"COMPLETED","FAILED"}:
            if not isinstance(s["execution_reference"],str) or not s["execution_reference"].strip() or not isinstance(s["deployed_sha"],str) or not re.fullmatch(r"[0-9a-f]{40}",s["deployed_sha"]):
                raise ValueError("executed slot requires exact revision and evidence reference")
            cutoff = _utc(s["cutoff"])
            if not start <= cutoff < start+timedelta(hours=1):
                raise ValueError("cutoff outside scheduled slot")
        elif any(s[k] is not None for k in ("cutoff","deployed_sha","execution_reference")):
            raise ValueError("missing or unknown slot cannot invent execution evidence")
    if any(b-a!=timedelta(hours=1) for a,b in zip(starts,starts[1:])):
        raise ValueError("slots must be consecutive and ordered")
    return obj


MAPPING_SQL = """
SELECT k.fid, count(DISTINCT m.match_id)::int, min(m.match_id)
FROM unnest(%s::text[]) AS k(fid)
LEFT JOIN match_source_ids m ON m.source_match_id=k.fid
  AND m.source_system=%s AND m.created_at<=%s
GROUP BY k.fid ORDER BY k.fid
"""


def run_review(conn, *, csv_path, source_manifest_path, slots_path, expected_slots_sha256):
    slots = read_slots(slots_path, expected_slots_sha256)
    if sha256(Path(source_manifest_path).read_bytes()).hexdigest()!=slots["source_manifest_sha256"]:
        raise ValueError("source manifest SHA256 mismatch")
    manifest, refs = load_authorised_csv(Path(csv_path),Path(source_manifest_path))
    if manifest.file_sha256 != slots["source_csv_sha256"]:
        raise ValueError("slot roster SHA256 mismatch")
    # Keep every declared main-draw source ID, even unmapped or not known at
    # a particular slot. Qualifiers remain counted separately, never silently
    # promoted to main-draw fixtures.
    roster = sorted((r for r in refs if r.draw_stage=="MAIN"), key=lambda r:r.source_match_id)
    if not roster or len(roster)>MAX_FIXTURES:
        raise ValueError("bounded nonempty main-draw roster required")
    if not conn.autocommit or conn.info.transaction_status != TransactionStatus.IDLE:
        raise ValueError("dedicated idle autocommit connection required")
    books = sorted(slots["books"])
    result = []
    for s in slots["slots"]:
        mappings, stored = {}, {}
        cutoff = _utc(s["cutoff"]) if s["cutoff"] is not None else None
        if cutoff is not None:
            with conn.transaction():
                conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                conn.execute("SET LOCAL statement_timeout='15s'")
                if conn.execute("SHOW transaction_read_only").fetchone()[0]!="on":
                    raise RuntimeError("read-only transaction required")
                ids=[r.source_match_id for r in roster]
                rows=conn.execute(MAPPING_SQL,(ids,manifest.source_system,cutoff)).fetchall()
                if len(rows)!=len(ids) or {row[0] for row in rows}!=set(ids):
                    raise RuntimeError("source roster population mismatch")
                mappings={fid:(n,mid) for fid,n,mid in rows}
                # A shared canonical ID for distinct source fixtures is ambiguous,
                # not two successful mappings.
                counts=Counter(mid for n,mid in mappings.values() if n==1)
                keys=sorted({(mid,b) for n,mid in mappings.values()
                             if n==1 and counts[mid]==1 for b in books})
                for offset in range(0,len(keys),MAX_KEYS):
                    chunk=keys[offset:offset+MAX_KEYS]
                    # Include earlier stored observations up to cutoff; do not
                    # imply the current request produced them.
                    for row in read_stored_rows(conn,keys=chunk,
                            window_start=_utc(s["scheduled_at"])-timedelta(hours=1),cutoff=cutoff):
                        stored[row["match_id"],row["bookmaker"]]=row
        counts=Counter(mid for n,mid in mappings.values() if n==1)
        for fixture in roster:
            fid=fixture.source_match_id
            n,mid=mappings.get(fid,(None,None))
            identity="UNKNOWN" if n is None else "NO_EXACT_STORED_MAPPING" if n==0 else "AMBIGUOUS" if n!=1 or counts[mid]!=1 else "EXACT_ID_STORED"
            for book in books:
                evidence=stored.get((mid,book)) if identity=="EXACT_ID_STORED" else None
                # An exact source ID is not proof of ordered participants;
                # stored pairs are not proven usable at decision time.
                result.append({
                    "source_fixture_id":fid,"tour":fixture.tour_scope,"bookmaker":book,
                    "scheduled_slot":s["scheduled_at"],"slot_state":s["state"],
                    "cutoff":s["cutoff"],"deployed_sha":s["deployed_sha"],
                    "execution_reference":s["execution_reference"],
                    "source_scheduled_start":fixture.scheduled_start.isoformat(),
                    "source_first_published":fixture.first_published.isoformat() if fixture.first_published else None,
                    "canonical_match_id":mid if identity=="EXACT_ID_STORED" else None,
                    "stored_identity_state":identity,"stored_evidence":evidence,
                    "first_unresolved_stage":"SLOT_EXECUTION" if cutoff is None else "CANONICAL_IDENTITY" if identity!="EXACT_ID_STORED" else "ORDERED_IDENTITY_AND_EDITION",
                    "supplier_request_scope":"UNKNOWN","provider_generation":"UNKNOWN",
                    "original_forecast_and_decision_clocks":"UNKNOWN",
                    "actual_commit_visibility":"UNKNOWN","later_recovery":"UNKNOWN",
                    "market_available_verified":False,
                })
    if len(result)!=len(roster)*len(books)*3:
        raise RuntimeError("frozen row population mismatch")
    return {"version":VERSION,"source_csv_sha256":manifest.file_sha256,
            "slot_manifest_sha256":expected_slots_sha256,"main_draw_source_fixtures":len(roster),
            "qualifying_excluded":len(refs)-len(roster),"expected_rows":len(result),
            "source_declares_complete_window":manifest.provider_declares_complete_window,
            "rows":result,"read_only":True,"provider_calls":0,
            "independent_references_verified":False,"official_coverage_verified":False,
            "supplier_absence_verified":False,"execution_authorized":False,
            "limitations":"Stored evidence only; no request, ordering, original-cutoff availability or independent custody certification."}


REVIEW_TABLES = (
    "match_source_ids", "raw_odds_observations", "odds_snapshots",
    "provider_bookmaker_mappings",
)


def verify_research_login(conn):
    """No owner/SET ROLE fallback in the operator entrypoint."""
    if conn.execute("SELECT current_user, session_user").fetchone() != (
            "tennis_research", "tennis_research"):
        raise RuntimeError("dedicated restricted research login required")
    if conn.execute("SHOW transaction_read_only").fetchone()[0] != "on":
        raise RuntimeError("read-only session required")
    for table in REVIEW_TABLES:
        selected, writable = conn.execute(
            """SELECT has_table_privilege(current_user, %s, 'SELECT'),
                      has_table_privilege(current_user, %s,
                          'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')""",
            (f"public.{table}", f"public.{table}"),
        ).fetchone()
        if not selected or writable:
            raise RuntimeError(f"restricted acquisition permission check failed: {table}")


def write_private_report(path, report):
    """Never emit source fixture IDs, receipt rows or price data to stdout."""
    raw = (json.dumps(report, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")
    # Exclusive create: do not overwrite an earlier evidence artifact.
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
        out.write(raw)
    summary = {k: v for k, v in report.items() if k != "rows"}
    summary["report_sha256"] = sha256(raw).hexdigest()
    summary["first_unresolved_stage_counts"] = dict(Counter(
        r["first_unresolved_stage"] for r in report["rows"]))
    summary["stored_identity_state_counts"] = dict(Counter(
        r["stored_identity_state"] for r in report["rows"]))
    summary["private_rows_written"] = len(report["rows"])
    return summary


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    for arg in ("csv","source-manifest","slots","slots-sha256","private-output"):
        parser.add_argument("--"+arg,required=True)
    args=parser.parse_args(argv)
    if Path(args.private_output).exists():
        parser.error("private output must not already exist")
    # DSN from restricted environment only, never command-line credentials.
    dsn = os.environ.get("TENNIS_DATABASE_URL")
    if not dsn:
        parser.error("authorized restricted TENNIS_DATABASE_URL required")
    with psycopg.connect(dsn,autocommit=True,connect_timeout=15,
                         options="-c default_transaction_read_only=on") as conn:
        verify_research_login(conn)
        report=run_review(conn,csv_path=args.csv,source_manifest_path=args.source_manifest,
            slots_path=args.slots,expected_slots_sha256=args.slots_sha256)
    print(json.dumps(write_private_report(args.private_output, report),sort_keys=True,allow_nan=False))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
