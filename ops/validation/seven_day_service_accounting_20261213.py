"""Seven-day service accounting with an independent Railway witness (read-only).

Expected hourly slots vs database-observed ingest/prediction hours, plus Railway
resource-metric hours and deployment cadence for the same window. No writes.
"""
from __future__ import annotations

import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, r"C:\Users\Desktop 2\AppData\Local\Temp\opencode")
import prod_ro  # noqa: E402

EVID = Path(r"C:\dev\private-evidence\execution_20261213")
TMP = Path(r"C:\Users\Desktop 2\AppData\Local\Temp\opencode")
START = datetime(2026, 12, 5, 0, 0, tzinfo=UTC)
END = datetime(2026, 12, 12, 0, 0, tzinfo=UTC)  # exclusive -> 168 hourly slots


def _hours(rows):
    return sorted({row[0].replace(minute=0, second=0, microsecond=0) for row in rows})


def main() -> None:
    expected = [
        START + timedelta(hours=index)
        for index in range(int((END - START).total_seconds() // 3600))
    ]
    conn = prod_ro.connect(timeout="600s")
    ingest_hours = _hours(conn.execute(
        "SELECT created_at FROM ingest_runs WHERE created_at >= %s AND created_at < %s",
        (START, END)).fetchall())
    prediction_hours = _hours(conn.execute(
        "SELECT started_at FROM prediction_runs WHERE started_at >= %s AND started_at < %s",
        (START, END)).fetchall())
    daily = conn.execute(
        """
        SELECT date_trunc('day', created_at)::date AS day,
               count(*) FILTER (WHERE status='COMPLETED') AS completed,
               count(*) FILTER (WHERE status='PARTIAL') AS partial,
               count(*) FILTER (WHERE status='FAILED') AS failed,
               coalesce(sum(rows_seen),0), coalesce(sum(rows_inserted),0),
               coalesce(sum(rows_rejected),0)
        FROM ingest_runs WHERE created_at >= %s AND created_at < %s
        GROUP BY 1 ORDER BY 1
        """, (START, END)).fetchall()
    pred_daily = conn.execute(
        """
        SELECT date_trunc('day', started_at)::date AS day,
               count(*) FILTER (WHERE run_status='COMPLETED') AS completed,
               count(*) FILTER (WHERE run_status<>'COMPLETED') AS not_completed
        FROM prediction_runs WHERE started_at >= %s AND started_at < %s
        GROUP BY 1 ORDER BY 1
        """, (START, END)).fetchall()
    attempts = conn.execute(
        """
        SELECT date_trunc('day', created_at)::date,
               count(*), count(*) FILTER (WHERE attempt_status='SUCCESS'),
               count(*) FILTER (WHERE attempt_status<>'SUCCESS'
                                 AND attempt_status<>'RESERVED')
        FROM oddspapi_request_ledger
        WHERE created_at >= %s AND created_at < %s GROUP BY 1 ORDER BY 1
        """, (START, END)).fetchall()

    metrics = json.loads((TMP / "runner_metrics_7d.json").read_text(encoding="utf-8"))
    cpu = metrics["measurements"].get("CPU_LIMIT", [])
    metric_hours = sorted({
        datetime.fromisoformat(point["ts"].replace("Z", "+00:00")).replace(
            minute=0, second=0, microsecond=0)
        for point in cpu
        if START <= datetime.fromisoformat(point["ts"].replace("Z", "+00:00")) < END
        and float(point["value"]) > 0
    })
    deployments = json.loads((TMP / "runner_deployments.json").read_text(encoding="utf-8"))
    deploy_hours = sorted({
        datetime.fromisoformat(row["createdAt"].replace("Z", "+00:00")).replace(
            minute=0, second=0, microsecond=0)
        for row in deployments
        if START <= datetime.fromisoformat(row["createdAt"].replace("Z", "+00:00")) < END
    })
    latest = max(deployments, key=lambda row: row["createdAt"])

    report = {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "source": "production railway, read-only; Railway CLI metrics/deployments",
        "window": {"start": START.isoformat(), "end_exclusive": END.isoformat(),
                   "expected_hours": len(expected), "days": 7},
        "database_accounting": {
            "ingest_hours_observed": len(ingest_hours),
            "ingest_missing_hours": [
                hour.isoformat() for hour in expected if hour not in ingest_hours],
            "prediction_hours_observed": len(prediction_hours),
            "prediction_missing_hours": [
                hour.isoformat() for hour in expected if hour not in prediction_hours],
            "daily": [
                {"day": str(row[0]), "completed": row[1], "partial": row[2],
                 "failed": row[3], "rows_seen": row[4], "rows_inserted": row[5],
                 "rows_rejected": row[6]} for row in daily],
            "prediction_daily": [
                {"day": str(row[0]), "completed": row[1], "not_completed": row[2]}
                for row in pred_daily],
            "oddspapi_attempts_daily": [
                {"day": str(row[0]), "attempts": row[1], "success": row[2],
                 "failed": row[3]} for row in attempts],
        },
        "independent_railway_witness": {
            "metric_name": "CPU_LIMIT",
            "metric_hours_observed": len(metric_hours),
            "metric_missing_hours": [
                hour.isoformat() for hour in expected if hour not in metric_hours],
            "deployment_hours_observed": len(deploy_hours),
            "deployments_in_window": sum(
                1 for row in deployments
                if START <= datetime.fromisoformat(row["createdAt"].replace("Z", "+00:00")) < END),
            "latest_deployment": {
                "created_at": latest["createdAt"],
                "status": latest["status"],
                "commit": latest["meta"].get("commitHash"),
                "cron": latest["meta"].get("cronSchedule"),
            },
            "note": (
                "Railway runtime log retention returned only the most recent hours; "
                "the independent seven-day witness is the hourly resource-metric "
                "series and deployment metadata, not the log stream."),
        },
    }
    (EVID / "seven_day_service_accounting_20261213.json").write_text(
        json.dumps(report, indent=1, default=str), encoding="utf-8")
    (EVID / "railway_runner_metrics_7d_20261213.json").write_text(
        json.dumps(metrics, indent=1), encoding="utf-8")
    (EVID / "railway_runner_deployments_20261213.json").write_text(
        json.dumps(deployments, indent=1), encoding="utf-8")
    print(json.dumps({
        "expected_hours": len(expected),
        "ingest_hours_observed": len(ingest_hours),
        "ingest_missing": len(report["database_accounting"]["ingest_missing_hours"]),
        "prediction_hours_observed": len(prediction_hours),
        "prediction_missing": len(report["database_accounting"]["prediction_missing_hours"]),
        "metric_hours_observed": len(metric_hours),
        "metric_missing": len(report["independent_railway_witness"]["metric_missing_hours"]),
        "latest_deployment": report["independent_railway_witness"]["latest_deployment"],
        "daily": report["database_accounting"]["daily"],
        "prediction_daily": report["database_accounting"]["prediction_daily"],
    }, indent=1, default=str))


if __name__ == "__main__":
    main()
