# 01 — Path-allowlist checker (loop bounded-authority, §3)

**Lane:** reversible (new isolated infra module + its own test; no pipeline behaviour, no model-facing surface, no outward effect, no live state).

**What to build:** a pure function the harness can call to decide whether a set of changed file paths is inside the autonomous loop's authority. Given the paths a candidate change touches, it returns an *allow* verdict only when **every** path is permitted, and otherwise names each blocked path and the rule that blocked it — so the harness can stop-and-escalate (§3, §8). Fail-closed: a path allowed by nothing is denied, and a deny rule always beats an allow rule.

**Blocked by:** None — can start immediately.

**Status:** ready-for-agent

- [ ] `classify_change(paths)` returns a verdict with `.allowed` (bool) and `.blocked` (list of `(path, reason)`).
- [ ] A change set is allowed iff every path is allowed; one blocked path blocks the set.
- [ ] Deny rules override allow rules (e.g. `src/` is allowed but `src/surface_preflight.py` is denied → blocked).
- [ ] Default-deny: a path matching no allow rule is blocked with a "default-deny" reason.
- [ ] The forbidden set covers the middle/outward lanes from §3: `rubrics/`, `prompts/`, the mechanical-check files, `run_suites.py`, `.github/`, `dispatcher/`.
- [ ] Pure: no I/O, no network, importable anywhere.
