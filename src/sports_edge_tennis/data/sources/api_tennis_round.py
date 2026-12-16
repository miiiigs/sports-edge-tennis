"""Reviewed API-Tennis round vocabulary used by the fixture decoder and compatibility layer."""
from typing import Any

_ROUND_SUFFIX_MAP = {
    "final": "F",
    "semi-finals": "SF",
    "quarter-finals": "QF",
    "1/8-finals": "R16",
    "1/16-finals": "R32",
    "1/32-finals": "R64",
    "1/64-finals": "R128",
}
#: Reviewed provider round-word suffixes for explicit qualification stages.
_QUALIFYING_ROUND_SUFFIX_TOKENS = {
    "q1": "Q1",
    "qualifying 1": "Q1",
    "qualifying round 1": "Q1",
    "1st qualifying round": "Q1",
    "first qualifying round": "Q1",
    "q2": "Q2",
    "qualifying 2": "Q2",
    "qualifying round 2": "Q2",
    "2nd qualifying round": "Q2",
    "second qualifying round": "Q2",
    "q3": "Q3",
    "qualifying 3": "Q3",
    "qualifying round 3": "Q3",
    "3rd qualifying round": "Q3",
    "third qualifying round": "Q3",
    "qual": "QUAL",
    "qualifying": "QUAL",
}


def _round_suffix(value: Any) -> str | None:
    raw = str(value).strip() if value is not None else ""
    if not raw:
        return None
    return raw.rsplit(" - ", 1)[-1].strip().casefold()


def canonical_tournament_round(value: Any) -> str | None:
    suffix = _round_suffix(value)
    if suffix is None:
        return None
    return _ROUND_SUFFIX_MAP.get(suffix)


def explicit_qualifying_round_code(value: Any) -> str | None:
    """Return a canonical qualifying code when the raw round names one exactly."""
    suffix = _round_suffix(value)
    if suffix is None:
        return None
    return _QUALIFYING_ROUND_SUFFIX_TOKENS.get(suffix)
