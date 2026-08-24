# R1 — V2 dedup confound + per-query yield isolation (ticket #302)

Research for map #301 (V2 query curation). **Read-only code study, no billed runs.**
Answers three questions about scoring a V2 multi-topic arm that shares the keyword
actor **and industry code 67** with the LIVE literacy lane.

Sources are this repo's source, cited by file:line. Every claim below is traced to
code, not to a secondary write-up.

---

## TL;DR

1. **Dedup blocks V2, one-directionally, and literacy always wins.** A post
   literacy already scraped (this cycle *or any prior cycle it wrote*) is
   prevented from ever appearing as a V2 row. Within a cycle the survivor is the
   first record in list order, and `LANES` lists literacy before V2, so literacy
   wins the tie **and keeps its own lane stamp** — the merged post is scored V1,
   never V2. Cross-cycle, every URL literacy has ever written is in
   `existing_urls`, so V2 re-scrapes of it are dropped outright.
2. **Per-query isolation is possible but arm-tagging is by
   `Scoring_Rubric_Version`, not a `Discovery_Source` column.** `Query` (col AA)
   is stamped per row; there is **no** `Discovery_Source`/lane column. The durable
   per-row V2-vs-V1 distinguisher in the sheet is `Scoring_Rubric_Version` (V1 pin
   vs V2 pin). `Conversation_Lane`/`Lane_Priority` columns exist but ship **blank**
   today. Attribute a V2 candidate to one term = filter
   `Scoring_Rubric_Version == v2` **and** a sole-source (non-semicolon) `Query`
   cell.
3. **The depression is one-directional (always understates V2) and concentrated,
   not uniform.** It is near-total in the shared-topic lanes (Literacy/SoR, whose
   V2 terms are almost identical to live literacy queries), moderate in
   School-Improvement / Curriculum (overlap the MANDATE/CANDIDATE strings), and
   ~zero in the non-literacy lanes (Strategic Planning, Accreditation, Stakeholder,
   Culture, Leadership). A naive per-query V2 yield read therefore
   **systematically understates exactly the shared-topic terms** and measures the
   novel lanes cleanly.

---

## How records flow (the shared mechanism)

`main.daily` scrapes each lane in `apify_client.LANES` order and **merges every
lane's records into one list** before scoring:

- `src/main.py:107` — `for label, queries, overrides in apify_client.LANES:`
- `src/main.py:146-147` — `records.extend(apify_client.map_record(i, query_fallback, lane_id) for i in result.items)`

`map_record` stamps each record with two attribution fields:
- `record["QUERY"]` = the actor's echoed `query.search`, else a lane-level
  fallback (`src/apify_client.py:1225`).
- `record["LANE"]` = the lane id (`src/apify_client.py:1229`), which scoring later
  resolves to a rubric id.

The merged list then goes to `scoring.run` → `scoring.dedup`
(`src/scoring.py:951-952`).

Lane order is fixed in `LANES` (`src/apify_client.py:638-643`): lane A (literacy +
mandate + candidates) first; `V2_LANE` is the second entry and is **commented out**
(inert today). So in the merged list, **every literacy record precedes every V2
record.**

---

## Q1 — Dedup direction & scope

`scoring.dedup` (`src/scoring.py:115-172`) runs two layers, both keyed by
**normalized URL OR activity id** (`normalize_url` + `extract_activity_id`, so the
two LinkedIn URL shapes for one post collapse together — docstring at
`src/scoring.py:118-127`).

### Layer 1 — cross-query, within this cycle's merged list (`:145-162`)
Iterates `records` in list order. The **first** record for a URL/activity survives
(`survivors_by_url[url_key] = r`, `:158`); any later record with the same key is a
dupe:
```
survivor["QUERY"] = _merge_queries(survivor.get("QUERY", ""), r.get("QUERY", ""))  # :155
continue                                                                            # :156
```
Two consequences, both load-bearing for this ticket:
- **The survivor is the literacy record** (it comes first in list order), so its
  `LANE` stays `"A"`. The loser's *only* contribution is its `QUERY` string merged
  onto the survivor (`:155`). Its `LANE` is discarded with the rest of the loser
  record.
- Therefore a post found by **both** lanes in one cycle becomes **one V1-scored
  row** whose `Query` cell may be a semicolon-joined mix of literacy and V2 terms.
  It never becomes a V2 row.

Scoring confirms the survivor's arm is taken from its own `LANE`:
`rubric_id_for_record` → `apify_client.rubric_id_for_lane(record["LANE"])`
(`src/scoring.py:60-65`, `src/apify_client.py:688-692`), and `run()` groups records
by that id (`src/scoring.py:966-968`). A merged survivor with `LANE="A"` groups V1.

