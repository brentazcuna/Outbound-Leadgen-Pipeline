# 06 — The §8 digest: the summary you actually read

**Lane:** reversible (new isolated infra module + its own test; pure parsing +
rendering over the operator journal, one read-only file access).

**Why:** §8 pairs the HALTing tripwire with "a digest you actually read".
`CLAUDE.md` records issues #86/#87 sitting unread because nobody watched —
automation that emits into the void repeats that failure. The journal
(`attention.log`, written by the live adapters, #329) is the single source of
truth; this turns it into an action-first summary.

**Blocked by:** #05 (shares the `Journal` line format it parses). Stacked on it.

**Status:** ready-for-agent

- [ ] `parse_journal(text)` reads the adapters' tab-separated lines into Entries;
      malformed/blank lines are SKIPPED, never raised (a corrupt line must not
      suppress the one report a human relies on).
- [ ] `summarize(entries, since=None)` buckets by kind (halt / escalate / merge
      live-vs-dry-run / evidence) with a time window; an entry whose timestamp is
      unparseable is KEPT despite the window (fail toward showing, not hiding).
- [ ] `render(digest)` is action-first: HALT, then escalations, then merges, then
      dry-run intents. ASCII-only markers — an operator prints this to a Windows
      (cp1252) console and an emoji would crash the read the digest exists for.
- [ ] `read_journal` returns '' for a missing file; `build_digest` is the
      read→parse→summarize→render convenience.
- [ ] Halts reach the digest through the SAME `Journal.record` the adapters use
      (kind `halt`), so the digest stays 100% journal-sourced.
- [ ] Writer↔reader parity proven against real `adapters.Journal` output; the
      malformed-skip and the keep-unparseable-timestamp branches mutation-verified.
