"""Does a construction in the generator's recent-comment window propagate into
the next comment? $0, READ-ONLY, no Anthropic calls. [P128 probe, 2026-11-27]

WHY. P117 (2026-09-20, PR #196) appended the newest 8 accepted comments to every
generation request verbatim as "NEGATIVE memory only". P61 measured that text a
model is shown becomes a template even when framed as something to avoid. If the
style memory works as a specimen bank, a construction present in the 8-comment
window the generator saw should raise that construction's odds in the next
comment, and it should do so MORE after P117 than before it (when the window was
never shown verbatim).

METHOD (stated as a proxy). Corpus = rows with Reviewer_Decision == Approve and a
Generated_Comment, in sheet order -- the same selector and recency proxy
src.generation._recent_approved uses. For each comment i:
  near = the 8 approved comments before it (what P117 showed the generator)
  far  = 8 approved comments 40-47 back (same era, never shown)
Feature = a run_shapes() construction, the opening bigram, or the closing stem.
Copy rate = share of comments that share a 5-word sequence with the window.
Comparing near vs far controls for slow drift (prompt changes, topic eras);
comparing pre-P117 vs post-P117 isolates what the verbatim window added. It
knowingly misses that sheet order is not strictly generation order (resets,
backfills), and that one run's comments share an input batch.

COST: one Sheets read. No write, no src.claude_api, no src.generation import.
"""
from __future__ import annotations

import io
import re
import sys
from collections import Counter, defaultdict

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.path.insert(0, ".")
from src import sheets
from src.core import QUEUE, QUEUE_COLUMNS, rows_to_dicts
from src.mechanical_checks import (P120_CONNECTION_PHRASES, _sentences,
                                   closer_signature, opener_signature, run_shapes)

P117_DAY = "2026-09-20"
NEAR, FAR_LO, FAR_HI = 8, 40, 48
NGRAM = 5


_CTA_RX = re.compile(r"huddle\s*up|huddleup|community of practice|each other's actual"
                     r"|fewer,? better meetings|https?://", re.I)


def _norm(text: str) -> str:
    """Drop P120 phrases and any CTA sentence (the fixed Huddle Up lines repeat by
    design, so they would read as copying)."""
    t = text
    for p in P120_CONNECTION_PHRASES:
        t = t.replace(p, " ")
    return " ".join(s for s in _sentences(t) if not _CTA_RX.search(s))


def _grams(text: str) -> set[tuple[str, ...]]:
    w = re.findall(r"[a-z']+", _norm(text).lower())
    return {tuple(w[i:i + NGRAM]) for i in range(len(w) - NGRAM + 1)}


_LEX = {
    "lex:since_clause": re.compile(r",\s+since\b", re.I),
    "lex:probably": re.compile(r"\bprobably\b", re.I),
    "lex:rarely": re.compile(r"\brarely\b", re.I),
    "lex:usually": re.compile(r"\busually\b", re.I),
    "lex:stories_get_told": re.compile(r"\bstor(?:y|ies)\b[^.?!]*\b(?:told|tell)\b", re.I),
    "lex:i_wonder": re.compile(r"\bI wonder\b"),
    "lex:curious": re.compile(r"\bcurious\b", re.I),
    "lex:the_part": re.compile(r"\bthe part\b", re.I),
}


def features(text: str) -> set[str]:
    text = _norm(text)
    f = {f"shape:{s}" for s in run_shapes(text)}
    f |= {f"open:{s}" for s in opener_signature(text)}
    f |= {f"close:{s}" for s in closer_signature(text)}
    for k, rx in _LEX.items():
        if rx.search(text):
            f.add(k)
    sents = _sentences(text)
    if sents and sents[-1].strip().endswith("?"):
        f.add("close:question")
    return f


