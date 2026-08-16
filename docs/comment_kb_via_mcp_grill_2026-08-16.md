# Grill prompt — "code the KB-via-MCP process into the pipeline model" (#210)

**Created 2026-08-16.** Kickoff prompt for a `/grilling` session to pressure-test
Brent's hypothesis before any build. Part of effort **#210** (outbound
comment-quality calibration). See memory `comment-calibration-effort-210` and
`no-ai-tells-blend-in`.

## Why grilling, not wayfinder (yet)

- Brent flagged the hypothesis himself ("that's just my thinking and I might be
  wrong") — the grilling trigger.
- The premise has a real wrinkle: the pipeline generation call is a **batch API
  call** (`claude-opus-4-8`), not an interactive MCP session, so it cannot do
  live MCP tool-calls the way Derek's manual Opus 4.8 (medium) session did. The
  *effect* is reproducible (embed / retrieve / distill the KB) but that is a
  design choice with tradeoffs, not a copy of the MCP mechanism.
- #210's standing decision: this ships via **rubric-patcher**, and only becomes
  a **wayfinder** map "if it grows into a deliberate voice/register redesign with
  competing tradeoffs." The grill decides which it is.

## What the pipeline actually does with the KB today

- `prompts/generation_system.md` does **not** connect to the live Drive KB. It
  carries a hand-distilled bullet list of KB principles and references KB docs
  only by number (e.g. `[P66, KB Messaging Principles #1/#11]`, `[KB 14.5]`,
  `[KB 14.4A]`). The full docs ("12 Messaging Philosophy & Voice Framework",
  "00.0 KB Usage & User Context") never enter the model's context.
- Headline #210 finding: a **monoculture** — 13 of 14 consecutive `Comment_Final`
  rows (190-203) end with the same move — plus em-dash / AI-tell output. Looks
  like ONE root generation bug producing all 5 candidate rules.

## Dependency

The actual reverse-engineering needs Derek's ChatGPT/Claude transcript of the
good KB-via-MCP session, which was private as of 2026-08-16 (Derek asked to make
it public). Run the grill on the *approach* now; fold the transcript into
question 2 when it lands.

## The prompt

```text
/grilling

Grill this hypothesis hard. Context: our LinkedIn comment pipeline (effort #210)
produces a "monoculture" -- 13 of 14 recent Comment_Final rows end with the same
move, and the text is full of em dashes / AI tells. Separately, when Derek ran
Claude Opus 4.8 (medium reasoning) in an interactive session with our Google
Drive KB connected via MCP, it produced noticeably better, more varied,
on-voice comments.

My hypothesis: the reason the manual session is better is that it reads and
reasons over the full Google Drive KB live via MCP, and I want to "code that
process into" the model we call in the pipeline so it does the same thing.

Facts to hold me to:
- The pipeline generation stage (prompts/generation_system.md, model
  claude-opus-4-8) does NOT connect to the live KB. It carries a hand-distilled
  bullet list of KB principles and references KB docs only by number.
- The pipeline call is a batch API call, not an interactive MCP session, so it
  cannot do live MCP tool-calls the way Derek's session did.
- The four calibration rules (shorter; peer-not-know-it-all; author-anchored
  question; don't project a problem) plus rule #5 (no em dashes / AI tells)
  already trace to what looks like ONE root generation bug, not five.

Things I want you to attack:
1. Is "the KB isn't in context" actually the cause of the monoculture, or am I
   pattern-matching? Could the cause be prompt structure / a worked example /
   the closing-question instruction instead?
2. Even if the KB IS the lever, what's the real mechanism to get it into a batch
   pipeline -- embed the full KB in the prompt, retrieve relevant chunks (RAG),
   or distill it harder -- and what does each cost (tokens, drift, maintenance)?
3. Am I about to build a retrieval system when a rubric-patcher prompt edit
   would get 80% of the win?
4. What evidence would actually settle this before I write any code?

Don't let me hand-wave "make the model use the KB via MCP." Make me say exactly
what changes in the pipeline and why it beats the cheaper fix.
```
