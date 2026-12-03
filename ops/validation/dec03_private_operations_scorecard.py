"""Private, offline incident scorecard. No database or network access."""
from __future__ import annotations

import argparse
import html
import json
from datetime import UTC, datetime
from pathlib import Path

MAX_AGE_SECONDS = 3600  # provisional display freshness, not a publication SLA


def _stamp(value):
    if not isinstance(value, str):
        return None
    try:
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return t.astimezone(UTC) if t.utcoffset() is not None else None
    except (ValueError, OverflowError):
        return None


def _count(value):
    return value if type(value) is int and value >= 0 else None


def summarize(snapshot, *, now):
    if not isinstance(snapshot, dict) or now.utcoffset() is None:
        raise ValueError("object and aware reference time required")
    audit = _stamp(snapshot.get("audit_utc"))
    age = (now - audit).total_seconds() if audit is not None else None
    trusted = (
        snapshot.get("read_only") is True
        and type(snapshot.get("provider_calls")) is int
        and snapshot["provider_calls"] == 0
        and type(snapshot.get("database_writes")) is int
        and snapshot["database_writes"] == 0
        and age is not None and 0 <= age <= MAX_AGE_SECONDS
    )
    control = snapshot.get("latest_control")
    control = control if isinstance(control, dict) else {}
    action = control.get("action")
    halt_at = _stamp(control.get("created_at"))
    post_halt = _count(snapshot.get("new_publications_after_current_halt"))
    publication = "UNKNOWN — verify current control and audit"
    if trusted and action == "HALT" and halt_at is not None and halt_at <= audit:
        if post_halt == 0:
            publication = "HALT observed; zero later publications in snapshot"
        elif post_halt is not None:
            publication = "INCIDENT — later publications observed"
    elif trusted and action == "ENABLE":
        publication = "ENABLE observed — not authorization or acceptance"
    runs = snapshot.get("recent_prediction_runs")
    runs = runs if isinstance(runs, list) else []
    observed = [r for r in runs if isinstance(r, dict)]
    markers = snapshot.get("schema_markers")
    markers = markers if isinstance(markers, dict) else {}
    return {
        "audit_utc": audit.isoformat() if audit else "UNKNOWN",
        "snapshot": "RECENT READ-ONLY SNAPSHOT" if trusted else "STALE / UNVERIFIED",
        "publication": publication,
        "post_halt": post_halt if trusted and action == "HALT" else None,
        "recent_run_rows": len(observed) if trusted else None,
        "schema_markers_present": sum(v is True for v in markers.values()) if trusted else None,
        "schema_markers_checked": len(markers) if trusted else None,
    }


def render(snapshot, *, now):
    summary = summarize(snapshot, now=now)
    fields = [
        ("Audit UTC", summary["audit_utc"]),
        ("Evidence status", summary["snapshot"]),
        ("Publication control", summary["publication"]),
        ("Post-HALT publications", summary["post_halt"]),
        ("Recent prediction-run rows (bounded)", summary["recent_run_rows"]),
        ("Schema markers present", summary["schema_markers_present"]),
        ("Schema markers checked", summary["schema_markers_checked"]),
        ("Runner runtime / root cause", "NOT CERTIFIED — obtain runtime evidence"),
        ("Supplier account allowance", "NOT VERIFIED by request ledger"),
        ("Release approval", "NOT ESTABLISHED by this report"),
    ]
    rows = "".join(
        "<tr><th scope='row'>" + html.escape(label) + "</th><td>"
        + html.escape("UNKNOWN" if value is None else str(value)) + "</td></tr>"
        for label, value in fields
    )
    return """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>Private operations evidence</title><style>
body{font:16px system-ui;max-width:820px;margin:40px auto;padding:0 20px;color:#202c38}
h1{font-size:26px}table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:12px;border-bottom:1px solid #d7dce2}th{width:46%}p{line-height:1.6}caption{text-align:left;font-weight:600}
</style></head><body><h1>Operations evidence scorecard</h1>
<p>Private, offline snapshot. Not live telemetry. No publication or release action is available. Missing or stale evidence is never healthy by default.</p>
<table><caption>Read-only diagnostic summary</caption>""" + rows + """</table>
<p>Schema presence is not migration certification. Prediction-run rows are not proof of successful cron execution or complete fixture coverage. Keep this report in authorized operator custody.</p></body></html>"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.snapshot.resolve() == args.output.resolve():
        parser.error("input and output must differ")
    snapshot = json.loads(args.snapshot.read_text(encoding="utf-8"))
    # Exclusive creation prevents accidentally overwriting original evidence.
    with args.output.open("x", encoding="utf-8") as target:
        target.write(render(snapshot, now=datetime.now(UTC)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
