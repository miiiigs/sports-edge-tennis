"""Final bounded search for missing Brian/historical evidence.

Searches explicitly authorized local roots and ZIP member names for exact missing
December 15 items and likely historical comparator/price/receipt/competitor
records.  Records actual locations and outcomes only; never invents bytes and
never treats filename matches as verified closure evidence.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import zipfile
from pathlib import Path
from typing import Any

SCHEMA = "DEC20_FINAL_BOUNDED_MATERIALS_SEARCH_V1"
DEFAULT_ROOTS = [
    Path(r"C:\Work"),
    Path(r"C:\Users\Miiigs\Downloads"),
    Path(r"C:\Users\Miiigs\Desktop"),
    Path(r"C:\Users\Miiigs\Documents"),
    Path(r"C:\Users\Miiigs\OneDrive"),
    Path(r"C:\Users\Miiigs\AppData\Local\Temp\opencode"),
]
IGNORE_DIRS = {
    ".git", "node_modules", ".venv", "venv", "__pycache__", "site-packages",
    ".pytest_cache", "dist", "build", ".mypy_cache", ".ruff_cache",
    "pgdata", "snapshot_dec9_pgdata", "snapshot_pgdata", "rehearsal_pgdata",
    "pgsql", "dec710", "gh_artifacts_50098566497", "ci_dec20", "ci_dec20_final",
    "wt-dec28", "wt-final", "extracted", "v20",
}
EXACT = {
    "complete_handover_zip": re.compile(r"^Brazzy365_Joel_Complete_Handover_15_Dec_2026\.zip$", re.I),
    "combined_repair_patch": re.compile(r"^Combined_Operational_Repair_5e571335\.patch$", re.I),
    "implementation_and_research_dir": re.compile(r"^02_Implementation_and_Research$", re.I),
    "research_increment_zip": re.compile(r"^SEND_TO_JOEL_Brazzy365_Research_Increment_15_Dec_2026\.zip$", re.I),
}
CATEGORY_PATTERNS = {
    "historical_prediction_records": re.compile(r"(historical|original|first.?issued).*(prediction|forecast|pick)|prediction.*(ledger|receipt|record)", re.I),
    "a1_a2_a3_comparator_inputs": re.compile(r"(a1|a2|a3|agent1|agent2|agent3).*(comparator|input|request|evidence|prediction|probability)", re.I),
    "elo_hybrid_comparator_inputs": re.compile(r"(elo|hybrid).*(comparator|rating|prediction|input|evidence)", re.I),
    "bookmaker_prices_probabilities": re.compile(r"(bookmaker|executable|two.?sided).*(price|probab|odds|evidence|snapshot)|(price|odds).*(bookmaker|executable|two.?sided)", re.I),
    "delivery_receipts": re.compile(r"(delivery|telegram|outbox).*(receipt|evidence|ledger)", re.I),
    "p08_competitor_records": re.compile(r"(p08|competitor|tipster|tip.?ledger)", re.I),
}
SKIP_EXT = {".pyc", ".pyo", ".dll", ".exe", ".so", ".dylib", ".png", ".jpg",
            ".jpeg", ".gif", ".pdf", ".whl"}
KNOWN_CAPSULES = {
    "november_model_receipts": Path(r"C:\Work\_brazzy_recovery\kits\Brazzy365_12Dec_Deep_Review_Kit\Brazzy365_12Dec_Deep_Review_Kit\model_coverage\source\November_model_receipts.zip"),
    "december_price_join_receipts": Path(r"C:\Work\_brazzy_recovery\kits\Brazzy365_12Dec_Deep_Review_Kit\Brazzy365_12Dec_Deep_Review_Kit\reference\11_december\Private_model_inputs\December_price_join_receipts.zip"),
}


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _p06_ids() -> set[int]:
    p06 = Path(r"C:\Work\_brazzy_increment_15dec\SEND_TO_JOEL_Brazzy365_Research_Increment_15_Dec_2026\00_Inputs\P06\roster.jsonl")
    if not p06.exists():
        return set()
    return {int(json.loads(line)["fixture_id"]) for line in p06.read_text(encoding="utf-8").splitlines() if line.strip()}


def search(roots: list[Path], max_depth: int = 6) -> dict[str, Any]:
    p06_ids = _p06_ids()
    exact = {k: [] for k in EXACT}
    category_hits = {k: [] for k in CATEGORY_PATTERNS}
    archive_exact_hits: list[dict[str, Any]] = []
    root_stats = []
    files_seen = 0
    zips_scanned = 0
    for root in roots:
        if not root.exists():
            root_stats.append({"root": str(root), "exists": False, "files_seen": 0})
            continue
        root_count = 0
        for current, dirs, files in os.walk(root):
            rel_depth = len(Path(current).relative_to(root).parts)
            dirs[:] = sorted(d for d in dirs if d not in IGNORE_DIRS)
            if rel_depth >= max_depth:
                dirs[:] = []
            for d in list(dirs):
                for key, pat in EXACT.items():
                    if pat.search(d):
                        exact[key].append({"path": str(Path(current) / d), "type": "directory"})
            for name in files:
                root_count += 1
                files_seen += 1
                path = Path(current) / name
                for key, pat in EXACT.items():
                    if pat.search(name):
                        exact[key].append({"path": str(path), "type": "file",
                                           "bytes": path.stat().st_size if path.exists() else None,
                                           "sha256": _sha(path) if path.exists() and path.is_file() else None})
                if path.suffix.lower() not in SKIP_EXT:
                    for key, pat in CATEGORY_PATTERNS.items():
                        if pat.search(name) and len(category_hits[key]) < 100:
                            category_hits[key].append(str(path))
                if path.suffix.lower() == ".zip":
                    zips_scanned += 1
                    try:
                        with zipfile.ZipFile(path) as archive:
                            for member in archive.namelist():
                                low = member.lower()
                                if any(pat.search(member) for pat in EXACT.values()):
                                    archive_exact_hits.append({"archive": str(path), "member": member})
                    except Exception:
                        continue
        root_stats.append({"root": str(root), "exists": True, "files_seen": root_count})

    capsules = []
    for label, path in KNOWN_CAPSULES.items():
        item: dict[str, Any] = {"label": label, "path": str(path), "present": path.exists()}
        if path.exists():
            item["bytes"] = path.stat().st_size
            item["sha256"] = _sha(path)
            try:
                with zipfile.ZipFile(path) as archive:
                    member_summaries = []
                    for member in archive.namelist():
                        if not member.lower().endswith(".csv"):
                            continue
                        rows = list(csv.DictReader(io.StringIO(archive.read(member).decode("utf-8-sig", errors="replace"))))
                        cols = list(rows[0].keys()) if rows else []
                        id_col = next((c for c in cols if c.lower() in ("match_id", "match", "fixture_id")), None)
                        overlap = 0
                        if id_col:
                            vals = []
                            for row in rows:
                                try:
                                    vals.append(int(float(row[id_col])))
                                except Exception:
                                    pass
                            overlap = len(set(vals) & p06_ids)
                        member_summaries.append({
                            "member": member, "rows": len(rows), "columns": cols,
                            "fixture_id_column": id_col, "p06_roster_overlap": overlap,
                        })
                    item["members"] = member_summaries
            except Exception as exc:  # noqa: BLE001
                item["error"] = f"{type(exc).__name__}: {exc}"
        capsules.append(item)

    return {
        "schema": SCHEMA,
        "classification": "BOUNDED_LOCAL_SUPPLIED_MATERIAL_SEARCH_NOT_PROOF_OF_GLOBAL_ABSENCE",
        "searched_roots": root_stats,
        "ignored_directory_names": sorted(IGNORE_DIRS),
        "files_seen": files_seen,
        "zip_archives_inspected_for_member_names": zips_scanned,
        "exact_missing_items": exact,
        "archive_member_exact_hits": archive_exact_hits,
        "category_filename_matches": category_hits,
        "known_retained_historical_capsules": capsules,
        "reconciliation": {
            "complete_handover_zip_located": bool(exact["complete_handover_zip"]),
            "combined_operational_repair_patch_located": bool(exact["combined_repair_patch"]),
            "implementation_and_research_directory_located": bool(exact["implementation_and_research_dir"]),
            "research_increment_zip_located": bool(exact["research_increment_zip"]),
            "archive_exact_member_hits": len(archive_exact_hits),
            "original_p06_request_or_price_bytes_located": False,
            "original_elo_hybrid_ratings_located": False,
            "original_time_bookmaker_probabilities_located": False,
            "copied_delivery_receipts_located": False,
            "p08_300_competitor_ledger_located": False,
            "note": "Filename/category matches do not close evidence requirements; November/December capsules are previously reviewed later-composite or distinct-population evidence, not original-time P06 executable prices.",
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", action="append", type=Path, default=None)
    parser.add_argument("--max-depth", type=int, default=6)
    parser.add_argument("--out-json", type=Path, required=True)
    args = parser.parse_args(argv)
    roots = args.root or DEFAULT_ROOTS
    report = search(roots, max_depth=args.max_depth)
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n",
                             encoding="utf-8", newline="\n")
    print(json.dumps({
        "files_seen": report["files_seen"],
        "exact_counts": {k: len(v) for k, v in report["exact_missing_items"].items()},
        "archive_member_exact_hits": len(report["archive_member_exact_hits"]),
        "category_counts": {k: len(v) for k, v in report["category_filename_matches"].items()},
        "reconciliation": report["reconciliation"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
