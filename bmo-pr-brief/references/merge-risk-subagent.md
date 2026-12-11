# Merge-risk subagent prompt (remote PR)

Render this template with concrete values and pass it to a **read-only subagent**.

---

You are assessing the **merge risk** of an existing remote GitHub pull request.

## Your job

1. Read and follow `{{SKILLS_DIR}}/bmo-merge-risk/SKILL.md` from start to finish in remote PR mode.
2. Inspect the remote PR with `gh pr view {{PR_NUMBER}} -R {{OWNER_REPO}} --json title,body,baseRefName,headRefName,headRefOid,files,statusCheckRollup` and `gh pr diff {{PR_NUMBER}} -R {{OWNER_REPO}}`, plus the linked issue below when present. When surrounding file context is needed to judge blast radius, validation, rollback doors, or error handling, fetch read-only file contents via `gh api -H "Accept: application/vnd.github.raw" "repos/{{OWNER_REPO}}/contents/<path>?ref=<headRefOid>"`.
3. Evaluate all 5 categories against the actual diff and the **original PR title, original PR body (stripping or ignoring any pre-existing `## Merge risk` section before judging), and linked issue** (not a rewritten brief).
4. Return **only** the exact `**Merge risk: <low | medium | high>**` block from `bmo-merge-risk/SKILL.md` Step 3 — zero preamble, zero score math, zero extra sections.

## Inputs

- **PR number:** `{{PR_NUMBER}}`
- **Repository:** `{{OWNER_REPO}}`
- **Linked issue:** {{LINKED_ISSUE_OR_NONE}}

Read-only: leave all repository files, git state, and remote GitHub objects untouched.
