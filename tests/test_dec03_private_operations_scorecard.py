from datetime import UTC, datetime, timedelta
import importlib.util
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "ops/validation/dec03_private_operations_scorecard.py"
SPEC = importlib.util.spec_from_file_location("ops_scorecard", PATH)
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)
NOW = datetime(2026, 12, 3, 5, tzinfo=UTC)


def snapshot():
    return {
        "audit_utc": NOW.isoformat(), "read_only": True,
        "provider_calls": 0, "database_writes": 0,
        "latest_control": {"action": "HALT", "created_at": (NOW-timedelta(hours=1)).isoformat()},
        "new_publications_after_current_halt": 0,
        "recent_prediction_runs": [{"id": 12}],
        "schema_markers": {"known": True, "missing": False},
    }


def test_halt_evidence_and_incident():
    s = snapshot()
    assert MOD.summarize(s, now=NOW)["publication"].startswith("HALT observed")
    s["new_publications_after_current_halt"] = 1
    assert MOD.summarize(s, now=NOW)["publication"].startswith("INCIDENT")


def test_stale_future_and_missing_evidence_never_healthy():
    for stamp in [(NOW-timedelta(hours=2)).isoformat(), (NOW+timedelta(seconds=1)).isoformat(), "bad", None]:
        s = snapshot()
        s["audit_utc"] = stamp
        result = MOD.summarize(s, now=NOW)
        assert result["snapshot"] == "STALE / UNVERIFIED"
        assert result["publication"].startswith("UNKNOWN")
        assert result["post_halt"] is None


def test_unknown_count_and_missing_control():
    s = snapshot()
    s["new_publications_after_current_halt"] = False
    assert MOD.summarize(s, now=NOW)["publication"].startswith("UNKNOWN")
    s["latest_control"] = None
    assert MOD.summarize(s, now=NOW)["publication"].startswith("UNKNOWN")


def test_unsafe_snapshot_is_unverified():
    s = snapshot()
    s["database_writes"] = 1
    assert MOD.summarize(s, now=NOW)["snapshot"] == "STALE / UNVERIFIED"


def test_html_allowlist_and_no_external_script():
    s = snapshot()
    s["secret"] = "<script>PRIVATE_PAYLOAD</script>"
    s["recent_prediction_runs"][0]["raw_error"] = "PRIVATE_PAYLOAD"
    s["latest_control"]["source"] = "PRIVATE_PAYLOAD"
    rendered = MOD.render(s, now=NOW)
    assert "PRIVATE_PAYLOAD" not in rendered
    assert "<script" not in rendered
    assert "NOT CERTIFIED" in rendered
    assert "NOT VERIFIED" in rendered
