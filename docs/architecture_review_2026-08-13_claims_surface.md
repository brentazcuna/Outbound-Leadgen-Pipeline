# Architecture review — the claim-about-code surface (2026-08-13)

**Scoped to PR #123**, *"Name the scrape concepts, correct three stale claims,
pin the spend gates."* Read at `origin/master` `14eaa86`. Run via
`/improve-codebase-architecture`; the HTML report was written to the OS temp
directory and **will not survive**, which is why this file exists.

**Candidate 1 SHIPPED as P88** (`check_domain_glossary`, PR #124). The other
five are recorded here so they are not lost. **None of them is scheduled.
Nothing below should be started because you found this file** — same rule as
`handoff_scrape_seam_refactor_2026-08-12.md`.

**This is the SECOND architecture review and it is a DIFFERENT six.** The first
(scrape → scoring) recorded its candidates in
`docs/handoff_scrape_seam_refactor_2026-08-12.md`, "Where the architecture
review lives". Those five are still open and are **not** duplicated here. Read
both lists before concluding something is unclaimed.

## The one thing every candidate has in common

#123's own thesis: **a claim that was true when written, went false, and was
never re-read.** Every item below is a fact about the code that is *restated*
somewhere instead of *derived* from one interface. That is the property to
check a proposal against — not "is this tidier".

---

## 2. The spend gate is a convention pinned by grepping source

**Strong.** `keyword_yield.py` · `measure_keyword_candidates.py` ·
`scrape_probe.py` · `tests_logic.py:8441-8489`

The invariant "gates live at the call site, never inside `run_pass`" is real and
correct. It is enforced by `inspect.getsource(run_pass)` scanned for four
literal tokens (`os.environ`, `getenv`, `CONFIRM`, `_DEEP`), plus a
disjointness check at `tests_logic.py:8471` that **compares two hardcoded
literal sets of gate names**. Rename a gate in either script and the sets are
still disjoint — the check passes while describing gates that no longer exist.
Existence is pinned separately by substring, so a rename does fail *somewhere*;
the disjointness claim itself is restated rather than derived. **#123's fix
reproduces, in miniature, the disease #123 fixed.**

Two further asymmetries, both measured 2026-08-13:

- The two scripts differ in gate *mechanism*. `measure_keyword_candidates`
  reads its gates into module globals at import (`:157-158`) and checks them at
  `:656` / `:703`; `keyword_yield` reads inside `main()` (`:477-478`) and checks
  at `:494` / `:548`. A shared body inherits whichever shape it is written into.
- Unset behaviour disagrees across seven harnesses: `return 2` and spend nothing
  (the two keyword scripts) vs `return 0` plus a dry-run report
  (`rescore_sample`, `score_roster_sample`, `probe_generation`,
  `test_stem_ablation`).

**Shape of the fix:** one `SpendGate` module. `require()` returns an opaque
authorization that the shared `run_pass` takes as a parameter, so an ungated
call cannot reach a billed run. Gate names live in the module's registry, so the
disjointness test *derives* them. Two adapters exist today — a real seam, not a
hypothetical one.

**Scope warning.** This sits on decision 5 of
`handoff_scrape_seam_refactor_2026-08-12.md`, whose eight decisions are settled
and **not open for re-litigation**, and whose risk 3 says *"do not simplify a
gate into the shared body."* This candidate honours that — it moves the gate
further **out**, not in. It should land **with** that refactor, on Brent's word,
not before it.

### 2a. `scrape_probe.py` has no confirmation gate at all — ACT ON THIS SEPARATELY

Not a refactor and not blocked by anything. `scrape_probe.py` spends Apify money
with only `budget_ok()` (`:402-438`, called at `:598`), which is **documented
fail-open**: an unreachable endpoint or an unexpected response shape returns
`True` and proceeds. `PROBE_MODE` defaults to `"live"` (`:579`). There is nothing
to leave unset — **a bare run spends.** No test names this, because the spend-gate
tests assert on the two scripts that *have* gates.

---

## 3. Parity checking is implemented twelve times inline

**Strong.** `tests_logic.py` · `src/surface_preflight.py` · `sheet_maintenance.py`

`surface_preflight` is the deep version of this idea and now has ten checks
behind one `check_surfaces() -> list[str]`, with stable problem strings and one
frozen equality baseline. Outside it, the same idea — *assert a fact about code
by scanning its text* — is re-implemented inline, each with its own regex style,
failure string and escape hatch:

`tests_logic.py:344`, `660-697` (the load-bearing `MODEL_KEYS_CONSUMED` pair),
`1063-1065`, `4743-4785` (the repo-wide raw-rubric-read scan), `4899-4906`,
`5002-5009`, `5181-5183`, `6394-6462` (`KNOWN_A1_LITERALS` — **a second frozen
baseline, its own comment says it is "modeled on `KNOWN_SURFACE_PROBLEMS`"**),
`8357-8397`, `8425-8489`, `9494-9513`, `9514-9566`, `9573-9592`. Plus
`sheet_maintenance.report_version_strings` (`:258-289`), a third implementation
of version-vs-prose parity aimed at the live sheet.

**Shape of the fix:** a sibling module with `surface_preflight`'s exact contract
— pure functions, injectable text, stable strings, argument-free in production,
one `list[str]` entry point, one frozen baseline. `tests_logic` then holds one
assertion instead of twelve.

**Do not fold these into `surface_preflight` itself.** That module's docstring
scopes it to the surfaces that define how comments are generated and scored, and
widening it to "any parity claim in the repo" would cost that scope for nothing.
A sibling with the same contract is the change.

---

## 4. A floor that cannot say what it counts

**Worth exploring.** `run_suites.py`

Measured at `14eaa86`, before P88: **950 lines, 880 of them comment or blank** —
70 lines of code around three `(file, floor)` tuples (`:163`, `:897`, `:898`)
and `run_one` (`:907`). The floor changelog is git history transcribed into the
file it describes.

The sharper problem is not the ratio. **One integer per file cannot distinguish
a check that was deleted from one that was renamed**, and growth anywhere masks
a collapse elsewhere. The rationale that makes each floor meaningful lives only
in the comment beside it.

**Shape of the fix:** the suite emits named group counts; `run_suites` floors per
group, so a group that empties fails on its own name.

**The floor idea itself is load-bearing and stays.** `CLAUDE.md` makes it a
standing rule and the docstring's justification is correct — delete half of
`tests_logic.py` and CI goes green. Sharpen it; do not remove it.

---

## 5. The rescore harness reimplements the write path it measures

**Worth exploring.** `rescore_sample.py` · `score_roster_sample.py` ·
`src/scoring.py`

1334 lines, 27 top-level functions, and its only coverage is three source-text
greps (`tests_logic.py:8351-8383`). It is **never executed by any suite.**

The parts #123 found healthy are exactly the ones that **call** production:
`production_emitted_keys()` (`:283`) derives by calling `_post_block`;
`_extended_block_active()` (`:335`) rebinds it rather than reimplementing
`score_batch`. Everything else restates:

- `run_confirmed`'s batching loop (`:654-725`) reimplements `scoring.run()`'s
  chunking (`src/scoring.py:721`), and is **copied line-for-line** into
  `score_roster_sample.py:284-336` — same `# noqa: BLE001`, same message string,
  same `.raw.json` dump comment.
- `build_fixed_record` (`:361`) overlaps `scoring.assemble_row` (`:612`).
- `extended_post_block` (`:306`) hand-copies production's own line-format
  expression.
- `estimate_cost` (`:506-531`) and `_parse_int` (`:727-732`) are identical to
  `score_roster_sample.py:142-165` / `:135-139`. `BATCH_SIZE = 12` is declared
  in three files.

**Live consequence, still open and inherited from #123:** `extended_only_keys()`
derives `as_rubric_fields() − production_emitted_keys()`. Patches 52–54 moved
`AUTHOR_LOCATION`, `AUTHOR_CONCURRENT_COMPANIES` and `AUTHOR_DATA_GAPS` into
production's 15-key contract, so the difference is **at or near empty** and
`extended_refusal()` (`:1242-1274`) refuses the flag. #123 recorded this and
deliberately left the call to whoever next runs it. **It is still a call nobody
has made.**

---

## 6. Vendor prices are restated in five places, none of them production

**Speculative.** `rescore_sample.py:197-200` · `score_roster_sample.py` ·
`estimate_stage3_5_cost.py:55-58` · `scrape_probe.py` · `keyword_yield.py`

The Anthropic per-million block (`5.00 / 25.00 / 6.25 / 0.50`) appears three
times; `COST_PER_POST_USD = 0.004` twice more. A price change is a five-file edit
with nothing comparing the copies, and every spend estimate a human reads is
computed from one of them.

**Why speculative rather than Strong:** no production caller — every consumer is
a harness — and prices move rarely. Three adapters make the seam real, but the
payoff stays small until a price actually moves. If one does, this becomes
Strong immediately.

**Note the dated source that already exists.** The vendor pay-per-event schedule
was confirmed 2026-08-12 and is recorded in
`handoff_scrape_seam_refactor_2026-08-12.md`: post `$0.002` + main profile
`$0.002` = `$0.004/post`; zero-result query `$0.001`, billed **per query even
inside a batched call**; actor start `$0.00005`; a zero-result single-keyword run
is exactly `$0.00105`. A pricing module should carry that confirmation date with
the numbers.

---

## What P88 already changed about this list

`check_domain_glossary` shipped candidate 1 and is worth reading before
attempting 2, 3 or 6, because it is the pattern all three want: a fact obtained
by **importing or calling** the thing it names, an `!` inversion for a
designed-not-built concept, and exceptions that default closed. It also factored
`_emitted_scoring_keys()` out so `check_scoring_input_contract` and the glossary
check share **one** derivation — a small instance of the same move candidates 3,
5 and 6 are asking for at larger scale.

`CLAUDE.md`'s check count is now deliberately **absent** rather than corrected.
If you find yourself about to write a count into prose anywhere in this repo,
that is the precedent to follow.
