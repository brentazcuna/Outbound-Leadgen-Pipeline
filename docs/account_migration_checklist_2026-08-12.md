# Account migration checklist — what travels, what doesn't

**Written 2026-08-12.** Inventory taken from this machine on that date. Lists
**names and locations only — no secret values appear in this file, and none
should ever be added to it.**

## RESOLVED 2026-08-12: same machine, same user. Almost nothing to do.

**Brent confirmed the new account is on this machine.** Verified the same day:
**nothing under `C:\Users\agent\.claude\` is namespaced by Claude account.**
Everything is keyed by **project path** (`projects/C--Users-agent-Claude-Code-Folder`)
or by session/task/process id.

**Therefore Tier 1 and Tier 2 below carry over automatically. No copying is
required.** The only work is **Tier 3 — reconnecting the connectors.**

**`gh` CLI auth is also unaffected** — it belongs to the GitHub account and the
machine, not to Claude.

**Tier 4 is unaffected** — the pipeline's secrets live in GitHub Actions.

The copy instructions later in this file are retained for a **future** move to a
different machine or a different Windows user, where they would apply. **They do
not apply to this migration.**

---

**The question that decides which path applies:** is the new account on the
**same Windows machine and user** (`C:\Users\agent`)?

- **Same machine + same user** → Tier 1 and Tier 2 carry over **for free**.
  Only Tier 3 (connectors) needs redoing. ← **this migration**
- **Different machine or user** → Tier 2 must be copied by hand, and the memory
  directory needs renaming (§2a).

---

## Tier 1 — Already in the repo. Nothing to do.

These travel with a `git clone` or a folder copy.

| What | Where |
|---|---|
| Project instructions | `CLAUDE.md` |
| All planning/measurement docs | `docs/` — 40+ files |
| **The two project skills** | `.claude/skills/breaker-triage/`, `.claude/skills/rubric-patcher/` — **tracked in git** (4 files), confirmed 2026-08-12 |
| Pipeline code, workflows, rubrics, prompts | `src/`, `.github/workflows/`, `rubrics/`, `prompts/` |
| **This session's output** | `docs/keyword_expansion_plan_2026-08-12.md`, `docs/session_handoff_2026-08-12_keyword_expansion.md` — commit `c0e2918` |

**Caveat: 11 docs in `docs/` are untracked** (`git status --short docs/`). They
exist on disk and are readable, but a `git clone` will **not** bring them. If
the new account is on another machine, **copy the folder, don't clone** — or
commit them first.

---

## Tier 2 — On this machine, outside the repo. Copyable.

### 2a. Memory — 21 files

```
C:\Users\agent\.claude\projects\C--Users-agent-Claude-Code-Folder\memory\
```

**The directory name is derived from the project path.** `C--Users-agent-Claude-Code-Folder`
is `C:\Users\agent\Claude Code Folder` with separators replaced. **If the new
machine puts the repo anywhere else, memory will not load** — the folder must be
renamed to match the new path's encoding.

Includes `MEMORY.md` (the index loaded every session) plus 20 memory files, among
them the ones that matter most here: `session-handoff-2026-08-11`,
`scrape-stage-guide-read-first`, `supply-is-the-binding-constraint`,
`apify-zero-run-cost-signature` (new this session), `shared-working-dir-hazard`,
`bulk-sheet-analysis-has-no-local-creds`.

### 2b. Global skills — 22

```
C:\Users\agent\.claude\skills\
```

`ask-matt · code-review · codebase-design · diagnosing-bugs · domain-modeling ·
grill-me · grill-with-docs · grilling · handoff · implement ·
improve-codebase-architecture · prototype · research ·
resolving-merge-conflicts · setup-matt-pocock-skills · tdd · teach · to-spec ·
to-tickets · triage · wayfinder · writing-great-skills`

**Standing hazard, already in memory as `mattpocock-skills-must-stay-available`:
a bulk harness install buried these once. Check this directory before installing
any skill bundle on the new account.**

**Note on visibility.** Roughly half of these carry
`disable-model-invocation: true` in their SKILL.md frontmatter —
`improve-codebase-architecture` is one. They are **user-invocable by typing
`/name` but invisible to the model**, which is why a session may report a skill
"doesn't exist" when it is on disk. **Type the slash command; don't ask whether
it exists.**

### 2c. Project-local Claude config — NOT tracked in git

```
C:\Users\agent\Claude Code Folder\.claude\
```

| Path | Contents | Tracked? |
|---|---|---|
| `skills/breaker-triage`, `skills/rubric-patcher` | project skills | **yes** |
| `skills/ecc`, `ecc/` | ecc tooling | no |
| `hooks/` | `hooks.json`, `memory-persistence/`, README | **no** |
| `mcp-configs/mcp-servers.json` | 34 stdio/http server definitions | **no** |
| `scripts/` | `auto-update.js`, `harness-audit.js`, `skills-health.js`, `setup-package-manager.js`, `hooks/`, `lib/` | **no** |
| `settings.local.json` | a `permissions` block | **no** |
| `worktrees/` | git worktrees — **do not copy**, regenerate | no |

**`hooks/memory-persistence` is the one to not lose** — it is what keeps memory
writing across sessions.

### 2d. Global settings

```
C:\Users\agent\.claude\settings.json
```

Currently one key: `agentPushNotifEnabled: true`. Trivial to recreate.

---

## Tier 3 — Account-bound. CANNOT be copied. Must be reconnected.

These are OAuth connectors tied to the Claude account
(`derekaihuddleup@gmail.com`). **Copying files will not bring them.** Each must
be reconnected from the new account's connector settings.

**Used in this project's work:**

| Connector | What it is used for | Criticality |
|---|---|---|
| **Apify** | the scrape stage — actor runs, run history, datasets | **essential** |
| **Google Sheets** | reading `Comment_Review_Queue`, Config tab, Scored Posts | **essential** — the dry-pipeline measurement came from here |
| **Unipile** | posting endpoint checks | high |
| Gmail / Google Calendar / Google Drive | Derek updates, KB reading | medium |
| Figma, Attio, Minutes | not used in scrape-stage work | low |

**Also account- or machine-bound and not copyable:**

- **`gh` CLI auth.** Needed for `gh workflow enable/disable`, `gh run list`, and
  every reliability measurement in the guide. Re-auth with `gh auth login`.
- **The `.claude/mcp-configs/mcp-servers.json` set (34 servers)** is a *separate*
  list from the connectors that were actually live this session. Do not assume
  copying that file restores anything.

---

## Tier 4 — Credentials. Never copy, never paste into a file.

**No credential files exist on this machine** — verified 2026-08-12, there is no
`.env`, no service-account JSON, no token file in the project. The pipeline runs
in GitHub Actions and reads its secrets there.

**Secrets referenced by the workflows** (names only):

`ANTHROPIC_API_KEY` · `APIFY_TOKEN` · `GOOGLE_SERVICE_ACCOUNT_JSON` ·
`UNIPILE_API_KEY` · `UNIPILE_DSN` · `GITHUB_TOKEN` (per-run, automatic)

**These live in the GitHub repository's Actions secrets and are unaffected by a
Claude account change.** The new account needs **GitHub access to the repo**, not
copies of the secrets. Do not export them, do not place them in any doc, and do
not ask an assistant to move them.

**Environment variables the local scripts read** are mostly run-time switches
(`KEYWORD_CANDIDATES_CONFIRM_SCRAPE`, `RESCORE_CONFIRM`, `PROBE_CONFIRM`, …) —
those are spend gates you set per-invocation, not stored config.

---

## The copy, if the new account is on a different machine

Copy these three trees, then rename the memory folder to match the new repo path:

```
C:\Users\agent\.claude\skills\
C:\Users\agent\.claude\settings.json
C:\Users\agent\.claude\projects\C--Users-agent-Claude-Code-Folder\memory\
```

plus the untracked parts of the project's own `.claude\` (`hooks`,
`mcp-configs`, `scripts`, `settings.local.json`, `ecc`) — and **copy the repo
folder rather than cloning it**, so the 11 untracked docs come along.

**Do not copy:** `.claude\worktrees\`, `.claude\sessions\`,
`.claude\shell-snapshots\`, `.claude\backups\`, `.claude\session-env\`.

---

## First things to verify on the new account

1. `MEMORY.md` loads — if the session does not mention prior context, the memory
   folder name does not match the new path (§2a).
2. `/rubric-patcher` and `/breaker-triage` resolve — these are the two skills
   this project's rules require for any config edit.
3. `/improve-codebase-architecture` resolves when typed.
4. Apify and Google Sheets connectors respond.
5. `gh workflow list --all` runs.

**Then read `docs/session_handoff_2026-08-12_keyword_expansion.md` — the pipeline
is dry and waiting on a human.**
