# Builder completion summary template (Phase 4d)

Output in chat when Phase 4c finishes:

```markdown
# Builder complete: [IDENTIFIER]

**Work:** [title](link-or-plain) · **Type:** [Bug / Feature / Chore]
**Branch:** `feature/…` · **WORKTREE_ID:** `…`
**Repos (n):** [repo → what changed, one line each]
**Worktrees:** [repo → path]
**Plan:** [absolute path]
**Units delivered:** U1 … Un
**Commits:** [hash + subject per repo, including any 4c fix commit]
**PRs:** [repo → url, or "failed: …" (note `agent-built label not in repo` if absent)]
**Evidence:** [PR → recorded (assertion counts or stills) | Skipped or Blocked — <preflight line>, plus user command or install hint when applicable | nothing observable — <why>]

## Problem
[Bug: what was broken and why. Non-bug: what was missing / requested.]

## Fix
[What we changed and why it resolves the problem. 2–4 bullets max.]

## Verification
[Per criterion: its check, base result (`red`, `green on base (parity)`, or `skipped (<reason>)`), and green on HEAD (from the manifests). Then the 4b check commands and exit codes, plus any 4c re-check after a Step 5 fix, per repo. List any open `ENCODE` rules or `REVIEW` comment items recorded during 3d, or None.]
```

When the handoff included a triage verdict, append:

```markdown
## Triage (reference)
Proceed · Pickup: Yes · Complexity: [Low / Medium] · Repos (n): [same as above]
```
