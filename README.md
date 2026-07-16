# proof-of-done

**Your agent says it's done. Make it prove it.**

[![CI](https://github.com/LeaiFish/proof-of-done/actions/workflows/ci.yml/badge.svg)](https://github.com/LeaiFish/proof-of-done/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
![Python 3.9+ stdlib only](https://img.shields.io/badge/python-3.9%2B%20·%20zero%20deps-green)

[English](#why) · [中文](#中文)

A zero-dependency Claude Code plugin that turns "✅ All done!" from a vibe into a
verified fact: the agent writes executable acceptance criteria *before* working, the
contract gets hash-sealed so the agent can't move the goalposts, and a Stop hook re-runs
every check whenever the agent tries to finish — bouncing it back to work until the
criteria actually pass, or honestly reporting **FAILED** when the attempt budget runs out.

![demo](docs/demo.gif)

## Why

Coding agents are good at generating code and bad at knowing when they're done.
Published benchmarks find **false success accounts for 44–76% of agent failures** —
the agent writes "tests passing ✅" while the suite has syntax errors
([arXiv:2606.09863](https://arxiv.org/pdf/2606.09863)).

The known fix is structural: *make the finish line an executable test the agent is
forbidden from editing.* That's the whole product:

```
 /pod "add a --json flag to mycli"
        │
        ▼
 ┌─────────────────────┐    seal    ┌─────────────────────────┐
 │ .pod/contract.json  │───────────▶│ contract.lock (sha-256) │
 │ C1: pytest -q       │            │ agent edits: DENIED     │
 │ C2: mycli --json ok │            │ shell tampering: CAUGHT │
 └─────────────────────┘            └─────────────────────────┘
        │  agent works … tries to stop
        ▼
 ┌────────────────────────────────────────────────┐
 │ STOP GATE — runs every verify command          │
 │  ❌ C2 exit 1 → agent bounced back with output │◀─┐
 │  ✅ all pass  → .pod/report.md + stop allowed  │──┘  ≤ max_attempts
 │  💸 budget out → honest FAILED report          │
 └────────────────────────────────────────────────┘
```

No LLM judging the LLM. No cloud. No dependencies. Just your own test commands,
replayed by ~400 lines of stdlib Python, with evidence logs you can read over coffee.

## Install

```bash
claude plugin marketplace add LeaiFish/proof-of-done
claude plugin install proof-of-done@proof-of-done
```

## Use

```
/pod migrate the config loader to TOML and keep all existing tests green
```

(In headless mode, use the fully-qualified name: `claude -p "/proof-of-done:pod <task>"`.)

The agent drafts a contract like:

```json
{
  "task": "Migrate config loader to TOML",
  "max_attempts": 20,
  "criteria": [
    { "id": "C1", "desc": "Full test suite passes",        "verify": "python3 -m pytest -q" },
    { "id": "C2", "desc": "TOML config actually loads",    "verify": "python3 -c 'from app.config import load; assert load(\"config.toml\")'" },
    { "id": "C3", "desc": "No references to legacy YAML",  "verify": "! grep -rn 'yaml' app/config/" }
  ]
}
```

…shows it to you, seals it, and works. When it tries to declare victory prematurely:

```
proof-of-done: NOT done — 1/3 acceptance criteria failing (attempt 3/20). Keep working:

• C2: TOML config actually loads  [`python3 -c '…'` → exit 1]
  output tail:
  ModuleNotFoundError: No module named 'tomllib_compat'

Full evidence: .pod/evidence/attempt-003/ — fix the work, not the contract;
contract edits are blocked and detected.
```

When everything genuinely passes, you get `.pod/report.md`: per-criterion PASS/FAIL,
the exact commands, exit codes, durations, output tails, and the full attempt timeline.
Built for **unattended runs** — kick off an overnight task, read a truthful report in
the morning.

### CLI (optional, also what the agent uses)

```
pod init      # scaffold .pod/contract.json
pod seal      # hash-lock the contract
pod verify    # run all checks now (doesn't consume attempts)
pod status    # seal state, attempts, per-criterion ✓/✗
pod report    # print the latest evidence report
pod release   # human escape hatch: unseal to fix a wrong contract
```

## What stops the agent from cheating?

| Cheat | Counter |
|---|---|
| Edit the contract to weaken criteria | PreToolUse hook denies writes under sealed `.pod/` |
| Rewrite it via `bash` instead | Stop gate re-hashes the contract every attempt — mismatch blocks completion until restored |
| Claim done without running checks | The gate runs them itself; the agent's claims are irrelevant |
| Loop forever against an impossible contract | `max_attempts` budget → run ends as **FAILED**, loudly, with evidence |
| Write vacuous criteria (`verify: "true"`) upfront | The one honest gap — criteria are drafted by the agent, so they're **shown to you before sealing**, and every command appears verbatim in the report. proof-of-done makes self-deception structurally hard; a human glance at 5 lines of JSON handles bad faith. |

Also honest: verify commands run with your permissions, same trust level as the agent
itself. `POD_DISABLE=1` turns everything off.

## FAQ

**Does this replace tests?** No — it replays *your* checks at the only moment that
matters: when the agent claims completion.

**Works with `--dangerously-skip-permissions` / overnight runs?** That's the target use
case. Note Claude Code caps consecutive stop-hook blocks (currently 8) as its own loop
guard; combined with `max_attempts` you always terminate with an honest report.

**Other agents (Codex, Gemini CLI, …)?** The contract format and `pod` CLI are
agent-agnostic; the enforcement hooks are Claude Code's. Ports welcome — the whole
gate is one stdin-JSON script.

**Python version?** 3.9+, stdlib only.

**Platforms?** Developed and end-to-end tested on macOS; test suite runs on Linux in CI.
Windows is untested — the hooks invoke `python3`, so at minimum you need `python3` on
PATH. Reports welcome.

## Development

```bash
python3 -m unittest discover -s tests -v
```

CI runs the suite on Linux and macOS, Python 3.9 and 3.13.

---

## 中文

**你的 agent 说"完成了"。让它拿出证据。**

编码 agent 最大的问题不是写不出代码,而是**不知道自己有没有做完**:基准测试显示
44–76% 的 agent 失败是"假完成"——嘴上说测试全过,实际测试根本跑不起来
([arXiv:2606.09863](https://arxiv.org/pdf/2606.09863))。

proof-of-done 是一个零依赖的 Claude Code 插件,把"完成"变成结构性约束:

1. **先立契约**:开工前,agent 把验收标准写成可执行的 shell 命令(`.pod/contract.json`);
2. **封印**:契约被 SHA-256 锁定——agent 改不了终点线,文件工具的修改会被拒绝,
   绕道 shell 篡改会在哈希校验时被抓;
3. **完成即验证**:agent 每次想结束,Stop hook 就真的把所有验证命令跑一遍,
   有失败就连同输出打回去继续干;
4. **诚实报告**:全部通过才放行并生成带证据的 `.pod/report.md`;尝试次数用尽则
   如实标记 **FAILED**——绝不无限循环,也绝不粉饰。

专为**无人值守**设计:睡前丢一个任务,早上读到的是一份可信的证据报告,
而不是一句"全部搞定✅"。

安装:

```bash
claude plugin marketplace add LeaiFish/proof-of-done
claude plugin install proof-of-done@proof-of-done
```

使用:`/pod <任务描述>`,其余交给契约。

## License

MIT
