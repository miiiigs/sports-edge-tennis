"""Offline classification of submitted fixture/book evidence, not supplier availability.

A stage is evidenced only by an explicit PASS and a reference. UNKNOWN is
never converted into a failure or a successful downstream stage. This does
not execute requests or certify external references.
"""
from collections import Counter

STAGES = (
    "canonical_inventory", "discovery_scope_and_response",
    "ordered_identity", "book_request_and_quota",
    "comparable_market", "complete_active_pair",
    "observation_clocks", "durable_snapshot_pair",
    "original_forecast", "commercial_assessment", "delivery_and_archive",
)
VALID = {"PASS", "FAIL", "UNKNOWN", "NOT_APPLICABLE"}

def classify(rows, *, expected_keys):
    """One row per frozen (match_id, bookmaker) key, no denominator substitution."""
    expected = list(expected_keys)
    def valid_key(k):
        return isinstance(k, tuple) and len(k)==2 and type(k[0]) is int and k[0]>0 and isinstance(k[1],str) and bool(k[1].strip())
    if not expected or not all(valid_key(k) for k in expected) or len(set(expected))!=len(expected):
        raise ValueError("unique frozen fixture/book keys required")
    indexed = {}
    for row in rows:
        key=(row["match_id"],row["bookmaker"])
        if key not in expected or key in indexed:
            raise ValueError("unexpected or duplicate fixture/book key")
        stages=row.get("stages",{})
        if set(stages)-set(STAGES):
            raise ValueError("unregistered evidence stage")
        indexed[key]=stages
    outcomes=[]
    for key in expected:
        supplied=indexed.get(key,{})
        normalized={}
        for stage in STAGES:
            item=supplied.get(stage,{})
            status=item.get("status","UNKNOWN")
            if status not in VALID:
                raise ValueError("invalid stage status")
            reference=item.get("reference")
            if status!="UNKNOWN" and (not isinstance(reference,str) or not reference.strip()):
                status="UNKNOWN"
            normalized[stage]=status
        first=next((s for s in STAGES if normalized[s]!="PASS"),None)
        outcomes.append({"match_id":key[0],"bookmaker":key[1],
            "first_unresolved_stage":first,
            "first_state":normalized[first] if first else "PASS",
            "submitted_stages":normalized})
    counts=Counter((r["first_unresolved_stage"] or "ALL_SUBMITTED_PASS")+":"+r["first_state"] for r in outcomes)
    return {"expected_fixture_book_keys":len(expected),"submitted_keys":len(indexed),
        "first_stage_counts":dict(sorted(counts.items())),"rows":outcomes,
        "independent_references_verified":False,"supplier_absence_verified":False,
        "execution_authorized":False,"provider_calls":0}
