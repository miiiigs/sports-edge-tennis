"""Explicit private manifest boundary for a one-cycle authorized preissue pilot.

No scheduler activation or permission inferred from a manifest. The operator
must independently authenticate the referenced approvals. This module never
reads credentials or accesses a provider during manifest validation.
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

from sports_edge_tennis.live.approved_preissue_collection import (
    ApprovedFixture, collect_approved_preissue,
)

@dataclass(frozen=True)
class PilotManifest:
    manifest_sha256: str
    authorization_reference: str
    retention_reference: str
    allowance_reference: str
    allowance_observed_at: datetime
    verified_remaining: int
    expires_at: datetime
    max_attempts: int
    fixtures: tuple[ApprovedFixture, ...]

def _aware(value):
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.utcoffset() is None:
        raise ValueError("timezone-aware timestamp required")
    return stamp

def load_manifest(path: Path, *, now: datetime) -> PilotManifest:
    raw=path.read_bytes()
    if len(raw)>65536:
        raise ValueError("oversized pilot manifest")
    data=json.loads(raw)
    required={"version","authorization_reference","retention_reference",
              "allowance_reference","allowance_observed_at","verified_remaining",
              "expires_at","max_attempts","fixtures"}
    if set(data)!=required or data["version"]!="APPROVED_PREISSUE_MANIFEST_V1":
        raise ValueError("invalid pilot manifest schema")
    for key in ("authorization_reference","retention_reference","allowance_reference"):
        if not isinstance(data[key],str) or not data[key].strip():
            raise ValueError("explicit authorization and allowance references required")
    observed=_aware(data["allowance_observed_at"])
    expiry=_aware(data["expires_at"])
    if not observed<=now<expiry or now-observed>timedelta(hours=1) or expiry-observed>timedelta(hours=1):
        raise ValueError("expired or future allowance confirmation")
    remaining=data["verified_remaining"]
    cap=data["max_attempts"]
    if type(remaining) is not int or remaining<1 or type(cap) is not int or not 1<=cap<=5 or cap>remaining:
        raise ValueError("invalid approved allowance")
    fixtures=[]
    for item in data["fixtures"]:
        fields=dict(item)
        fields["scheduled_start"]=_aware(fields["scheduled_start"])
        fixtures.append(ApprovedFixture(**fields))
    if not 1<=len(fixtures)<=10 or len({f.match_id for f in fixtures})!=len(fixtures) or len({f.oddspapi_id for f in fixtures})!=len(fixtures):
        raise ValueError("invalid frozen cohort")
    return PilotManifest(hashlib.sha256(raw).hexdigest(),data["authorization_reference"],
        data["retention_reference"],data["allowance_reference"],observed,remaining,expiry,cap,tuple(fixtures))

def persist_private_report(directory: Path, report: dict) -> Path:
    """Exclusive file creation, flush and readback. Not independent archival."""
    if not directory.is_dir():
        raise ValueError("existing private evidence directory required")
    # On POSIX refuse group/world permissions. Windows ACLs must be operator verified.
    if os.name=="posix" and directory.stat().st_mode & 0o077:
        raise ValueError("private evidence directory permissions required")
    content=json.dumps(report,sort_keys=True,indent=2,allow_nan=False).encode()
    path=directory/f"preissue-{uuid4().hex}.json"
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,"wb") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
    if path.read_bytes()!=content:
        raise IOError("evidence readback mismatch")
    return path

def bind_collector(manifest, *, directory, api_key, ledger_config, attempt_cap, clock, collect=collect_approved_preissue):
    """One callback per batch; remaining allowance bounded across slate callbacks.

    The batch caller must hold the shared production lock and supply the exact
    same cap as all other OddsPapi requests. Local report is not independent
    proof and the callback never marks a forecast qualified.
    """
    start_used=attempt_cap.used
    # Claim this exact manifest before requests. A failed/aborted execution
    # deliberately cannot reuse the same approval snapshot in this directory.
    if not directory.is_dir() or (os.name=="posix" and directory.stat().st_mode & 0o077):
        raise ValueError("existing private evidence directory required")
    claim=directory/f"claimed-{manifest.manifest_sha256}.json"
    fd=os.open(claim,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,"wb") as stream:
        stream.write(manifest.manifest_sha256.encode())
        stream.flush()
        os.fsync(stream.fileno())
    # A successful preflight report is required before any provider attempt.
    persist_private_report(directory,{"status":"MANIFEST_PREFLIGHT_NOT_AUTHORIZATION_PROOF",
        "manifest_sha256":manifest.manifest_sha256,"frozen":len(manifest.fixtures),
        "provider_calls":0,"qualified":0})
    # One authoritative envelope: expiry, allowance and the bound attempt cap are
    # enforced by acquisition_runtime.execute_authorised_acquisition, so this
    # authorised path and any other binding cannot diverge on the safety rules.
    from sports_edge_tennis.live.acquisition_runtime import (
        Authorisation, execute_authorised_acquisition,
    )
    authorisation = Authorisation(
        authorization_reference=manifest.authorization_reference,
        retention_reference=manifest.retention_reference,
        allowance_reference=manifest.allowance_reference,
        allowance_observed_at=manifest.allowance_observed_at,
        expires_at=manifest.expires_at,
        max_attempts=manifest.max_attempts,
        verified_remaining=manifest.verified_remaining,
    )

    def executor(conn, ids, cutoff, *, authorization_reference, retention_reference,
                 entitlement_verified, verified_remaining, attempt_cap, clock):
        return collect(conn, ids, cutoff, fixtures=manifest.fixtures, api_key=api_key,
                       authorization_reference=authorization_reference,
                       retention_reference=retention_reference,
                       entitlement_verified=entitlement_verified,
                       verified_remaining=verified_remaining,
                       ledger_config=ledger_config, attempt_cap=attempt_cap, clock=clock)

    def callback(conn, ids, cutoff):
        def report_hook(report: dict) -> None:
            persist_private_report(directory, {
                "manifest_sha256": manifest.manifest_sha256,
                "cutoff": cutoff.isoformat(), "report": report})
        return execute_authorised_acquisition(
            conn, ids, cutoff, authorisation=authorisation, attempt_cap=attempt_cap,
            start_used=start_used, clock=clock, executor=executor,
            report_hook=report_hook)
    return callback
