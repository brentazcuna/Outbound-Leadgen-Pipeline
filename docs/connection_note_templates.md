# Connection-note templates (static, Derek-approved 2026-09-10)

Static connection notes for the auto-connect lane. **Fully static:** the only
fill is `{first_name}`. The wording is **Derek's own** (supplied 2026-09-10).
Note 3 is his text trimmed only to fit Brent's free-account cap (see Caps). We
are never cold at the connect step -- we were already exchanging comments -- so
the notes lead with that.

**No sign-off.** Derek's `— Brent` / `— Derek` at the end of each message was
just his label to tell Brent which version was which (2026-09-10); it is NOT
part of the note and is not included. With the sign-off gone, the prospect note
is the SAME text whether Brent or Derek sends it (the sign-off was the only
difference), so there is one prospect note (1/2) plus the Brent->Derek's-network
note (3).

## Two-tier rule (which note to use)

1. **They replied to our comment** -> personalize per **KB 14.5**
   (`prompts/inbound_reply_system.md`). We have the exchange; use it. Do NOT drop
   to a template here -- that wastes the strongest context we have.
2. **They did NOT reply** (proactive `/icp-worklist` lane) -> use the matching
   static template below.

## Caps (LinkedIn-enforced, T1-verified)

- Brent = **free** account -> note must be **<200 chars**.
- Derek = **Premium** -> **<300 chars**.
- The prospect note (1/2) is 159 as written. Note 3 as Derek first wrote it was
  **214** -> over the 200 cap -> a live 422 (the T1 failure mode), so it is
  trimmed to ~186 with headroom for long first names. Beyond that `/connect-prep`
  trims under cap, never mid-sentence.

## Em dashes are ALLOWED here (deliberate exception)

Our outbound `no-ai-tells` habit strips em/en dashes (`core.BANNED_DASH_RE`)
because AI overuses them. **These notes keep the ONE greeting em dash on
purpose** (`Hi {first_name} — ...`): Derek, a human and the account owner, wrote
it that way, and the auto-connect send path applies no dash guard, so it goes
out as written. `/connect-prep` must NOT strip that em dash from these approved
templates. (Scoped to this file only; the comment surface's rule 5 is
unchanged.)

## Mechanical (all three)

No markdown (LinkedIn renders literally), no pitch, no link, **HuddleUp never
named**. Em dashes allowed (above). Wording is Derek's; do not "improve" it.

## The templates ({first_name} is the only fill)

### 1 / 2. Prospect note -- Brent OR Derek sending  (free <200 / Premium <300)  [verbatim, same text either sender]

> Hi {first_name} — we were exchanging comments, and I thought I'd reach out here and connect since it seems like we're trying to solve some of the same problems.

### 3. Brent -> a connection of Derek's  (free, <200)  [trimmed to fit cap]

> Hi {first_name} — I saw your exchange with Derek Luebbe in the comments and thought I'd connect. I work with Derek, and it seems like we're all thinking about some of the same challenges.

_Derek's original note 3 (214 chars, over cap) for reference:_ "Hi {first_name}
— I saw the exchange you were having with Derek Luebbe in the comments and
thought I'd reach out and connect. I work with Derek. It seems like we're all
thinking about some of the same challenges."

## Routing (which template for a row)

- `Posted_By` is Brent AND the row carries a reliable **Derek's-network** signal
  (a warm-via-Derek row) -> template **3**.
- Otherwise (Brent or Derek sending to their own prospect) -> the **prospect
  note (1/2)** -- same text either way.

**Fallback:** network distance in the sheet is relative to the SENDING account,
not Derek's, so "in Derek's network" is not knowable from distance alone. Absent
an explicit Derek's-network signal on the row, **default to the prospect note
(1/2)** -- never guess membership to reach for template 3.

## Wiring note

`{first_name}` is the only fill key -- align it to whatever `/connect-prep` /
`/draft-inbound` actually substitute (the fill key, not the display) at wiring
time.
