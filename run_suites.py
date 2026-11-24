"""Run every offline suite and enforce BOTH exit code and test count. $0.

WHY A SCRIPT AND NOT THREE `run:` LINES. Exit code alone is not enough here, and
this repo has the scar to prove it. From the 2026-07-27 handoff:

    "An uncaught raise at module level in tests_logic.py /
     tests_main_integration.py kills the file before any FAIL prints, so a real
     regression greps as zero failures."

That specific trap is now handled inside the suites (they wrap risky assertions),
but its sibling is not: a suite that silently stops running most of its checks
still exits 0. Delete half of tests_logic.py and CI goes green. Every count in
this session was verified by hand-counting `^PASS` lines for exactly that reason,
and hand-counting does not survive contact with a busy week.

So each suite must clear a FLOOR. The floor is a minimum, not an equality --
adding tests must never break the build. Lowering a floor is a deliberate edit
with a reason, which is the point: removing coverage should cost a commit
message.

NO SECRETS, NO NETWORK, NO SPEND. These three suites are offline by
construction: no ANTHROPIC_API_KEY, no APIFY_TOKEN, no
GOOGLE_SERVICE_ACCOUNT_JSON. If a suite ever starts needing one, it does not
belong here.

Run:  python run_suites.py        (identical locally and in CI, on purpose)
"""
from __future__ import annotations

import re
import subprocess
import sys

