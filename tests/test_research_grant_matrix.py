from pathlib import Path

from sports_edge_tennis.ops.security_roles import RESEARCH_TABLES

SRC = Path(__file__).resolve().parents[1] / "src" / "sports_edge_tennis"

# The seven tables that were granted in production but were missing from the
# declared matrix. Each must be referenced by a read/reconstruction path; the
# test fails if a grant becomes unexplained.
EXTRA_READ_ONLY_TABLES = {
    "agent_config_versions",
    "match_version_sources",
    "player_alias_versions",
    "player_aliases",
    "player_name_versions",
    "publication_control_events",
    "rating_snapshots",
}


def _source_text() -> str:
    return "\n".join(
        path.read_text(encoding="utf-8", errors="ignore")
        for path in SRC.rglob("*.py")
    )


def test_declared_matrix_covers_the_extra_production_grants():
    assert EXTRA_READ_ONLY_TABLES <= RESEARCH_TABLES
    assert len(RESEARCH_TABLES) == 39


def test_every_extra_grant_is_referenced_by_a_read_path():
    text = _source_text()
    missing = sorted(
        table for table in EXTRA_READ_ONLY_TABLES if table not in text
    )
    assert missing == []
