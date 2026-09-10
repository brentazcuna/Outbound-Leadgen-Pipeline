# Connection-note templates (semi-static, topic slot)

Static fallback connection notes for the auto-connect lane, one per
sender/recipient combo. **Semi-static:** the only fill is `{First}` and
`{topic}` (a short noun phrase from the person's post, ~3-6 words). We are never
cold at the connect step -- we already commented on their post -- so these nod to
that real touchpoint instead of pretending we found them fresh.

Derek asked for these on 2026-09-10. **The wording (esp. #2, Derek's own voice)
is a taste call that is Derek's, not the pipeline's -- do not stamp these `ready`
or auto-send until Derek has eyeballed them.** (Same gate as every other
first-live voice batch.)

## Two-tier rule (which note to use)

1. **They replied to our comment** -> personalize per **KB 14.5**
   (`prompts/inbound_reply_system.md`). We have the exchange; use it. Do NOT drop
   to a template here -- that wastes the strongest context we have.
2. **They did NOT reply** (proactive `/icp-worklist` lane) -> use the matching
   semi-static template below. Thin context, but our comment on their post is
   still a real, recent touchpoint.

## Caps (LinkedIn-enforced, T1-verified)

- Brent = **free** account -> note must be **<200 chars**.
- Derek = **Premium** -> **<300 chars**.
- The templates hold under cap even with a long `{topic}` (~37 chars). Beyond
  that, `/connect-prep` trims under cap (trim the `{topic}` fill first, never
  mid-sentence). Keep `{topic}` a short noun phrase.

## Mechanical (all three)

No em/en dash, no markdown (LinkedIn renders literally), no pitch, no link,
**HuddleUp never named**. Brent = org-observer (never first-person school
leadership); Derek = **retired head of school** -- past-tense leadership, still
engaged. NEVER present-tense "I run a school / my day to day" (he is retired,
2026-09-10).

## Must not feel AI (`no-ai-tells`)

These read like a person typed them fast: contractions (`it'd`, `I'd`, `we've`),
a casual anchor (`the other day`, `dropped a comment`), and a dropped subject
(`saw your post...`). **Banned bot phrasing** -- do not reintroduce when editing:
"keep learning from what you share", "your perspective stood out", "was a good
read", "crossed paths", "reaching out", "resonated", "excited to", "passionate
about", or the stiff subject-dropped "Would like to connect". No generic
flattery; the specificity comes from `{topic}` + the fact that we actually
commented, not from praise.

## The templates

### 1. Brent -> prospect  (free, <200)

> Hi {First}, I dropped a comment on your post about {topic} the other day. I keep an eye on the K-12 space and figured it'd be good to connect.

### 2. Derek -> prospect  (Premium, <300)

> Hi {First}, your post on {topic} hit on something I dealt with for years. I ran a school for a long time and still spend a lot of time on how we support teachers and students. Left a comment, but figured I'd reach out and connect.

### 3. Brent -> a connection of Derek's  (free, <200)

> Hi {First}, saw your post on {topic} and left a comment. I work with Derek Luebbe and noticed we've got a few mutual connections, so I thought I'd connect.

## Routing (which template for a row)

- `Posted_By` is Derek -> template **2**.
- `Posted_By` is Brent AND the person is in Derek's network (a warm-via-Derek
  row) -> template **3**.
- `Posted_By` is Brent otherwise -> template **1**.