# (file, floor). Floors are the counts as of 2026-07-29. Raise them freely when
# adding tests; lowering one is a deliberate act that should say why.
SUITES = [
    # 1114 -> 1129: +15 for naming the silent drop at the write boundary.
    # 1129 -> 1131: +2 for MAX_POSTS_PER_WAKE 2 -> 3 [2026-08-06] -- the
    # ordering relationship against MAX_POSTS_PER_HOUR, and the behavioural
    # proof that the per-wake ceiling is now inert (99 buys no extra posts).
    # RECOUNTED from `grep -c '^PASS'`, not derived by addition.
    # assemble_row is a hand-written dict and SCORED_POSTS_COLUMNS is a
    # separate statement of the same schema, so a key the MODEL produces and
    # the row omits vanishes with no error -- how F1_Reason (carrying every
    # orchestrator override notice) was discarded for this pipeline's whole
    # life, and how AUTHOR_CURRENT_COMPANY read blank for weeks with every
    # test green. scoring.unmapped_model_keys now names any model key that is
    # neither consumed nor on the declared-droppable list, and run() reports
    # it through the same empty-string-when-clean channel as
    # score_batches_failed. REPORT ONLY, never a halt: a junk key from the
    # model must not kill a paid scoring run.
    #   The load-bearing check is the source-text parity pair (+2):
    #   MODEL_KEYS_CONSUMED is compared BOTH ways against a regex over
    #   assemble_row's own source for `scored.get("...")`. Without it the
    #   constant is just a fourth statement of the same mapping, free to
    #   drift -- the exact defect it exists to catch. Mutation-verified: an
    #   unlisted scored.get read fails it by name and prints the drifted key.
    #   Plus disjointness (+1), the rubric Output Schema parsed from its own
    #   ```json block with a guard on the parse itself (+2), and six
    #   unmapped_model_keys cases (+6) incl. a non-dict yielding [] rather
    #   than raising inside a paid run.
    #   +4 more for the WIRING, added after review: run()'s summary key, not
    #   just the pure function. unmapped_model_keys() being unit-tested cannot
    #   catch a bad wiring -- deleting run()'s `unmapped.update(...)` left every
    #   one of those unit tests green. Caught by re-asking the question that
    #   found the read_eligible gap a few commits earlier: what actually
    #   executes the line I changed? Mutation-verified: removing the wiring now
    #   fails a named iso-scoring test.
    # RECOUNTED from `grep -c '^PASS'`, never computed by addition.
    # [2026-08-06]
    # 1090 -> 1107: +17 for the action_tier extraction -- src/action_tier.py
    # is a pure module for the first time, owning the ACTION tier ladder that
    # used to be stated four times (rubric prose, scoring._plain_tier, a bare
    # ("Engage", "Usually Engage") tuple in generation.py, and that same tuple
    # again in scoring.apply_weekly_cap) and compared zero. plain_tier's
    # 8-case boundary table (+8), is_eligible's 6 label cases incl. the
    # load-bearing Monitor=False (+6), RANK ordering (+1), and the no-bare-
    # tuple regression guard over src/generation.py + src/scoring.py (+2).
    # RECOUNTED from `grep -c '^PASS'` against tests_logic.py, never computed
    # by addition. [2026-08-06]
    # 1107 -> 1114: +7 for read_eligible's OWN filter, executed for real.
    # Every other test in this file stubs read_eligible outright (seven call
    # sites), so the filter INSIDE it -- the comment-supply gate -- had never
    # been executed by any suite. Stubbing sheets.get_values one layer lower
    # runs the real function: the two eligible labels in, Monitor and Skip out
    # at high Total_Score, Actioned=TRUE and already-Queued out, sort order,
    # and _sheet_row's 1-based offset. Found while extracting action_tier --
    # the extraction was covered by unit tests that could not have caught a
    # bad WIRING, because nothing called the caller. Mutation-verified:
    # admitting "Monitor" to ELIGIBLE_ACTIONS fails 3 of these by name and
    # shows the real consequence (['Engage', 'Monitor', 'Usually Engage']).
    # [2026-08-06]
    # 1025 -> 1043: +18 for Stage 4's pacing extraction -- src/pacing.py is a
    # pure module for the first time, so decide()'s four-gate precedence and
    # attributed_to()'s fallback-account proxy get table tests that used to
    # require driving the whole poster.run() wake harness. [2026-08-06]
    # 1043 -> 1072: +29 for Stage 5's assignment module and its poster wiring
    # -- pick_account's least-recently-posted / pin-is-absolute policy,
    # last_post_at, _resolve_accounts failing OPEN, per-account caps, the
    # same-post/CIB invariant, a real two-account wake, and the roster path
    # production actually runs. [2026-08-06]
    # 1072 -> 1090: +18 for the scoring band-mismatch guard (+12) and the
    # F1_Reason/F2_Reason schema append (+6).
    #   +12: _verify_scores gains a clause for a non-Skip ACTION ranking BELOW
    #   its plain tier -- 11 measured Scored Posts rows (2026-08-05) at
    #   Total >= 45 were labelled Monitor/Skip and the existing guard, which
    #   fires only on ACTION == "Skip", could not see 10 of them. 7 positive
    #   table cases at the real measured Totals, 5 discriminating negatives
    #   (never-promote direction, Auto_Skip_Reason escape hatch, below
    #   MIN_NON_SKIP_TOTAL, no double-fire with the invalid-Skip clause, and
    #   Patch 30 ordering). Deliberately NOT tested: 43/44 + Monitor. Mutation
    #   testing showed those discriminate nothing -- at 43-44 the plain tier
    #   IS Monitor, so the rank comparison short-circuits before the zone
    #   check ever reads TIEBREAKER_ZONES. Two such tests were written and
    #   removed the same day; see the note in tests_logic.py.
    #   +6: SCORED_POSTS_COLUMNS 24 -> 26 (A-X -> A-Z, appended never
    #   inserted) so assemble_row can copy _verify_scores' override audit
    #   trail into the row dict instead of write_rows dropping it. 2 position
    #   pins, 1 cap check, 2 missing-key-produces-"" guards, and the real
    #   regression: a band-mismatch correction surviving assemble_row.
    # RECOUNTED from `grep -c '^PASS'` against the post-merge tree, never
    # computed by addition -- this branch and Stage 5 both added tests to this
    # file concurrently, which is the exact case the 971 note below warns
    # about. [2026-08-06]
    # 1131 -> 1155: +24 for the external dispatcher and poster_canary.py.
    #   +12 canary logic: the Posted-only / in-window count, ragged sheet rows
    #   (trailing blanks come back SHORT, not as ""), a naive Posted_At read as
    #   ET, and the load-bearing one -- a failed GitHub API read returns None,
    #   never 0, because 0 would mean "dispatcher dead" and alert on the wrong
    #   thing. Plus two floor sanity checks: both thresholds must stay well
    #   under the observed rate or the canary fires on ordinary thin days and
    #   gets muted.
    #   +12 cross-surface parity between worker.js, wrangler.toml, poster.yml
    #   and poster-canary.yml. These four cannot see each other at runtime and
    #   nothing else compares them -- the same drift mechanism the four
    #   model-facing surfaces have, minus a preflight. Covers the cron-prefix
    #   routing drift, the UTC hour span, 204-not-200, the User-Agent GitHub
    #   requires, PERMANENT excluding 5xx, no credential in a tracked file,
    #   the canary's read-only env, and timeout-minutes 30.
    # 1155 -> 1162: +7 from the review of that same branch, all three findings
    # caught before anything fired. The warm-up trio is driven THROUGH main()
    # rather than grepping the source for the gating expression -- a text
    # assertion would pass just as happily on a gate written correctly and
    # never reached. Plus three documentation checks, because a hand-minted
    # PAT's only enforcement surface is the README that specifies it: it said
    # "Actions and Metadata, nothing else", and a token built to that spec
    # dispatches perfectly while 403ing every alert.
    # RECOUNTED from `grep -c '^PASS'`, not derived by addition. [2026-08-07]
    # 1304 -> 1310: +6 for run_log.SCRAPE_REGIME_START, the volume-floor
    # baseline cutoff (excludes pre-2026-08-05 postedLimit=month cycles, which
    # are not comparable). Counts the regime filter, its inclusive boundary,
    # its fail-open on undated rows, ragged-row safety, and the pair that
    # reproduces the 2026-08-11 false positive: a healthy 75-record cycle
    # trips on a mixed window and is clean on a filtered one. RECOUNTED from
    # `grep -c '^PASS'`. [2026-08-11]
    # 1310 -> 1315: +5 for the two refresh_health defects found on the live
    # tab 2026-08-11 -- the first-cycle banner keying off `xrun == 0` (normal
    # since the 24h window, so it cried wolf daily) and stage 7 hardcoding
    # "0 -- paused since launch" while posting ran at its cap. Counts both
    # fixes, the control that the caution still fires with no previous cycle,
    # and the pointer to where the posted figure really lives. RECOUNTED from
    # `grep -c '^PASS'`. [2026-08-11]
    ("tests_logic.py", 2806), # 2792 -> 2806: +14 [2026-11-24] account-health check 8 walks back up to REPLY_WALK_MAX posted comments to find one with replies, plus an informational made-up-id control read; v2 im.username = public_identifier handle. Prior: 2790 -> 2792: +2 [2026-11-24] v2 list_comment_replies switched offset -> cursor (next_cursor) after the live route 400d on offset; tests assert cursor paging, no offset param, empty page stops. Prior: 2762 -> 2790: +28 [2026-11-24] check_account_health checks 8-10: read-only replies / profile / sent-invites reads (pick newest posted comment, assess_replies/assess_user/assess_invites, main wiring + SKIP paths); 11 mutants all killed by named tests. Prior: 2725 -> 2762: +37 [2026-11-24] Unipile v2 adapter (src/unipile_v2.py): UnipileClient routes an acc_ account to api.unipile.com/v2 and converts every v2 response back to the v1 shape callers read. Checks drive the REAL client through FakeTransport and feed the converted shapes into the REAL consumers (check_account_health.assess, detection.match_author_reply/capture_fields): routing (acc_ -> v2, v1 id byte-for-byte on /api/v1), default base + UNIPILE_V2_API_KEY header, get_account raw-on-non-2xx / status map (running->OK only; disconnected, is_locked, unknown all fail closed) / /users/me identity + its failure, resolve_post native activity:/ugcPost: id + raises on non-2xx or missing id, replies offset pagination + distance map, get_user is_relationship, invitations cursor + type=sent + 100 clamp, post_comment JSON {text} + inline @mention + 201 discipline, send_reply/send_invite routes, and check_account_health per-account credential names (v2 account passes without a v1 DSN; v2 key missing fails under its own name; v1 still needs the DSN). Mutation-verified (12 mutants, each restored cmp-identical): running->DEGRADED, unknown->OK, acc_ predicate broken, offset frozen, SECOND->DISTANCE_1, mention dropped, 200 accepted for a post, cursor ignored, env names always v1, colon escaped, is_relationship always True, and UnipileClient._v2 always None -- each fails a named check (the last was first a file-killing KeyError, so the default-base check now converts it into a named FAIL). v2 field names are from Unipile docs, UNCONFIRMED live until account-health runs against an acc_ account. RECOUNTED via `python tests_logic.py | grep -c '^PASS'` = 2762. Prior: 2722 -> 2725: +3 [2026-11-24] PWC scrape path -- PROFILE_LANE_IDS lacked "PWC" since T5-4, so the cluster lane's 8 author URLs ran as keyword searchQueries. +1 is_profile_lane("PWC"), +1 lane path parity (every active lane of /in/ URLs routes profile and vice versa -- guards the whole class), +1 live PWC_LANE dispatches to _run_profile_scrape. Mutation-verified: reverting to {"PW"} fails all 3; adding "A" fails parity + the PW keyword checks; disabling the dispatch branch fails the PW and PWC routing checks; restored (cmp-identical). RECOUNTED via `python tests_logic.py | grep -c '^PASS'` = 2725. Prior: 2716 -> 2722: +6 [2026-09-18] T5-4 cluster go-live: PWC lane ACTIVE with 8 verified leaders, PW trimmed 20->12 (8 hard-zeros dropped, converters kept), footprint-neutral so theoretical_max stays 1089; the 5-lane count/arithmetic markers updated (four->five lanes, B7 PW 20x3 -> 12x3+8x3, query_count derivation +PWC). Mutation-verified: the Spraggins wrong-same-name slug fails its guard. 2699 -> 2716: +17 [2026-09-18] T5 watchlist priority: PWC lane/tag wiring + parity, is_watchlist_source recognizes both tags, generation.order_eligible watchlist-first ordering. Mutation-verified: single-tag predicate kills cluster+order tests; score-only key kills the watchlist-first tests. 2698 -> 2699: +1 [2026-09-18] review fix -- parity guard pinning denylist._HANDLE_RE to scoring.AUTHOR_LI_HANDLE_RE (mutation-verified: changing either pattern flips it). 2696 -> 2698: +2 [2026-09-18] Do_Not_Comment DM backstop -- dm_eligible_rows(denied=) drops an already-connected denied author (mutation-verified: removing the check flips the DM drop test). 2672 -> 2696: +24 [2026-09-18] Do_Not_Comment denylist (T2): normalize_handle / from_values / row_denied / apply (outbound suppression, live-status count) + auto_reply.select & auto_connect.select denied-filter (default None byte-identical). Mutation-verified: dropping .lower() kills the normalize checks; removing the select filter kills the inbound drop checks; making apply's count unconditional flips the live-count check. 2660 -> 2672: +12 [2026-09-16] for [Option 2, #319] a `pacing_enabled` Config key that turns generation pacing on/off cleanly, superseding the fragile GEN_LIMIT_FLOOR=45 hack (which pinned the floor to the literal cap, a coincidence that breaks silently if the VOLATILE daily_post_cap moves off 45). +9 config boolean-parse checks (Config.pacing_enabled default TRUE/fail-open, parsed exactly like generation_enabled: absent/blank/whitespace/typo/'0' -> ON, only exact FALSE/false/' False ' -> OFF) +3 recommended_limit short-circuit (pacing OFF -> returns the full daily_post_cap WITHOUT calling the survivor reader; a call-counting stub reader returning low survivors [5,6,7] discriminates the real short-circuit from the fail-open except clause which also returns the cap; ON control still reads and paces to floor 20 != cap 45). GEN_LIMIT_FLOOR stays 20, limit_from_survivors unchanged. Mutation-verified: dropping `if not cfg.pacing_enabled: return cfg.daily_post_cap` from recommended_limit fires the two OFF checks (returns 20 and calls the reader); flipping the config default to "FALSE" fires the absent-key check; each reverted (diff-confirmed). RECOUNTED via `python tests_logic.py | grep -c '^PASS'` = 2672. Prior: 2657 -> 2660: +3 for [#319] the Regen_Dropped Run_Log column -- a new LAST cell (sheet AG, 0-based 32) after the six cost columns logging len(gen_summary["dropped"]) so Dashboard v2 reads the per-cycle regen-drop count from its own column instead of the NOTES_CAP-truncated notes cell. +1 pins the 33rd cell blank when counts carries no "dropped" key (append-never-insert: the cost block [26:32] is untouched); +2 value cases (a reported count is written verbatim, a reported 0 stays 0 not blank -- the distinct-states rule). RUN_LOG_WIDTH 32->33 (DERIVED, +1). Mutation-verified: removing run_log.append's `row.append(counts.get("dropped", ""))` fails "the row is exactly 33 cells wide"; reverted. The width-pin checks (32->33) were edited in place, net 0. RECOUNTED via `python tests_logic.py | grep -c '^PASS'` = 2660. Prior: 2655 -> 2657: +2 for [#319] hardening the stance pass against P57 self-collision -- the rewrite is now fed the saturated-closer avoid-list (saturated_closers, the same A1 list the generator gets), so it cannot swap a projected closer for a P57-saturated one and thereby CAUSE the drops it exists to prevent. +2 wiring: a saturated census puts the avoid clause (naming a dead stem) into the stance call's user message; a clean census puts none. Mutation-verified: forcing the stance-pass `avoid=[]` fails the saturated-census test (clause absent) and leaves the clean-census test green; reverted. A mechanical diversity guard on the rewrite's opening words only -- does NOT touch the stance logic. RECOUNTED via `python tests_logic.py | grep -c '^PASS'` = 2657. Prior: 2651 -> 2655: +4 for [#319] the code-review fixes on the stance pass -- +1 provenance close (a rewrite resets value_prop to UNKNOWN/None, since a closer rewrite may drop the VP language, so a stale label is not persisted or fed to diversity budgeting), +1 full-regen coverage close (the pass now runs on every FRESH generation via `not repairing`, not only attempt 0, so a regen cannot re-introduce a projected closer), +2 surface anchor pins (check_stance_critique_surface now requires P108 and P115 -- the cues the prompt operationalizes -- on both sides, not just P104/#366). Mutation-verified: reverting `not repairing`->`attempt == 0` fails the full-regen test (calls=3 not 4); replacing the value_prop reset with pass fails the provenance test (vp=5 not None); dropping P108 from gen or P115 from the stance prompt fires the new surface pins; each reverted. RECOUNTED via `python tests_logic.py | grep -c '^PASS'` = 2655. Prior: 2643 -> 2651: +8 for [#319] the stance-critique pass -- attempt-0 enforcement of P104/#366 (no projected problem/goal; no reflexive gap-probing closer), a distinct step because the rule is stated at full weight in generation_system.md and the generator kept breaking it while nominally compliant (measured 2026-09-15: 0/19 substantive survivors fully clean; P57 closer reuse ~95% of a ~70% drop rate). +4 _generate_one behavioural (OFF by default = no stance call; ON/unchanged = draft+closer_move pass through and the stance call is made; ON/rewritten = the rewrite reaches the gates and re-declares closer_move; FAIL-OPEN = a stance-call error leaves the draft unchanged, never a drop) +4 surface parity (check_stance_critique_surface clean when both surfaces carry the P104/#366 anchor + the canonical-home citation; fires when the stance prompt drops the anchor, when generation_system.md drops it, or when the stance prompt stops naming generation_system.md). Default-CLOSED (cfg.stance_critique_enabled, pipeline_enabled direction: a rewrite pass on posted text is outward-facing) and fail-open at the call site (generation._stance_pass), so the flag being ON can never drop or degrade a comment relative to OFF. surface_preflight check_surfaces()==0 (subordinate enforcement surface, cite-not-restate; not a fifth rule surface). Mutation-verified: the 3 surface mutations fire via injectable params (no file edit); the OFF/unchanged/rewritten/fail-open behaviours are pinned by the scripted-complete_json ladder tests. RECOUNTED via `python tests_logic.py | grep -c '^PASS'` = 2651. Prior: 2634 -> 2643: +9 for B (#319) generation pacing to recent survivors -- stop feeding the batch far past what its closer-DIVERSITY can survive. Survivors are diversity-bound (~11-20/day, the P57 ceiling) regardless of batch size, so rows fed past that ceiling are generated, fail P57, and DROP -- paying their full regen budget for nothing, then re-read next cycle (the 2026-09 waste). main.daily now paces with generation.recommended_limit(cfg) instead of cfg.daily_post_cap. +3 reader (run_log.recent_generated_counts: OK-cycle numeric survivors from col O, oldest-first, non-OK/blank/junk skipped; caps at limit; empty->[]) +6 pure (limit_from_survivors: cold-start<min_history->cap, typical median paces to floor, healthy run loosens toward cap, never exceeds cap, floor spiral-guard, _median even/odd/empty). Changes NO posting throughput (survivors diversity-bound below the limit) -- only the wasted regen spend; self-scales as A1/scraping raise survival. Mutation-verified: dropping the floor/cap clamp fires the typical+cap+floor checks; dropping the cold-start guard fires the cold-start check; dropping the reader's OK-cycle filter fires the OK-only check (yields [20,3,13,11]); each reverted (diff-confirmed). Integration: the I-gate-ON wiring check now pins generation.recommended_limit(cfg) (stubbed to a distinctive 13) reaching generation.run, so a revert to the raw cap fails it. RECOUNTED via `python tests_logic.py | grep -c '^PASS'` = 2643. Prior: 2628 -> 2634: +6 for A1 (#319) saturated-closer avoid-list -- the PREVENTION counterpart to check_closer_novelty. saturated_closers() returns the closer opening-bigrams already at the P57 reuse cap (the exact set the gate would reject); _generate_one feeds them to the generator on the first attempt so it dodges a guaranteed drop instead of burning a regen rediscovering each dead stem (the 2026-09 ratchet, ~90% of drops P57). Gate UNCHANGED; production-only (in _generate_one, not build_generation_user, so #358 harnesses measure the prompt unchanged). +4 pure (worst-first sort of at/over-cap bigrams, below-cap excluded, empty->[], max_reuse=3 spares a 2-use bigram) +2 behavioural wiring (capture the user message: saturated census -> avoid-list naming the dead bigram in the prompt; clean census -> nothing). Mutation-verified: saturated_closers->[] fires the worst-first+cap-honoured pure checks and the positive wiring check; unconditional avoid_clause fires the clean-census wiring check; each reverted (diff-confirmed). surface_preflight check_surfaces()==0 (no fork -- dynamic runtime hint). RECOUNTED via `python tests_logic.py | grep -c '^PASS'` = 2634. Prior: 2619 -> 2628: +9 for stop-slop report-only intensifier-adverb flags (slop_flags). Stolen from the stop-slop skill but SCOPED BY MEASUREMENT: a 2026-09-14 census of 888 live Generated_Comment cells found its essay-style tells (throat-clearing, filler, false-agency, fragmentation) at ~0 in our short replies but intensifier adverbs pervasive ("actually" 589, "just" 215), so the flag targets adverbs ALONE. REPORT-ONLY, same posture as rule5_flags (never gates -- a hard drop mid-B4-ratchet is the exact thing to avoid); reduction happens at generation time via the prompt's CUT INTENSIFIER ADVERBS note. +7 pure (clean->[], 'actually'/'just' flagged, distinct adverbs in order, repeat deduped, 'genuinely' NOT flagged since rule5 owns it, report-only so check_comment still PASSES) +2 behavioural wiring (SLOP FLAGS segment appears on family_note for an adverb-carrying accepted comment, absent for a clean batch). Mutation-verified: slop_flags->[] fires the 4 pure detection checks + the positive wiring check; making the segment unconditional fires the clean-batch wiring check; each reverted by .bak swap. surface_preflight check_surfaces()==0 problems (no fork: adverbs are report-only telemetry, not a banned-vocab-table term; the prompt note lives in one surface). RECOUNTED via `python tests_logic.py | grep -c '^PASS'` = 2628. Prior: 2615 -> 2619: +4 for per-account REPLY cap (Brent, 2026-09-13: Adam 5 / Derek 15 / Brent 20). Accounts tab gains a Reply_Daily_Cap column (col M) read by auto_reply (NOT the poster, NOT the connector): +3 parse_roster checks (blank/omitted -> None not 0; '15' parses to int, distinct from Daily_Cap=5 AND Connect_Daily_Cap=9; '0' -> 0 real override) and +1 auto_reply.select check (caps_by_account caps B at 1 while A absent falls to the global default -- fail-open). The ACCOUNTS-schema check was edited in place 12 -> 13 cols (net 0). Mutation-verified: dropping select's caps_by_account forwarding to pick_batch fires the select check ([2,3,4,5] not [2,3,4]); hardwiring parse_roster's reply_daily_cap to None fires the '15' parse check; each reverted. RECOUNTED via `python tests_logic.py | grep -c '^PASS'` = 2619. Prior: 2612 -> 2615: +3 (net) for the 24h wrap-around posting window (Brent, 2026-09-13): _inside_window is now WRAP-AWARE -- an end <= start crosses midnight -- so the live sheet runs 04:30->04:29 ET (24h, anchored at the 4am cycle). The old "no midnight wrap" check (end 00:00 -> empty) was REPLACED by 4 checks: 04:30->04:29 == 1440 min (full 24h), an overnight 02:00 instant is inside it, 08:00->00:00 now wraps to 961 min (not 0), and a normal 08:00->20:00 window is unchanged at 721 min (never touches the wrap branch). The wrangler parity check moved from "30 8-23,0-4" to "30 0-23 * * *" (hourly all 24h; edited in place, net 0). Mutation-verified: collapsing _inside_window's wrap branch to the bare `start<=now<=end` fires exactly the 3 wrap checks and leaves the normal-window check green; reverted. RECOUNTED via `python tests_logic.py | grep -c '^PASS'` = 2615. Prior: 2611 -> 2612: +1 for is_already_invited_error also matching the `already_invited_recently` 422 subtype (the 2nd already-invited token, alongside cannot_resend_yet) -- live loop on Engagement Log row 208 (run 34731985736, 2026-09-13) that #446 did not catch. ALREADY_INVITED_STATUS generalized to "Skipped: already invited" (no test pins its literal; is_send_ready keys on != ready). Mutation-verified: dropping "already_invited_recently" from _ALREADY_INVITED_TOKENS fires the new check and nothing else. RECOUNTED via `python tests_logic.py | grep -c '^PASS'` = 2612. Prior: 2571 -> 2611: +40 for Cloudflare-only fan-out scheduling: 12 Worker-driven workflows lose their GitHub `schedule:` crons (+2 checks each = 24: cron+schedule stripped, workflow_dispatch kept), poster-canary KEEPS its cron as the sole watchdog (+1), 7 fan-out vars (+2 each = 14: wrangler declares the file, worker.js dispatches env.<VAR>), + the clock-derived fail-closed guard (+1). Mutation-verified: re-adding a cron to v2-census.yml fires its cron-stripped check; stripping poster-canary's cron fires the watchdog check; dropping REPLY_WORKFLOW from wrangler fires its declared check; each reverted. RECOUNTED via `python tests_logic.py | grep -c '^PASS'` = 2611. Prior: 2565 -> 2571: +6 for per-account connection cap. Accounts tab gains a Connect_Daily_Cap column (col L) read by auto_connect (NOT the poster): +2 parse_roster checks (blank -> None not 0; '9' parses to int, distinct from Daily_Cap) and +4 pick_batch checks (caps_by_account override A=9/B=5 caps each account at its own ceiling, an account ABSENT from the map falls to the global default, and the override still nets off sent_today). The ACCOUNTS-schema check was edited in place 11 -> 12 cols (net 0). Mutation-verified: hardwiring pick_batch's `cap = caps.get(acct, daily_cap)` to `cap = daily_cap` fires the A=9/B=5/sent_today checks; reverted by .bak swap. RECOUNTED via `python tests_logic.py | grep -c '^PASS'` = 2571. Prior: 2558 -> 2565: +7 for LinkedIn-as-truth. connection_queue.classify now decides LinkedIn's pending state BEFORE any sheet status: a pending invite is SENT-pending/DRIFT-zombie even when the row is hand-Skipped or carries a stale accepted date (+4 checks, replacing the old skipped-precedence check: pending overrides Skipped -> DRIFT-zombie, pending overrides accepted -> SENT-pending, Skipped stands when not-pending, Skipped stands when LinkedIn unknown). auto_connect.is_already_invited_error + ALREADY_INVITED_STATUS (#446): a cannot_resend_yet 422 is terminal -> mark the row skipped (LinkedIn as truth), not a retry-forever error that re-picks/422s/alerts/burns a slot every wake (+3 + a wiring pin that ALREADY_INVITED_STATUS is not 'ready' so is_send_ready drops it). Mutation-verified: making `skipped` win over `li_pending` in classify fires the "pending OVERRIDES Skipped" check; hardwiring is_already_invited_error to False fires the "cannot_resend_yet -> True" check; each reverted by diff. RECOUNTED via `python tests_logic.py | grep -c '^PASS'` = 2565. Prior: 2556 -> 2558: +2 pinning unipile.list_invitations_sent's live-legal limit=100 (the OpenAPI spec advertises 250 but the provider 400s errors/invalid_parameters "maximum":100 -- found on the Connection Queue log's first live run 2026-09-11; the method now clamps). Prior: 2459 -> 2556: +33 for the Connection Queue log (src/connection_queue reconciler -- classify's 8 states incl. DRIFT-zombie (the #442 pattern: LinkedIn-pending but sheet-unrecorded) + DRIFT-vanished, is_connection_intent, _sheet_sent, the reconcile end-to-end incl. onboarding-drift flag/summary; unipile.list_invitations_sent cursor pagination + non-2xx raise; 2 connection_queue_log report-tab A1 sites). Mutation-verified: collapsing classify's `SENT_PENDING if sheet_sent else DRIFT_ZOMBIE` to `SENT_PENDING` fires the classify + reconcile zombie checks; removing the skipped-precedence guard fires the "Skipped wins over pending" check; each reverted by diff. RECOUNTED via `python tests_logic.py | grep -c '^PASS'` = 2556 (prior ACTUAL 2523; the 2459 floor was a stale minimum below actual -- floors are minimums). Prior: 2453 -> 2459: +6 for run_log.ran_today_utc, the same-UTC-day double-run guard for main.daily() (daily-cycle is now dispatcher-primary with the GitHub cron as backstop; the guard no-ops the second same-day fire before any Apify scrape). Checks: most-recent-row-today -> True (blocks), yesterday -> False, newest-row-wins scan, empty tab -> False, trailing-blank skipped, transport error swallowed -> False (fail-open so a Sheets outage never skips the only cycle of the day). Mutation-verified: `run_date == today` -> `!= today` fires the 4 date-dependent checks (empty/transport stay green, correctly); reverted. RECOUNTED via `python tests_logic.py | grep -c '^PASS'` = 2459. Prior: 2452 -> 2453: +1 for #402 wire-shape fix -- the live testing-account post returned a 400 errors/invalid_parameters on the mentions param when sent as a JSON-string multipart field, so the mention path now sends an application/json body (account_id/text/mentions) per Unipile's own sendComment example; the mention-free path stays multipart, unchanged. The transport boundary gained a `json=` param. The mention-present checks now assert the JSON body (not-multipart + {{0}} text + account_id/mentions) instead of the old multipart field. 2435 -> 2452: +17 for #402 (auto @mention post author via Unipile mentions). post_comment gains an optional `mentions` arg: 4 checks pin the multipart payload (mentions=None byte-for-byte the old text-only form; mention present -> a leading {{0}} placeholder AND a JSON-encoded `mentions` field; empty list treated as absent). poster._author_mention (the degrade-closed tagging decision): 6 checks -- ACo/ADo -> a mention list, blank/whitespace/numeric(company) -> None (never a plain-text @Name), blank name -> falls back to the id. cfg.mention_author_enabled: 4 checks pin default-OFF (absent -> False), TRUE/true/FALSE. poster.run wiring: 3 checks -- flag ON + ACo id -> post_comment receives the mention; flag ON + blank id -> None (degrade closed); flag OFF + good id -> None (flag is the master gate). Mutation-verified: dropping the "{{0}} " prefix in post_comment fires the placeholder check; loosening _author_mention's ACo/ADo guard fires the company-id check; flipping the flag default to TRUE fires the absent-key check; each reverted. RECOUNTED via `python tests_logic.py | grep -c '^PASS'` = 2452. Prior: 2431 -> 2435: +4 for B/T2 (#398) gen-only warmer-tone clause + LABEL PIN on the generation surface: the clause names action_tier.V2_QUAL_WATCHLIST verbatim (pinned to the code constant, drift-proof), the WARMER stance instruction is present (clause not gutted to a bare label echo), and the clause is GEN-ONLY -- absent from both the verifier and repair surfaces, which never receive Qualification_Type. Mutation-verified: renaming `Priority Watchlist`->`Priority Roster` in the clause fires the label-pin check, and dropping "WARMER" fires the clause-present check; the two gen-only checks stay green (clause correctly absent from those surfaces); restored by .bak swap. RECOUNTED via `python tests_logic.py | grep -c '^PASS'` = 2435. Prior: 2426 -> 2431: +5 for B/T1 (#397) expose Qualification_Type to the generator: it is on P46_WHITELIST, the DERIVED label value reaches the prompt (not just the key), F4_Reason + Comment_Suggestion stay OFF the whitelist (leak hygiene, P46), and Qualification_Type is a real SCORED_POSTS column so the live _payload read never KeyErrors. Mutation-verified: dropping "Qualification_Type" from P46_WHITELIST fires the on-whitelist check AND the value-reaches-prompt check (and the pre-existing carry-every-whitelisted-field check); adding "F4_Reason" to the whitelist fires the leak-hygiene check; each reverted by diff. RECOUNTED via `python tests_logic.py | grep -c '^PASS'` = 2431. Prior: 2409 -> 2426: +17 for V2 Patch 1 (watchlist qualification path): passes_watchlist_path F1/F3 boundaries (both directions) + F2-absent structural check, is_watchlist_source exact/trimmed/default-closed, the apify_client.DISCOVERY_PROFILE_WATCHLIST parity pin, v2_tier watchlist rescue on the PW near-miss shape (Skip off-source, Priority Watchlist on Profile Watchlist, F3<16 safeguard, rescue-only-when-unqualified), plus the v2_tier signature split (discovery_source is sourcing not priority). Mutation-verified: F3_MIN 16->15 fires the F3 boundary + F3<16 safeguard tests AND the surface gate-parity check ("F3 >= 15" absent from the file); defeating is_watchlist_source flips the Topic-Discovery/default Skip cases; each reverted by diff. RECOUNTED via `python run_suites.py`. Prior: 2400 -> 2409: +9 for #388 (V2 lane split into V2P (28 P1+P2-non-lit terms, codes 67+69, maxPosts 10) + V2 remainder (43 Literacy+P3, code 67, maxPosts 3)): "four lanes ship" replaces "three" (net 0, edited in place), and a V2P block adds 9 -- active/index-1/id, the codes+depth decision pin, the 28-term membership derived from the taxonomy, the disjoint+union partition of V2_QUERIES, the _LITERACY_LANE_NAME drift-guard, the V2P->v2 rubric binding, keyword+Topic-Discovery routing, and postedLimit-valid. Mutation-verified: dropping "69" from the V2P override -> the codes-67+69 decision check fails and nothing else; maxPosts 10->3 -> that check + theoretical_max + the P94 marker check fail; _LITERACY_LANE_NAME -> a non-existent name -> the 28-term membership, the drift-guard, AND the v2p_queries/v2_remainder_queries markers all fire; each reverted by diff. RECOUNTED from `python tests_logic.py | grep -c '^PASS'` = 2409. Prior: 2397 -> 2400: +3 for #389 (V2 term prune: one check pins the 13 mode-2 terms are gone from every lane, two bind V2_AUTHOR_DISCOVERY_TERMS <= pool and disjoint-from-pruned). Mutation-verified below. Prior: 2396 -> 2397 for #385.
                              # 2391 -> 2396: +5 for #382 (persist model Primary_Conversation_Lane into Conversation_Lane on V2 rows; Lane_Priority looked up from taxonomy, not model): lane persisted, priority from taxonomy not model, descriptive-only (ACTION/Qual unchanged), off-taxonomy lane -> blank priority, V1 rubric_id gate ignores a model lane. RECOUNTED via grep -c '^PASS'.
    # 2374 -> 2391: +17 for P107/#377 check_vp_why_not (CONTRASTIVE forcing made a spoken gate) -- 3 exemption cases (value_prop 0, None, post_text=None on trust), 4 declared-must-speak (with-contrast pass, blank fail, whitespace fail, failure names #377+vp_why_not+value_prop 0), 3 _parse_vp_why_not cases, 6 _generate_one wiring asserts (called, post_text passed, whynot.ok in hard_ok, failures->feedback, forces regen-not-repair, repair carries vp_why_not), 1 contract (build_generation_user asks vp_why_not). value_prop-0 branch parity with vp_anchor; mutation-verified. RECOUNTED via grep -c '^PASS'.
                               # 2371 -> 2374: +3 net for the #371 follow-up -- vp_anchor is TWO-SIDED: value_prop 0 (NO PROBLEM PRESENT) now REQUIRES a non-empty own-words declaration instead of a blank anchor (closes the celebratory-line escape); replaced the 4 old vp0/None exemption checks with 7 (vp0 non-empty passes, vp0 needs no grounding, vp0 blank FAILS, failure names NO PROBLEM PRESENT, vp0 blank on trust when post_text=None, None exempt, post_text=None trust). check_vp_anchor value_prop-0 branch mutation-verified. RECOUNTED via grep -c '^PASS'.
                               # 2346 -> 2371: +25 for P106/#371 check_vp_anchor (THE PURCHASE CHECK made mechanical) -- 6 vp_anchor_grounded cases (verbatim span, quote/whitespace normalization, sub-min-word floor, absent-span rationalized fit, empty, min-word==quote_detect.MIN_RUN_WORDS), 8 check_vp_anchor cases (vp0/None/post_text-None exemptions x2, grounded pass, fake/empty/too-short fail, failure names #371+PURCHASE CHECK+value_prop 0), 3 _parse_vp_anchor cases, 7 _generate_one wiring asserts (called, post_text passed, anchor.ok in hard_ok, failures->feedback, anchor forces regen-not-repair, repair carries vp_anchor), 1 contract (build_generation_user asks vp_anchor). Mutation-verified. RECOUNTED via grep -c '^PASS'. Prior: 2335 -> 2346: +11 for #373 B2 benign-422 classification, mutation-verified.
                              # 2311 -> 2335: +24 for #361 wiring the judge into probe_generation (columns APPENDED not inserted, _verdict_cells blanks an undeclared judge, build_probe_row threads the verdict as data, project_row keeps the P68 by-name property, the judge-vs-human agreement math + small-N-honest format, and the hot-path guard that the judge stays offline in the probe). RECOUNTED via grep -c '^PASS'.
                              # 2283 -> 2311: +28 for #360 quality_judge (parse/degrade/post-aware/build-guard, all injected-send, no network); prior: 2277 -> 2283 +6 for #359 check_active_rule_labels (5 unit + 1 wiring), stacked on #358's 2277
                              # (Fix A / #322) -- pure verdict, drop/allow/blank,
                              # the V1/V2 set divergence pin, provenance,
                              # lane isolation, and the parity check green.
                              # 2212 -> 2215: +3 for the postedLimit guard --
                              # V2's "48h" is not a valid actor value and 400'd
                              # the daily cycle on the first live scrape; the
                              # override is now "24h" and a new guard asserts
                              # every lane's postedLimit (and BASE_INPUT's) is in
                              # ACTOR_POSTED_LIMITS. Mutation-verified. RECOUNTED = 2215.
                              # 2211 -> 2212: +1 net for #312 V2 activation --
                              # V2 lane is now LIVE (maxPosts 3): the V2-inert
                              # checks flipped to V2-active (bound 620->878,
                              # ceiling 837->1185, 2 lanes), the activation-proof
                              # became a deactivation-proof, and the P94 count
                              # markers + append-probe were corrected for the
                              # two-lane config. Mutation-verified. RECOUNTED = 2212.
                              # 2210 -> 2211: +1 for #309 V2 cost-fit -- new check
                              # that V2_LANE's override carries maxPosts 2; the
                              # existing V2 overrides + activation-max tests were
                              # updated in place (2340 -> 792 = 31x20 + 86x2).
                              # Mutation-verified. RECOUNTED = 2211.
                              # 2209 -> 2210: +1 for #311 review follow-up --
                              # multi-source primary lane is now the highest-
                              # PRIORITY matched lane (P1>P2>P3), not alphabetical
                              # cell order (Brent's call); the existing multi-source
                              # test flipped to assert it and an order-independence
                              # guard was added. Mutation-verified. RECOUNTED = 2210.
                              # 2189 -> 2209: +20 for #311 v2_report render seam
                              # (to_sheet_rows / to_text) -- row width, taxonomy
                              # + day-desc ordering, confounded flag on lane and
                              # query rows, unmapped bucket, int count cells, and
                              # the observation-only disclaimer on both surfaces
                              # (incl. an empty rollup). RECOUNTED from
                              # `python tests_logic.py | grep -c '^PASS'` = 2209.
                              # 2188 -> 2189: +1 for #310 CONFOUND_LANES parity guard
    # 2168 -> 2188: +20 for #310 v2_report.v2_rollup
    # pure-function unit tests (V1-row exclusion, sole-source lane+by_query
    # attribution, multi-source primary-lane + multi_source counting +
    # by_query exclusion, unmapped-query bucketing, five independent funnel
    # stages, normalized-URL join, CONFOUND_LANES membership, and a real
    # taxonomy term exercised end to end). RECOUNTED from `grep -c '^PASS'`.
    # [2026-08-24]
    # 2160 -> 2168: +8 for P103 surface-parity close
    # (2026-08-24) -- 5 banned-vocab tests (multi-word "edge case" flagged when
    # missing / passes when present / live rubric+BANNED_VOCAB agree / "edge
    # case" is in the live list / mutation: dropping it re-fires against the
    # live rubric) and 3 threshold tests (inconsistent share detected, share
    # over the ceiling detected, a reverted "~35-40%" range reported as a
    # missing single-value statement). KNOWN_SURFACE_PROBLEMS emptied; net
    # count from `grep -c '^PASS'`.
    # 2146 -> 2160: +14 for the #298 V2 go-live wiring
    # -- the V2 lane declared as DATA but INERT (V2_LANE not in LANES; live count
    # and B7 bound untouched), its lane id "V2" bound to the V2 rubric with the
    # fail-safe intact, its overrides (postedLimit 48h + code 67, NO actor
    # geography key -- geography is a rubric rule), the 86-query pool derived from
    # Derek's ratified taxonomy (active lanes only, deduped), the P1/P2/P3/Inactive
    # tiers pinned, and an activation probe proving theoretical_max/B7 read the V2
    # lane's per-lane override when it is switched on. RECOUNTED from
    # `python tests_logic.py | grep -c '^PASS'` = 2160. [#298, 2026-08-24]
    # 2125 -> 2146: +21 for V2 rubric ROUTING + the
    # dual-output SCHEMA (tickets #296 + #293). Schema (#293): the four appended
    # Scored Posts fields pinned as an exact suffix + as the last four (append,
    # never insert) and the width bumped 27->31; the queue's distinct
    # Scoring_Rubric_Version pinned last (30 wide) and carried per-row from the
    # source row (V1 vs V2 stamp, legacy blank not KeyError); assemble_row stamps
    # the arm on both V1 and V2 rows and blanks V2 metadata on V1; the
    # Schema/col_letter/dump_rows range literals moved to AE (Scored) / AD
    # (Queue); map_record's key set 17->18 (LANE). Routing (#296): _verify_scores
    # branches on rubric_id -- six V2 cases (Core recompute, derived qual immune
    # to a wrong model label, unqualified forced Skip, Exceptional path, auto-skip
    # forced Skip, V1 guards NOT applied) + the branch-is-real discriminator; and
    # the COMPOSED routing seam -- a mixed V1+V2 batch through the real
    # score/assemble/write chain asserts per-row stamp, the V2 row's derived
    # ACTION overriding a mislabelled model Skip, a V2 batch and V1 batch scored
    # with DIFFERENT prompts, the extended written shape, and V1 rows untouched
    # by the V2 arm alongside. The unmapped-key union-parity now spans BOTH
    # rubric schemas (V1 21 + V2 25), with the V2-only drops pinned. RECOUNTED
    # from `python tests_logic.py | grep -c '^PASS'` = 2146. [#293/#296, 2026-08-23]
    # 2111 -> 2125: +14 for the V2 scoring rubric
    # FILE port + drift guards (ticket #295, the #292 go-live gate). Two new
    # surface_preflight checks over the new rubric FILE
    # (HuddleUp_Claude_Scoring_Prompt_V2_multitopic_v2_patched0.md):
    # check_scoring_version_pins_v2 (+7: clean; stale pin vs header AND vs
    # filename; header/filename disagreement; missing header; unparseable
    # filename; live-repo argument-free) and check_scoring_v2_gate_parity
    # (+5: live clean; a live copy with the ICP F1 gate removed fires naming
    # 'ICP Path F1'; Exceptional F2 exact gate removed fires; a dropped
    # Qualification_Type label fires; an injected V1 /80 'Core >= 64' cutoff
    # fires as the scale trap) plus both wired-into-check_surfaces() asserts
    # (+2). The gate-parity needles are BUILT from the src/action_tier.py V2
    # constants exactly as the check builds them, so reverting a constant (or
    # the file) fires by name -- mutation-verified for F1/F2/F3/Core-max,
    # Exceptional==, qual label, and scale trap, each reverted. The frozen
    # KNOWN_SURFACE_PROBLEMS baseline is unchanged (both new checks clean on the
    # live tree). RECOUNTED from `python tests_logic.py | grep -c '^PASS'` =
    # 2125, not derived by addition. [ticket #295, 2026-08-23]
    # 2078 -> 2111: +33 for the V2 multi-topic
    # qualification gates in src/action_tier.py (ticket #294) -- a SECOND ladder
    # parallel to V1's /80 one, on the /100 Core scale (F1/45 + F2/35 + F3/20).
    # Scale-trap guards (+4: Core==100!=80, V2 ICP gates not copied from V1's
    # 45/64/24, Exceptional F2 exact ==35==F2_MAX). ICP-path boundaries (+6:
    # F1 30/29, F2 22/21, F3 10/9). Exceptional-path boundaries (+6: F2 35/34,
    # F2 at ICP-floor 22 fails the ==35 term, F3 16/15, and F1 structurally
    # absent -- passes_exceptional_path has 2 params). Qualification_Type over
    # all four outcomes (+6) incl. the two discriminators that separate the F3
    # floors (10 vs 16) and the F1 floor: F2/F3 double-shaped but F3 15 -> ICP,
    # F1 29 -> Exceptional. v2_tier (Qualification_Type, ACTION) x4 cases with
    # the load-bearing is_eligible routing (+8: both qualified actions eligible,
    # unqualified Skip NOT eligible). Signature pins (+3): every V2 decision fn
    # takes only (f1,f2,f3) so lane priority cannot reach Core (AC #5). All six
    # meaningful mutations verified against src/action_tier.py -- F1 floor,
    # F3 floor, Exceptional ==->>, Double conjunction weakened, ACTION map,
    # and an added lane param -- each killed by a NAMED test, file restored by
    # diff. RECOUNTED from `python tests_logic.py | grep -c '^PASS'` = 2111.
    # [ticket #294, 2026-08-23]
    # 2077 -> 2078: +1 for the column-UX revision
    # (2026-08-22) -- guards that run_log._COST_ROWS_RANGE (now derived from
    # _COST_TOTAL_IDX via col_letter) always reaches cost_total's column.
    # 2072 -> 2077: +5 for #282 -- run_log.compose_notes,
    # the pure notes-cell assembler that PINS a required note (the cost_per_post
    # partial marker) past the 2000-char cap that used to truncate it. Checks:
    # a pinned note survives when the diagnostics alone overflow the cap (the
    # #282 defect); no pinned note -> the old ' | '-join-then-truncate exactly;
    # everything-fits -> diagnostics + pinned in order; empty diagnostics ->
    # pinned alone, no leading separator; a pinned note over the cap is trimmed
    # not raised. RECOUNTED from `python tests_logic.py | grep -c '^PASS'` = 2077.
    # [2026-08-21]
    # 2071 -> 2072: +1 for #281 follow-up -- an
    # explicit ET-midnight day-bucketing test for run_log.posted_days (a post
    # 23:59 vs 00:01 either side of ET midnight lands on its own ET day, no UTC
    # conversion), closing a /code-review gap: the trailing-window edge was
    # tested but the ET-ISO-prefix bucketing the docstring claims was not.
    # RECOUNTED from `python tests_logic.py | grep -c '^PASS'` = 2072. [2026-08-21]
    # 2060 -> 2071: +11 for #281 (cost_per_post, the
    # trailing-7-ET-day headline rate -- the LAST blank cost cell). Pure
    # run_log.cost_per_post_rate (6 checks): full 7-day window = sum(cost_total)
    # / posts-in-same-window; cold start includes THIS cycle's own cost_total
    # (the daily row is not appended yet) and reports days_with_cost=1; zero
    # posts -> (None, n) never 0 and never a crash; a TRAILING window prices a
    # drain day (spend today, posts earlier) where SAME-DAY (window=1) is
    # undefined; window is [D-6 .. D] inclusive so D-7 is excluded from BOTH
    # numerator and denominator; an unparseable day -> (None, 0) not a raise.
    # run_log.posted_days (1): one ET-day per counts_as_posted row, non-ISO /
    # missing Posted_At dropped, unposted excluded. run_log.recent_cost_totals
    # (1): parses (run_date, cost_total), skips blank/unparseable cost_total.
    # run_log.append(cost_per_post=...) (3): writes the rounded rate at the
    # RUN_LOG_COST_COLUMNS-derived index, other five cells stay blank
    # (independent of the stage-cost gate), None -> blank. Mutation-verified by
    # diffing: numerator excluding today, window default 7->1 (same-day),
    # removing the zero-denom guard, and off-by-one window each fail a named
    # check; each reverted. RECOUNTED from `python tests_logic.py | grep -c
    # '^PASS'` = 2071, not derived by addition. [2026-08-21]
    # 2045 -> 2060: +15 for #280 (Anthropic per-stage
    # costs -> cost_scoring/cost_generation/cost_verifier/cost_total).
    # claude_api.cache_stats_delta (5 checks): subtracts each of the four
    # priced classes class-by-class; drops "calls"/"prefixes" from the
    # result (a per-prefix subtraction would go negative for any prefix not
    # touched this span); identical before/after prices to an all-zero
    # delta; missing keys on either side default to 0; and it composes
    # correctly with pricing.price_snapshot end-to-end. run_log.append's
    # three new stage-cost keywords plus the DERIVED cost_total (10 checks,
    # driven the same way #278/#279's tests already drive append()):
    # cost_scoring/cost_generation/cost_verifier land at their
    # RUN_LOG_COST_COLUMNS-derived indices; cost_apify (#279's cell) is
    # untouched; cost_total == apify + the three stage costs; cost_per_post
    # stays blank (that's #281's job); a stage cost of 0.0 (a stage that
    # made no calls) is WRITTEN not left blank, and passing only ONE of the
    # three still fires cost_total with the other two defaulted to 0; and
    # passing NONE of the four cost keywords leaves all six cells blank,
    # restated explicitly rather than only relied on from the #279 block.
    # Mutation-verified: swapping cache_stats_delta's read/write subtraction
    # order fails the class-by-class check; writing scoring_cost into the
    # cost_generation cell fails "lands at its derived index"; summing
    # cost_total without apify_cost fails the derived-total check; gating
    # cost_total on "apify_cost is not None" instead of the three stage
    # costs fails the apify-only regression (#279's own test); each
    # reverted. RECOUNTED from `python tests_logic.py | grep -c '^PASS'` =
    # 2060, not derived by addition. [2026-08-21]
    # 2037 -> 2045: +8 for #279 (Apify actual cost ->
    # cost_apify): apify_client.total_usage_usd -- a PURE sum of
    # ScrapeRun.usage_total_usd across a lane's runs, treating a None reading
    # as 0 rather than skipping the sum (3 checks: multi-run sum incl. a None
    # entry, an all-None tuple sums to 0.0, an empty tuple sums to 0.0); and
    # run_log.append's new `apify_cost` keyword, driven the same way #278's
    # tests already drive append() (sheets.append_rows stubbed to capture
    # tab/rows/expected_width): the row stays 32 cells wide, the cost_apify
    # cell (index DERIVED from RUN_LOG_COST_COLUMNS.index, not hardcoded)
    # holds the summed value, the other five cost cells stay blank, the
    # original 26 cells stay untouched (4 checks), and apify_cost=None still
    # writes all six cells blank, same as a caller that omits the keyword (1
    # check). Mutation-verified: making total_usage_usd skip the None-checking
    # `if` (crash on None) fails the None-tolerant tests; summing without the
    # None guard silently drops the case; writing apify_cost at a hardcoded
    # index 29 instead of RUN_LOG_COST_COLUMNS.index("cost_apify") passes today
    # but is exactly the drift #278's own note warns against -- caught by
    # re-deriving _cost_apify_idx from the same source of truth as
    # run_log.append() itself; writing the sum into a wrong cell (e.g.
    # cost_total) fails the "other five stay blank" test. RECOUNTED from
    # `python tests_logic.py | grep -c '^PASS'` = 2045, not derived by
    # addition. [2026-08-21]
    # 2031 -> 2037: +6 for #278, the Run_Log cost-column
    # PREFACTOR: RUN_LOG_WIDTH 26 -> 32 and core.RUN_LOG_COST_COLUMNS (the six
    # trailing names, DERIVED into the width rather than a second literal --
    # the same drift the PR #54 note above warns about). Checks: the six
    # names/order pinned against core.py; RUN_LOG_WIDTH == 32 == 26 +
    # len(RUN_LOG_COST_COLUMNS); a driven run_log.append() call (sheets.
    # append_rows stubbed to capture tab/rows/expected_width) proving
    # expected_width == 32, the written row is exactly 32 cells, the original
    # 26 cells are byte-for-byte unchanged by the widening, and the six new
    # cells are blank placeholders in order. Mutation-verified: reordering
    # RUN_LOG_COST_COLUMNS in core.py fails the order-pin test; truncating
    # append()'s trailing extend() to 5 cells fails the width and blank-cells
    # tests; hardcoding RUN_LOG_WIDTH back to the literal 26 fails the
    # width-pin and expected_width tests -- each killed by a named test, each
    # reverted by diff. [2026-08-21]
    # 2018 -> 2031: +13 for src/pricing.py (#277), the ONE
    # home for every dollar-cost figure in this repo. Generalizes the P89
    # COST_PER_POST_USD single-declaration fix to the four Anthropic
    # per-token rates (INPUT_PER_M/OUTPUT_PER_M/CACHE_WRITE_PER_M/
    # CACHE_READ_PER_M), which were declared three times over
    # (estimate_stage3_5_cost.py, score_roster_sample.py, rescore_sample.py)
    # before this module existed. +8 single-declaration guard (4 rates x
    # "declared in pricing.py ONLY, importers import" + 4 rates x "all
    # readers resolve to the same object"), +1 pinning the four rates to the
    # EXACT figures the issue specifies, and +4 for price_snapshot:
    # a fixture that DISCRIMINATES per-class pricing from a lump-all-input
    # implementation (the two must disagree, or the fixture proves nothing),
    # the correct-not-lumped result, a partial delta dict defaulting missing
    # classes to 0, and an empty snapshot pricing to 0.0. The two pre-existing
    # P89 COST_PER_POST_USD checks were UPDATED in place for the
    # scrape_probe.py -> src/pricing.py move (net 0), not added -- so the
    # breakdown is 8+1+4=13.
    # Mutation-verified: collapsing price_snapshot's four terms into one
    # blended INPUT_PER_M rate fails the discriminating test by name;
    # reverted. RECOUNTED from `python tests_logic.py | grep -c '^PASS'` =
    # 2031, not derived by addition. [2026-08-21]
    # 2011 -> 2018: +7 for check_private_school_tier_present (Patch 59 / #266) -- the POSITIVE counterpart to the INVERTED check_private_school_rule_absent: Patch 59 admits private/independent K-12 schools to the F1 district (20) tier, and this guards the admission the same way the absence check guards the deletion (private-school handling has drifted in BOTH directions). Checks: a clean synthetic F1 section passes; the admission struck from the 20-tier ROW fires WHILE the phrase survives in the note's cross-reference and a post-Factor-2 patch-log line (the anchoring discriminator -- a file-wide grep would pass on those); a companion assert that the phrase really does survive outside the row; a deleted note HEADING fires though the row's inline 'see ... note' cross-reference remains (bolded-heading anchor); a missing '### Factor 1' section is reported not silently passed; an F1 section that exists but lacks a 20-tier row is reported distinctly (the tier_row-is-None branch, not a defensive dead end); and the live rubric admits private schools. Mutation-verified against the real rubric text: strip the admission from the 20-tier row only (phrase left in note+log) -> the row test fires; rename the note heading -> the heading test fires; rename the F1 heading -> the locate test fires; remove the tier_row-None guard -> the no-20-row test fires; each reverted. RECOUNTED from `python tests_logic.py | grep -c '^PASS'` = 2018, not derived by addition. 2000 -> 2011: +11 for the THESIS census (#250/#251) -- src/thesis_detect.py (post-AWARE closer detector, kept out of the post-blind surfaces like quote_detect): 5 detector checks (a cluster term ABSENT from the post flags; a term the POST itself uses is FOUND not flagged = the found-not-fitted discriminator; a no-cluster closer is clean; a mid-comment import with a clean CLOSER is out of scope = the closer_of discriminator; the quietly-fade + took-vs-reverted frames flag when absent from post); and thesis_census.bucket_rows: 6 partition checks mirroring the quote census (posted evaluable via status+evidence, posted flagged set, pending evaluable+flagged, no-join row is NOT-EVALUABLE not dropped, rejected/comment-less out of scope, in_scope strict partition). Two guards mutation-verified: remove the post_re found-not-fitted guard -> the FOUND test fails; closer_of returns the whole comment -> the mid-comment test fails; each reverted by diff. 1995 -> 2000: +5 for the P101/#247 P59 closer-family ADVISORY change (budget.ok removed from _generate_one's hard_ok): a family-only over-allowance draft is ACCEPTED (queued) on attempt 0 at one billed call not three (mutation guard: re-add budget.ok -> drops after 3), a real hard failure STILL drops with a fine family, a family-concentrated batch drops NOTHING (so B4 cannot see a family drop) while the concentration is still REPORTED (UNPREVENTED, report-only), plus a batch-fixture hard-clean/distinct-signature guard. Existing P77 (b)/(f) updated in place (same check count): (b) now co-occurs a real failure to keep exercising budget's retained draft_needs_new_closer clause; (f)'s otherwise-clean retro drafts are now accepted-not-dropped while the report-only retro counter still fires. 1987 -> 1995: +8 for the DYNAMIC canary post floor (#244, from #232 firing on a healthy supply-bound day). Static MIN_POSTS=5 went stale when the backlog drained; floor now self-calibrates = max(ABS_MIN, round(0.25*median(recent complete ET days))). New checks: _daily_posts buckets by ET day dropping non-posted/ragged; the #232 day (median 9 -> floor 2) does NOT trip though the old 5 did; floor <= its own baseline (replaces the retired MIN_POSTS<11 invariant); ABS_MIN clamp so a thin baseline still yields a positive floor (never inert); cold-start fallback with <3 days; CANARY_MIN_POSTS env override wins; and two end-to-end main() runs -- healthy supply-bound day is silent, a true 0-post stoppage against the same baseline alerts. Mutation-verified: fraction-drop, ABS_MIN-drop, and today-exclusion each killed by a named test, each reverted by diff. 1983 -> 1987: +4 for the quote-detector PRECISION PASS (#239, from run 32050479786's ~40% raw FP-dominated rate): boundary-stopword trim + intra-word apostrophe strip + unified >=4 rule (drops the v1 quoted >=2-word path). Detector block now 10 checks: added article-inflated 3-word term does NOT flag (trim discriminator), a no-boundary-stops lift survives the trim, an intra-word apostrophe is stripped (contraction is one token), a quoted >=4-word lift still flags; FLIPPED the v1 "quoted >=2-word span flags" to "short quoted <4 does NOT flag"; the all-function-word test now discriminates the TRIM (content guard removed as subsumed). Mutation-verified: threshold 4->3, skip-trim, and apostrophe-strip each killed by a named test, each reverted by diff. 1971 -> 1983: +12 for the quote census (#233, rule 5 / P99) -- src/quote_detect.py (post-AWARE, kept out of the post-blind mechanical_checks): 6 detector checks (>=4-word verbatim lift flags, <=3-word mirror term does NOT flag = the threshold discriminator, all-function-word run does NOT flag = content guard, quoted >=2-word span present in post flags, paraphrase is clean, MIN_RUN_WORDS==4 pin); and quote_census.bucket_rows: 6 partition checks (posted evaluable via status+evidence, posted flagged set, pending evaluable+flagged, no-join row is NOT-EVALUABLE not dropped, rejected/comment-less out of scope, in_scope strict partition). All four guards mutation-verified (threshold 4->3, content guard, quoted path, not-evaluable drop), each killed by a named test, each reverted by diff. 1968 -> 1971: +3 for the soft-cap run summary folded into p36_note (#223, from #220) -- REPORT-ONLY: a shortened-by-repair comment and a persistently-over-soft queued comment each report their over-soft/shortened/still-over counts and the batch mean word count, and the soft segment is ABSENT when the cap never engaged. 1956 -> 1968: +12 for the non-fatal SOFT word cap (#221, from #220) -- pure over_soft_length boundary + constant (3), hard 20-150 bound proven UNCHANGED at 150/151 (2), fixture provenance checks (2), and behavioural wiring through generate_comments over the mocked complete_json seam: long-over-soft-then-short-on-repair carries the shorten target (2), a persistently-over-soft-but-hard-clean draft is QUEUED not dropped/B4'd (2), a genuine hard failure still drops (1). 1955 -> 1956: +1 net for replacing the rule5_flags source-grep with two behavioural wiring checks (drive generate_comments over the mocked seam; assert the RULE5 FLAGS segment fires/does-not-fire on family_note; P70 grep-not-behaviour); 1942 -> 1955: +13 for P98 rule5_flags detect-and-flag tests (#217); 1940 -> 1942: +2 for canary empty-200 guard (issue #208 false alarm); 1927 -> 1940: +13 for friendly network-distance + reply-date labels (Brent 2026-08-15); 1916 -> 1927: +11 for issue #205's PURE repair
                              # helper, src/repair_205.py's
                              # repair_shifted_inbound_row -- the row-35
                              # fixture straight from the issue's own report
                              # table (each of the 6 fields individually,
                              # incl. Reply_Draft reconstructed FROM
                              # Strategy_Note by name), no-spillover honest
                              # partial repair, None/non-str coercion, and an
                              # all-blank input. RECOUNTED from `grep -c
                              # '^PASS'`. [2026-08-15]
                              #
                              # 1906 -> 1916: +10 for issue #205's fail-
                              # before-write guard,
                              # sheets.verify_engagement_schema_fresh: a
                              # Schema snapshotted at the top of a stage's
                              # run() must be re-checked against the LIVE
                              # header immediately before any write trusts its
                              # resolved column letters. Covers: the guard
                              # itself (no-op on a match, raises
                              # core.SchemaDriftError on an insert, raises on
                              # a pure reorder too -- exact-equality, not
                              # same-set-of-names) plus detection.run,
                              # inbound_generation.run and .run_dm each
                              # aborting with NOTHING written when the header
                              # drifts between schema-load and their own
                              # write. RECOUNTED from `grep -c '^PASS'`.
                              # [2026-08-15]
                              #
                              # 1885 -> 1906: +21 for issue #201 (2026-08-15,
                              # ACTIVE INCIDENT) -- Engagement Log resolved BY
                              # NAME from the live header instead of the
                              # frozen 32-column position list. Covers:
                              # ENGAGEMENT_LOG_REQUIRED_COLUMNS excludes
                              # exactly "Comment_Draft" (2, incl. the source
                              # audit backing the exclusion), the poster.run
                              # header-check split across verify_schemas
                              # (QUEUE+SCORED, unchanged strict) and the new
                              # sheets.load_engagement_schema (4), a
                              # RuntimeError from either propagating with
                              # nothing written (4), sheets.load_engagement_
                              # schema against the REAL incident live header
                              # (37 cols, 5 inserted + 1 renamed) resolving
                              # Posted_By_Account and both inbound spans to
                              # their correct physical position (5),
                              # poster._append_engagement_log against that
                              # same header landing values at the right
                              # index, sized to the live width, with the 5
                              # human columns AND the renamed Comment_Draft
                              # cell left blank (5), a missing required
                              # column raising and naming it across all three
                              # writer modules (4), and the negative case --
                              # the real incident header does NOT raise (1).
                              # RECOUNTED from `python tests_logic.py | grep
                              # -c '^PASS'`. [2026-08-15]
                              # 1869 -> 1885: +16 for account_monitor.py's
                              # evaluate_account (wayfinder #185, the
                              # account-safety monitor). Covers the clean
                              # case, the load-bearing divergence from
                              # check_account_health.assess() -- CONNECTING
                              # alongside OK is NOT an alarm here, alone or
                              # paired (2) -- each of the four real bad
                              # statuses individually (4), an unrecognized
                              # status alarming by exclusion rather than an
                              # allowlist gap, empty/missing/non-list
                              # sources[] (3), a non-dict account payload and
                              # a None payload (2), one bad source among
                              # three -- alarm and the detail names only the
                              # offender, not the healthy ones either side
                              # (2), and a non-dict entry inside sources[]
                              # reported as unreadable rather than crashing.
                              # RECOUNTED from `python tests_logic.py | grep
                              # -c '^PASS'`. [2026-08-15]
                              # 1799 -> 1834: +35 for inbound Stage 5
                              # connection-acceptance-watch (wayfinder #177,
                              # src/detection.run_acceptance_watch +
                              # src/unipile.get_user). 1834 -> 1869: +35 for
                              # inbound Stage 6 DM-gen (wayfinder #179,
                              # src/inbound_generation.run_dm +
                              # prompts/inbound_dm_system.md). RECOUNTED from
                              # `python tests_logic.py | grep -c '^PASS'`.
                              # Prior history: 1752 -> 1799: +47 for inbound Stage 3 reply-time
                              # generation (wayfinder #168, src/inbound_generation.py
                              # + prompts/inbound_reply_system.md + two new
                              # surface_preflight checks). Covers eligible_rows'
                              # three gates (blank Lead_ID, no captured reply,
                              # already-drafted on EITHER draft cell, 6),
                              # _row_context's join incl. the Comment_Final
                              # fallback and the no-Post_Text skip signal (4),
                              # _has_banned_dash em/en vs plain-hyphen
                              # discrimination (4), _parse_reply_result's
                              # defensive coercion (4), _plan_writes hitting
                              # EXACTLY cols V/W/Z and none of the frozen-15 or
                              # Reply_Status/Reply_Sent_Date/Connection_Status/
                              # Connection_Request_Sent_Date/Connection_Accepted_
                              # Date columns (9), a full run() integration
                              # fixture through stubbed sheets + complete_json
                              # (skipped_no_context, the one write, its exact
                              # range, 8) and its per-row-error twin (alerts
                              # once, never writes, generated 0, 4), plus the
                              # two new surface_preflight checks: clean on the
                              # real prompt (2) and four mutations -- a renamed
                              # {{RUBRIC}} placeholder, an injected banned-vocab
                              # table header, a canonical closer-family name
                              # written in PLAIN PROSE (proving the substring
                              # check catches what the numbered-list regex
                              # would miss), and a VPn. marker (4), plus the
                              # wiring-into-check_surfaces() pair (2).
                              # A first draft of the reply prompt's own
                              # STRATEGY_NOTE section accidentally tripped
                              # check_inbound_reply_no_restatement itself: item
                              # 3 read "...where this exchange sits -- first
                              # reply..." and the " -- " made
                              # _extract_generation_closer_families misread it as
                              # a numbered closer-family line. Caught by running
                              # the check against the file it polices, not by
                              # inspection; reworded to drop the dash separator.
                              # RECOUNTED from `grep -c '^PASS'`. [2026-08-14]
                              # 1715 -> 1752: +37 for inbound Stage 4 reply
                              # detection (wayfinder #170, src/detection.py +
                              # UnipileClient.list_comment_replies). Covers
                              # list_comment_replies (URL/params/items/non-2xx/
                              # missing-items/non-dict-body, 6),
                              # match_author_reply (exact provider_id, mismatch,
                              # blank-provider_id name fallback, name mismatch,
                              # first-match-wins, empty list, missing
                              # author_details, non-dict reply, both-blank ->
                              # None, 9), capture_fields (2), is_expired
                              # (within/past/boundary/unparseable/blank/bare-date,
                              # 6), and a full detection.run() integration
                              # fixture through stubbed sheets + a fake
                              # UnipileClient: the watch-gate (blank account,
                              # already-captured, no queue join, expired -- none
                              # of the four ever construct a client), the
                              # write-back (exactly one write, exact A1 span,
                              # exact 4 values, does not touch Reply_Date/
                              # Current_Status), and the fail-soft per-row error
                              # path (caught, alerts once naming the count,
                              # never writes). RECOUNTED from
                              # `grep -c '^PASS'`. [2026-08-14]
                              # 1704 -> 1715: +11 for inbound Stage 2 schema
                              # scaffold (wayfinder #165): resolve_post author
                              # extraction (3 cases), ENGAGEMENT_LOG_COLUMNS
                              # width/order (4), and _append_engagement_log's
                              # two new post-time cells (4). 1687 -> 1704: +17 for stage 7f (the warm-up
                              # ramp, docs/multi_account_priority_plan_
                              # 2026-08-12.md "Warm-up ramp"). New
                              # `limits._ramp_allowance` pure helper plus its
                              # application inside `resolve_limits` (an outer
                              # `min()` against the cap already computed) and
                              # `Config.default_ramp_days` (blocked in
                              # sheet_maintenance.FORBIDDEN_CONFIG_KEYS since
                              # stage 7c). 11 checks on `_ramp_allowance`
                              # itself (inert-on-None, day-0, future-start,
                              # midpoint, ramp-complete, only-ever-lowers x2,
                              # cap=0 across all three branches x3), 3
                              # end-to-end through `resolve_limits` (mid-ramp
                              # lowers daily_cap, hourly_cap/max_per_wake
                              # untouched by the ramp x2), 1 proving the
                              # blank-Ramp_Start_Date inert guarantee through
                              # the full seam, 2 for `Config.default_ramp_days`
                              # (absent -> 14, sheet wins), 1 re-asserting
                              # FORBIDDEN_CONFIG_KEYS membership (the SET
                              # already carried default_ramp_days as of stage
                              # 7c; this is a fresh discriminating check on
                              # it, not a duplicate of the stage-7c one, which
                              # asserts the same membership by subset
                              # comparison of all three defaults together) --
                              # 17 new checks total.
                              # RECOUNTED from `grep -c '^PASS'`. [2026-08-14]
                              # 1678 -> 1687: +9 for stage 7e (poster.py's
                              # _select_fresh_target: two-tier candidate
                              # ordering -- urgent tier (eb <= today +
                              # urgency_days) most-urgent-first with absolute
                              # precedence, slack tier by Total descending,
                              # ties on Queue_ID; new cfg.urgency_days, code
                              # default 7, docs/multi_account_priority_plan_
                              # 2026-08-12.md). The plan's explicit 7e trap
                              # (tier precedence beats a bare Total sort) plus
                              # within-urgent, within-slack (incl. a Total
                              # tie), the inclusive urgency_days boundary on
                              # both sides, the QID 209 sweep-all-expired
                              # invariant preserved under the split, and
                              # _total_of blank/malformed -> sorts last --
                              # 9 new checks, all discriminating (verified by
                              # breaking the group split, the sign on Total,
                              # the boundary operator, and the sweep-vs-fresh
                              # grouping in turn and reading the failure).
                              # RECOUNTED from `grep -c '^PASS'`. [2026-08-14]
                              # 1674 -> 1678: +4 for stage 7d (assignment.py's
                              # rule 2 replaced: least-recently-posted ->
                              # priority waterfall, 2026-08-14). The 7
                              # existing pick_account(...) call sites dropped
                              # `last_posts=`; the 4 pure-`pick_account`
                              # ordering checks that asserted LRP behaviour
                              # (never-vs-real, oldest-wins, tie-on-None,
                              # tie-on-same-timestamp -- 4 checks) were
                              # REPLACED, not merely edited, by 6 priority
                              # checks (priority-not-first, blank-sorts-last,
                              # equal-priority tiebreak, both-blank tiebreak,
                              # N=1 inert with a real priority, N=1 inert with
                              # a blank priority) plus 2 N=1/pin checks
                              # unchanged in shape (pin-hits-despite-priority
                              # x1, pin-beats-priority x1 NEW) -- net +3 in
                              # that block (12 new vs 9 old). The
                              # `_pw_run_multi` integration check ("ledger
                              # stage 2" #7) that exercised LRP end-to-end
                              # through poster.run was similarly REPLACED (not
                              # edited) by two checks: one confirming
                              # assignment no longer reads posting history at
                              # all (blank-priority tie -> account_id, not
                              # last-post-time), one confirming a real
                              # Priority difference still wins through the
                              # full poster.run path -- net +1. RECOUNTED via
                              # `python tests_logic.py | grep -c '^PASS'`.
                              # 1655 -> 1674: +19 for stage 7c (pacing reads
                              # per-account hourly_cap/max_per_wake instead
                              # of module constants, 2026-08-14) -- decide()'s
                              # 6 gate-isolation calls plus the ledger-union
                              # and double-count-trap calls updated to the
                              # new signature (no new PASS from those, same
                              # assertions); NEW: 4 max_per_wake/hourly_cap
                              # param-drives-the-gate discriminators, 6
                              # Config.default_hourly_cap/default_max_per_wake
                              # parity+override checks, 1
                              # FORBIDDEN_CONFIG_KEYS-contains-the-3-new-keys
                              # check, 4 resolve_limits account-override-vs-
                              # Config-default cases (hourly_cap x2,
                              # max_per_wake x2), 3 N=1 inert-parity checks
                              # (hourly_cap==3, max_per_wake==3, decide still
                              # blocks at 3 exactly as the pre-stage-7c module
                              # constant did), and 1 mutation-verify
                              # discriminator on poster.run's own decide()
                              # call site (an hourly_cap/max_per_wake param
                              # swap there is caught only by a test whose
                              # account has genuinely different values for
                              # the two -- confirmed to fail under that exact
                              # mutation, then reverted). RECOUNTED via
                              # `python tests_logic.py | grep -c '^PASS'`, not
                              # computed by addition.
                              # 1645 -> 1655: +10 for posting_account's
                              # stage 7b (parsing Priority/Hourly_Cap/
                              # Max_Per_Wake/Ramp_Start_Date, 2026-08-14) --
                              # the widened 11-column ACCOUNTS_COLUMNS
                              # check, the new-fields-default-None
                              # construction check, a full 11-col
                              # parse_roster row, blank H-K -> all None, an
                              # old 7-cell-wide row still padding correctly,
                              # malformed new-column ints via _parse_cap,
                              # and five _parse_date cases (valid/blank/
                              # whitespace/two malformed shapes). RECOUNTED
                              # via `python tests_logic.py | grep -c
                              # '^PASS'`, not computed by addition.
                              # 1637 -> 1645: +8 for limits.resolve_limits
                              # (stage 7a', the cap-resolution seam,
                              # 2026-08-14) -- four daily_cap parity cases
                              # against _todays_cap, hourly_cap/max_per_wake
                              # against the pacing constants, frozen-ness,
                              # and the exact field set. RECOUNTED via
                              # `python tests_logic.py | grep -c '^PASS'`,
                              # not computed by addition.
                              # 1617 + 1536 chains MERGED 2026-08-13.
                              # RECOUNTED from grep -c '^PASS' after the
                              # merge, NOT derived by adding the two
                              # branch floors -- this file's own rule,
                              # and the arithmetic happens to agree
                              # (1516 base + 101 ledger + 20 census),
                              # which is a check on the recount rather
                              # than a substitute for it.
                              # 1610 -> 1617 (RECOUNTED from grep -c '^PASS'):
                              # +7 from a SECOND cold review, which found a
                              # SURVIVING MUTANT in the checks added by the
                              # first one.
                              # The canary test stubbed sheets.get_values as
                              # `lambda rng: rows` -- THE RANGE ARGUMENT WAS
                              # DISCARDED. Asking for U:W instead of U:X
                              # passed all 1610 tests. Live, that returns
                              # 3-wide rows, `len(row) > 3` is never true, the
                              # evidence cell is always blank, and the canary
                              # silently reverts to counting Posted_Status
                              # alone -- the exact defect that hunk removes,
                              # green suite, docstring claiming otherwise.
                              # PINNING THE COLUMN ORDER PROVES NOTHING UNLESS
                              # THE READ ACTUALLY REQUESTS THAT RANGE. The
                              # stub captures `rng` now.
                              # Also: a row carrying evidence with a CLEARED
                              # Posted_At was silent in BOTH directions --
                              # posted_today matches on an ISO date prefix,
                              # which a blank fails, so it counted toward no
                              # cap; and discrepancies() skipped any row it
                              # could not parse a stamp from, so it raised no
                              # alarm. The blind-spot note saying so had been
                              # deleted when the scope changed while the code
                              # kept the blind spot.
                              # And the run summary now carries an explicit
                              # failure marker rather than a fabricated zero:
                              # "checked, found none" and "never ran" must not
                              # look identical in the record.
                              # 1595 -> 1610 (RECOUNTED from grep -c '^PASS'):
                              # +15 from a COLD REVIEW of the branch, and one
                              # of them was a live overshoot the module was
                              # built to prevent.
                              # THE COUNT WAS max(|A|, |B|), NOT |A union B|.
                              # Those are equal only when one set contains the
                              # other. A day holding BOTH an evidence-only row
                              # (the P78 sweep shape) AND a status-only row (a
                              # legacy row, a 201 with no comment_id, or a hand
                              # edit during remediation) came up short.
                              # Measured: 25 real posts, |A|=22, |B|=24,
                              # max=24 -> a cap of 25 does not bind and a 26th
                              # comment posts. The old test ENSHRINED it --
                              # same fixture, wrong expected value -- because
                              # "NOT the sum" and "the max" were conflated.
                              # The sum double-counts the intersection; the
                              # union is the number of posts that happened.
                              # Fixture kept, expected value corrected, plus
                              # the 25-post regression case at the scale where
                              # it costs a post.
                              # Also: discrepancies are scoped BY KIND, not by
                              # date -- a row posted the 5th and swept the 9th
                              # carries Posted_At = the 5th, so a date scope
                              # dropped it on the 9th while nothing was wrong
                              # yet on the 5th. It alerted on NO day. The alert
                              # now also precedes the stale-sentinel latch, and
                              # its body describes the kind actually present
                              # (a 201 with no comment_id yields the opposite
                              # kind on a genuinely successful post).
                              # poster_canary was a SIXTH counting site with
                              # the identical defect; it counts through the
                              # Ledger now.
                              # THE CANARY CHECKS ARE DRIVEN, NOT GREPPED: the
                              # first pair asked whether "counts_as_posted"
                              # appeared in the function source and BOTH
                              # mutants survived, because getsource() includes
                              # the docstring, which names it. A source-text
                              # check its own docstring satisfies tests
                              # nothing.
                              # 1592 -> 1595 (RECOUNTED from grep -c '^PASS'):
                              # +3 pinning that the queue COLUMN NAMES the
                              # Ledger reads by string key actually exist in
                              # QUEUE_COLUMNS, and that the poster writes
                              # evidence to the same one the Ledger reads.
                              # Misspell Posted_Comment_ID and source B
                              # vanishes for every row forever: counts fall
                              # back to status-only, eligible() stops
                              # guarding, the alarm goes quiet -- and every
                              # other test stays green, because the fixtures
                              # build their own dicts. That is the PR #54
                              # failure mode (a change that ships inert while
                              # its title claims an effect), which is why
                              # this is a mechanical check and not a comment.
                              # The second check exists because the first is
                              # a regex over source: it pins that the regex
                              # actually FOUND the evidence column, so it
                              # cannot pass by matching nothing.
                              # 1580 -> 1592 (RECOUNTED from grep -c '^PASS'):
                              # +12 for Posting Ledger stage 4, the alarm.
                              # Taking the max PREVENTS the overshoot; this is
                              # the half that makes the WRITER findable, which
                              # is the part still unsolved. Two sightings have
                              # been lost already -- 2026-08-08 sat unread for
                              # three days and 2026-08-04 was never chased at
                              # all ("origin unknown; not in any doc").
                              # Checked BOTH ways, because an alarm has two
                              # failure modes and only one of them is loud: it
                              # fires naming the Queue_ID and the overwriting
                              # Posted_Status text, AND it stays silent on
                              # clean data and on legacy pre-evidence rows. An
                              # alarm that cries wolf every wake gets filtered,
                              # and then the third sighting is lost like the
                              # first two.
                              # The PLACEMENT is pinned by its own check: the
                              # call sits before every early-exit gate, because
                              # on ET 2026-08-08 the cap was reached and wake
                              # after wake returned at the daily-cap gate -- an
                              # alert sited after it would not have fired on
                              # the one day it was needed. Mutation-verified by
                              # moving the call, not by reading it.
                              # And it must NEVER stop the wake: it runs
                              # outside run()'s per-post try, so an alarm that
                              # can halt posting is worse than no alarm.
                              # 1574 -> 1580 (RECOUNTED from grep -c '^PASS'):
                              # +6 for Posting Ledger stage 3, which gives
                              # eligible() the evidence clause -- the first
                              # stage that changes what the poster DOES, which
                              # is why it ships alone.
                              # THE SHAPE IT GUARDS DOES NOT EXIST IN
                              # PRODUCTION, and that is the reason it needs a
                              # test rather than a note: the observed
                              # 2026-08-08 writer STAMPS Posted_Status rather
                              # than clearing it, so every overwritten row
                              # correctly stayed out of candidacy and nothing
                              # was double-posted. That was luck. A writer
                              # that BLANKED the cell on an already-posted row
                              # would have re-admitted it, and the poster
                              # would have commented twice under the same
                              # LinkedIn post as the same identity --
                              # excluded_urls is within-wake only and would
                              # not catch it. Nothing in the live sheet would
                              # fail if this regressed.
                              # Checked at the unit level AND end to end
                              # through poster.run, where the candidate filter
                              # actually lives, each paired with a clean-row
                              # control so the clause cannot pass by closing
                              # candidacy for everything.
                              # 1559 -> 1574 (RECOUNTED from grep -c '^PASS'):
                              # +15 for Posting Ledger stage 2, the repoint.
                              # NET of rewrites: the stage-1 parity block
                              # compared the Ledger against pacing.posted_today
                              # / posted_in_last_hour / consecutive_failures
                              # and assignment.last_post_at, and stage 2
                              # DELETES all four. Those checks now pin the
                              # values those functions returned on the same
                              # fixture, verified green at commit 79ce271 --
                              # which is where the parity claim permanently
                              # lives, in a commit that still had both sides.
                              # Deleting them instead would have retired the
                              # only evidence the refactor changed nothing.
                              # A mutation pass over the repoint left SEVEN
                              # survivors, and that is the real content of
                              # this raise. SIX were PRE-EXISTING gaps stage 2
                              # merely exposed: nothing drove the candidate
                              # filter (the cross-wake DOUBLE-POST guard),
                              # B2's wiring, the wake-start cap gate's
                              # ordering, or -- because they are inert at N=1
                              # -- the global per-wake ceiling, decide()'s
                              # per-account ledger view, or last_posts. The
                              # seventh was stage 2's own and is the trap
                              # decide()'s docstring warns about in capitals:
                              # re-adding `+ posts_this_wake` to a daily count
                              # that record() already folds it into. A
                              # docstring warning is not a test. All seven are
                              # now killed by a named check.
                              # 1516 -> 1559 (RECOUNTED from grep -c '^PASS'):
                              # +43 for the Posting Ledger, stage 1
                              # (src/ledger.py). The load-bearing block is
                              # PARITY: on clean fixture data every Ledger
                              # answer is compared against the pacing /
                              # assignment function it will replace, for two
                              # accounts, plus four checks pinning that the
                              # fixture actually discriminates (a fixture
                              # where every answer is 0 or None would pass
                              # parity while proving nothing). Without that
                              # block the stage-2 refactor that repoints five
                              # call sites is unattributable.
                              # Then the 2026-08-08 case as a fixture: an
                              # overwritten Posted_Status with the evidence
                              # cells intact must STILL count toward the
                              # daily total, the rolling hour and
                              # last_post_at -- each paired with the assertion
                              # that today's pacing/assignment function gets
                              # that same fixture WRONG, which is what makes
                              # the test discriminate rather than merely
                              # agree. max() is driven by taking a source
                              # away rather than by mocking. discrepancies()
                              # is checked BOTH ways: it fires on the
                              # corrupted row and stays silent on clean data,
                              # because an alarm that fires on clean data
                              # becomes noise and the next sighting is lost
                              # (two have been already).
                              # eligible() is pinned at TODAY'S predicate on
                              # purpose -- stage 3 adds the evidence clause;
                              # asserting it here would make stage 1 a
                              # behaviour change and falsify its parity claim.
                              # ---- merged from master 2026-08-13: the
                              # census PR raised the same floor in
                              # parallel. Both chains kept; the live number
                              # above is RECOUNTED post-merge, not the sum.
                              # 1516 -> 1536 (RECOUNTED from grep -c '^PASS'):
                              # +20 for census_discrepancies.py, a read-only
                              # whole-queue audit. SAFETY properties AND
                              # BEHAVIOUR.
                              # THE BEHAVIOUR HALF EXISTS BECAUSE A COLD
                              # REVIEW MUTATED THE TWO LOAD-BEARING LINES AND
                              # BOTH SURVIVED: dropping undated rows from the
                              # lifetime total, and swapping counts_as_posted
                              # for says_posted -- which reverts to the exact
                              # undercount src/ledger.py was built to fix.
                              # This comment previously claimed the counting
                              # was "tested on the branch that carries
                              # src/ledger.py". IT WAS NOT TESTED ANYWHERE.
                              # A bare mutant score beside untested arithmetic
                              # reads as more coverage than exists.
                              # main() is now driven against a STUB Ledger so
                              # the checks run identically on a ref with the
                              # module and one without -- an `if it exists`
                              # guard would change the check COUNT between
                              # refs and break this floor. Where the real
                              # module IS present, a check pins that the stub
                              # agrees with it, so the fixtures cannot be
                              # measuring a fiction.
                              # Two of these were WEAK on the first pass and a
                              # mutation caught them: "sheet row" appears in
                              # two output sections, so the substring survived
                              # deleting it from one (now pins the Queue_ID/
                              # row PAIRING); and no fixture had a
                              # leading-space Posted_At, so _iso_day's
                              # deliberate no-strip -- which matches
                              # ledger._stamp_text, and whose absence would
                              # bucket a row the cap assigns to no day -- was
                              # unexercised.
                              # The env check reads CODE LINES ONLY: the first
                              # version searched the whole file and FAILED on
                              # the header comment explaining that those
                              # secrets are absent. The writer guard list also
                              # dropped a function that exists nowhere in the
                              # repo and gained ensure_tab/ensure_columns,
                              # which really do write.
                              # 1509 -> 1516 (RECOUNTED from grep -c '^PASS'):
                              # P97 REVIEW FIXES. Fresh eyes found the check
                              # missed four MORE furniture shapes (bullets,
                              # table pipes, emphasis around the digits, and
                              # the hyphen landing on the wrap) in docs that
                              # are bullet- and table-heavy; that its citation
                              # half was FILE-wide, so a copy pasted into any
                              # already-citing file passed clean; that an
                              # unguarded read_text let one undecodable file
                              # take down every check; and that the docstring
                              # restated the number it polices, so the check
                              # was a copy of its own subject.
                              # AND IT CORRECTED THE STORY: the blockquote
                              # case was NOT a survivor this check found. The
                              # patch reworded the candidate-2 doc to bring it
                              # under the anchor, wrapped it across a `>` line
                              # doing so, and then "discovered" the gap it had
                              # just made. The shape CLASS is real; the
                              # provenance was inflated.
                              # 1490 -> 1509 (RECOUNTED from grep -c '^PASS'):
                              # P97, candidate 7. check_measurement_claims --
                              # P96 fixed "one prose surface asserted a rival
                              # definition and nothing compared the two", then
                              # wrote the FINDING out longhand with nothing
                              # comparing THOSE copies. Verifying the candidate
                              # moved it again, as it did for every candidate
                              # in this review; the reasoning lives in
                              # check_measurement_claims' docstring rather than
                              # a fourth copy of it here. Restatement is
                              # allowed; UNCITED restatement is not.
                              # 1479 -> 1490 (RECOUNTED from grep -c '^PASS'):
                              # P96 REVIEW FIXES. A fresh-eyes pass found the
                              # negative half of check_eligibility_guidance did
                              # not catch a threshold WRAPPED across comment
                              # lines -- the normal shape in the file it
                              # polices. The P96 mutation that "proved" the
                              # check worked only passed because the rival
                              # definition was reintroduced on one line.
                              # 1465 -> 1479 (RECOUNTED from grep -c '^PASS'):
                              # P96, candidate 2. check_eligibility_guidance --
                              # apify_client asserted "ELIGIBLE IS Total_Score
                              # >= 45 ... Not the ACTION label" while all five
                              # gates computed is_eligible(ACTION), so a live
                              # keyword study's documented method was one
                              # nothing implemented. MEASURED before deciding:
                              # the two disagree on ONE row in 346 post-guard
                              # rows. NO module was built -- action_tier
                              # already owns it; see docs/adr/0001.
                              # 1462 -> 1465 (RECOUNTED from grep -c '^PASS'):
                              # P95, candidate 6 -- CLOSED WITHOUT A PATCH
                              # (its premise was wrong: dedup returns a list
                              # and two ints, not three ints, and both
                              # "surprising" behaviours are documented).
                              # Verifying it found the real gap:
                              # pull_recent_runs.classify_duplicates mirrors
                              # dedup's keying and its only agreement assertion
                              # sat behind a network call. Now bound offline.
                              # One of the three checks exists because a
                              # vacuity mutant SURVIVED: ids shorter than
                              # ACTIVITY_ID_RE's 15-digit floor made the
                              # agreement hold without ever id-matching.
                              # 1450 -> 1462 (RECOUNTED from grep -c '^PASS'):
                              # P94, candidate 5. check_query_count_claims --
                              # prose stating a DERIVED query count must agree
                              # with what the code derives. Four claims had
                              # already drifted, including
                              # theoretical_max_records' own docstring saying
                              # "22 queries x 20 = 440" four lines under the
                              # argument that a literal just moves the trap --
                              # the function returned 620.
                              # 1446 -> 1450 (RECOUNTED from grep -c '^PASS',
                              # not added as a delta): candidate 3 fixes the
                              # truncation defect the entry below pinned. The
                              # pinned KNOWN-DEFECT check was REWRITTEN to
                              # assert the fix, not deleted (net -1 +3 there),
                              # plus an under-cap no-change check and a pin on
                              # F4_REASON_CAP's VALUE. That last one exists
                              # because a mutation raising the cap 2000 ->
                              # 50000 SURVIVED the whole suite -- every other
                              # assertion about it was written `<= the
                              # constant` and moved with it, which is exactly
                              # the wrong fix for this defect wearing a
                              # plausible face.
                              # 1436 -> 1446: +10 for COMPOSING THE SCORED-ROW
                              # WRITE PATH. `scoring.complete_json` was rebound
                              # NOWHERE in this suite, so score_batch had never
                              # executed in a test at all, and the run()
                              # isolation block stubs five of the seven things
                              # run() calls. Every stage was covered; the CHAIN
                              # was not. Now faked only at the two real edges
                              # (complete_json and sheets) with _post_block,
                              # the shape guard, _verify_scores,
                              # unmapped_model_keys, assemble_row,
                              # apply_weekly_cap, gist_guard and write_rows all
                              # real. IT FOUND A LIVE DEFECT on the first run:
                              # _verify_scores APPENDS its override audit trail
                              # to F1_Reason and assemble_row TRUNCATES that
                              # field at F4_REASON_CAP, so a long model reason
                              # silently drops the record of why an ACTION was
                              # corrected. Pinned as current behaviour, NOT
                              # blessed. Six mutations, all killed by a named
                              # check -- one only after a fix (a skipped append
                              # tripped write_rows' own row-count verify and
                              # CRASHED the file with no FAIL line).
                              # RECOUNTED from `grep -c '^PASS'`. [2026-08-13]
                              # 1412 -> 1436: +24 for the SPEND GATE REGISTRY
                              # (src/spend_gate.py). The invariant "gates at
                              # the call site, never in shared code" was
                              # enforced by scanning run_pass's source for four
                              # literal tokens -- a property of TEXT, and P90
                              # made the hazard concrete by giving two scripts
                              # with two budgets ONE run_pass body. require()
                              # now returns an opaque authorization that the
                              # shared body demands as a parameter, so an
                              # ungated billed call is unreachable rather than
                              # merely unwritten. Registry <-> source parity is
                              # asserted BOTH ways; disjointness is derived, not
                              # restated. Eight mutations, all killed by a NAMED
                              # check -- two only after fixes: check()'s
                              # gate-name comparison had no test at all, and
                              # deleting the gate check CRASHED the suite
                              # instead of failing a check until the stand-in
                              # returned a well-formed ScrapeResult.
                              # RECOUNTED from `grep -c '^PASS'`. [2026-08-13]
                              # 1392 -> 1412: +20 for the SCRAPE-SEAM REFACTOR.
                              # scrape_lane is now the one seam and returns a
                              # frozen ScrapeResult; run_scrape went private.
                              # New coverage: raw=True makes no retry call,
                              # `retried` as a named absence (three-way, so a
                              # constant True cannot pass), ScrapeResult/ScrapeRun
                              # frozen + assignment raises, `runs` carries one
                              # entry per actor call DERIVED from the fixture's
                              # own call log, usage_total_usd None-not-0.0 at
                              # BOTH capture sites, the B7 `query.search`
                              # precondition the suite was structurally blind to,
                              # and run_pass identity across the two harnesses.
                              # Seven mutations run, all killed by a named check
                              # -- including one that SURVIVED first pass and
                              # bought the "both capture sites" assertion.
                              # RECOUNTED from `grep -c '^PASS'`, not added.
                              # [2026-08-13]
                              # 1372 -> 1392: +20 for Patches 56/57 (geography
                              # widened to US/CA/GB/AU, private-school
                              # auto-skip removed) and their three preflight
                              # guards. RECOUNTED from `grep -c '^PASS'`
                              # after rebasing onto post-P89 master; the
                              # branch was cut pre-P77/P88/P89 and its own
                              # entry read 1315 -> 1322.
                              # 1364 -> 1372: +8 net for P89 (detail below).
    # 1315 -> 1322: +7 for check_scoring_version_pins, a leg that never
    # existed -- check_version_pins covers only the COMMENT rubric, so the
    # scoring rubric's pin/header/filename could disagree silently. Proven by
    # mutation 2026-08-12: SCORING_RUBRIC_VERSION reverted to v7_patched55
    # against a v7_patched56 file produced no problem and left the suite
    # green. Counts the clean case, both legs of the surviving mutant, the
    # header/filename disagreement a rename invites, the en/em/hyphen dash
    # variants (the live header uses an EN DASH -- a separator class that
    # missed it would report "could not locate" instead of a mismatch and
    # test nothing), the missing-header case, and an argument-free assertion
    # that the live repo agrees with itself. RECOUNTED from
    # `grep -c '^PASS'`. [2026-08-12]
    # 1322 -> 1335: +13 putting the two NEW RULES under mechanical guard, so
    # neither can drift back in prose. Code cannot ENFORCE either -- the
    # scoring model decides both by reading the rubric -- so these fail the
    # BUILD when the rubric text stops matching src/core.py's declaration.
    # check_private_school_rule_absent is INVERTED (Patch 57 deleted the rule;
    # a deletion needs guarding too, and the only place it can grow back is
    # the surface it was deleted from). check_geography_scope_parity compares
    # the rubric's in-scope codes to IN_SCOPE_COUNTRY_CODES. Counts both
    # clean cases, the resurrected row, keywords returning via a table row AND
    # via a section note, the 'st.'-inside-prose false positive that would
    # have got the check deleted on day one, the patch-log discrimination
    # (deleted keywords are quoted verbatim in the history and must NOT fire
    # -- a whole-file grep could only pass by censoring the record), codes
    # missing/extra vs the constant, the lost GB-not-UK warning, and the
    # deleted geography row. Mutation-verified against the LIVE rubric, 4 of
    # 4 killed; M2 (a code dropped from the enumeration while surviving in the
    # same row's prose) SURVIVED the first version of the check and is why it
    # anchors to the enumeration rather than the row. RECOUNTED from
    # `grep -c '^PASS'`. [2026-08-12]
                              # [superseded floor line, kept as changelog]
                              # 1288 -> 1304: +16 for
                              # RECOUNTED from `grep -c '^PASS'` after
                              # rebasing onto post-P88 master.
                              # 1344 -> 1364: +20 for P88 (detail below). The
                              # 1364 -> 1372: +8 net for P89 (detail below).
                              # STACKED on P88, so the base is 1364 not 1337.
                              # 1344 -> 1364: +20 for P88 (detail below). STACKED
                              # 1337 -> 1345: +8 NET for P89's scrape_probe spend
                              # gate. THAT SCRIPT SPENT APIFY CREDIT WITH NO
                              # CONFIRMATION GATE AT ALL: budget_ok() refuses
                              # only when the account is ALREADY at its billing
                              # cap and FAILS OPEN by design, and PROBE_MODE
                              # defaults to "live", so a bare `python
                              # scrape_probe.py` started an actor run per arm --
                              # $7.12 worst case across the seven arms.
                              # +1 the gate name exists, +4 the gate EXECUTED
                              # (main() returns 2, run_scrape called zero times,
                              # the refusal happens before budget_ok AND
                              # read_baseline so no network call is made at all,
                              # and PROBE_MODE=recompute stays ungated because
                              # it is the $0 path), +2 COST_PER_POST_USD now has
                              # ONE declaration (it moved to scrape_probe, the
                              # lower module: keyword_yield imports it and
                              # measure_keyword_candidates reads it through
                              # keyword_yield).
                              # +2 net on the disjointness pair: the old single
                              # hardcoded-literal check is REPLACED (-1) by two
                              # DERIVED ones (+3) that extract each script's
                              # gate names from its own source across all seven
                              # billed harnesses. The literal version could not
                              # see a rename and could not see a third script
                              # joining -- it restated the names it claimed to
                              # verify, which is the defect PR #123 exists to
                              # fix, reproduced inside #123's own fix.
                              # on P77, so the base is 1344 not 1337.
                              # base is 1344, NOT the 1337 the entry below
                              # quotes: P77 landed first and took it to 1344.
                              # RECOUNTED from `grep -c '^PASS'` after rebasing
                              # onto post-P77 master, never derived by addition.
                              # 1337 -> 1344: +7 from P77 (repair-ladder closer
                              # 1337 -> 1357: +20 for P88's check_domain_glossary,
                              # the TENTH surface check. CONTEXT.md states facts
                              # about code and NOTHING READ IT until now; PR #123
                              # had already put a `Scrape Result` entry in it
                              # describing a frozen dataclass THAT DOES NOT
                              # EXIST -- a claim that was not stale but never
                              # true. Every glossary term now carries a
                              # `<!-- binds: verb:target -->` comment resolved by
                              # IMPORTING or CALLING the thing it names, and a
                              # term with no binding is itself a problem, so a
                              # new term cannot be added unchecked.
                              # +1 clean binding, +1 missing binding, +1 failing
                              # binding, +1 frozen=True is required (not merely
                              # "is a dataclass"), +2 the `!` inversion in BOTH
                              # directions -- it is what lets a designed-not-
                              # built concept be named honestly, and it fails
                              # the day the thing gets built, +5 exceptions
                              # default closed (unknown verb / outside src/ /
                              # module will not import / malformed target /
                              # member with no #value are all REPORTED, never
                              # skipped), +1 negation does not excuse a module
                              # that will not import, +1 emits: really calls
                              # _post_block, +1 the emitted-key derivation is
                              # SHARED with check_scoring_input_contract rather
                              # than written twice, +2 member:/constants:,
                              # +1 the live CONTEXT.md is clean, +1 it still
                              # carries >= 12 terms and >= 12 bindings, +1 an
                              # empty glossary FAILS rather than passing
                              # vacuously, +1 the check is actually wired into
                              # check_surfaces() -- an unwired check is inert.
                              # failures). Two ladder-routing tests proving a
                              # closer-novelty (P57) or family-budget (P59)
                              # failure sends attempt 1 straight to full regen
                              # instead of repair; one discriminating test
                              # proving a non-closer mechanical failure still
                              # gets a repair (the fix gates on failure TYPE,
                              # not a blanket repair disable); two
                              # closer_move=0 / value_prop=0-from-repair
                              # preservation tests (D2: 0 is a declaration, not
                              # undeclared); and two retroactive-family-block
                              # boundary tests (strictly-greater fires, the
                              # legitimate at-ceiling equal case does not).
                              # REBASED 2026-08-13. This entry read 1166 -> 1173
                              # when the branch was cut on 08-08; it was 75
                              # commits behind by the time it landed. RECOUNTED
                              # from `grep -c '^PASS'` against the REBASED tree:
                              # 1337 + 7 = 1344 is what the count RETURNED, not
                              # how it was obtained.
                              # 1332 -> 1337: +5 pinning that SPEND GATES ARE
                              # PER-SCRIPT and run_pass() carries none.
                              # keyword_yield.py had NO gate assertion at all
                              # before this (+2: KEYWORD_YIELD_CONFIRM,
                              # KEYWORD_YIELD_DEEP), the two scripts' gate
                              # names are asserted DISJOINT (+1), and each
                              # run_pass's OWN source is scanned for any env
                              # read or gate name (+2). Pinned ahead of the
                              # planned collapse of the two near-identical
                              # run_pass bodies: once shared, a gate read
                              # inside that body would let one script's
                              # confirmation authorise the other's spend, and
                              # nothing would fail -- the wrong script would
                              # just run.
                              # 1327 -> 1332: +5 for P86's candidate query list
                              # (CANDIDATE_QUERIES, 18 -> 31 queries): the list
                              # is non-empty and sized (+1), no candidate
                              # duplicates a shipped tier query -- which would
                              # double that query's spend and make its column-AA
                              # attribution ambiguous, the exact signal P86 reads
                              # (+1), no candidate carries more than ONE Boolean
                              # operator (+1), and the P85 interaction: 31
                              # queries split into 4 batches none over the
                              # ceiling, preserving every query exactly once
                              # (+2). The lane-count, lane-composition and B7
                              # shipped-bound checks were UPDATED not added
                              # (18 -> 31, 360/486 -> 620/837).
                              # 1315 -> 1327: +12 for P85 scrape_lane batching
                              # (SCRAPE_BATCH_SIZE / _batched): batches
                              # partition each pass exactly once with order
                              # preserved and none over the ceiling (+3),
                              # overrides reach EVERY batch not just the first
                              # (+1), the <= boundary at exactly
                              # SCRAPE_BATCH_SIZE stays one call (+1), no retry
                              # when nothing is missing and all batches merge
                              # (+2), the RETRY is batched on the same ceiling
                              # and still asks each missing query at most once
                              # and never a found one (+3), finished_at is the
                              # max across ALL batches (+1), and an empty lane
                              # still makes exactly one call as it did pre-P85
                              # (+1). The two B7 assertions in scrape_lane test
                              # 6 were UPDATED, not added -- the bound is
                              # unchanged by batching, which is the point of
                              # re-asserting it against the real lane.
                              # 1288 -> 1304: +16 for
                              # measure_keyword_candidates.py's
                              # KEYWORD_CANDIDATES_QUERIES override
                              # (resolve_candidates / _parse_custom_queries):
                              # unset stays byte-identical to the built-in
                              # arms (+3), 'query|ARM' parsing incl. a
                              # Boolean operator + internal spacing surviving
                              # intact (+3), only the first '|' splits (+1),
                              # missing '|' raises rather than silently
                              # defaulting an arm (+2), dedupe on the
                              # (query, arm) pair incl. same-query-different-
                              # arm NOT deduping (+3), comma-fallback parsing
                              # (+1), and arbitrary (non-S/P) arm labels
                              # aggregating correctly through
                              # aggregate_by_arm()/build_report() (+3).
                              # RECOUNTED from `grep -c '^PASS'`.
                              # 1273 -> 1288: +15 for run_log's scrape volume
                              # floor (recent_scraped_counts,
                              # _scrape_volume_problems, check_scrape_volume)
                              # -- the under-delivery counterpart to B7's
                              # ceiling. RECOUNTED from `grep -c '^PASS'`.
                              # 1251 -> 1273: +22 for apify_client.scrape_lane
                              # (P82) -- per-query empty-return detection plus
                              # a single retry, wired into main.py's lane loop.
                              # Covers: no-missing single-call (+5), some-
                              # missing retries only the missing subset and
                              # carries the SAME overrides (+6), still-empty-
                              # after-retry reports and does not loop (+3),
                              # all-empty retries everything and returns
                              # cleanly (+3), finished_at is the max across
                              # both calls incl. a retry that finishes EARLIER
                              # (+3), and the B7 invariant -- the retry can
                              # never re-ask an already-answered query, so the
                              # merged count is bounded by
                              # theoretical_max_records() even at the
                              # all-empty-then-fully-saturated edge (+2).
                              # RECOUNTED via `python tests_logic.py | grep -c
                              # '^PASS'`. [2026-08-11]
                              # 1248 -> 1251: +3 for measure_keyword_candidates.py's
                              # static safety scan (no sheet-write call, both
                              # spend gates present) -- same discipline as
                              # rescore_sample.py's own scan. [2026-08-11]
                              # 1241 -> 1248: +7 for the Patch 46 content-maximal
                              # promotion enforced in code (src/scoring.py's
                              # _verify_scores). Pins the conjunction, the
                              # 62-63 zone, the ordering against Patch 30, the
                              # Auto_Skip_Reason escape, and the deliberate
                              # BOUNDARY that a content-maximal 62 labelled
                              # Monitor is NOT promoted. RECOUNTED via
                              # `python tests_logic.py | grep -c '^PASS'`.
                              # [2026-08-11]
                              # 1237 -> 1241: +4 net, score_roster_sample.py's
                              # static safety scan (new sibling to
                              # rescore_sample.py's own scan): no sheet-write
                              # helper call, no run_scrape call, the
                              # ROSTER_CONFIRM spend gate exists, and -- one
                              # notch stricter than rescore_sample.py, which
                              # is allowed a read-only sheets import -- no
                              # import of the sheets module in any form at
                              # all. Merged with the S3 floor raises below,
                              # which landed on master concurrently: the two
                              # are independent (+24 and +4 for the ISD
                              # disambiguation and RATES remeasurement, +4
                              # here), so the floors ADD rather than replace.
                              # RECOUNTED via
                              # `python tests_logic.py | grep -c '^PASS'`.
                              # [2026-08-11]
                              # (run 31404184535). Four source-grep parity
                              # checks became real object assertions against
                              # the imported RATES/NO_SIGNAL_TIERS -- a grep
                              # passes just as happily on a table that is
                              # present and wrong. Adds the invariant that
                              # every NO_SIGNAL tier is PRICED at the unmatched
                              # fallback (a tier could otherwise be flagged in
                              # the output and still move predictions), the
                              # probability-pair shape, the "non-US below US in
                              # every tier" Patch 8 property the arms are read
                              # through, and the provenance run id. RECOUNTED
                              # via `grep -c '^PASS'`. Mutation-verified with
                              # three more mutants: giving F1~14 its own rate,
                              # inverting a US/non-US pair, and dropping a tier
                              # from RATES each kill one named test.
                              # [2026-08-10]
                              # 1209 -> 1233: +24 for the ISD disambiguation
                              # (S3). tier_of had never been executed by any
                              # suite despite being the instrument that ranks
                              # probe arms. 6 real Texas districts from the
                              # 2026-08-10 measurement, 2 precedence checks
                              # (superintendent still F1~20, coach still
                              # F1~4-7), 6 genuine-agency regressions, 3 STATED
                              # PROXY BOUNDARY pins for the Michigan districts
                              # the fix knowingly gives up, 1 source-level
                              # anti-drift check that a bare \bISD\b
                              # alternative cannot come back quietly, and 4 on
                              # scrape_probe parity. Mutation-verified with
                              # four mutants, diffed against a pre-mutation
                              # BACKUP rather than against HEAD: re-adding bare
                              # \bISD\b kills 10 named tests, deleting the
                              # boundary docstring 1, un-flagging F1~14 from
                              # NO_SIGNAL_TIERS 1, restoring the hardcoded
                              # "n=2" flag text 1. The first mutant reported a
                              # false SURVIVED on its first run -- the mutated
                              # regex was unbalanced, so re.compile raised at
                              # import and the suite died before printing any
                              # FAIL. Exactly the trap the project instructions
                              # name; the diff is what caught it.
                              # RECOUNTED via `python tests_logic.py |
                              # grep -c '^PASS'`. [2026-08-10]
                              # 1208 -> 1209: +1 net from P81 (22 -> 15 scrape
                              # queries). No new behavior; the B7 volume guard
                              # was ONE check and is now TWO. The old
                              # `384 <= b7_ceiling()` did not just go stale, it
                              # went VACUOUS -- at 15 queries the theoretical
                              # max is 300, so 384 records cannot be returned,
                              # and the assertion still passed while comparing
                              # a volume above the maximum against the ceiling.
                              # Replaced by a derived full-bore check plus an
                              # observed-volume margin check. RECOUNTED via
                              # `python tests_logic.py | grep -c '^PASS'`.
                              # [2026-08-09]
                              # 1194 -> 1208: +14 from P80 (Query column
                              # persisted end-to-end: SCORED_POSTS_COLUMNS
                              # append, dedup() Layer-1 QUERY accumulation,
                              # assemble_row copying it through). 1 position
                              # pin (Query is the new last column; the two
                              # existing F1_Reason/F2_Reason position checks
                              # were edited in place, not counted as new). 2
                              # on assemble_row (record["QUERY"] copied
                              # through; the row dict's width still matches
                              # SCORED_POSTS_COLUMNS when projected the same
                              # way write_rows does). 11 on dedup()/
                              # _merge_queries: a 3-keyword match collapsing
                              # to one row with all 3 queries sorted and
                              # joined, survivor identity/order unchanged
                              # (same dict, first-in-list-order), blank/
                              # missing QUERY merging without KeyError, mixed
                              # blank+real producing only the real value with
                              # no stray ";", an all-blank set producing "",
                              # three determinism/no-duplicate-parts checks
                              # directly on _merge_queries, and Layer 2
                              # (cross-sheet) staying untouched. RECOUNTED via
                              # `python tests_logic.py | grep -c '^PASS'`
                              # against the post-edit tree, not derived by
                              # addition. [2026-08-09]
                              # 1187 -> 1194: +7 from P79 (author key derived
                              # from Author_LI_URL handle, name fallback).
                              # 6 new behavioral checks on apply_weekly_cap /
                              # _author_key directly: same-handle-different-name
                              # collision (P79-1), same-name-different-handle
                              # non-collision (P79-2, the false positive P79
                              # fixes), blank/non-/in/ URL falls back to the
                              # name key unchanged from P78 (P79-3), handle
                              # normalization folds slash/query/case/whitespace
                              # variants to one key (P79-4), a handle key and a
                              # name-fallback key never collide even on
                              # identical raw text (P79-5), and the cross-run
                              # pass suppressing a different display name that
                              # shares a prior row's handle (P79-7). +1 more on
                              # _load_prior_author_weeks: a populated
                              # Author_LI_URL produces an li:<handle>-shaped
                              # index key rather than the raw name. RECOUNTED
                              # from `grep -c '^PASS'` against the post-edit
                              # tree, not derived by arithmetic. [2026-08-09]
                              # 1166 -> 1187: +21 from P78 (author weekly cap
                              # goes cross-run). +19 for apply_weekly_cap's
                              # new prior_author_weeks pass and the
                              # _load_prior_author_weeks loader: the
                              # discriminating asymmetry test (higher score
                              # does not save a cross-run collision), a
                              # different-week non-collision negative, the
                              # single-arg-call-still-works regression, the
                              # reason-string distinguishability pair,
                              # within-batch-then-cross-run ordering (3
                              # checks: both suppressed, loser's reason
                              # untouched, winner carries the cross-run
                              # reason), the loader's two exclusions
                              # (Suppressed_Author_Cap prior rows;
                              # ineligible-ACTION prior rows) each with a
                              # positive-control counterpart, the
                              # ragged-column padding hazard (2 checks), and
                              # the empty-index-is-not-an-error case. +4 from
                              # wiring run() to fail open on a read failure
                              # (does not raise, within-batch cap still ran,
                              # cross-run half skipped, note populated). +3
                              # anti-drift on scoring_mechanism_map.md's
                              # "Author weekly cap" guards-table row (exists,
                              # names apply_weekly_cap, carries no
                              # scoring.py:<digits> reference), located by its
                              # leading cell text rather than a whole-file
                              # regex. RECOUNTED from `grep -c '^PASS'`
                              # against the post-edit tree, not derived by
                              # arithmetic. [2026-08-08]
                              # 1162 -> 1166: +4 from P76 (count-windowed closer
                              # census). Replaced the 3-test P59 date-window
                              # trio with 7 count-window equivalents: the
                              # discriminating boundary test (old scaffold
                              # pushed out of the last-100 window), recent
                              # closers still counted, Reject rows still
                              # excluded, the _recent_approved selection
                              # itself, the _closer_counts/_recent_approved
                              # cross-check, the _closer_texts/_recent_approved
                              # shared-selector invariant (Queue_ID sets equal),
                              # and the empty-Generated_Comment edge case that
                              # replaced the retired date-parsing "undated row"
                              # test. RECOUNTED from `grep -c '^PASS'`.
                              # 1009 -> 1025: +16 for Stage 3's unipile client
                              # extraction -- src/unipile.py's transport seam
                              # (FakeTransport) gets FakeTransport-level
                              # coverage that requests-level mocking never
                              # exercised: DSN scheme derivation through the
                              # client, %-encoding in the comment path,
                              # status/body validation on both resolve_post
                              # and post_comment, and the lazy-env-read
                              # guarantee. [2026-08-06]
                              # 998 -> 1009: +11 for the two queue attribution
                              # columns -- position pins for AB/AC, Posted_By on
                              # the Engagement Log, and the success-writes /
                              # failure-does-not pair in poster.run [2026-08-05]
                              # 975 -> 998: +23 for parse_roster and the
                              # ACCOUNTS schema -- Enabled defaulting CLOSED,
                              # blank caps as None not 0, duplicate
                              # Account_ID raising [2026-08-05]
                              # 971 -> 975: urgency ordering in
                              # _select_fresh_target [2026-08-04]
                              # 971 = #70's 945 and this branch's 968 rebased
                              # onto one file. RECOUNTED from `grep -c '^PASS'`
                              # after the rebase finished, never added: two
                              # branches adding tests independently is exactly
                              # the case where floor arithmetic goes wrong, and
                              # a floor that is too LOW fails open -- it permits
                              # a silent coverage drop and CI stays green. The
                              # intermediate counts seen mid-rebase (957) were
                              # real but partial; only the count taken after
                              # `rebase` reported success means anything.
                              #
                              # 942 -> 945: posting-window default guards
                              # (non-empty interval; >=950 min; the 00:00
                              # no-wrap trap pinned) [2026-08-04, #70]
                              #
                              # The invalid-Skip invariant in
                              # _verify_scores and the Patch 54 sentence that
                              # forbids the ACTION change in prose -- 7 measured
                              # regressions from run 30953764373 as table cases,
                              # 5 legitimate-outcome guards (an auto-skip with
                              # zeroed factors, an auto-skip that ALSO carries a
                              # Total of 46, a genuine 0-23 Skip, 62-63
                              # tiebreaker rounding, Patch 46 promotion), 1
                              # ordering test vs Patch 30, 1 rubric-text parity
                              # check.
                              #
                              # The second auto-skip case is the one that
                              # matters: without it, deleting the whole
                              # Auto_Skip_Reason clause from the guard leaves
                              # this suite GREEN, because the zeroed-factor case
                              # is already excluded by `total >= 24`. Found by
                              # mutation, not by review.
                              #
                              # 942 -> 954: Patches 52/53/54, the 15-key scoring
                              # contract (AUTHOR_LOCATION, AUTHOR_CONCURRENT_COMPANIES,
                              # AUTHOR_DATA_GAPS added to _post_block/rubric/field_map).
                              # +12: map_record 17-key inversion (2 new assertions
                              # replacing the old 15-key/absent check, +2 more for the
                              # concurrent-companies/data-gaps values on the fixture);
                              # _post_block 15-key emission tests (+2); GAP_* verbatim-
                              # vocabulary parity, both sides derived from source (+5);
                              # rescore_sample.extended_only_keys()/extended_post_block()/
                              # build_fixed_record(extended=True) updated in place for the
                              # now-empty extended contract (no net count change, same
                              # assertions); extended_refusal() new tests (+3), net -2 from
                              # the removed 3-key extended_post_block line-count assertion
                              # replaced by a 0-line one. check_scoring_input_contract()
                              # against the real repo continues to assert [] (pre-existing
                              # test, unchanged count contribution).
                              # 937 -> 942: rescore_sample EXTENDED (15-key)
                              # contract mode. Full chain after the rebase onto
                              # the wiring merge: 905 -> 914 (author_profile
                              # wired into map_record) -> 926 (stratify quota
                              # fix + candidate-key guard) -> 937 (--stability
                              # sweep) -> 942 (this).
                              # contract mode. +5, all offline: extended_only_keys()
                              # derives exactly the three fields
                              # as_rubric_fields() exposes that production's
                              # 12-key _post_block does not send yet
                              # (AUTHOR_LOCATION, AUTHOR_CONCURRENT_COMPANIES,
                              # AUTHOR_DATA_GAPS); extended_post_block() starts
                              # with production's own _post_block output
                              # VERBATIM and appends exactly those 3 lines;
                              # build_fixed_record(extended=False) stays
                              # byte-identical to pre-extended-mode behaviour;
                              # build_fixed_record(extended=True) keeps exactly
                              # production keys plus the three extended ones;
                              # _extended_block_active() restores
                              # src.scoring._post_block afterward, INCLUDING
                              # when the body raises.
                              # Prior history: 917 -> 928: rescore_sample --stability sweep. +11,
                              # all pure: summarise_stability() is a plain
                              # function over already-collected run results, so
                              # the flip-rate aggregation is testable without a
                              # network call or a cent of spend. Covers: stable
                              # vs FLIPS labelling; eligible_flip being
                              # INDEPENDENT of action flip (Monitor<->Skip moves
                              # ACTION without moving supply); per-run eligible
                              # counts; F1_Reason retained only on flipping rows
                              # (calibrate_verifier's docstring records that
                              # discarding failing_rule made an earlier
                              # flip-rate measurement useless); a failed run
                              # costing one sample rather than corrupting every
                              # rate; zero flips reported as a rule-of-three
                              # BOUND rather than as proven stability; and the K
                              # cost guard refusing >25 and non-positive K.
                              # Prior history: 905 -> 917: rescore_sample.stratify() per-stratum
                              # quota fix (dry-run found each priority stratum
                              # taking ALL remaining budget, starving non_us,
                              # concurrent_roles and random_remainder to zero on
                              # the real 383-row dataset). +11, covering: quotas
                              # respected on the measured 4/26/51/110/103/89
                              # availability shape (realised == 4/26/10/8/6/6,
                              # total exactly 60), available counts reported
                              # alongside realised, non_us and random_remainder
                              # non-zero (the exact starvation regression),
                              # a starved stratum (2 available against a quota
                              # of 10) does not steal budget and the slack lands
                              # in random_remainder, total never exceeds n even
                              # when the two None-quota strata are huge,
                              # random_remainder is reproducible under the fixed
                              # seed, and every sampled candidate carries a
                              # 'stratum' key.
                              # 902 -> 905: rescore_sample.py static safety
                              # +9, all offline: check_author_population returns
                              # [] on a clean batch and names the field, rate,
                              # floor and n when one drops below its floor;
                              # returns [] below MIN_RECORDS_FOR_POPULATION_CHECK
                              # even when every field is empty (a small batch
                              # cannot tell a collapse from a quiet day);
                              # AUTHOR_FOLLOWERS=0 counts as populated but None
                              # does not; map_record on a LIST-shaped
                              # author.experience finally yields a non-empty
                              # AUTHOR_CURRENT_COMPANY (the regression the whole
                              # arc exists for); map_record's key set is
                              # UNCHANGED at exactly 15 with neither
                              # AUTHOR_CONCURRENT_COMPANIES nor AUTHOR_DATA_GAPS
                              # leaking into it; and a "--" headline arrives
                              # normalised to "" through map_record.
                              # Prior history: 902 -> 905: rescore_sample.py static safety
                              # scan added (this is the PR2/PR3 gate script --
                              # untracked, but its source is scanned the same
                              # way tests_logic.py's own P72 RUBRIC_PATH scan
                              # reads other repo files). +3, covering: no
                              # sheet-write call anywhere in its source
                              # (update_values/append_rows/batch_update_values/
                              # ensure_tab/ensure_columns, enumerated directly
                              # from src/sheets.py's def lines), it never calls
                              # run_scrape (reading an existing Apify dataset
                              # must stay free), and it references
                              # RESCORE_CONFIRM (the spend gate exists).
                              # Prior history: 879 -> 902: src/author_profile.py added (PR2,
                              # no wiring). +23, covering: primary company
                              # from LIST-shaped experience (the regression
                              # the whole arc exists for), empty/absent
                              # experience -> GAP_NO_COMPANY with no crash,
                              # author=None and author=[] (non-dict) -> no
                              # crash / all-empty profile, headline "--"
                              # sentinel normalises to "" with GAP_NO_HEADLINE,
                              # a real headline suppresses that gap,
                              # "Self-employed" -> GAP_SELF_EMPLOYED not
                              # GAP_NO_COMPANY, a Christopher-Brewer-modeled
                              # fixture (dateless summary row as primary, a
                              # Present consultancy, and a duplicate Present
                              # entry at the primary district that must NOT
                              # reappear in concurrent_companies), case/
                              # punctuation dedup ("Mastery Map Ltd" vs
                              # "Mastery Map"), country_code extraction and
                              # its gap, is_org_account for "company" vs
                              # "profile", as_rubric_fields' exact nine keys
                              # and its "none"/joined AUTHOR_DATA_GAPS, and
                              # that AuthorProfile is genuinely frozen.
                              # Prior history: 873 -> 879: check_scoring_input_contract added
                              # (src/surface_preflight.py). +6, covering: the
                              # real repo is clean, the synthetic fixtures used
                              # to prove drift-detection are themselves clean,
                              # a rubric missing an emitted key is reported, a
                              # rubric declaring an extra key is reported, an
                              # unmarked field_map row for a sheet-only field
                              # (AUTHOR_LOCATION) is reported, and the two
                              # orchestrator-synthesized fields (POST_NUMBER,
                              # SCRAPE_TIME) do not need a field_map row.
                              # Prior history: 865 -> 873: run_log.alert rewritten from SMTP to
                              # GitHub Issues. +8, and they are the FIRST tests
                              # this function has ever had -- both integration
                              # suites monkeypatch alert() away, so the SMTP
                              # body was dead code no test executed. Covers:
                              # unconfigured makes no HTTP call at all, a new
                              # issue is POSTed with the prefixed title, a
                              # same-title OPEN issue gets a comment instead of
                              # a duplicate (a latched breaker alerting on 25
                              # wakes/day would otherwise open 25 issues), a
                              # PULL REQUEST with a matching title is skipped
                              # (/issues returns PRs; without the filter every
                              # alert would post as a comment on that PR and
                              # look delivered while being invisible), the body
                              # links back to the Actions run, and an API
                              # failure degrades to a print instead of raising.
                              # That last one is the reason for the rewrite:
                              # callers alert from inside except: blocks, so a
                              # raise here replaces the failure being reported.
                              # All three mutation-verified -- dropping the PR
                              # filter, making dedupe always-miss, and narrowing
                              # the blanket except each killed exactly one
                              # named test.
                              # Prior history: 859 -> 865: poster.py rolling-hour rate bound
                              # (MAX_POSTS_PER_WAKE alone was not a rate
                              # limit -- the cron fires every 15 min, so
                              # consecutive wakes each posting up to
                              # MAX_POSTS_PER_WAKE stacked instead of
                              # resetting; simulated 18 comments in 61
                              # minutes). +5 net (7 added, 2 renamed in
                              # place, not counted as new): the rolling-hour
                              # cap binds within a single wake given recent
                              # posts already in the snapshot, a 5-wake
                              # 15-min-apart sequence against a same-day-stale
                              # next_post_not_before (the case the anchor
                              # clamp does NOT catch) stays bounded near
                              # MAX_POSTS_PER_HOUR instead of wake-count x
                              # MAX_POSTS_PER_WAKE, per-post timestamps are
                              # distinct within a multi-post wake, B2's
                              # _consecutive_failures returns 2 for two
                              # failures with REAL chronological Posted_At
                              # after a real success (the case a blank-
                              # Posted_At failure path could never produce --
                              # B2 could never trip on a live queue before
                              # this fix), the "not a 3rd post attempted"
                              # check now actually asserts that half instead
                              # of only the Failed: write, and the Failed:
                              # write itself is asserted to carry a real
                              # Posted_At (mutation-verified: reverting to
                              # Posted_Status-only passed every OTHER test in
                              # this file silently -- this is the one check
                              # that catches it).
                              # Prior history: 848 -> 859: poster.py catch-up
                              # scheduling + up-to-MAX_POSTS_PER_WAKE loop
                              # (dropped GitHub Actions wakes no longer
                              # permanently forfeit
                              # their slot). +11: on-schedule stays at 1 post
                              # even with a 2nd fresh candidate available,
                              # behind-schedule posts up to MAX_POSTS_PER_WAKE
                              # (4) with a 5th fresh candidate left untouched,
                              # _scored_eb_index called exactly once per wake
                              # regardless of post count, the daily cap binds
                              # mid-wake even though the schedule alone would
                              # allow more, a failure on the 2nd post stops
                              # the wake immediately without losing the 1st
                              # post from the summary, and a 3-day-stale
                              # next_post_not_before clamps to today's window
                              # start instead of bursting through the cap.
                              # 846 -> 848: review fixes on P75. The
                              # order-preservation claim in verify_batch
                              # was PROSE -- a cold review appended in the
                              # model's response order instead of the
                              # chunk's and survived all 846 tests, because
                              # every stub echoed ids back in prompt order.
                              # A permuted-response test now discriminates
                              # it. Plus a pin on VERIFIER_CHUNK_SIZE's
                              # value, so a retune costs a deliberate edit:
                              # it is a token-budget number, and the 20 it
                              # shipped as was justified by a calibration
                              # harness that has been RETIRED since P71.  # 844 -> 846: a chunk response can satisfy the
                              # length check and still leave a comment
                              # undecided -- N objects with one queue_id twice
                              # and another missing. The reorder loop then died
                              # on a bare KeyError, an exception type nothing
                              # upstream expects, instead of the named
                              # "malformed" error every other shape failure in
                              # verify_batch produces. +2: the raised type is
                              # RuntimeError, and the message says how many of
                              # the chunk's comments were actually covered.  # 828 -> 844: verify_batch() chunking (fix for the
                              # documented ~41-comment truncation failure
                              # recorded in reset_queue_decisions.py's
                              # docstring). +16 tests. Sizes are DERIVED from
                              # VERIFIER_CHUNK_SIZE rather than hardcoded, after
                              # the constant moved 20 -> 15 and every hardcoded
                              # boundary test broke at once: 41 pending -> full
                              # chunks plus a remainder in original order, the
                              # exact-one-chunk boundary (no trailing empty
                              # call), 0 pending -> 0 calls, CHUNK_SIZE+1 -> 2
                              # calls with 1 in the second, a
                              # wrong-count chunk raising and naming the chunk,
                              # a cross-chunk queue_id raising as a clean
                              # RuntimeError rather than a bare KeyError later
                              # (the per-chunk by_id scoping a global by_id
                              # would have missed, mutation-verified), a
                              # non-bool wording_reuse still raising, and a
                              # last-chunk raise returning nothing at all.
                              # 821 -> 828: check_account_health.main() itself,
                              # after a cold review found BOTH of its
                              # wrong-verdict defects living in main's
                              # branching rather than in the pure functions --
                              # the "checks 4-6 are pure and unit-tested"
                              # structure is what made that gap look like
                              # completeness. +7: a 200 with a JSON null body
                              # (used to print PASS, SKIP everything, and end
                              # in ALL PASS / exit 0 having verified nothing),
                              # a list body (used to escape as an uncaught
                              # AttributeError with no FAILURES line), the 401
                              # body being shown (401 means bad key OR expired
                              # credentials OR disconnected account, and only
                              # the body separates them), GOOGLE_SERVICE_ACCOUNT_JSON
                              # failing under its own name, the healthy path,
                              # the identity line being INFO not a check, and
                              # a float-rendered Queue_ID ("3.0") being
                              # accepted as poster._select_fresh_target
                              # accepts it. The main() harness converts an
                              # escaping exception into a returned sentinel:
                              # letting it propagate kills the whole file
                              # before any FAIL prints, which is how a mutation
                              # here first reported a false SURVIVED.
                              # 816 -> 821: _pick_queue_url, which decides
                              # WHICH queue row check 7 exercises the poster's
                              # read path against. +5: lowest Queue_ID wins
                              # (not sheet order), a row with Posted_Status is
                              # not a candidate, a blank/non-numeric Queue_ID
                              # is skipped instead of reaching int() in the
                              # sort key (it raised ValueError and killed the
                              # whole preflight on a traceback), the fallback
                              # to any non-empty Post_URL, and None -> the
                              # caller SKIPs.
                              # 806 -> 816: check_account_health.assess() --
                              # the pure interpretation of one Unipile
                              # /accounts/{id} payload (shape, per-source
                              # status, identity) behind the new read-only
                              # account-health preflight. +10 tests: healthy
                              # LINKEDIN/one-OK-source pass (x3 fields),
                              # CREDENTIALS source names itself in the FAIL
                              # message, ERROR on the SECOND of two sources
                              # (loop does not stop at [0]), empty sources[]
                              # is a FAIL not a vacuous pass, type='MAIL'
                              # fails shape, missing 'object' fails shape,
                              # and identity is still emitted with no
                              # connection_params at all (no KeyError).
                              # 811 -> 806: LOWERED DELIBERATELY. Schema.position()
                              # and Schema.header() were removed -- a two-axis
                              # review found neither had a caller outside this
                              # suite, i.e. they were tested because they existed,
                              # not because anything used them. The 5 tests that
                              # went with them asserted nothing about pipeline
                              # behaviour. No other assertion was dropped; the
                              # coverage this floor exists to protect is intact.
                              # 789 -> 811: commit 3 of the sheet-address
                              # migration -- verify_header now normalizes its
                              # `expected` to a list (Schema.columns is a
                              # tuple, and list != tuple made it raise against
                              # a CORRECT header on every call), plus
                              # verify_schemas and its calls in poster.run,
                              # queue_sync.run and verifier.write_decisions.
                              # 786 -> 789: commit 2 of the sheet-address
                              # migration -- call sites migrated onto
                              # core.Schema, a written == 0 guard test for
                              # scoring.write_rows's spot check, the
                              # A1-literal enforcement test (frozen category-D
                              # set keyed on content+count, not line number --
                              # a cold review found the line-keyed original
                              # porous to a literal tab name, a lowercase
                              # column, and a concatenated tail), and a
                              # dump_rows.py DUMP_FROM<2 guard test (that same
                              # review found row 1 uncaught -- an uncaught
                              # ValueError instead of a clean stderr exit).
                              # 762 -> 786: review fix on the same commit --
                              # full-list ORDER assertions for all three column
                              # lists (the equivalence table alone pinned only
                              # the columns it named; transposing two unnamed
                              # ones passed the whole suite), no-duplicate-name
                              # assertions, letter/position/header/rect
                              # equivalence + validation, and int/bool type
                              # validation on row/lo/hi.
                              # 726 -> 762: src.core.Schema (A1-range builder)
                              # plus the col_letter move from dump_rows.py --
                              # commit 1 of the sheet-address migration, the
                              # equivalence table pinning today's hardcoded
                              # ranges plus validation coverage.
                              # 723 -> 726: B1 demoted to a reported metric --
                              # tests now assert the ABSENCE of a trip, since an
                              # accidental reinstatement halts every cycle silently.
                              # 704 -> 723: P74 thesis-vocabulary recency gate.
                              # 19 tests incl. the STATED PROXY BOUNDARY (the
                              # synonyms it knowingly misses) and the shared-detector
                              # assertion, so report and gate cannot drift.
                              # 699 -> 704: reset writes a VOID sentinel, not a
                              # blank -- the blank put voided rows back into
                              # verifier.read_pending() and broke a live Stage 4.
                              # 688 -> 699: reset_queue_decisions.plan -- 11 tests,
                              # 4 of them refusals (posted row, out-of-range ID,
                              # unparseable ID, partial-batch poisoning).
                              # 673 -> 688: P73 value-proposition recency gate.
                              # 15 tests: the gate itself, the None-vs-0 conflation
                              # _parse_value_prop warns about, and 4 that pin the
                              # LADDER call site (a gate defined and not wired is
                              # the whole failure P67 already had in prose form).
                              # 659 -> 673: dump_rows.col_letter -- A1 column
                              # arithmetic past Z (12 unit + 2 CALL-SITE tests; the
                              # call-site mutant survived the unit tests alone).
                              # 652 -> 659: generation.run(limit=N) ceiling. 7 tests --
                              # truncation, top-N order, held_back, no-op above the row
                              # count, expired STILL marked when limited, and B4's
                              # denominator being the LIMITED batch. Three mutants killed.
                              # 649 -> 652: the P72 embed test generalised from
                              # one named script to a REPO-WIDE scan, after the
                              # single-script version let test_stem_ablation ship the
                              # identical bug and waste a live billed A/B. The scan
                              # then found two more instances nobody had looked at.  # 629 -> 649: [2026-08-02] P72 strips the patch log
                              # from the rubric embed (55% of what the generator read
                              # was its own changelog). +20 tests, most of them on the
                              # FAIL-OPEN direction, because a bad strip ships a rubric
                              # missing its hard rules with every other check green.
                              # Four mutants; the fourth SURVIVED the first pass -- every
                              # test drove _rubric_for_model directly and none asked what
                              # probe_generation actually sends.  # -> 629 after merging master (#42, #43): the
                              # version-scan tests auto-merged in on top of the
                              # port below.
                              # 576 -> 598: [2026-08-02] sheet_maintenance.py and its
                              # tests brought over from master (PRs #42, #43) so this
                              # branch stops carrying a third, older copy of that file.
                              # The script derives every target from the code it ships
                              # with, so the SAME file yields different (correct) values
                              # here: 27-column queue schema and verifier_v7, against
                              # master's 26 and verifier_v5.
                              #
                              # --- history below predates that port ---
                              # 505 -> 511: P64 family-8 mechanical-reachability regression tests
                              # 511 -> 512: P65 removed the sentence-word cap and 8-word floor
                              # (net +1 test: three replaced P59-era sentence/floor assertions
                              # with three P65 equivalents, plus one new positive test for
                              # "paradigm" now passing check_comment; check_threshold_parity's
                              # two synthetic tests stayed at two, just re-pointed at the new
                              # interim-problem-reporting behavior).
                              # -> 520: P67 added seven _parse_value_prop red/green unit tests
                              # (valid 1-12, deliberate 0, undeclared -> None, out-of-range ->
                              # None, bool-subclass guard, string numerals, non-numeric string),
                              # modeled on the existing _parse_closer_move tests.
                              # -> 533: P68 added thirteen ensure_columns tests, mirroring the
                              # ensure_tab block immediately above them (all-present no-op,
                              # missing columns appended at the end in `required`'s order, a
                              # human-added column left in place and not relocated, a present
                              # required column not relocated, absent tab created). Mutation-
                              # verified: reverting the missing-column filter or the
                              # actual+missing append order each fail multiple of these.
                              # -> 538: [2026-08-01] C7 remeasured live (probe run 30705011872,
                              # mechanical pass rate 6/6 -> 4/6). Five new tests for the "model"
                              # ban fix: mirror-escape RED/GREEN using the run's actual failing
                              # comment, verb-escape GREEN using the run's other actual failing
                              # comment, and two still-fails pins (unmirrored noun uses). Both
                              # escapes were mutation-verified (reverting either fails its own
                              # test) outside this suite; see the mechanical_checks.py fix and
                              # its docstring for the transcripts.
                              # -> 549: [2026-08-01] P70. Hard Rule 3 gains the mirror
                              # exception (owner's decision) and the mirror exception gains
                              # an evidence check: a declared term is honored only where the
                              # POST uses it, for every term, not just "model". +11 tests.
                              # Mutation-verified with three mutants: neutering the evidence
                              # check fails 3, dropping post_text at the production call site
                              # fails the source-level pin, and loosening the inflection proxy
                              # to a 5-char prefix stem SURVIVED the whole suite until the two
                              # PROXY BOUNDARY tests were added for it (efficient/efficacy,
                              # pedagogical/pedagogy) -- the rubric asserted that boundary
                              # before anything tested it.
                              # -> 567: [2026-08-02] P71. Verifier becomes an advisory
                              # auto-approver: 7 of its 8 tests were duplicates of rules
                              # already in generation_system.md, so they were cut and the
                              # pass can no longer reject anything. +18 tests, most of
                              # them pinning ONE property -- nothing this stage writes can
                              # stop a comment shipping -- because that failure is silent
                              # (a Reject in column Q syncs to CS_REJECTED and the comment
                              # never posts, with no error anywhere). Mutation-verified
                              # with four mutants, each killed by a named test: writing
                              # Reject in _plan_decisions (4 fail), dropping the B1
                              # flag-rate trip (1), reporting a nonzero rejected count (3),
                              # and reintroducing the closer families into the verifier
                              # prompt (caught by check_surfaces against the baseline).
                              # -> 576: [2026-08-02] sheet_maintenance.py, which runs with
                              # live WRITE credentials against the production sheet. +9
                              # tests on its safety guards, all pure. Mutation-verified
                              # with four mutants: dropping generation_enabled from the
                              # block list, promoting daily_post_cap to a managed write
                              # target, deleting the mode validation, and hardcoding the
                              # verifier_version target instead of deriving it -- each
                              # caught by a named test.
                              # quota fix + the candidate-key guard. +12 on top of
                              # the wiring floor below.
                              # Rebased onto the wiring merge, so the chain
                              # below reads 905 -> 914 (author_profile wired)
                              # -> 926 (stratify quota fix + candidate-key
                              # guard) -> 937 (this).
    ("tests_main_integration.py", 119),  # 116 -> 119: +3 for [#319] Regen_Dropped wiring through main.daily -- counts["dropped"] = len(gen_summary["dropped"]) in the gen-ON branch and = 0 in the generation_enabled=FALSE branch. Gate-OFF asserts dropped==0, gate-ON asserts dropped==0 (mock returns dropped=[]), and Scenario N (dropped=["QID 5"]) asserts counts["dropped"]==1 -- proving the wire computes the LENGTH, not forwards the list. Mutation-verified: forwarding gen_summary["dropped"] (the list) fails the gate-ON and Scenario-N checks; reverted. RECOUNTED via `python tests_main_integration.py | grep -c '^PASS'` = 119. Prior: 110 -> 116: +6 for #433 Scenario N2 (B4 regeneration exhaustion is a NON-LATCHING ALERT, not a raise: cycle does not crash, Stage 4 still runs, alert fires, B4 stays OUT of the Breakers column, exit 0). Mutation-verified: re-raise in generation.run() -> no-crash + Stage-4 checks fail; append B4 to breakers -> breakers-clean + exit-0 checks fail. 109 -> 110: +1 for #433 (gate-ON asserts generation.run is paced with limit=cfg.daily_post_cap); prior 106 -> 109: +3 for #354 Scenario G2 (profile-lane off-target filter through a whole cycle); prior: 103 -> 106: +3 for #282 Scenario R --
                              # drives REAL main.daily() with a partial
                              # cost_per_post and a >2000-char diagnostic note,
                              # proving the partial marker is PINNED into the
                              # written notes cell (survives the cap) instead of
                              # being truncated as a trailing append. RECOUNTED
                              # via `python tests_main_integration.py | grep -c
                              # '^PASS'` = 106.
                              # 96 -> 103: +7 for #280's Scenarios
                              # P/Q, driving the REAL main.daily() control
                              # flow (not just run_log.append in isolation).
                              # The harness gained inject_scoring/
                              # inject_generation, mirroring the existing
                              # `inject` (verifier-only) hook, so a test can
                              # seed a DISTINCT claude_api token profile
                              # inside each stage's own fake. Scenario P (5
                              # checks): scoring_cost/generation_cost/
                              # verifier_cost each attribute ONLY their own
                              # stage's tokens (three distinct expected
                              # values, proven distinct so a mutation that
                              # swapped two stage deltas fails rather than
                              # passing by coincidence); apify_cost reads 0.0
                              # in this harness (no vendor usage on the fake
                              # transport). Scenario Q (2 checks): the
                              # generation_enabled gate leaves
                              # generation_cost at 0.0 (a stage that made no
                              # calls really did cost $0), while scoring_cost
                              # and verifier_cost are undisturbed by the
                              # gate. Mutation-verified: bracketing the
                              # scoring snapshot around the WHOLE try block
                              # instead of tightly around scoring.run() fails
                              # the cross-stage-bleed check (generation_cost
                              # picks up scoring's tokens too); dropping the
                              # per-stage snapshot before generation.run()
                              # (leaving cost_generation stuck at the 0.0
                              # default) fails Scenario P's generation
                              # assertion even with the gate ON; each
                              # reverted. RECOUNTED from
                              # `python tests_main_integration.py |
                              # grep -c '^PASS'` = 103, not derived by
                              # addition. [2026-08-21]
    # 78 -> 96: +18 for the wiring-hardening
                              # pass (scenarios M/N/O + one D check). M gives
                              # preflight() its first whole-cycle coverage --
                              # both SystemExit gates, asserting the ABSENCE of a
                              # Run_Log row because preflight runs before the
                              # finally. N drives all six Stage-3 observability
                              # notes non-empty (each was a dead branch under the
                              # old all-empty fake; a dropped append survived the
                              # whole suite). O pins the apify-retries note, the
                              # untested twin of the sheets one. Every addition
                              # mutation-verified. RECOUNTED from
                              # `grep -c '^PASS'`. [2026-08-17]
                              # 74 -> 78: +4 for the scrape-seam
                              # refactor. The fake moved from the seam to the
                              # TRANSPORT -- it no longer simulates
                              # scrape_lane's control flow (`_lane_ptr`,
                              # `_retry_expected` are gone), which is what made
                              # it need updating when P85 landed. Batching,
                              # retry and empty-return detection are now the
                              # real code running for real. The +4 pins the
                              # Run_Log empty-return note BYTE FOR BYTE: it is
                              # the live instrument for P85's and P86's reads,
                              # and ScrapeResult's tuples would have rendered
                              # ('q',) where the old lists rendered ['q'].
                              # RECOUNTED from `grep -c '^PASS'`. [2026-08-13]
    ("tests_run_stage3_5.py", 25),  # 22 -> 25: p36/family/vp notes pinned to stdout
                                    # (generation.run returned them; this script dropped them).
                                    # 11 -> 22: --limit parse (6 reject cases) + forwarding
    ("tests_firecrawl_client.py", 73),  # 59 -> 73: +14 [2026-11-24] client-side date
                                        # window -- the billed comparison measured
                                        # profile-posts returning 3-4-day-old posts
                                        # in a 24h lane. window_of + parity with
                                        # ACTOR_POSTED_LIMITS, post_time (ms / ISO /
                                        # naive / activity-id proxy / unreadable),
                                        # the measured case, filter-before-cap,
                                        # undated dropped, keyword stale -> missing,
                                        # 'any' unfiltered. Mutation-verified: four
                                        # mutants (check off, undated kept, cap
                                        # first, window unwired) each fail by name.
                                        # RECOUNTED from `grep -c '^PASS'`.
                                        # NEW [2026-11-24] Firecrawl scrape backend
                                        # (evaluation, SCRAPE_BACKEND unset = Apify):
                                        # input mapping, query echo, maxPosts/B7
                                        # truncation, retry-once of missing only,
                                        # transport retry + idempotency key, terms
                                        # error raises, profile absences, backend
                                        # switch fail-closed, EnrichLayer mapping
                                        # into author_profile.build. Offline -- fake
                                        # HTTP, no key, no spend. RECOUNTED from
                                        # `grep -c '^PASS'`.
    ("tests_d1_store.py", 181),  # 160 -> 181: +21 [2026-11-24] d1_tab append mode (one hand-written row, e.g. a breaker-triage TRIAGE row, through the router so it lands in D1 once the tab is routed): build_row places by header and refuses unknown / empty / duplicate-header / leading-"=" values; parse_cells splits on the first "="; cells_from_args refuses a header given twice and non-object or bad JSON; routed append lands in D1 and leaves Sheets a prefix; unrouted append goes to Sheets only; a count that did not grow is exit 1; main needs --confirm. 13 mutants each killed by a named FAIL. Prior: 131 -> 160: +29 [2026-11-24] Run_Log cutover: d1_tab.py (compare/prefix health, copy-out tail, read_sheets forces + restores the Sheets path, copy-in refuses while routed or when D1 holds rows, check flags Sheets-only rows, copy-out refuses while routed or diverged, --confirm) and the workflow wiring check (every GOOGLE_SERVICE_ACCOUNT_JSON env line followed by the four D1 lines). 14 mutants each killed by a named FAIL. Prior: 107 -> 131: +24 [2026-11-24] D1 column projection (reads of <= PROJECT_MAX_COLS columns ask json_extract for just those cells): 16-range differential vs the whole-row path, SQL-shape checks (one-column read never selects vals; 4 cols projected, 5 not; whole tab + writes keep whole rows), named first-read guard. 6 mutants (offset, json path, width bound, NULL->blank, projection off, flag ignored) each killed by a named FAIL. Prior: new [2026-11-24]: D1 grid store + D1_TABS routing
                                 # (docs/d1_migration_plan.md phase 1). A1 parsing,
                                 # Sheets read/write shape, append batching, echo
                                 # read-back, routing off by default, REST retry
                                 # policy (fake HTTP). 18 mutants all KILLED, each
                                 # by a named FAIL (file diffs confirmed).
                                 # RECOUNTED from `grep -c '^PASS'`.
]

