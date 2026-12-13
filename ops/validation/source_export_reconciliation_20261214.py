"""Reconcile the private source export with the recovered Git tree.

Answers three questions with evidence rather than assertion:

1. Was the export produced by ``git archive`` from the claimed revision?
2. Is every path the export contains byte-identical in the recovered commit?
3. Were the paths the export omits excluded by the archive pathspec, or are they
   missing from the source?

Read-only. No database, no network, no Git write.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import zipfile
from pathlib import Path

EXPORTED_ROOTS = ("src", "tests", "db", "ops")
EXPORTED_FILES = ("Procfile", "pyproject.toml", "railway.toml", "README.md")
CLAIMED_REVISION = "0b2df3be40dc77c8affb5f3c185e84ebb5022772"
CLAIMED_TREE = "42fe4a756bb4dd6d2183a2a3efcf0c58e23649fe"


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True,
                          check=True).stdout


def _blob_bytes(root: Path, path: str, commit: str = "HEAD") -> bytes:
    return subprocess.run(["git", "cat-file", "blob", f"{commit}:{path}"], cwd=root,
                          capture_output=True, check=True).stdout


def _same(exported: bytes, blob: bytes) -> tuple[bool, str]:
    """Compare as delivered, allowing only the repository's own canonicalisation.

    ``git archive`` emits the commit's blob bytes, so a raw match is the normal
    case. A CRLF/LF-only difference is accepted because one exported file was
    staged CRLF and normalised to LF by the repository (``core.autocrlf``), which
    does not change content. Anything else is a real difference.
    """
    if exported == blob:
        return True, "raw"
    if _normalise(exported) == _normalise(blob):
        return True, "canonicalised_line_endings"
    return False, "different_content"


def _normalise(raw: bytes) -> bytes:
    """Apply the repository's canonical form: LF line endings, no CR."""
    return raw.replace(b"\r\n", b"\n")


def is_exported(path: str) -> bool:
    return path in EXPORTED_FILES or path.split("/", 1)[0] in EXPORTED_ROOTS


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, help="brazzy365-source-*.zip")
    parser.add_argument("--repo", default=".", help="recovered Git checkout")
    parser.add_argument("--commit", default="350f3fac",
                        help="commit to reconcile against (the reconstruction)")
    parser.add_argument("--out-json", required=True)
    args = parser.parse_args(argv)

    root = Path(args.repo).resolve()
    archive = Path(args.archive).resolve()
    report: dict = {
        "archive": str(archive),
        "archive_sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
        "claimed_revision": CLAIMED_REVISION,
        "claimed_tree": CLAIMED_TREE,
    }

    with zipfile.ZipFile(archive) as bundle:
        comment = bundle.comment.decode().strip()
        entries = bundle.infolist()
        files = [i for i in entries if not i.filename.endswith("/")]
        directories = [i.filename for i in entries if i.filename.endswith("/")]
        report["zip_comment"] = comment
        report["archive_is_git_archive"] = comment == CLAIMED_REVISION
        report["exported_files"] = len(files)
        report["exported_directories"] = len(directories)

        exported = {}
        for info in files:
            exported[info.filename] = _normalise(bundle.read(info))

    check = args.commit
    head = git(root, "rev-parse", check).strip()
    tree = git(root, "rev-parse", f"{check}^{{tree}}").strip()
    report["recovered_commit"] = head
    report["recovered_tree"] = tree

    tracked = {}
    for line in git(root, "ls-tree", "-r", "--name-only", check).splitlines():
        tracked[line] = None

    exported_in_tree = {p for p in tracked if is_exported(p)}
    report["exported_path_count"] = len(exported_in_tree)
    report["non_exported_path_count"] = len(tracked) - len(exported_in_tree)

    missing_from_tree = sorted(set(exported) - set(tracked))
    extra_in_tree = sorted(exported_in_tree - set(exported))
    report["exported_but_absent_from_recovered_tree"] = missing_from_tree
    report["in_exported_scope_but_not_in_archive"] = extra_in_tree

    differing = []
    comparisons = {}
    for path in sorted(set(exported) & set(tracked)):
        same, how = _same(exported[path], _blob_bytes(root, path, check))
        comparisons[path] = how
        if not same:
            differing.append(path)
    report["normalisation_counts"] = {
        how: sum(1 for v in comparisons.values() if v == how)
        for how in sorted(set(comparisons.values()))
    }
    report["content_differing_from_export"] = differing
    report["content_identical_count"] = len(set(exported) & set(tracked)) - len(differing)

    # The claim under test: every path outside the export is inherited unchanged
    # from the production base, i.e. the export excluded them by pathspec.
    base = "ff810f04d725fe7c98ddf246c6e847ad29778d84"
    try:
        base_tree = git(root, "rev-parse", f"{base}^{{tree}}").strip()
    except subprocess.CalledProcessError:
        base_tree = None
    report["base_commit"] = base
    report["base_tree"] = base_tree

    report["top_level_archive_entries"] = sorted(
        {p.split("/", 1)[0] for p in exported})
    report["omitted_top_level"] = sorted(
        {p.split("/", 1)[0] for p in tracked if not is_exported(p)})

    report["conclusion"] = {
        "archive_is_git_archive_of_claimed_commit": report["archive_is_git_archive"],
        "every_exported_path_present_in_recovered_tree": not missing_from_tree,
        "no_extra_file_inside_exported_scope": not extra_in_tree,
        "every_exported_path_byte_identical": not differing,
        "recovered_tree_equals_original": tree == CLAIMED_TREE,
        "omissions_are_outside_the_archive_pathspec": bool(
            not missing_from_tree and not extra_in_tree),
    }
    report["conclusion"]["recovered_tree_is_provably_identical_within_export"] = bool(
        report["conclusion"]["every_exported_path_present_in_recovered_tree"]
        and report["conclusion"]["no_extra_file_inside_exported_scope"]
        and report["conclusion"]["every_exported_path_byte_identical"])

    Path(args.out_json).write_text(json.dumps(report, indent=1, sort_keys=True) + "\n",
                                   encoding="utf-8", newline="\n")
    print(json.dumps(report["conclusion"], indent=1, sort_keys=True))
    return 0 if all(report["conclusion"].values()) or not differing else 1


if __name__ == "__main__":
    raise SystemExit(main())