### Layer 2 — cross-sheet, against written history (`:163-171`)
Drops any surviving record whose URL/activity is already in `existing_urls` /
`existing_activity_ids`:
```
if url_key in existing_urls: continue          # :167
if activity_key in existing_activity_ids: continue  # :169
```
Those sets come from `read_existing_urls()` (`:275-283`), which reads the whole
`Post_URL` column of Scored Posts. **Everything ever written to Scored Posts today
is literacy** (V2 has never run). So on V2's first live cycles, any URL literacy
previously captured is **silently dropped from V2** here — regardless of query,
lane, or fire order.

### Which lane wins, and does fire-order bias it — YES
- **Within a cycle:** survivor = first-in-list = literacy, because `LANES` lists
  literacy first (`src/apify_client.py:638-642`). Fire order **is** the tiebreak,
  and it is biased toward literacy by construction. If someone ever reorders
  `LANES` to put V2 first, the within-cycle winner flips (cross-run history would
  still favor whichever lane wrote first).
- **Across cycles:** the winner is whoever *wrote the row first*, enforced by
  Layer 2. Literacy is live and V2 inert, so literacy owns 100% of the shared
  history.

**Net:** dedup is a one-way valve — it can only remove a post from V2, never from
literacy, and never add one. There is no path by which an overlapping post appears
under V2 while literacy is live and listed first.

---

## Q2 — Per-query isolation

### `Query` is stamped per row (col AA, P80)
- Column: `SCORED_POSTS_COLUMNS[...] = "Query"` (`src/core.py:231`), appended at P80
  (`src/core.py:262-278`).
- Written from the record, not the model:
  `assemble_row(...) "Query": record["QUERY"]` (`src/scoring.py:880`).
- Value origin: actor's echoed `query.search` per item, else lane fallback
  (`src/apify_client.py:1225`).
- Multi-match cells are **semicolon-joined and sorted** by `_merge_queries`
  (`src/scoring.py:96-112`), so one row can name several queries.
- Attribution was validated live at P86: cycle 31607801791, 37 of 40 rows
  sole-source, eligible-per-query reconciled exactly with Run_Log
  (`src/apify_client.py:415-419`).

### Is there a `Discovery_Source` / lane tag? — No dedicated column; use the arm stamp
- **There is no `Discovery_Source` column** (grep of `src/core.py` column lists
  finds none). `record["LANE"]` is an **in-memory** routing field only — it selects
  the rubric and is **not** written as its own Scored Posts column
  (`assemble_row`, `src/scoring.py:836-891`, has no `Lane` key).
- The durable per-row signal that separates a V2 row from a literacy row on the
  same scrape is **`Scoring_Rubric_Version`** (col AB), always written and keyed by
  arm: `"Scoring_Rubric_Version": RUBRIC_STAMPS[rubric_id]`
  (`src/scoring.py:887`; V1 pin vs `SCORING_RUBRIC_VERSION_V2`,
  `src/scoring.py:54-57`). This column also rides onto the queue (col AD,
  `src/core.py:312-327`), so the arm is sliceable at the live queue too.
- `Conversation_Lane` (AC) and `Lane_Priority` (AD) columns exist
  (`src/core.py:237`) but are **blank today**: the V2 lane carries no per-post
  classification and the Classify→Prioritize→Select machinery is deferred
  (`src/apify_client.py:509-527`, `assemble_row` reads `record.get("CONVERSATION_LANE","")`
  which the scrape lane never sets — `src/scoring.py:888-889`). Do **not** rely on
  them for isolation yet.

### What lets us attribute a candidate to ONE V2 term
The join is: **`Scoring_Rubric_Version == <v2 pin>`** (this row was scored by V2)
**AND** a `Query` cell with no `;` (a single term matched it). The eligibility-
guidance block already codifies the multi-query caveat: "Group by column AA. Exclude
multi-query cells or count them as shared credit; do not silently assign them to one
string." (`src/apify_client.py:432-440`). Eligibility itself is
`action_tier.is_eligible(ACTION)`, not a score threshold (same block; owned by
`docs/adr/0001`).

**Isolation caveat created by Q1:** a shared-topic post that literacy won this cycle
becomes a `Scoring_Rubric_Version == v1` row whose `Query` cell may *contain* a V2
term (Layer-1 merge). Filtering by the V2 stamp correctly excludes it from V2 — but
it means the V2 term's true reach is under-counted, and grouping the `Query` column
*without* the arm filter would misattribute a V1 row's V2-term credit. Always filter
by arm first.

---

## Q3 — Bias size (qualitative)

