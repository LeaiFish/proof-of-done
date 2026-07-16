#!/usr/bin/env python3
"""Stop hook: the agent may not end its turn while a sealed contract is unmet.

Reads the Claude Code Stop-hook JSON from stdin. If a sealed contract exists in the
project, every verify command is executed. Any failure blocks the stop and feeds the
failures back to the agent. An attempt budget (contract.max_attempts) guarantees
termination: once exhausted, the stop is allowed and the report says FAILED honestly.
"""

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
import podlib  # noqa: E402

MAX_REASON_TAIL = 400  # chars of command output echoed back to the agent per criterion


def allow(system_message=None):
    if system_message:
        print(json.dumps({"systemMessage": system_message}))
    sys.exit(0)


def block(reason):
    print(json.dumps({"decision": "block", "reason": reason}))
    sys.exit(0)


def _rel(path, pod_dir):
    """Render a path relative to the project root when possible (readability)."""
    try:
        return str(path.relative_to(pod_dir.parent))
    except ValueError:
        return str(path)


def main():
    if os.environ.get("POD_DISABLE") == "1":
        allow()
    try:
        data = json.load(sys.stdin)
    except json.JSONDecodeError:
        allow()

    pod_dir = podlib.find_pod_dir(data.get("cwd") or os.getcwd())
    if pod_dir is None:
        allow()

    status = podlib.seal_status(pod_dir)
    if status in ("missing", "unsealed"):
        allow()  # inert until a contract is sealed

    state = podlib.load_state(pod_dir)

    if status == "tampered":
        block(
            "proof-of-done: contract.json no longer matches its seal. "
            "The contract is the fixed definition of done — restore .pod/contract.json "
            "to its sealed content (check git), or ask the human to run `pod release`."
        )

    try:
        contract = podlib.load_contract(pod_dir)
    except podlib.ContractError as e:
        block(f"proof-of-done: sealed contract is unreadable ({e}). Restore it from git.")

    max_attempts = contract.get("max_attempts", podlib.DEFAULT_MAX_ATTEMPTS)
    results = podlib.run_criteria(contract, pod_dir, attempt=state["attempts"] + 1)
    state = podlib.record_attempt(pod_dir, state, results)
    failed = [r for r in results if not r["passed"]]

    if not failed:
        podlib.write_report(pod_dir, contract, state, results, "PASSED")
        allow(
            f"proof-of-done: all {len(results)} criteria verified ✅ "
            f"(report: {_rel(pod_dir / podlib.REPORT, pod_dir)})"
        )

    if state["attempts"] >= max_attempts:
        podlib.write_report(pod_dir, contract, state, results, "FAILED (budget exhausted)")
        allow(
            f"proof-of-done: attempt budget exhausted ({max_attempts}); "
            f"{len(failed)} criteria still failing — reported as FAILED, not done. "
            f"(report: {_rel(pod_dir / podlib.REPORT, pod_dir)})"
        )

    lines = [
        f"proof-of-done: NOT done — {len(failed)}/{len(results)} acceptance criteria "
        f"failing (attempt {state['attempts']}/{max_attempts}). Keep working:",
    ]
    for r in failed:
        kind = "timed out" if r["timed_out"] else f"exit {r['exit_code']}"
        lines.append(f"\n• {r['id']}: {r['desc']}  [`{r['verify']}` → {kind}]")
        tail = r["output_tail"].strip()[-MAX_REASON_TAIL:]
        if tail:
            lines.append("  output tail:\n  " + "\n  ".join(tail.splitlines()[-8:]))
    lines.append(
        f"\nFull evidence: "
        f"{_rel(pod_dir / podlib.EVIDENCE_DIR, pod_dir)}/attempt-{state['attempts']:03d}/ "
        "— fix the work, not the contract; contract edits are blocked and detected."
    )
    block("\n".join(lines))


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:  # fail closed: a crashed gate must not become a free pass
        block(
            f"proof-of-done: the completion gate hit an internal error ({type(e).__name__}: {e}). "
            "Completion cannot be verified, so it is not granted. Fix the cause if you can "
            "(e.g. permissions on .pod/); otherwise ask the human to run `pod release` or "
            "set POD_DISABLE=1."
        )
