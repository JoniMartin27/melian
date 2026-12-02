"""CLI: run a command as a governed action.

.. code-block:: bash

   melian-govern --contract C-001 --action "pytest" \\
       --bus .melian/bus.jsonl -- pytest tests/ -q

The command runs wrapped by GovernedRunner: its events
(action.started/completed/failed) land on the persisted bus, with
the contract_id and the agent's identity. It is the instrument
that makes an agent's work on the repo observable.
"""
from __future__ import annotations

import argparse
import subprocess
import sys

from melian.core.bus import persist_bus, restore_bus  # noqa: E402
from melian.core.runner import GovernedRunner  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="melian-govern",
        description="Run a command as a governed action of the harness",
    )
    parser.add_argument("--contract", required=True,
                        help="contract_id to charge the action to")
    parser.add_argument("--action", required=True,
                        help="name of the action (e.g. 'pytest', 'commit')")
    parser.add_argument("--bus", required=True,
                        help="persisted bus .jsonl file")
    parser.add_argument("--agent", default="hermes-1",
                        help="identity of the acting agent")
    parser.add_argument("command", nargs=argparse.REMAINDER,
                        help="the command to run (after '--')")
    args, unknown = parser.parse_known_args(argv)
    if unknown and unknown != ["--"]:
        # if the command starts without '--', argparse put it in command
        pass
    cmd = [c for c in args.command if c != "--"]
    if not cmd:
        parser.error("missing command: melian-govern ... -- <command>")

    bus = restore_bus(args.bus)
    runner = GovernedRunner(bus=bus, agent_id=args.agent)

    def run_cmd():
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.stdout:
            print(r.stdout, end="")
        if r.stderr:
            print(r.stderr, end="", file=sys.stderr)
        if r.returncode != 0:
            raise RuntimeError(
                f"the command failed (exit {r.returncode}): {cmd}"
            )
        return r.stdout

    try:
        runner.action(args.action, run_cmd, contract_id=args.contract)
    except RuntimeError as e:
        # action.failed is already on the bus; exit with the real code
        persist_bus(bus, args.bus)
        return 1
    persist_bus(bus, args.bus)
    return 0


if __name__ == "__main__":
    sys.exit(main())