PASS_RE = re.compile(r"^PASS", re.M)
FAIL_RE = re.compile(r"^FAIL", re.M)


def run_one(path: str, floor: int) -> tuple[bool, str]:
    proc = subprocess.run([sys.executable, path], capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    out = (proc.stdout or "") + (proc.stderr or "")
    passes = len(PASS_RE.findall(out))
    fails = FAIL_RE.findall(out)
    problems = []
    if proc.returncode != 0:
        problems.append(f"exit {proc.returncode}")
    if fails:
        problems.append(f"{len(fails)} FAIL line(s)")
    if passes < floor:
        # The check that exit code cannot make: the suite ran, said nothing was
        # wrong, and quietly stopped testing most of what it used to.
        problems.append(f"only {passes} PASS, floor is {floor} -- COVERAGE DROPPED")
    status = "OK " if not problems else "BAD"
    print(f"  {status} {path:32} {passes:>4} PASS (floor {floor})"
          + ("   <-- " + "; ".join(problems) if problems else ""))
    return (not problems), out


def main() -> int:
    print("OFFLINE SUITES -- no secrets, no network, no spend.\n")
    ok = True
    logs = {}
    for path, floor in SUITES:
        good, out = run_one(path, floor)
        ok = ok and good
        logs[path] = out
    if ok:
        print("\nALL SUITES PASS, all floors met.")
        return 0
    print("\nFAILING SUITE OUTPUT")
    for path, out in logs.items():
        bad = [l for l in out.splitlines() if l.startswith("FAIL") or "Traceback" in l]
        if bad:
            print(f"\n--- {path} ---")
            for line in bad[:25]:
                print("  " + line)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
