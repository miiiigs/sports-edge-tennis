"""December 20 bounded search and verification of Brian-supplied materials.

Distinguishes possession of verified bytes from implementation equivalence.
The December 15 research increment directory and START_HERE.html were located
on this workspace and are hash-verified against the package's own manifest.
The separate complete handover ZIP and combined operational repair patch bytes
remain absent in the searched scopes; no unseen bytes are invented.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dec22_missing_evidence_reconciliation as search  # noqa: E402

SCHEMA = "DEC20_BRIAN_PACKAGE_MATERIALS_SEARCH_V1"
INCREMENT_FOLDER = Path(r"C:\Work\_brazzy_increment_15dec\SEND_TO_JOEL_Brazzy365_Research_Increment_15_Dec_2026")
P06_DIR = INCREMENT_FOLDER / "00_Inputs" / "P06"
EXPECTED_P06 = {
    "roster.jsonl": "01e85039548e570309b9e25114c05e6a2286caa751de44ee364b579951566b2b",
    "issues.jsonl": "53283010f1ac2f02d3fe5b28284d7691bc5721aacc6a8465b153d4c4e8ae0e59",
    "grades.jsonl": "d360f2ba3597cbae393f2d47b922d47897189b245ab4558a2907863e667eeeb9",
}


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_increment_folder(folder: Path) -> dict[str, Any]:
    if not folder.exists():
        return {"present": False}
    manifest_path = folder / "FILE_MANIFEST.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    missing = []
    mismatched = []
    for item in manifest["files"]:
        path = folder / item["path"]
        if not path.exists():
            missing.append(item["path"])
        elif _sha(path) != item["sha256"] or path.stat().st_size != int(item["bytes"]):
            mismatched.append(item["path"])
    start_here = folder / "START_HERE.html"
    return {
        "present": True,
        "path": str(folder),
        "manifest_schema": manifest.get("schema"),
        "sealed_at_utc": manifest.get("sealed_at_utc"),
        "declared_file_count": manifest.get("file_count_excluding_manifest"),
        "manifest_entries": len(manifest["files"]),
        "missing_files": len(missing),
        "mismatched_files": len(mismatched),
        "all_declared_files_verified": not missing and not mismatched,
        "start_here_html": {
            "present": start_here.exists(),
            "bytes": start_here.stat().st_size if start_here.exists() else None,
            "sha256": _sha(start_here) if start_here.exists() else None,
        },
        "p06_inputs": {
            name: {
                "present": (P06_DIR / name).exists(),
                "sha256": _sha(P06_DIR / name) if (P06_DIR / name).exists() else None,
                "expected_sha256": expected,
                "matches": (P06_DIR / name).exists() and _sha(P06_DIR / name) == expected,
            }
            for name, expected in EXPECTED_P06.items()
        },
    }


def analyze(roots: list[Path], *, max_depth: int = 5) -> dict[str, Any]:
    exact = search.find_exact_items(roots, max_depth=max_depth)
    p06 = search.inventory_p06_packages(roots, max_depth=max_depth)
    increment = verify_increment_folder(INCREMENT_FOLDER)
    problems = []
    if exact["files"]["brian_dec15_complete_handover_zip"]["present"]:
        problems.append("complete handover zip located; review exact bytes before closure")
    if exact["files"]["brian_dec15_research_increment_zip"]["present"]:
        matches = exact["files"]["brian_dec15_research_increment_zip"]["matches"]
        if not matches:
            problems.append("research increment zip present flag without matches")
    for item in exact["files"].values():
        if item["present"] != bool(item["matches"]):
            problems.append(f"{item['target_name']}: present flag mismatch")
    if increment.get("present") and not increment.get("all_declared_files_verified"):
        problems.append("December 15 research increment manifest mismatch")
    if any(not item["matches"] for item in increment.get("p06_inputs", {}).values()):
        problems.append("P06 input hash mismatch")
    return {
        "schema": SCHEMA,
        "classification": "BOUNDED_LOCAL_MATERIALS_SEARCH_WITH_HASH_VERIFICATION_NOT_GLOBAL_ABSENCE_PROOF",
        "searched_roots": [str(root) for root in roots],
        "exact_items": exact["files"],
        "directory_targets": exact["dirs"],
        "p06_package_inventory": p06,
        "december15_research_increment_package": increment,
        "reconciliation": {
            "complete_handover_zip_present": exact["files"][
                "brian_dec15_complete_handover_zip"]["present"],
            "research_increment_zip_present": exact["files"][
                "brian_dec15_research_increment_zip"]["present"],
            "start_here_html_present": exact["files"][
                "brian_dec15_start_here_html"]["present"],
            "combined_operational_repair_patch_present": exact["files"][
                "combined_operational_repair_patch"]["present"],
            "implementation_and_research_directory_present": exact["dirs"][
                "brian_dec15_implementation_and_research"]["present"],
            "verified_increment_equivalent_bytes": bool(increment.get("all_declared_files_verified")),
            "no_unseen_package_bytes_invented": True,
        },
        "checks": problems,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", action="append", type=Path, required=True)
    parser.add_argument("--max-depth", type=int, default=5)
    parser.add_argument("--out-json", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    report = analyze(args.root, max_depth=args.max_depth)
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n",
                             encoding="utf-8", newline="\n")
    if args.check and report["checks"]:
        print(json.dumps(report["checks"], indent=2))
        return 2
    print(json.dumps({
        "reconciliation": report["reconciliation"],
        "increment_verified": report["december15_research_increment_package"].get(
            "all_declared_files_verified"),
        "problems": report["checks"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
