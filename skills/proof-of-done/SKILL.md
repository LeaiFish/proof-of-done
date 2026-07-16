---
name: proof-of-done
description: Use when the user asks for verifiable/proven completion of a coding task, mentions acceptance criteria or definition of done, complains about fake "all done" claims, or before long unattended/overnight agent runs — sets up an executable, sealed contract that gates completion.
---

# proof-of-done

False success — an agent claiming completion that doesn't match reality — accounts for
44–76% of agent failures in published benchmarks. The fix is structural, not behavioral:
make the finish line an executable check the agent cannot edit.

## When to use

- The user wants guarantees a task is *actually* finished (not narrated as finished).
- Before an unattended run (overnight, CI-like, `--dangerously-skip-permissions`).
- Any task where "done" can be expressed as commands that exit 0.

## How to run one

Follow the `/pod` command workflow (see `commands/pod.md` in this plugin):

1. Write `.pod/contract.json` — 3–7 criteria, each with an honest `verify` shell command.
   At least one must fail before you start (or the contract measures nothing).
2. Seal it: `python3 "$CLAUDE_PLUGIN_ROOT/bin/pod" seal`. After sealing, the contract is
   read-only for you; tampering is hash-detected and blocks completion.
3. Work. Check progress freely with `pod verify` (doesn't consume attempts).
4. End your turn to trigger the gate. Failures come back with output tails; fix the work.
   All-pass writes `.pod/report.md` with evidence. Budget exhaustion reports FAILED.

## Writing criteria that mean something

| Weak (rejected in review) | Strong |
|---|---|
| `echo done` | `python3 -m pytest tests/ -q` |
| `test -f newfile.py` alone | `python3 -c "from newmod import handler"` + a test run |
| "tests pass" only | tests pass **and** the new behavior is exercised end-to-end |

- Derive criteria from the user's words: every deliverable they named gets a criterion.
- A criterion the user can read and nod at beats a clever one-liner.
- Never write a criterion you plan to satisfy by weakening it — the seal makes that
  impossible anyway.

## Honesty rules

- If the budget exhausts, say the run FAILED and show `.pod/report.md`. Never reframe
  a FAILED report as success.
- If a criterion is wrong (genuinely mistaken, not merely hard), tell the human to run
  `pod release`, fix the contract together, and re-seal. You cannot and must not do
  this yourself.
