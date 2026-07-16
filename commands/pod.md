---
description: Start a proof-of-done contract — define executable acceptance criteria, seal them, then work until they verifiably pass
argument-hint: [task description]
---

You are starting a **proof-of-done** run for this task:

> $ARGUMENTS

proof-of-done makes your completion claim verifiable: you define acceptance criteria as
executable shell commands BEFORE working, the contract gets sealed (hash-locked), and a
Stop hook re-runs every command whenever you try to finish — you will be bounced back
with the failures until all of them actually pass. You cannot edit the contract after
sealing; tampering is detected and blocks completion.

Follow these steps exactly:

## 1. Draft the contract

Think about what "done" means for this task in terms a shell command can check. Write
`.pod/contract.json` in the project root (create the directory if needed):

```json
{
  "task": "<one-line task summary>",
  "max_attempts": 20,
  "criteria": [
    { "id": "C1", "desc": "<human-readable outcome>", "verify": "<shell command, exit 0 = met>" },
    { "id": "C2", "desc": "...", "verify": "...", "timeout": 600 }
  ]
}
```

Rules for good criteria (the whole point is that they're honest):
- Every criterion must be **checkable by a command**, not by your own assertion.
  Good: `python3 -m pytest tests/ -q`, `npm run build`, `grep -q "export function foo" src/api.ts`,
  `curl -sf localhost:3000/health`. Bad: `true`, `echo done`, anything vacuous.
- Cover the *user's request*, not just "tests pass": if the task says "add a --json flag",
  add a criterion that actually exercises `mycli --json`.
- Include at least one criterion that would FAIL right now (otherwise the contract is
  not measuring this task).
- Prefer 3–7 criteria. Default per-command timeout is 300s; override with `"timeout"`.

## 2. Show the human and seal

Print the criteria as a short table for the user, then seal the contract:

```bash
python3 "$CLAUDE_PLUGIN_ROOT/bin/pod" seal
```

From this moment the finish line is fixed. Do not attempt to modify `.pod/` — edits are
denied and hash-verified.

## 3. Work

Do the task. To check your progress at any time without consuming an attempt:

```bash
python3 "$CLAUDE_PLUGIN_ROOT/bin/pod" verify
```

## 4. Finish

Just end your turn when you believe you're done. The Stop gate runs every criterion:
- If anything fails, you'll receive the exact failures — fix the work, not the contract.
- When everything passes, a report with evidence is written to `.pod/report.md`.
- If the attempt budget runs out, the run is honestly reported as FAILED. Do not
  "work around" this — surface it to the user.
