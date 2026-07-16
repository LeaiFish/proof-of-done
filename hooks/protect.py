#!/usr/bin/env python3
"""PreToolUse hook: deny Edit/Write to anything under a *sealed* .pod directory.

The contract is the definition of done. Once sealed, the agent may not modify the
contract, the lock, the evidence, or the report through file tools. (Modification via
shell is detected instead: the Stop gate re-checks the contract hash on every attempt.)
Before sealing, writes are allowed — the agent needs to draft contract.json.
"""

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
import podlib  # noqa: E402

WRITE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}


def allow():
    sys.exit(0)


def deny(reason):
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": reason,
                }
            }
        )
    )
    sys.exit(0)


def main():
    if os.environ.get("POD_DISABLE") == "1":
        allow()
    try:
        data = json.load(sys.stdin)
    except json.JSONDecodeError:
        allow()

    if data.get("tool_name") not in WRITE_TOOLS:
        allow()

    tool_input = data.get("tool_input") or {}
    raw_path = tool_input.get("file_path") or tool_input.get("notebook_path")
    if not raw_path:
        allow()

    cwd = data.get("cwd") or os.getcwd()
    target = Path(raw_path)
    if not target.is_absolute():
        target = Path(cwd) / target
    target = target.resolve()

    pod_dir = podlib.find_pod_dir(cwd)
    if pod_dir is None:
        allow()
    pod_dir = pod_dir.resolve()

    if pod_dir not in [target, *target.parents]:
        allow()

    if podlib.seal_status(pod_dir) in ("sealed", "tampered"):
        deny(
            f"proof-of-done: {target.name} is under the sealed .pod contract and cannot "
            "be modified. The definition of done is fixed — make the verify commands "
            "pass instead. (Human escape hatch: `pod release`.)"
        )
    allow()


if __name__ == "__main__":
    main()
