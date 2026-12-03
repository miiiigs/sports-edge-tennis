"""Offline comparison of two timestamped internal acquisition censuses.

No network, database writes, forecast scores, Manager status or price requests.
Presence flags describe stored evidence, not actual market availability.
"""
from collections import Counter
from datetime import datetime


def _index(report):
    cutoff = datetime.fromisoformat(report["cutoff"])
    if cutoff.tzinfo is None or cutoff.utcoffset() is None:
        raise ValueError("timezone-aware census cutoff required")
    if report.get("denominator") != "INTERNAL_CANONICAL_SCHEDULED_MAIN_DRAW_AS_OF_CUTOFF":
        raise ValueError("incompatible census denominator")
    rows = {}
    for row in report["fixtures"]:
        mid = row["match_id"]
        if type(mid) is not int or mid <= 0 or mid in rows:
            raise ValueError("invalid or duplicate canonical match ID")
        for field in ("persisted_valid_pair", "oddspapi_mapped", "raw_observation_present"):
            if type(row.get(field)) is not bool and row.get(field) is not None:
                raise ValueError("evidence must be boolean or unknown")
        if row.get("persisted_valid_pair") is True and row.get("raw_observation_present") is False:
            raise ValueError("pair contradicts missing raw observation")
        rows[mid] = row
    if report.get("internal_eligible") != len(rows):
        raise ValueError("population count does not reconcile")
    return cutoff, rows


def _transition(before, after):
    if before is None or after is None:
        return "UNKNOWN"
    if before and after:
        return "RETAINED_EVIDENCE"
    if not before and after:
        return "GAINED_EVIDENCE"
    if before and not after:
        return "NO_LONGER_EVIDENCED"
    return "NOT_EVIDENCED_IN_EITHER"


def compare_censuses(earlier, later):
    first, a = _index(earlier)
    second, b = _index(later)
    if not first < second:
        raise ValueError("later census must have strictly later cutoff")
    retained = sorted(a.keys() & b.keys())
    exited = sorted(a.keys() - b.keys())
    entered = sorted(b.keys() - a.keys())
    pair_counts = Counter()
    mapping_counts = Counter()
    raw_counts = Counter()
    records = []
    for mid in retained:
        pair = _transition(a[mid].get("persisted_valid_pair"), b[mid].get("persisted_valid_pair"))
        mapping = _transition(a[mid].get("oddspapi_mapped"), b[mid].get("oddspapi_mapped"))
        raw = _transition(a[mid].get("raw_observation_present"), b[mid].get("raw_observation_present"))
        pair_counts[pair] += 1
        mapping_counts[mapping] += 1
        raw_counts[raw] += 1
        records.append({"match_id":mid,"pair_evidence":pair,
                        "mapping_presence":mapping,"raw_evidence":raw})
    def pair_presence(ids, rows):
        return {name:sum(rows[i].get("persisted_valid_pair") is flag for i in ids)
                for name,flag in (("present",True),("not_evidenced",False),("unknown",None))}
    return {
        "earlier_cutoff":first.isoformat(),"later_cutoff":second.isoformat(),
        "earlier_population":len(a),"later_population":len(b),
        "retained_ids":retained,"exited_ids":exited,"entered_ids":entered,
        "retained_pair_transitions":dict(sorted(pair_counts.items())),
        "retained_mapping_presence_transitions":dict(sorted(mapping_counts.items())),
        "retained_raw_evidence_transitions":dict(sorted(raw_counts.items())),
        "exited_pair_presence":pair_presence(exited,a),
        "entered_pair_presence":pair_presence(entered,b),
        "retained_records":records,
        "mapping_identity_changes_verified":False,
        "provider_market_availability_verified":False,
        "original_time_qualification_verified":False,
        "limitations":[
            "Absence of stored evidence is not provider absence.",
            "Mapping presence is not mapping ID equality.",
            "A changed window or cutoff can change evidence without a new acquisition.",
            "No Manager filtering or forecast score used in comparison.",
        ],
    }
