"""Fail-closed publication HALT gate for release and post-deploy acceptance.

Publication control is fail-closed: with no control event, publication is
blocked because no operator decision exists. The release gate additionally
requires the latest control action to be an explicit HALT. This script turns
both conditions into a machine check.

Usage:

    python ops/validation/publication_halt_verification.py --dsn "$DATABASE_URL"
    python ops/validation/publication_halt_verification.py --dsn "$DATABASE_URL" --json

Exit codes: 0 when the latest control action is HALT, 1 when it is not, 2 when
the control table cannot be read. Read-only: it never writes a control event.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import asdict
from datetime import datetime

import psycopg

from sports_edge_tennis.publication_control import load_publication_control_state


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsn", default=os.environ.get("DATABASE_URL"))
    parser.add_argument("--recovery-epoch", default=os.environ.get(
        "TENNIS_PUBLICATION_RECOVERY_EPOCH"
    ))
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if not args.dsn:
        print("missing --dsn or DATABASE_URL", file=sys.stderr)
        return 2
    epoch = None
    if args.recovery_epoch:
        try:
            epoch = datetime.fromisoformat(
                args.recovery_epoch.replace("Z", "+00:00")
            )
        except ValueError:
            print("invalid --recovery-epoch", file=sys.stderr)
            return 2
        if epoch.tzinfo is None or epoch.utcoffset() is None:
            print("--recovery-epoch requires an explicit timezone", file=sys.stderr)
            return 2

    try:
        with psycopg.connect(args.dsn, autocommit=True) as conn:
            state = load_publication_control_state(conn, recovery_epoch=epoch)
    except psycopg.Error as exc:
        print(
            f"PUBLICATION_HALT_GATE status=ERROR error={type(exc).__name__}",
            file=sys.stderr,
        )
        return 2

    halted = state.action == "HALT" and not state.enabled
    payload = {
        "halted": halted,
        "enabled": state.enabled,
        "action": state.action,
        "source": state.source,
        "actor": state.actor,
        "created_at": state.created_at.isoformat() if state.created_at else None,
        "reason": state.reason,
        # An empty history is the dangerous case: no operator has ever decided.
        "control_history_empty": state.action is None,
        "recovery_epoch": epoch.isoformat() if epoch else None,
        "obsolete_enable": state.action == "ENABLE" and not state.enabled,
    }
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True, default=str))
    else:
        print(
            "PUBLICATION_HALT_GATE "
            + f"halted={int(halted)} enabled={int(state.enabled)} "
            + f"action={state.action or 'NONE'} source={state.source or 'NONE'} "
            + f"control_history_empty={int(payload['control_history_empty'])}"
        )
    if not halted:
        if payload["obsolete_enable"]:
            print(
                "latest publication control action is an ENABLE recorded before "
                "the recovery epoch; it is obsolete. Record a new HALT and then "
                "a new operator ENABLE after recovery",
                file=sys.stderr,
            )
        elif payload["control_history_empty"]:
            print(
                "publication control has no events: record an explicit operator "
                "HALT before starting the runner on a new or restored database",
                file=sys.stderr,
            )
        else:
            print(
                "latest publication control action is not HALT",
                file=sys.stderr,
            )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
