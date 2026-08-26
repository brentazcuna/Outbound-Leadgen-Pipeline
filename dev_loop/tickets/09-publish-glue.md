# 09 — Publish glue: push the branch, open the PR (§4, §8)

**Lane:** reversible in code, but it performs OUTWARD actions (push, open PR) —
so, like the merge adapter, it is dry-run by default and never acts unless
`live=True`.

**What it closes:** the build seam leaves the worker's commits on a local branch;
the merge adapter acts on a PR. `Publisher.publish(ticket, plan, branch)` bridges
them — pushes the branch and opens the PR — so a human (attended) or the merge
adapter (semi/hands-off) has something to act on.

**Blocked by:** #04 (`Ticket`), #05 (`Journal`), #07 (`WorkPlan`). All merged.

**Status:** ready-for-agent

- [ ] **Dry-run default:** `live=False` records the push + PR-open intents and
      performs neither; a dry-run cycle can still do real local work while nothing
      leaves the machine.
- [ ] **Push-before-PR:** live pushes first and opens the PR only on a successful
      push — a PR is never opened for a branch the remote does not have.
- [ ] **Honest PR:** `pr_content` names the ticket, states the `verify` command,
      and says the loop opened it and that green alone is not a merge.
- [ ] **Journalled (§8):** every push/PR intent and outcome goes to the operator
      journal, tagged LIVE/DRY-RUN, so the digest shows what was published.
- [ ] **Injected runner:** no real `git push`/`gh` in tests. The dry-run guard and
      the push-before-PR guard are mutation-verified; failure paths (push fails,
      PR-create fails) are covered.