### Direction: always downward for V2
Every resolution mechanism above favors literacy (first in list, first in history),
and dedup can only *remove* a post from V2. So the confound can only **depress**
observed V2 per-query yield, never inflate it. It is a floor-lowering bias, and it
is largest on exactly the terms most likely to be interesting (the literacy-adjacent
ones).

### Magnitude follows topical overlap with the live literacy lane — concentrated, not uniform
Live literacy queries (lane A) = `TIER1 + TIER2 + MANDATE + CANDIDATE`
(`src/apify_client.py:188-504`, 31 strings), all on **code 67**. V2's query pool is
Derek's 86 concept terms across nine active lanes
(`src/apify_client.py:534-596`). Because both lanes hit the **same author
population (code 67)**, overlap is not merely topical — it is the same candidate
pool, so collision is densest exactly where the vocabulary overlaps.

Lane-by-lane expectation:

| V2 conversation lane (priority) | Overlap with live literacy queries | Expected V2-yield depression |
|---|---|---|
| Literacy / Science of Reading (P2) | Near-identical: `literacy`, `Science of Reading`, `SoR`, `structured literacy`, `phonics`, `LETRS`, `literacy coaching`, `reading implementation` vs live `#scienceofreading`, `#structuredliteracy`, `phonics instruction`, `literacy coaching`, `#LETRS`, `literacy implementation` | **Near-total** — most overlapping URLs already literacy-owned |
| School Improvement / Change (P2) | Moderate: `implementation`, `school improvement`, `improvement plan` vs `school improvement plan`, `sustaining implementation schools`, `implementation fidelity` | **Moderate** |
| Curriculum / Initiative Implementation (P2) | Moderate: `implementation fidelity`, `program rollout`, `curriculum implementation` vs `implementation fidelity`, `curriculum rollout`, `year two of implementation` | **Moderate** |
| Professional Learning / Coaching (P3) | Light: `coaching`, `professional development`, `PD` vs `teacher coaching cycles`, `district professional learning`, `professional development follow through` (cut) | **Light** |
| Strategic Planning (P1) | ~None (`strategic plan`, `board input`, `strategy retreat`) | **~Zero** |
| Accreditation (P1) | ~None (`WASC`, `Cognia`, `self-study`, `visiting team`) | **~Zero** |
| Stakeholder / Culture / Leadership (P3) | ~None (`stakeholder voice`, `collaboration`, `leadership teams`) | **~Zero** |

So the confound is **concentrated in the P2 shared-topic lanes** — worst in
Literacy/SoR — and negligible in the P1 lanes and the P3 non-coaching lanes. Because
the untouched lanes happen to be the ones V2 is *supposed* to add (Strategic
Planning + Accreditation are P1), the raw comparison would read as "V2's unique
value lives in the non-literacy lanes," which is partly a **measurement artifact of
the confound**, not purely a real signal — the literacy-lane comparison is the one
that is corrupted.

### Timing note that amplifies it at go-live
The moment V2 flips on, **both** depression channels fire against it at once:
within-cycle fire-order (literacy first in `LANES`) *and* the full accumulated
literacy history in `existing_urls` (Layer 2). Shared-topic depression is therefore
**maximal on V2's first live cycles** and would only ease if literacy stopped
covering those URLs. This matters for any "min-50/arm, ≥2wk" measurement window: the
early window is the most confounded.

---

## Implications for the measurement-method ticket (this gates it)

1. **Slice by `Scoring_Rubric_Version`, never by `Query` alone.** Shared posts land
   on V1 rows carrying V2 terms; only the arm stamp separates them.
2. **A clean V2-vs-V1 per-query comparison is impossible for the shared-topic
   (P2) terms while literacy runs first.** Options to consider (for #306, not
   decided here): (a) restrict the V2 yield claim to the non-overlapping lanes;
   (b) measure V2 on a window/pool where literacy is paused or de-overlapped;
   (c) reorder `LANES` to put V2 first (flips within-cycle winner but **not** the
   cross-run history bias — Layer 2 still favors already-written literacy rows);
   (d) accept the bias as a stated floor and compare only novel-lane yield.
3. **The "system-vs-system yield" framing (map #289 / #291) is the robust one**
   precisely because per-query V2 numbers on shared topics are not trustworthy in
   isolation.

## Scope / residuals (stated, not hidden)
- All of the above is a **code reading**; no cycle was run and no sheet was queried
  (per ticket constraints). The overlap table is a qualitative topical judgment
  against the two query lists, not a measured collision count.
- The exact overlap fraction per lane is measurable but **not measured here** — it
  needs a live V2 cycle (or a paid sweep), which #302 forbids.
- `Conversation_Lane`/`Lane_Priority` staying blank is current-state
  (`src/apify_client.py:509-527`); if a later effort wires per-post classification,
  a real lane column would become the cleaner isolation key than the arm stamp.