def main() -> int:
    print("PROPAGATION CENSUS -- $0, READ-ONLY, ONE SHEETS READ, NO WRITES.\n")
    sheets.verify_schemas(QUEUE)
    raw = rows_to_dicts(sheets.get_values(QUEUE.all()), QUEUE_COLUMNS)
    rows = [r for r in raw
            if str(r.get("Reviewer_Decision", "")).strip() == "Approve"
            and str(r.get("Generated_Comment", "")).strip()]
    texts = [str(r["Generated_Comment"]).strip() for r in rows]
    days = [str(r.get("Date_Added", "")).strip()[:10] for r in rows]
    feats = [features(t) for t in texts]
    grams = [_grams(t) for t in texts]
    print(f"approved comments: {len(rows)}; Date_Added {min(d for d in days if d)} .. "
          f"{max(days)}")

    def era(i: int) -> str | None:
        d = days[i]
        if not d:
            return None
        if d < P117_DAY:
            return "pre"
        if d > P117_DAY:
            return "post"
        return None

    # 1. verbatim copy rate: shares a 5-gram with near window vs far window.
    copy = defaultdict(lambda: [0, 0, 0])  # era -> [n, near_hits, far_hits]
    for i in range(FAR_HI, len(rows)):
        e = era(i)
        if not e:
            continue
        near = set().union(*grams[i - NEAR:i])
        far = set().union(*grams[i - FAR_HI:i - FAR_LO])
        c = copy[e]
        c[0] += 1
        c[1] += bool(grams[i] & near)
        c[2] += bool(grams[i] & far)
    print(f"\n1. SHARES A {NGRAM}-WORD SEQUENCE WITH THE WINDOW (P120 phrases stripped)")
    print("era   n     near8   far8    ratio")
    for e in ("pre", "post"):
        n, a, b = copy[e]
        if n:
            print(f"{e:5} {n:5} {a / n:6.1%} {b / n:6.1%}  {(a / max(b, 1)):5.2f}")

    # 2. feature propagation: P(f in i | f in near) vs P(f in i | f in far).
    print("\n2. CONSTRUCTION PROPAGATION, pooled over features with era prevalence 3-60%")
    for e in ("pre", "post"):
        idx = [i for i in range(FAR_HI, len(rows)) if era(i) == e]
        if not idx:
            continue
        prev = Counter(f for i in idx for f in feats[i])
        keep = {f for f, c in prev.items() if 0.03 <= c / len(idx) <= 0.60}
        pool = {"near": [0, 0], "far": [0, 0], "near0": [0, 0]}  # [hits, trials]
        per = defaultdict(lambda: [0, 0, 0, 0])  # f -> near hits/trials, far hits/trials
        for i in idx:
            nearf = Counter(f for j in range(i - NEAR, i) for f in feats[j])
            farf = Counter(f for j in range(i - FAR_HI, i - FAR_LO) for f in feats[j])
            for f in keep:
                hit = f in feats[i]
                if nearf[f]:
                    pool["near"][0] += hit; pool["near"][1] += 1
                    per[f][0] += hit; per[f][1] += 1
                else:
                    pool["near0"][0] += hit; pool["near0"][1] += 1
                if farf[f]:
                    pool["far"][0] += hit; pool["far"][1] += 1
                    per[f][2] += hit; per[f][3] += 1
        r = {k: (h / t if t else 0.0) for k, (h, t) in pool.items()}
        print(f"  {e}: n={len(idx)} features={len(keep)}  "
              f"P(f|in near8)={r['near']:.3f}  P(f|in far8)={r['far']:.3f}  "
              f"P(f|absent near8)={r['near0']:.3f}  near/far={r['near'] / max(r['far'], 1e-9):.2f}")
        top = sorted(keep, key=lambda f: -prev[f])[:18]
        print(f"    {'feature':42} prev   |near  |far   lift")
        for f in top:
            nh, nt, fh, ft = per[f]
            pn = nh / nt if nt else 0
            pf = fh / ft if ft else 0
            print(f"    {f[:42]:42} {prev[f] / len(idx):5.1%} {pn:6.1%} {pf:6.1%} "
                  f"{pn / pf if pf else 0:5.2f}")

    # 3. diversity by month: distinct opening bigrams per 40, top-construction share.
    print("\n3. DIVERSITY BY MONTH (blocks of 40 consecutive approved comments)")
    by_month = defaultdict(list)
    for i, d in enumerate(days):
        if d:
            by_month[d[:7]].append(i)
    print("month    n    distinct-openers/40  top-opener-share  pairwise-5gram-share")
    for m in sorted(by_month):
        idx = by_month[m]
        blocks = [idx[k:k + 40] for k in range(0, len(idx) - 39, 40)]
        if not blocks:
            continue
        dist, tops, pw = [], [], []
        for b in blocks:
            ops = [next(iter(opener_signature(texts[i])), "") for i in b]
            c = Counter(ops)
            dist.append(len(c))
            tops.append(c.most_common(1)[0][1] / len(b))
            pairs = hits = 0
            for x in range(len(b)):
                for y in range(x + 1, len(b)):
                    pairs += 1
                    hits += bool(grams[b[x]] & grams[b[y]])
            pw.append(hits / pairs)
        print(f"{m}  {len(idx):4}  {sum(dist) / len(dist):6.1f}             "
              f"{sum(tops) / len(tops):6.1%}           {sum(pw) / len(pw):6.1%}")

    # 4. what is copied: most frequent 5-grams shared with the near window, post era.
    print("\n4. MOST-REUSED 5-WORD SEQUENCES FROM THE NEAR WINDOW (post-P117, last 300)")
    shared = Counter()
    post_idx = [i for i in range(FAR_HI, len(rows)) if era(i) == "post"][-300:]
    for i in post_idx:
        near = set().union(*grams[i - NEAR:i])
        for g in grams[i] & near:
            shared[" ".join(g)] += 1
    for g, c in shared.most_common(25):
        print(f"  {c:3}  {g}")

    # 5. birthday check: in a window of W consecutive comments, how often does
    #    SOME shape repeat (>=2), observed vs the same comments shuffled? If the
    #    two match, a "repeated construction in this batch" is base-rate chance,
    #    not propagation, and banning it only moves the repeat elsewhere.
    import random
    rng = random.Random(7)
    print("\n5. ANY SHAPE/OPENER REPEATED IN W CONSECUTIVE COMMENTS, observed vs shuffled (post era, last 600)")
    post = [i for i in range(len(rows)) if era(i) == "post"][-600:]
    shp = [{f for f in feats[i] if f.startswith("shape:")} for i in post]
    opn = [{f for f in feats[i] if f.startswith("open:")} for i in post]
    def rep_rate(seq, w):
        hit = tot = 0
        for k in range(0, len(seq) - w + 1, w):
            c = Counter(f for s_ in seq[k:k + w] for f in s_)
            tot += 1
            hit += any(v >= 2 for v in c.values())
        return hit / max(tot, 1)
    for w in (5, 7, 10):
        for name, seq in (("shape", shp), ("opener", opn)):
            obs = rep_rate(seq, w)
            sims = []
            for _ in range(200):
                q = seq[:]
                rng.shuffle(q)
                sims.append(rep_rate(q, w))
            print(f"  W={w:2} {name:6} observed {obs:6.1%}  shuffled {sum(sims) / len(sims):6.1%}")
    prev_s = Counter(f for s_ in shp for f in s_)
    print("  shape prevalence (post, last 600): " + ", ".join(
        f"{k[6:]} {v / len(shp):.0%}" for k, v in prev_s.most_common(12)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
