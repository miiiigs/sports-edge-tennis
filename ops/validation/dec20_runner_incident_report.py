"""Render the December 20 runner incident root-cause and remediation reports.

Reads the sanitized incident evidence JSON and the reviewed markdown procedures,
checks key consistency facts, substitutes the exact candidate commit/tree, and
writes offline HTML reports plus JSON/Markdown copies. No Railway/network/DB call.
"""
from __future__ import annotations

import argparse
import html
import json
import re
from pathlib import Path
from typing import Any


def _inline(text: str) -> str:
    text = html.escape(text)
    text = re.sub(r"`([^`]+)`", lambda m: f"<code>{m.group(1)}</code>", text)
    text = re.sub(r"\*\*([^*]+)\*\*", lambda m: f"<strong>{m.group(1)}</strong>", text)
    return text


def markdown_to_html(md: str, title: str) -> str:
    lines = md.replace("\r\n", "\n").splitlines()
    out: list[str] = []
    in_code = False
    in_list = False
    para: list[str] = []

    def flush_para():
        nonlocal para
        if para:
            out.append("<p>" + _inline(" ".join(para)) + "</p>")
            para = []

    def close_list():
        nonlocal in_list
        if in_list:
            out.append("</ul>")
            in_list = False

    for line in lines:
        if line.strip().startswith("```"):
            flush_para(); close_list()
            if in_code:
                out.append("</code></pre>")
                in_code = False
            else:
                out.append("<pre><code>")
                in_code = True
            continue
        if in_code:
            out.append(html.escape(line))
            continue
        s = line.strip()
        if not s:
            flush_para(); close_list()
            continue
        m = re.match(r"^(#{1,4})\s+(.*)$", s)
        if m:
            flush_para(); close_list()
            level = min(len(m.group(1)), 4)
            out.append(f"<h{level}>{_inline(m.group(2))}</h{level}>")
            continue
        if s.startswith("- "):
            flush_para()
            if not in_list:
                out.append("<ul>"); in_list = True
            out.append("<li>" + _inline(s[2:]) + "</li>")
            continue
        para.append(s)
    flush_para(); close_list()
    if in_code:
        out.append("</code></pre>")
    body = "\n".join(out)
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{html.escape(title)}</title>
<style>body{{font-family:Segoe UI,Arial,sans-serif;line-height:1.5;color:#172b3a;margin:24px auto;max-width:1050px;padding:0 24px}}
h1{{color:#123d53;border-bottom:2px solid #d8e2e8;padding-bottom:6px}}h2{{color:#123d53;margin-top:26px}}
code{{font-family:Consolas,monospace;font-size:13px;background:#eef3f6;padding:1px 4px}}
pre{{background:#162d3d;color:#eef6fa;padding:14px;border-radius:8px;white-space:pre-wrap;overflow-wrap:anywhere}}
@page{{size:A4;margin:14mm}}</style></head><body>{body}</body></html>"""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--evidence-json", type=Path, required=True)
    ap.add_argument("--root-cause-md", type=Path, required=True)
    ap.add_argument("--remediation-md", type=Path, required=True)
    ap.add_argument("--candidate-commit", required=True)
    ap.add_argument("--candidate-tree", required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    args = ap.parse_args(argv)
    ev = json.loads(args.evidence_json.read_text(encoding="utf-8"))
    failed = ev["failed_attempts_since_last_success"]
    if failed["observed_failed_hourly_deployments"] != 38:
        raise SystemExit("incident evidence failed: expected 38 failed deployments")
    if failed["failed_slate_requests"] != 114:
        raise SystemExit("incident evidence failed: expected 114 failed slates")
    if ev["runtime_exit_reason"]["exit_code"] != 2:
        raise SystemExit("incident evidence failed: expected exit 2")
    if not ev["database_and_halt_observation"]["forward_table_rows"] or any(ev["database_and_halt_observation"]["forward_table_rows"].values()):
        raise SystemExit("incident evidence failed: forward tables not empty")
    if ev["database_and_halt_observation"]["publication_control_counts"] != {"HALT": 1}:
        raise SystemExit("incident evidence failed: HALT control parity")
    root_md = args.root_cause_md.read_text(encoding="utf-8").replace("__CANDIDATE_COMMIT__", args.candidate_commit).replace("__CANDIDATE_TREE__", args.candidate_tree)
    rem_md = args.remediation_md.read_text(encoding="utf-8").replace("__CANDIDATE_COMMIT__", args.candidate_commit).replace("__CANDIDATE_TREE__", args.candidate_tree)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "Runner_Incident_Root_Cause_Report.html").write_text(
        markdown_to_html(root_md, "Runner incident root cause and remediation — 20 December 2026"),
        encoding="utf-8", newline="\n")
    (args.out_dir / "Runner_Remediation_and_Rollback_Procedure.html").write_text(
        markdown_to_html(rem_md, "Runner remediation and rollback procedure — 20 December 2026"),
        encoding="utf-8", newline="\n")
    (args.out_dir / "Runner_Incident_Root_Cause_Report.md").write_text(root_md, encoding="utf-8", newline="\n")
    (args.out_dir / "Runner_Remediation_and_Rollback_Procedure.md").write_text(rem_md, encoding="utf-8", newline="\n")
    (args.out_dir / "Runner_Incident_Root_Cause_Report.json").write_text(
        json.dumps(ev, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"rendered": True, "failed_deployments": 38, "failed_slates": 114,
                      "exit_code": 2, "candidate_commit": args.candidate_commit,
                      "candidate_tree": args.candidate_tree}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
