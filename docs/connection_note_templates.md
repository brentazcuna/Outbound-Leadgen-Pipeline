# Connection-note templates (static, Derek-approved 2026-09-10)

Static connection notes for the auto-connect lane, one per sender/recipient
combo. **Fully static:** the only fill is `{first_name}`. The wording is
**Derek's own** (supplied 2026-09-10) -- notes 1 and 2 are verbatim; note 3 is
his text trimmed only to fit Brent's free-account cap (see Caps). We are never
cold at the connect step -- we were already exchanging comments -- so the notes
lead with that.

## Two-tier rule (which note to use)

1. **They replied to our comment** -> personalize per **KB 14.5**
   (`prompts/inbound_reply_system.md`). We have the exchange; use it. Do NOT drop
   to a template here -- that wastes the strongest context we have.
2. **They did NOT reply** (proactive `/icp-worklist` lane) -> use the matching
   static template below.

## Caps (LinkedIn-enforced, T1-verified)

- Brent = **free** account -> note must be **<200 chars**.
- Derek = **Premium** -> **<300 chars**.
- Notes 1 (162) and 2 (162) fit as written. Note 3 as Derek first wrote it was
  **214** -> over the 200 cap -> a live 422 (the T1 failure mode), so it is
  trimmed to ~189 with headroom for long first names. Beyond that `/connect-prep`
  trims under cap, never mid-sentence.

## Em dashes are ALLOWED here (deliberate exception)

Our outbound `no-ai-tells` habit strips em/en dashes (`core.BANNED_DASH_RE`)
because AI overuses them. **These notes keep them on purpose**: Derek, a human
and the account owner, wrote them that way, and the auto-connect send path
applies no dash guard, so they go out as written. `/connect-prep` must NOT strip
the em dashes from these three approved templates. (This exception is scoped to
this file only; the comment surface's rule 5 is unchanged.)

## Mechanical (all three)

No markdown (LinkedIn renders literally), no pitch, no link, **HuddleUp never
named**. Em dashes allowed (above). Wording is Derek's; do not "improve" it.

## The templates ({first_name} is the only fill)

### 1. Brent -> prospect  (free, <200)  [verbatim]

> Hi {first_name} — we were exchanging comments, and I thought I'd reach out here and connect since it seems like we're trying to solve some of the same problems. — Brent

### 2. Derek -> prospect  (Premium, <300)  [verbatim]

> Hi {first_name} — we were exchanging comments, and I thought I'd reach out here and connect since it seems like we're trying to solve some of the same problems. — Derek

### 3. Brent -> a connection of Derek's  (free, <200)  [trimmed to fit cap]

> Hi {first_name} — I saw your exchange with Derek Luebbe in the comments and thought I'd connect. I work with Derek, and it seems like we're all thinking about some of the same challenges. — Brent

_Derek's original (214 chars, over cap) for reference:_ "Hi {first_name} — I saw
the exchange you were having with Derek Luebbe in the comments and thought I'd
reach out and connect. I work with Derek. It seems like we're all thinking about
some of the same challenges. — Brent"

## Routing (which template for a row)

- `Posted_By` is Derek -> template **2**.
- `Posted_By` is Brent AND the person is in Derek's network (a warm-via-Derek
  row) -> template **3**.
- `Posted_By` is Brent otherwise -> template **1**.

## Wiring note

`{first_name}` is the only fill key -- align it to whatever `/connect-prep` /
`/draft-inbound` actually substitute (the fill key, not the display) at wiring
time.
