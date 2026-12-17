"""December 22 bounded missing-evidence search and reconciliation.

Searches only explicitly supplied local roots for exact named December 15
Brian package items and inventories P06-like packages plus archive members that
could contain original request bytes, ratings or executable prices.  It never
reads unrelated personal file contents and never invents missing evidence.

Optional ``--dsn`` additionally records the coverage of the retained
``private_agent2_input_evidence`` table against P06 run ids; the DSN must be
loopback-only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import zipfile
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlsplit

SCHEMA = "DEC22_MISSING_EVIDENCE_RECONCILIATION_V1"
IGNORED_DIRS = {
    ".git", "node_modules", ".venv", "venv", "__pycache__", "site-packages",
    ".pytest_cache", "dist", "build", ".mypy_cache", ".ruff_cache",
}
MISSING_EXACT_FILES = {
    "brian_dec15_complete_handover_zip": "Brazzy365_Joel_Complete_Handover_15_Dec_2026.zip",
    "brian_dec15_research_increment_zip": "SEND_TO_JOEL_Brazzy365_Research_Increment_15_Dec_2026.zip",
    "brian_dec15_start_here_html": "START_HERE.html",
    "combined_operational_repair_patch": "Combined_Operational_Repair_5e571335.patch",
}
MISSING_EXACT_DIRS = {
    "brian_dec15_implementation_and_research": "02_Implementation_and_Research",
}
EXPECTED_PATCH_SHA256 = "406868765279f855f690c5f7fd011a4f44c403ea1be90836ac0dcf1df9a3a44c"
ARCHIVE_NAME_HINTS = ("brazzy", "handover", "model_receipts", "sports_edge",
                      "tennis")
ZIP_MEMBER_TERMS = (
    "request", "original", "price", "odds", "elo", "rating", "receipt",
    "p06", "agent2", "a2_", "combined_operational",
)


def _assert_loopback(dsn: str) -> None:
    host = (urlsplit(dsn).hostname or "").lower()
    if host not in ("localhost", "127.0.0.1", "::1"):
        raise SystemExit(f"requires loopback snapshot database, got host={host!r}")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def iter_bounded_files(root: Path, *, max_depth: int = 6) -> Iterable[Path]:
    if not root.exists():
        return
    base_parts = len(root.parts)
    for current, dirs, files in os.walk(root):
        depth = len(Path(current).parts) - base_parts
        dirs[:] = sorted(d for d in dirs if d not in IGNORED_DIRS)
        if depth >= max_depth:
            dirs[:] = []
        for name in sorted(files):
            yield Path(current) / name


def find_exact_items(roots: list[Path], *, max_depth: int = 6) -> dict[str, Any]:
    found_files: dict[str, list[str]] = {key: [] for key in MISSING_EXACT_FILES}
    found_dirs: dict[str, list[str]] = {key: [] for key in MISSING_EXACT_DIRS}
    for root in roots:
        if not root.exists():
            continue
        for path in iter_bounded_files(root, max_depth=max_depth):
            for key, target in MISSING_EXACT_FILES.items():
                if path.name.lower() == target.lower():
                    found_files[key].append(str(path))
            for key, target in MISSING_EXACT_DIRS.items():
                if path.parent.name.lower() == target.lower():
                    found_dirs[key].append(str(path.parent))
    result = {"files": {}, "dirs": {}}
    for key, target in MISSING_EXACT_FILES.items():
        matches = sorted(set(found_files[key]))
        result["files"][key] = {
            "target_name": target,
            "present": bool(matches),
            "matches": [
                {"path": match, "bytes": Path(match).stat().st_size,
                 "sha256": _sha256(Path(match))}
                for match in matches
            ],
            "expected_sha256": EXPECTED_PATCH_SHA256 if key == "combined_operational_repair_patch" else None,
        }
    for key, target in MISSING_EXACT_DIRS.items():
        matches = sorted(set(found_dirs[key]))
        result["dirs"][key] = {"target_name": target, "present": bool(matches),
                               "matches": matches}
    return result


def inventory_p06_packages(roots: list[Path], *, max_depth: int = 6) -> list[dict[str, Any]]:
    package_dirs: set[Path] = set()
    for root in roots:
        if not root.exists():
            continue
        for path in iter_bounded_files(root, max_depth=max_depth):
            if path.name in ("roster.jsonl", "issues.jsonl"):
                if (path.parent / "roster.jsonl").exists() and (path.parent / "issues.jsonl").exists():
                    package_dirs.add(path.parent)
    result = []
    for package in sorted(package_dirs):
        export_summary = package / "export_summary.json"
        declared_files = None
        export_version = None
        if export_summary.exists():
            try:
                summary = json.loads(export_summary.read_text(encoding="utf-8"))
                declared_files = summary.get("files")
                export_version = summary.get("version")
            except (OSError, ValueError):
                declared_files = None
        if ("p06" not in package.name.lower()
                and export_version != "P06_GRAPH_REPLAY_EXPORT_20261213_V1"):
            continue
        files = []
        for path in sorted(package.iterdir()):
            if not path.is_file():
                continue
            name = path.name.lower()
            files.append({
                "name": path.name,
                "bytes": path.stat().st_size,
                "sha256": _sha256(path),
                "name_suggests_original_requests_or_prices": any(
                    term in name for term in ("request", "payload", "odds", "price", "receipt")),
            })
        result.append({
            "package_path": str(package),
            "export_summary_version": export_version,
            "files": files,
            "export_summary_declared_files": declared_files,
            "request_or_price_file_present_by_name": any(
                item["name_suggests_original_requests_or_prices"] for item in files),
        })
    return result


def scan_archives(roots: list[Path], *, max_depth: int = 3) -> list[dict[str, Any]]:
    archives = []
    seen = set()
    for root in roots:
        if not root.exists():
            continue
        for path in iter_bounded_files(root, max_depth=max_depth):
            if path.suffix.lower() != ".zip" or path in seen:
                continue
            seen.add(path)
            name_lower = path.name.lower()
            if not any(hint in name_lower for hint in ARCHIVE_NAME_HINTS):
                continue
            matched_members = []
            try:
                with zipfile.ZipFile(path) as archive:
                    for member in archive.namelist():
                        member_lower = member.lower()
                        if any(term in member_lower for term in ZIP_MEMBER_TERMS):
                            matched_members.append(member)
            except (OSError, zipfile.BadZipFile):
                matched_members.append("<unreadable archive>")
            archives.append({
                "path": str(path),
                "bytes": path.stat().st_size,
                "sha256": _sha256(path),
                "matched_member_count": len(matched_members),
                "matched_members": matched_members[:40],
            })
    return sorted(archives, key=lambda item: item["path"].lower())


def snapshot_agent2_evidence(dsn: str, p06_issues: Path | None) -> dict[str, Any]:
    _assert_loopback(dsn)
    import psycopg

    p06_runs: list[int] = []
    if p06_issues and p06_issues.exists():
        runs = set()
        with p06_issues.open(encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    runs.add(int(json.loads(line)["run_id"]))
        p06_runs = sorted(runs)
    with psycopg.connect(dsn) as conn:
        conn.execute("SET default_transaction_read_only=on")
        count, min_at, max_at = conn.execute(
            "SELECT count(*), min(recorded_at), max(recorded_at) "
            "FROM private_agent2_input_evidence").fetchone()
        run_rows = conn.execute("""
            SELECT pr.prediction_run_id, count(*)
            FROM private_agent2_input_evidence e
            JOIN predictions p ON p.prediction_id = e.prediction_id
            JOIN prediction_runs pr ON pr.prediction_run_id = p.prediction_run_id
            GROUP BY 1 ORDER BY 1
        """).fetchall()
    evidence_runs = sorted(int(row[0]) for row in run_rows)
    return {
        "table": "private_agent2_input_evidence",
        "row_count": int(count),
        "min_recorded_at": min_at.isoformat() if min_at else None,
        "max_recorded_at": max_at.isoformat() if max_at else None,
        "distinct_prediction_runs": len(evidence_runs),
        "min_prediction_run_id": min(evidence_runs) if evidence_runs else None,
        "max_prediction_run_id": max(evidence_runs) if evidence_runs else None,
        "p06_run_count": len(p06_runs),
        "p06_run_id_min": min(p06_runs) if p06_runs else None,
        "p06_run_id_max": max(p06_runs) if p06_runs else None,
        "p06_runs_with_original_agent2_input_evidence": len(
            set(p06_runs) & set(evidence_runs)),
        "note": ("private_agent2_input_evidence retains recent experiment rows only; "
                 "it is not a P06 original request archive."),
    }


def analyze(roots: list[Path], *, max_depth: int = 6,
            dsn: str | None = None, p06_issues: Path | None = None) -> dict[str, Any]:
    exact = find_exact_items(roots, max_depth=max_depth)
    p06 = inventory_p06_packages(roots, max_depth=max_depth)
    archives = scan_archives(roots, max_depth=min(max_depth, 3))
    report: dict[str, Any] = {
        "schema": SCHEMA,
        "classification": "BOUNDED_LOCAL_SUPPLIED_MATERIAL_SEARCH_NOT_PROOF_OF_GLOBAL_ABSENCE",
        "searched_roots": [str(root) for root in roots],
        "ignored_directories": sorted(IGNORED_DIRS),
        "missing_package_exact_items": exact["files"],
        "missing_package_directories": exact["dirs"],
        "p06_package_inventory": p06,
        "archives_scanned": archives,
        "reconciliation": {
            "brian_dec15_companion_zip_present": any(
                exact["files"][key]["present"] for key in (
                    "brian_dec15_complete_handover_zip",
                    "brian_dec15_research_increment_zip")),
            "brian_dec15_start_here_html_present": exact["files"]["brian_dec15_start_here_html"]["present"],
            "brian_dec15_implementation_research_dir_present": exact["dirs"][
                "brian_dec15_implementation_and_research"]["present"],
            "combined_operational_repair_patch_present": exact["files"][
                "combined_operational_repair_patch"]["present"],
            "p06_package_contains_original_request_or_price_file_by_name": any(
                item["request_or_price_file_present_by_name"] for item in p06),
            "no_unseen_package_content_invented": True,
        },
    }
    if dsn:
        report["snapshot_agent2_input_evidence"] = snapshot_agent2_evidence(dsn, p06_issues)
    report["checks"] = consistency_checks(report)
    return report


def consistency_checks(report: dict[str, Any]) -> list[str]:
    problems = []
    for key, item in report["missing_package_exact_items"].items():
        if item["present"] != bool(item["matches"]):
            problems.append(f"{key}: present flag mismatch")
        if key == "combined_operational_repair_patch" and item["present"]:
            if not any(hit["sha256"] == EXPECTED_PATCH_SHA256 for hit in item["matches"]):
                problems.append("combined patch found but expected SHA-256 does not match")
    for package in report["p06_package_inventory"]:
        names = {item["name"] for item in package["files"]}
        if not {"roster.jsonl", "issues.jsonl"} <= names:
            problems.append(f"package missing roster/issues: {package['package_path']}")
    return problems


def markdown(report: dict[str, Any]) -> str:
    lines = [
        "# December 22 bounded missing-evidence reconciliation",
        "",
        f"Schema `{report['schema']}`. Classification `{report['classification']}`.",
        "",
        "## Bounded searched roots",
        "",
    ]
    lines += [f"- `{root}`" for root in report["searched_roots"]]
    lines += ["", "## Exact missing December 15 Brian package items", ""]
    for key, item in report["missing_package_exact_items"].items():
        state = "PRESENT" if item["present"] else "MISSING_IN_SEARCHED_SCOPES"
        lines.append(f"- `{key}` (`{item['target_name']}`): **{state}**")
        for match in item["matches"]:
            lines.append(f"  - `{match['path']}` ({match['bytes']} bytes, SHA-256 `{match['sha256']}`)")
    lines += ["", "## Directory targets", ""]
    for key, item in report["missing_package_directories"].items():
        state = "PRESENT" if item["present"] else "MISSING_IN_SEARCHED_SCOPES"
        lines.append(f"- `{key}` (`{item['target_name']}`): **{state}**")
        for match in item["matches"]:
            lines.append(f"  - `{match}`")
    lines += ["", "## P06 package inventory", ""]
    for package in report["p06_package_inventory"]:
        lines.append(f"### `{package['package_path']}`")
        lines.append("")
        files = ", ".join(item["name"] for item in package["files"])
        lines.append(f"- Files: {files}")
        lines.append(f"- Export summary declared: {package['export_summary_declared_files']}")
        lines.append(f"- Request/price-named file present: "
                     f"{package['request_or_price_file_present_by_name']}")
        lines.append("")
    lines += ["## Scanned supplied archives", ""]
    for archive in report["archives_scanned"]:
        lines.append(
            f"- `{archive['path']}`: {archive['matched_member_count']} matched member "
            f"names; SHA-256 `{archive['sha256']}`")
        for member in archive["matched_members"][:12]:
            lines.append(f"  - `{member}`")
    if "snapshot_agent2_input_evidence" in report:
        lines += ["", "## Retained snapshot Agent 2 input evidence", "",
                  f"{report['snapshot_agent2_input_evidence']}"]
    lines += ["", "## Reconciliation", "", f"{report['reconciliation']}", "",
              "## Consistency checks", "",
              "All consistency checks passed." if not report["checks"]
              else "\n".join(f"- {item}" for item in report["checks"]), ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", action="append", type=Path, required=True)
    parser.add_argument("--max-depth", type=int, default=6)
    parser.add_argument("--dsn", default=None)
    parser.add_argument("--p06-issues", type=Path, default=None)
    parser.add_argument("--out-json", type=Path, required=True)
    parser.add_argument("--out-markdown", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    report = analyze(args.root, max_depth=args.max_depth, dsn=args.dsn,
                     p06_issues=args.p06_issues)
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(
        json.dumps(report, indent=2, sort_keys=True, default=str, allow_nan=False) + "\n",
        encoding="utf-8", newline="\n")
    args.out_markdown.parent.mkdir(parents=True, exist_ok=True)
    args.out_markdown.write_text(markdown(report), encoding="utf-8", newline="\n")
    if args.check and report["checks"]:
        print(json.dumps(report["checks"], indent=2))
        return 2
    print(json.dumps({"reconciliation": report["reconciliation"],
                      "p06_packages": len(report["p06_package_inventory"]),
                      "archives": len(report["archives_scanned"]),
                      "problems": report["checks"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
