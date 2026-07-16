"""Shared core for proof-of-done: contract loading, sealing, verification, reporting.

Everything is Python 3.9+ stdlib. No third-party dependencies.
"""

import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

POD_DIR_NAME = ".pod"
CONTRACT = "contract.json"
LOCK = "contract.lock"
STATE = "state.json"
REPORT = "report.md"
EVIDENCE_DIR = "evidence"

DEFAULT_TIMEOUT = 300  # seconds per verify command
DEFAULT_MAX_ATTEMPTS = 20
OUTPUT_TAIL_CHARS = 2000  # how much command output to keep as evidence


class ContractError(Exception):
    pass


def find_pod_dir(start):
    """Walk up from `start` looking for a .pod directory. Returns Path or None."""
    cur = Path(start).resolve()
    for candidate in [cur, *cur.parents]:
        pod = candidate / POD_DIR_NAME
        if pod.is_dir():
            return pod
        # Don't escape the repo/home boundary
        if (candidate / ".git").exists() or candidate == Path.home():
            break
    return None


def load_contract(pod_dir):
    path = pod_dir / CONTRACT
    if not path.is_file():
        raise ContractError(f"no contract at {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise ContractError(f"contract.json is not valid JSON: {e}")
    validate_contract(data)
    return data


def validate_contract(data):
    if not isinstance(data, dict):
        raise ContractError("contract must be a JSON object")
    if not data.get("task") or not isinstance(data["task"], str):
        raise ContractError('contract needs a non-empty "task" string')
    criteria = data.get("criteria")
    if not isinstance(criteria, list) or not criteria:
        raise ContractError('contract needs a non-empty "criteria" array')
    seen = set()
    for c in criteria:
        if not isinstance(c, dict):
            raise ContractError("each criterion must be an object")
        cid = c.get("id")
        if not cid or not isinstance(cid, str):
            raise ContractError('each criterion needs an "id"')
        if cid in seen:
            raise ContractError(f"duplicate criterion id: {cid}")
        seen.add(cid)
        if not c.get("desc") or not isinstance(c["desc"], str):
            raise ContractError(f'{cid}: needs a "desc" string')
        if not c.get("verify") or not isinstance(c["verify"], str):
            raise ContractError(f'{cid}: needs a "verify" shell command')
        if "timeout" in c and (not isinstance(c["timeout"], int) or c["timeout"] <= 0):
            raise ContractError(f'{cid}: "timeout" must be a positive integer')
    ma = data.get("max_attempts", DEFAULT_MAX_ATTEMPTS)
    if not isinstance(ma, int) or ma <= 0:
        raise ContractError('"max_attempts" must be a positive integer')
    gt = data.get("timeout", DEFAULT_TIMEOUT)
    if not isinstance(gt, int) or gt <= 0:
        raise ContractError('"timeout" must be a positive integer (seconds)')


def contract_hash(pod_dir):
    return hashlib.sha256((pod_dir / CONTRACT).read_bytes()).hexdigest()


def seal(pod_dir):
    """Hash-lock the contract. After this, edits are denied and tampering is detected."""
    load_contract(pod_dir)  # must be valid before sealing
    lock = {"sha256": contract_hash(pod_dir), "sealed_at": _now_iso()}
    (pod_dir / LOCK).write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8")
    return lock


def seal_status(pod_dir):
    """Returns one of: 'unsealed', 'sealed', 'tampered', 'missing'."""
    if not (pod_dir / CONTRACT).is_file():
        return "missing"
    lock_path = pod_dir / LOCK
    if not lock_path.is_file():
        return "unsealed"
    try:
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
        expected = lock["sha256"]
    except (json.JSONDecodeError, KeyError):
        return "tampered"
    return "sealed" if contract_hash(pod_dir) == expected else "tampered"


def release(pod_dir):
    """Human escape hatch: remove the lock (and stale state)."""
    removed = False
    for name in (LOCK, STATE):
        p = pod_dir / name
        if p.exists():
            p.unlink()
            removed = True
    return removed


def load_state(pod_dir):
    path = pod_dir / STATE
    if path.is_file():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {"attempts": 0, "history": []}


def save_state(pod_dir, state):
    (pod_dir / STATE).write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def run_criteria(contract, pod_dir, attempt):
    """Run every criterion's verify command. Returns a list of result dicts."""
    project_root = pod_dir.parent
    evidence_dir = pod_dir / EVIDENCE_DIR / f"attempt-{attempt:03d}"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    default_timeout = contract.get("timeout", DEFAULT_TIMEOUT)
    results = []
    for c in contract["criteria"]:
        timeout = c.get("timeout", default_timeout)
        started = time.time()
        try:
            proc = subprocess.run(
                c["verify"],
                shell=True,
                cwd=str(project_root),
                capture_output=True,
                text=True,
                timeout=timeout,
                env={**os.environ, "POD_VERIFYING": "1"},
            )
            exit_code = proc.returncode
            output = (proc.stdout or "") + (proc.stderr or "")
            timed_out = False
        except subprocess.TimeoutExpired as e:
            exit_code = -1
            output = _decode(e.stdout) + _decode(e.stderr) + f"\n[timed out after {timeout}s]"
            timed_out = True
        duration = time.time() - started
        tail = output[-OUTPUT_TAIL_CHARS:]
        result = {
            "id": c["id"],
            "desc": c["desc"],
            "verify": c["verify"],
            "exit_code": exit_code,
            "passed": exit_code == 0,
            "timed_out": timed_out,
            "duration_s": round(duration, 2),
            "output_tail": tail,
        }
        (evidence_dir / f"{c['id']}.log").write_text(
            f"$ {c['verify']}\n(exit {exit_code}, {result['duration_s']}s)\n\n{tail}\n",
            encoding="utf-8",
        )
        results.append(result)
    return results


def write_report(pod_dir, contract, state, results, status):
    """Write report.md. status: 'PASSED' | 'FAILED (budget exhausted)' | 'IN PROGRESS'."""
    lines = [
        "# proof-of-done report",
        "",
        f"**Task:** {contract['task']}",
        f"**Status:** {status}",
        f"**Attempts:** {state['attempts']} / {contract.get('max_attempts', DEFAULT_MAX_ATTEMPTS)}",
        f"**Generated:** {_now_iso()}",
        "",
        "| Criterion | Result | Command | Exit | Time |",
        "|---|---|---|---|---|",
    ]
    for r in results:
        icon = "✅ pass" if r["passed"] else ("⏱ timeout" if r["timed_out"] else "❌ fail")
        lines.append(
            f"| {r['id']}: {r['desc']} | {icon} | `{_md_escape(r['verify'])}` "
            f"| {r['exit_code']} | {r['duration_s']}s |"
        )
    lines.append("")
    for r in results:
        if not r["passed"] or status != "PASSED":
            lines += [
                f"## {r['id']}: {r['desc']}",
                "",
                f"```console",
                f"$ {r['verify']}",
                r["output_tail"].rstrip() or "(no output)",
                "```",
                "",
            ]
    if state["history"]:
        lines += ["## Attempt timeline", ""]
        for h in state["history"]:
            failed = ", ".join(h["failed_ids"]) if h["failed_ids"] else "none"
            lines.append(f"- {h['ts']} — attempt {h['attempt']}: failed = {failed}")
        lines.append("")
    (pod_dir / REPORT).write_text("\n".join(lines), encoding="utf-8")


def record_attempt(pod_dir, state, results):
    state["attempts"] += 1
    state["history"].append(
        {
            "attempt": state["attempts"],
            "ts": _now_iso(),
            "failed_ids": [r["id"] for r in results if not r["passed"]],
        }
    )
    save_state(pod_dir, state)
    return state


def _now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def _md_escape(s):
    return s.replace("|", "\\|")


def _decode(b):
    if b is None:
        return ""
    if isinstance(b, bytes):
        return b.decode("utf-8", errors="replace")
    return b
