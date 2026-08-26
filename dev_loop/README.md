# `dev_loop/` — the autonomous overnight dev loop (#324)

A loop that picks a `ready-for-agent` ticket, does reversible-lane work, and
opens/merges a PR — designed so we can **trust the system, not the agent**
(#324 §2). Every consequential decision is pure and mutation-verified; every
side effect is injected and dry-run-gated. A wrong merge's worst case is
`git revert` + a red CI badge.

## The pass

```
select (§7) → plan (§7) → build in a worktree (§4) → publish (§8)
            → gather evidence (§6) → gate (§5/§6b) → act (§9) → tripwire (§8)
```

## The modules

| Module | Role | Key guard |
|---|---|---|
| `allowlist.py` | §3 path authority | deny beats allow; default-deny |
| `planner.py` | §7 criteria → `WorkPlan` | never invents criteria; no `verify` ⇒ park |
| `worker.py` | §4 build seam | isolated worktree; `run_worker` inert by default |
| `publish.py` | §8 push + open PR | dry-run default; push-before-PR |
| `harness.py` | §6 evidence gathering | red-green in a worktree; never the shared tree |
| `gate.py` | §5/§6b merge authority | deterministic-only authorises; review vetoes, never blesses; fail-closed |
| `orchestrator.py` | §4/§7/§9 control | ATTENDED default; tripwire HALTs |
| `adapters.py` | §4/§8 side effects | dry-run default; fail-closed evidence |
| `digest.py` | §8 operator summary | journal-sourced; action-first |
| `driver.py` | §4 capstone | composes all of the above; journals halts |

## Three switches, all off by default

1. **`DevLoop.live = False`** — nothing is pushed, opened, or merged.
2. **`run_worker = _inert_worker`** — the worker commits nothing.
3. **`config.tier = ATTENDED`** — even a green gate asks a human to merge.

A default `DevLoop` runs the whole pass and changes nothing outward.

## Turning it on (only when §9's gate is met)

Go-live is **earned, not declared** (§9), and gated on there being **≥ N pure-code
`ready-for-agent` tickets** — else the loop starves or drifts outward. When that
holds, and after attended dry-runs have shown its judgment is sound:

```python
loop = DevLoop(
    planner=make_planner(ticket_file_loader("dev_loop/tickets")),
    journal=Journal("attention.log"),
    run_worker=claude_cli_worker(),   # spawns `implement` on Claude Code PLAN usage
    live=True,                        # push / open PR / merge for real
    config=LoopConfig(tier=Tier.SEMI),
)
```

The worker runs via the `claude` CLI — **Claude Code plan usage, not a billed API
call**. Raise the tier (`ATTENDED → SEMI → HANDS_OFF`) only after the tripwire and
digest have proven they don't fire falsely and do catch real problems.

## Tests

Every module has an offline, mutation-verified suite (no secrets, no network, no
plan usage):

```
python -m dev_loop.test_allowlist   # …gate, harness, orchestrator, adapters,
                                     #  digest, worker, planner, publish, driver
```
