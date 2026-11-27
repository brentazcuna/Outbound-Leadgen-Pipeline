"""Config tab access. Read fresh every run, never cached across cycles.

Two kinds of keys live here:
- Operator keys (human-edited): caps, window, spacing, breaker threshold,
  account id, pipeline_enabled.
- Runtime keys (orchestrator-managed, humans normally leave alone):
  next_post_not_before, breaker_tripped. These are upserted by code.

The breaker latch: any breaker writes breaker_tripped with a description.
Stage 0 preflight refuses to run while it is non-empty. A human clears the
cell (after investigating) to resume. This implements the design's
"halt requires human attention to resume" without parsing Run_Log."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from . import sheets
from .core import CONFIG_TAB


@dataclass
class Config:
    raw: dict[str, str] = field(default_factory=dict)

    # ---- typed operator accessors ----
    @property
    def pipeline_enabled(self) -> bool:
        return self.raw.get("pipeline_enabled", "FALSE").strip().upper() == "TRUE"

    @property
    def autosend_connect(self) -> bool:
        """Auto-connect LIVE send on/off (T3 step 4). Defaults FALSE -- fail
        CLOSED, like pipeline_enabled and the DELIBERATE OPPOSITE of
        generation_enabled/verifier_enabled: a missing key must mean 'do NOT
        auto-send connection requests', never accidentally on. The auto-connector
        runs its DRY-RUN regardless; only auto_connect.run's live-send path reads
        this, and even then only sends to accounts in ALLOWED_LIVE_ACCOUNTS."""
        return self.raw.get("autosend_connect", "FALSE").strip().upper() == "TRUE"

    @property
    def campaign_accred_live(self) -> bool:
        """"Accred Higher Ed Institution" campaign live send on/off
        (src/campaign_*.py). Defaults FALSE -- fail CLOSED like autosend_connect:
        a missing key means the campaign's three jobs only log what they would
        send. Only the campaign's live paths read it."""
        return self.raw.get("campaign_accred_live", "FALSE").strip().upper() == "TRUE"

    @property
    def auto_connect_nonreplier_days(self) -> int:
        """Days after our comment before the auto ICP non-replier lane
        (src/icp_autoconnect.py) drafts AND stamps a connection note for a
        rank-1/2 non-replier on Derek's or Adam's account. 0 disables the lane.
        Defaults to 4 when the key is absent -- Derek's explicit call
        (2026-09-30), the deliberate opposite of autosend_connect's fail-closed
        default; actual SENDING still needs autosend_connect TRUE. A blank cell
        means the default, the same as every other key here; a malformed or
        negative cell reads as 0 (off): an unreadable value must not start an
        outbound lane."""
        raw = str(self.raw.get("auto_connect_nonreplier_days", "") or "").strip() or "4"
        try:
            n = int(float(raw))
        except ValueError:
            return 0
        return max(n, 0)

    @property
    def autosend_reply(self) -> bool:
        """Auto-REPLY live send on/off (T2). Defaults FALSE -- fail-closed, same
        as autosend_connect: a missing key means 'do NOT auto-post replies'. Only
        auto_reply.run's live path reads it, and even then only posts to accounts
        in ALLOWED_LIVE_ACCOUNTS."""
        return self.raw.get("autosend_reply", "FALSE").strip().upper() == "TRUE"

    @property
    def generation_enabled(self) -> bool:
        """Stage 3 on/off. Note the default is TRUE, the OPPOSITE of
        pipeline_enabled's FALSE, and the asymmetry is deliberate.

        pipeline_enabled defaults FALSE because a missing master switch should
        stop everything loudly -- preflight raises SystemExit and the Actions run
        is visibly red. This key has no such backstop: a cycle that skips Stage 3
        still completes, still writes Run_Log, still exits 0. Defaulting FALSE
        would mean a deleted row or a partial Config read silently stops comment
        generation, and the only symptom would be `generated: 0`, which is
        indistinguishable from "no eligible candidates today" -- the pipeline's
        normal state for most of its life. That failure could run for a week
        unnoticed.

        So absence means enabled. Pausing generation requires SAYING so.
        """
        return self.raw.get("generation_enabled", "TRUE").strip().upper() != "FALSE"

    @property
    def verifier_enabled(self) -> bool:
        """Stage 4 on/off. Same default direction and the same reasoning as
        generation_enabled, for the same reason: a cycle that skips Stage 4
        still completes, still writes Run_Log, still exits 0.

        Its silent failure mode is actually WORSE than Stage 3's. A gated
        Stage 3 shows `generated: 0`, which reads as "nothing to say today."
        A gated Stage 4 writes `kill_rate: 0.0` into Run_Log -- indistinguishable
        from a healthy batch the verifier approved in full. There is no zero
        that reads as "no verdict was rendered"; 0.0 reads as a clean pass. So
        absence must mean enabled here even more than it does for generation_enabled.

        Pausing this key also has a second consequence worth knowing about,
        not gated by this flag itself: generation.py's closer-corpus census
        (_closer_counts, _closer_texts) filters to Reviewer_Decision ==
        "Approve" on a 30-day rolling window. With Stage 4 off, that corpus
        stops growing from verifier decisions -- the P57/P59/P60 anti-monoculture
        guards keep working only if a human is writing Approve/Reject into
        column Q by hand, which is the documented reason to pause this key at
        all (every comment gets a human decision instead of an automated one).
        Reviewed_By has no consumers, so a hand-written decision feeds that
        corpus identically to a verifier one.
        """
        return self.raw.get("verifier_enabled", "TRUE").strip().upper() != "FALSE"

    @property
    def mention_author_enabled(self) -> bool:
        """#402 -- auto @mention the post author (a real Unipile LinkedIn tag,
        blue-link + notification) at the top of each generated comment.

        Default FALSE, the pipeline_enabled direction, NOT the
        generation/verifier direction. The asymmetry is deliberate: this is an
        outward-facing posting-behaviour change (an unconditional mention on
        every comment reads as automated -- see the ticket's product-risk
        note), it rests on the UNCONFIRMED `author_provider_id` extraction path
        AND the UNCONFIRMED multipart `mentions` wire shape, and its silent
        failure mode is "we tagged real people on every post before anyone
        decided to." A missing/partial Config read must therefore leave
        mentioning OFF, not on. Absence means disabled; enabling requires
        SAYING so -- after the live testing-account render+notify verification
        the ticket requires, and a Derek/Brent decision to flip it.

        Degrade-closed is enforced at the call site too (poster passes no
        mention when the author's provider_id is empty or non-individual), so
        this flag being on never forces a mention onto a row that lacks a
        confident individual id."""
        return self.raw.get("mention_author_enabled", "FALSE").strip().upper() == "TRUE"

    @property
    def stance_critique_enabled(self) -> bool:
        """#319 -- run the stance-critique pass (prompts/stance_critique_system.md)
        on each attempt-0 draft before the mechanical gates. It enforces P104/#366
        (no projected problem/goal; no reflexive gap-probing closer) as a distinct
        step, because the rule is stated at full weight in generation_system.md and
        the generator kept breaking it while nominally compliant (measured 2026-09-15:
        0/19 substantive survivors fully clean; P57 closer reuse ~95% of a ~70% drop
        rate).

        Default FALSE, the pipeline_enabled/mention_author_enabled direction, NOT the
        generation/verifier_enabled direction. The asymmetry is deliberate: this pass
        REWRITES text that will be posted, so its silent failure mode ('we shipped a
        pass that mangled closers on every comment before anyone reviewed a batch') is
        outward-facing, exactly like the mention flag's. A missing/partial Config read
        must therefore leave it OFF, never accidentally on. Absence means disabled;
        enabling requires SAYING so -- after a before/after drop-rate read and a Brent
        sign-off (voice authority; Derek gate dropped 2026-09-15).

        Fail-open at the call site regardless: a stance-pass API/parse error returns
        the original draft unchanged (generation._stance_pass), so this flag being on
        can never DROP or degrade a comment relative to it being off -- it can only
        rewrite a closer or leave the draft alone."""
        return self.raw.get("stance_critique_enabled", "FALSE").strip().upper() == "TRUE"

    @property
    def daily_post_cap(self) -> int:
        return int(float(self.raw.get("daily_post_cap", "0")))

    @property
    def weekend_post_cap(self) -> int:
        return int(float(self.raw.get("weekend_post_cap", "0")))

    @property
    def default_hourly_cap(self) -> int:
        """The per-account default a blank Accounts `Hourly_Cap` cell
        inherits (stage 7c, docs/multi_account_priority_plan_2026-08-12.md).

        The `"3"` literal MUST equal `pacing.MAX_POSTS_PER_HOUR` -- it is not
        imported from there (importing `pacing` here would risk a
        config<->pacing import cycle) so the two are pinned equal by a
        parity test in tests_logic.py instead. This is a BLOCKED Config key
        (sheet_maintenance.FORBIDDEN_CONFIG_KEYS): like the caps, it decides
        how fast a real LinkedIn identity is allowed to post."""
        return int(float(self.raw.get("default_hourly_cap", "3")))

    @property
    def default_max_per_wake(self) -> int:
        """The per-account default a blank Accounts `Max_Per_Wake` cell
        inherits (stage 7c, docs/multi_account_priority_plan_2026-08-12.md).

        The `"3"` literal MUST equal `pacing.MAX_POSTS_PER_WAKE` -- not
        imported, for the same import-cycle reason as `default_hourly_cap`
        above, and pinned equal by the same parity test. Also a BLOCKED
        Config key."""
        return int(float(self.raw.get("default_max_per_wake", "3")))

    @property
    def default_ramp_days(self) -> int:
        """How many days a ramping account takes to climb from the minimum
        allowance to its full configured cap (stage 7f,
        docs/multi_account_priority_plan_2026-08-12.md). Only ever consulted
        for an account whose `Ramp_Start_Date` is set -- see
        `limits._ramp_allowance`. Already a BLOCKED Config key
        (sheet_maintenance.FORBIDDEN_CONFIG_KEYS, added at stage 7c): like
        the caps, it decides how fast a real LinkedIn identity is allowed to
        ramp up."""
        return int(float(self.raw.get("default_ramp_days", "14")))

    @property
    def posting_window(self) -> tuple[str, str]:
        # Catch-up throughput [2026-08-03], operator's explicit request:
        # 08:00-20:00 (was 08:30-17:30) widens the window to 720 minutes so a
        # ~30-minute mean spacing (see spacing_minutes below) clears ~25
        # posts/day without needing an unrealistic gap.
        #
        # [2026-08-04] End moved 20:00 -> 23:59, operator's explicit request
        # ("about 12am ET"). 959 minutes / ~30-minute mean gap is ~32 posts of
        # capacity against daily_post_cap = 25, which is the point: at 720 min
        # capacity sat exactly ON the cap, so roughly half of all days landed
        # under 25 from spacing draws alone. Capacity now exceeds the cap and
        # the cap does the trimming.
        #
        # This DEFAULT stays a conservative same-day window (08:00 -> 23:59).
        # _inside_window is now WRAP-AWARE (2026-09-13): an end <= start reads as
        # crossing midnight, so the live sheet runs a 24h window (04:30 -> 04:29,
        # anchored at 04:30 ET -- Brent's ask to post around the clock from the
        # morning cycle). The default is left as a daytime window on purpose: it
        # is the fail-open fallback if the sheet ever goes unreadable, and a
        # same-day window is the safer thing to fall back to than 24h posting.
        #
        # Still NOT exactly 00:00 as an end: with start 08:00 that wraps to a
        # near-24h window rather than the empty one the old non-wrap code gave,
        # but 23:59 keeps the default's intent (a daytime window) unambiguous.
        # For a wrap window use an end strictly less than start (e.g. 04:29).
        #
        # This default is INERT while the Config tab defines the key (it did,
        # at 20:00, measured 2026-08-04). The sheet wins. The real change is
        # the sheet cell; this keeps the code from disagreeing with it.
        return (
            self.raw.get("posting_window_start", "08:00"),
            self.raw.get("posting_window_end", "23:59"),
        )

    @property
    def spacing_minutes(self) -> tuple[int, int]:
        # Catch-up throughput [2026-08-03], operator's explicit request: this
        # deliberately replaces the previous human-pacing posture (50-140 min
        # gaps) with a tighter one sized to the throughput target, not to
        # reading like a human: 720-minute window / mean 30-minute gap
        # (mean of 20-40) ~= 24 gaps ~= 25 posts/day.
        return (
            int(float(self.raw.get("min_spacing_minutes", "20"))),
            int(float(self.raw.get("max_spacing_minutes", "40"))),
        )

    @property
    def connect_max_per_wake(self) -> int:
        """Max auto-connect invites per ACCOUNT per wake (Config
        `connect_max_per_wake`). Default 1 = the pre-2026-09-25 behaviour, so a
        missing cell changes nothing. Clamped to 1..3 and fail-safe to 1 on a
        blank or unparseable cell: a typo can only narrow, never widen, a burst.
        Invites past the first in a wake go out in rounds with a 2-3 min pause
        (auto_connect.WAKE_ROUND_PAUSE_SECONDS). Enforcement lives in
        auto_connect.plan_rounds, which clamps again."""
        try:
            n = int(float(self.raw.get("connect_max_per_wake", "1")))
        except (TypeError, ValueError):
            return 1
        return min(max(n, 1), 3)

    @property
    def connect_spacing_minutes(self) -> tuple[int, int]:
        """Spacing between AUTO-CONNECT invites (minutes) -- SEPARATE from the
        poster's spacing_minutes. LinkedIn throttles connection invites far harder
        than comments: a 422 errors/cannot_resend_yet hit after ~3 invites in an
        hour on the testing account (2026-09-09). So invites need HOURS between
        them, without slowing posting. Defaults 120-240 min (2-4h)."""
        return (
            int(float(self.raw.get("connect_min_spacing_minutes", "120"))),
            int(float(self.raw.get("connect_max_spacing_minutes", "240"))),
        )

    @property
    def verifier_kill_rate_breaker(self) -> float:
        return float(self.raw.get("verifier_kill_rate_breaker", "0.40"))

    @property
    def regen_max_cycles(self) -> int:
        return int(float(self.raw.get("regen_max_cycles", "2")))

    @property
    def pacing_enabled(self) -> bool:
        """Generation pacing on/off [Option 2, #319]. When ON (the default),
        generation.recommended_limit sizes the batch to ~1.3x the recent
        survivor count so rows fed past the P57 closer-diversity ceiling are not
        generated-then-dropped (wasted regen spend). When OFF, generation feeds
        the full daily_post_cap every cycle -- draining the standing candidate
        pool faster, accepting the higher regen-drop spend.

        Default TRUE, the generation_enabled/verifier_enabled direction, NOT the
        pipeline_enabled one. The asymmetry is deliberate: pacing is the
        spend-SAVING designed behaviour, so a missing/partial Config read must
        leave it ON (fail-open toward saving money), never silently switch to
        feeding the full cap. Disabling pacing costs real regen spend and is a
        deliberate operator choice, so it requires SAYING so -- exactly one word,
        FALSE, in the Config cell; anything else a human might type leaves pacing
        ON, the loud-and-cheap direction.

        This code default is INERT the moment the Config tab defines the key: the
        sheet wins, and no test can see the sheet. Turning pacing OFF is the
        Config cell edit (pacing_enabled = FALSE), not a change here.

        Supersedes the earlier GEN_LIMIT_FLOOR=45 hack, which pinned the floor to
        the literal cap: daily_post_cap is a VOLATILE sheet value (25 and 45 at
        different times), so floor==cap was a numeric coincidence that would
        break silently if the cap moved. A named on/off flag has no such coupling.
        """
        return self.raw.get("pacing_enabled", "TRUE").strip().upper() != "FALSE"

    @property
    def p120_enabled(self) -> bool:
        """[P120] Kill switch for the code-requested "visible implementation"
        closer. Default TRUE (Derek 2026-09-26: live on merge), parsed exactly
        like pacing_enabled -- only the one word FALSE turns it off. When OFF,
        code requests no P120 closers; the ban on unrequested connection
        language (mechanical_checks.check_p120) stays in force regardless.

        This code default is INERT once the Config tab defines the key: the
        sheet wins, and no test can see the sheet."""
        return self.raw.get("p120_enabled", "TRUE").strip().upper() != "FALSE"

    @property
    def opening_move_rotation_enabled(self) -> bool:
        """[P128] Kill switch for the code-assigned opening move (one of the
        OPEN AT THE AUTHOR'S ACTUAL POINT modes per comment, rotated across
        runs). Default TRUE, parsed exactly like p120_enabled -- only the one
        word FALSE turns it off. When OFF, no move is assigned and the cursor
        is neither read nor written.

        This code default is INERT once the Config tab defines the key: the
        sheet wins, and no test can see the sheet."""
        return self.raw.get("opening_move_rotation_enabled", "TRUE").strip().upper() != "FALSE"

    @property
    def middle_move_rotation_enabled(self) -> bool:
        """[P129] Kill switch for the code-assigned contribution + ending (one
        Hormozi part (2) mode and one ending form per comment, rotated across
        runs). Default TRUE, parsed exactly like opening_move_rotation_enabled --
        only the one word FALSE turns it off. When OFF, nothing is assigned and
        the cursor is neither read nor written.

        This code default is INERT once the Config tab defines the key: the
        sheet wins, and no test can see the sheet."""
        return self.raw.get("middle_move_rotation_enabled", "TRUE").strip().upper() != "FALSE"

    @property
    def author_window_days(self) -> int:
        """[2026-09-26] Rolling window, in days, within which the SAME posting
        account may not comment on the SAME author twice (measured from the
        comment's Posted_At; per account -- see assignment.split_by_author_window
        and poster.run). Default 7. 0 disables the rule. A blank or unparseable
        cell falls back to 7 (the rule stays ON: a typo must not silently
        switch it off); a negative value is treated as 0.

        This code default is INERT once the Config tab defines the key: the
        sheet wins, and no test can see the sheet."""
        raw = str(self.raw.get("author_window_days", "7")).strip()
        try:
            n = int(float(raw))
        except (TypeError, ValueError):
            return 7
        return max(n, 0)

    @property
    def verdict_opener_repair_enabled(self) -> bool:
        """[P119] Kill switch for the verdict-opener repair route
        (mechanical_checks.verdict_opener -> a never-drop first-sentence repair in
        generation._generate_one). Default TRUE, parsed exactly like
        pacing_enabled: only the one word FALSE in the Config cell turns it off;
        blank, missing, or anything else leaves it ON. When OFF, the detector
        still runs REPORT-ONLY on accepted comments (a VERDICT OPENER flag in the
        run summary) but no draft is routed to repair.

        Why a switch at all (Derek, 2026-09-25): the route rewrites posted text
        and adds one Anthropic repair call per affected comment -- measured at
        ~72% of v1.44 comments -- so an operator must be able to stop it with a
        cell edit, without a deploy. The route never drops a comment, so turning
        it OFF only stops the rewrite; it never changes supply.

        This code default is INERT once the Config tab defines the key: the sheet
        wins, and no test can see the sheet."""
        return self.raw.get("verdict_opener_repair_enabled", "TRUE").strip().upper() != "FALSE"

    @property
    def urgency_days(self) -> int:
        """The tier boundary `poster._select_fresh_target` uses to split fresh
        candidates into an urgent tier (most-urgent-first, absolute
        precedence) and a slack tier (Total descending) -- stage 7e,
        docs/multi_account_priority_plan_2026-08-12.md.

        STATED AS A PROXY, per CLAUDE.md's writing rule. This number
        approximates "this row will expire before the backlog drains." It
        knowingly does NOT model arrival rate or per-account caps -- it is a
        fixed threshold standing in for a dynamic one that would need both. A
        future session that wants to move it should re-measure drain rate
        against the deadline distribution, not argue with the number itself.

        NOT a BLOCKED Config key -- unlike daily_post_cap or the default_*
        caps, this decides ORDER, not how much a real identity posts, so it
        is not in sheet_maintenance.FORBIDDEN_CONFIG_KEYS. It runs on the
        code default (7) unless an operator adds the Config row by hand."""
        return int(float(self.raw.get("urgency_days", "7")))

    @property
    def scoring_batch_size(self) -> int:
        return int(float(self.raw.get("scoring_batch_size", "12")))

    @property
    def unipile_account_id(self) -> str:
        v = self.raw.get("unipile_account_id", "").strip()
        if not v:
            raise RuntimeError("unipile_account_id missing from Config tab")
        return v

    @property
    def verifier_version(self) -> str:
        # Fallback only -- the Config tab is authoritative. Kept in step with the
        # shipped prompt identity [P59]: a stale default here would stamp
        # Reviewed_By with a version that never judged the comment, breaking the
        # audit trail the calibration process depends on. It sat at verifier_v1
        # through the v2 and v3 bumps; corrected at v1.7. Bumped to verifier_v6
        # at P66 (rubric v1.14) -- ships un-recalibrated, on purpose, while
        # Stage 4 stays paused; recalibration is a gate on un-pausing, not on
        # this default agreeing with verifier_system.md's identity line.
        #
        # verifier_v7 at P71: the stage became ADVISORY (it writes Approve for
        # every comment and can no longer reject). The identity stays the plain
        # "verifier_vN" shape because check_verifier_identity matches
        # `You are (verifier_v\d+):` against the prompt's line 1 -- a decorated
        # name like "verifier_v7_auto" would fail that regex, and bending a
        # working check to fit a cosmetic label is backwards. The "no human
        # vetted this" fact is already legible without one: column S holding
        # ANY verifier_vN means a machine wrote the row, and a human decision
        # is distinguished by Human_Review_Notes (AA) being filled instead.
        #
        # verifier_v8 at P75: verify_batch now CHUNKS, so the prompt's three
        # claims that it sees the whole batch at once became false. The prompt
        # was corrected to say it sees a group and to judge reuse within what it
        # is given. No judgment rule changed -- but the model's belief about its
        # own input did, and that is a prompt change like any other, so it gets
        # a version. Ships UN-RECALIBRATED while Stage 4's output posts nowhere
        # (daily_post_cap is 0); recalibration is a gate on un-pausing.
        return self.raw.get("verifier_version", "verifier_v9")

    # competitor_terms REMOVED 2026-07-22 (field_map v1.4): competitor
    # suppression retired per Derek; the Config competitor_list key is ignored.

    # ---- runtime keys ----
    @property
    def breaker_tripped(self) -> str:
        return self.raw.get("breaker_tripped", "").strip()

    @property
    def next_post_not_before(self) -> datetime | None:
        v = self.raw.get("next_post_not_before", "").strip()
        if not v:
            return None
        try:
            return datetime.fromisoformat(v)
        except ValueError:
            return None


def load() -> Config:
    values = sheets.get_values(f"'{CONFIG_TAB}'!A2:B")
    raw = {row[0].strip(): (row[1] if len(row) > 1 else "") for row in values if row}
    return Config(raw=raw)


def set_value(key: str, value: str, note: str = "") -> None:
    """Upsert a Config key. Runtime keys get created on first use."""
    values = sheets.get_values(f"'{CONFIG_TAB}'!A:A")
    for idx, row in enumerate(values, start=1):
        if row and row[0].strip() == key:
            sheets.update_values(f"'{CONFIG_TAB}'!B{idx}", [[value]])
            return
    row = [[key, value, note or "Runtime key, orchestrator-managed."]]
    sheets.append_rows(CONFIG_TAB, row, expected_width=3)


def trip_breaker(breaker_id: str, detail: str) -> None:
    stamp = datetime.now().isoformat(timespec="seconds")
    set_value(
        "breaker_tripped",
        f"{breaker_id} @ {stamp}: {detail}",
        note="BREAKER LATCH. Non-empty = pipeline halted. Investigate, then clear this cell to resume.",
    )
