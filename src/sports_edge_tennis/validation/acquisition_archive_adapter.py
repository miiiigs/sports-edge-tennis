"""Adapt frozen internal census records without inventing per-book evidence."""
from collections import Counter
from datetime import datetime
from hashlib import sha256
import json

FIELDS=("api_tennis_mapped","oddspapi_mapped","raw_observation_present",
        "persisted_valid_pair","tournament_crosswalk_present",
        "complete_edition_window","original_a1_issued")
DENOMINATOR="INTERNAL_CANONICAL_SCHEDULED_MAIN_DRAW_AS_OF_CUTOFF"

def adapt_census(report, *, expected_sha256, raw_bytes):
    """The exact private file is supplied by operator, not copied to GitHub."""
    if sha256(raw_bytes).hexdigest()!=expected_sha256:
        raise ValueError("archive digest mismatch")
    if json.loads(raw_bytes)!=report:
        raise ValueError("archive content mismatch")
    if report.get("denominator")!=DENOMINATOR:
        raise ValueError("incompatible internal denominator")
    cutoff=datetime.fromisoformat(report["cutoff"])
    if cutoff.utcoffset() is None:
        raise ValueError("naive cutoff")
    indexed={}
    for r in report["fixtures"]:
        mid=r["match_id"]
        if type(mid) is not int or mid<=0 or mid in indexed:
            raise ValueError("invalid or duplicate canonical fixture")
        if any(type(r.get(k)) is not bool for k in FIELDS):
            raise ValueError("missing or nonboolean stored evidence flag")
        if r["persisted_valid_pair"] and not r["raw_observation_present"]:
            raise ValueError("pair without recorded raw evidence")
        indexed[mid]=r
    if len(indexed)!=report["internal_eligible"]:
        raise ValueError("archive population mismatch")
    counts={k:sum(r[k] for r in indexed.values()) for k in FIELDS}
    if any(report["counts"].get(k)!=v for k,v in counts.items()):
        raise ValueError("archive aggregate mismatch")
    # No attribution to a named book: the source has no book-specific fields.
    def first_gap(r):
        for field in ("api_tennis_mapped","oddspapi_mapped","raw_observation_present",
                      "persisted_valid_pair","original_a1_issued"):
            if not r[field]:
                return field
        return "ALL_LISTED_PRESENCE_FLAGS"
    return {"cutoff":cutoff.isoformat(),"archive_sha256":expected_sha256,
            "internal_fixture_count":len(indexed),"presence_counts":counts,
            "first_missing_presence_counts":dict(sorted(Counter(first_gap(r) for r in indexed.values()).items())),
            "official_denominator_verified":False,"bookmaker_specific_evidence":False,
            "ordered_identity_verified":False,"request_scope_verified":False,
            "freshness_verified":False,"independent_archive_verified":False,
            "provider_calls":0,"execution_authorized":False,
            "limitations":"Stored presence is not supplier absence, complete market, or original-time availability."}
