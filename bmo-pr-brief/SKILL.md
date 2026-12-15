---
name: bmo-pr-brief
description: Generates a read-only local review brief for a GitHub PR by rewriting it from the diff with an independent merge-risk assessment.
disable-model-invocation: true
argument-hint: "<pr-url-or-number>"
---

# Pull request brief

Produce a local reviewer briefing for an existing GitHub pull request by rewriting what the diff actually does in [`bmo-pr`](../bmo-pr/SKILL.md) format alongside an independent [`bmo-merge-risk`](../bmo-merge-risk/SKILL.md) assessment.

**Read-only boundary:** Inspect the PR via `gh` and write only the local brief file outside any git repository; never modify repository files, alter git state, or edit/comment on the remote GitHub PR.

## 1. Fetch the remote PR and verify claims

1. **Resolve `<owner>/<repo>` and `<n>`:** Accept a PR URL (`https://github.com/<owner>/<repo>/pull/<n>`) or a bare PR number. From a URL, extract `<owner>/<repo>` and `<n>` directly; from a bare number, resolve `<owner>/<repo>` via `gh repo view --json nameWithOwner -q .nameWithOwner` (if outside a git repository, ask for the full PR URL and stop). If no PR reference is supplied or `gh` is unavailable/unauthenticated, stop and report what is needed.
2. **Fetch PR metadata, commits, CI rollup, and diff:**

   ```bash
   gh pr view <n> -R <owner>/<repo> \
     --json number,url,title,body,author,baseRefName,headRefName,headRefOid,state,isDraft,additions,deletions,changedFiles,commits,files,statusCheckRollup
   gh pr diff <n> -R <owner>/<repo>
   ```

3. **Fetch linked issue (best-effort):** When the PR body or commits reference a GitHub issue — excluding stacked PR references (`depends on #`, `followed by #`, `Part i of k`) — inspect it via `gh issue view <id> -R <issue-owner>/<issue-repo> --json number,title,body,url` (defaulting `<issue-owner>/<issue-repo>` to `<owner>/<repo>` for `#<id>`) or `gh issue view <issue-url> --json number,title,body,url` without `-R` for full issue URLs. Discard any `gh issue view` response whose `url` contains `/pull/`, and skip cleanly on non-GitHub trackers or inaccessible repositories.
4. **Compute slice size:** Split changed lines from `files` into **production LOC** vs. **test/generated LOC** (excluding tests, lockfiles, snapshots, SVGs, and generated code from production LOC). Flag the PR when production LOC exceeds **400**.
5. **Verify author claims against the diff:** Read commit messages and the full diff, verifying every claim in the author's original PR description against the actual code changes (including deleted lines). Record any factual mismatches, undocumented side changes, missing motivation, or unverified claims.

**Done:** PR metadata, commits, CI check rollup, full diff, and any accessible linked issue are read; production LOC vs. test/generated LOC is computed (flagged if > 400 prod LOC); every claim in the original PR description is verified against the actual diff.

---

## 2. Run independent merge-risk subagent

1. Spawn **one read-only subagent** using [`references/merge-risk-subagent.md`](references/merge-risk-subagent.md), supplying `SKILLS_DIR`, `<n>`, `<owner>/<repo>`, and the linked issue (summary/URL or `None`).
2. **Inline fallback:** If subagent dispatch is unavailable, read and follow [`../bmo-merge-risk/SKILL.md`](../bmo-merge-risk/SKILL.md) standalone in remote PR mode on `<n> -R <owner>/<repo>` with the linked issue.
3. Assess the remote diff against the **original PR title, original PR body (stripping or ignoring any pre-existing `## Merge risk` section before judging), and linked issue** — not the rewritten brief — with **no fix pass**.

**Done:** One verbatim `**Merge risk: <low | medium | high>**` block assessed against the original PR description and linked issue is returned, with zero pre-publish fix sections and zero mutations.

---

## 3. Write the local review brief

1. Read [`../bmo-pr/references/body-format.md`](../bmo-pr/references/body-format.md) as the single source of truth for layout, section structure, optional sketch rules, and pruning rules. Pick the layout from the PR's base branch on GitHub, since the brief often runs outside the repository:

   ```bash
   gh api "repos/<owner>/<repo>/git/trees/<base>?recursive=1" -q '.tree[].path' \
     | grep -iE '^(\.github/|docs/)?pull_request_template(\.(md|txt))?$|^(\.github/|docs/)?pull_request_template/[^/]+\.(md|txt)$'
   gh api "repos/<owner>/<repo>/contents/<path>?ref=<base>" -q .content | base64 -d
   ```

   A match means the Repository template layout, framed by that file; no match means the Default template.
2. **Compact metadata header:** Open the file above the rewritten body with:
   - **PR:** `[#<n> <Original title>](<url>)` by `@<author>`
   - **Branches & state:** `<base> <- <head>` · `<Open | Draft | Merged | Closed>`
   - **Size:** `+<add> / -<del>` across `<changedFiles>` files (`<prod>` prod LOC, `<other>` test/generated LOC; append `⚠️ > 400 prod LOC` when exceeded)
   - **CI checks:** deduplicate `statusCheckRollup` by check name (latest run per check, matching `gh pr checks`); format as `<passed>/<total> passing` with no parenthetical when all pass, append `(<failing or pending check names>)` only when non-empty, or write `None reported` when empty
3. **Rewrite strictly from the actual diff:** Ground every section of `body-format.md` in what Step 1 verified in the code rather than repeating unverified author claims:
   - **Opening (what & why):** State the observed behavior change and the motivation from the PR or linked issue; state explicitly when both omit motivation. When the original description and the diff disagree, name the gap in one more opening sentence.
   - **Stack lineage & links:** Carry any stack lineage (`Part i of k`, `depends on`, `followed by`) from the original PR body, and expand shorthand `#<n>` PR or issue references to full GitHub URLs (`https://github.com/<owner>/<repo>/pull/<n>` or `/issues/<n>`).
   - **`More details`:** Include `## Decisions` only for choices visible in the diff or documented in the PR/issue, and write `## Verification` from actual tests added or changed plus the CI check rollup per `body-format.md` (noting verification gaps).
   - **Checklist (Repository template):** Carry the original PR's ticked boxes, unticking any the diff contradicts.
   - **Screenshots & recordings:** Carry existing screenshots or recordings from the original PR body verbatim into the media section per `body-format.md`; omit it when none exist.
   - **Merge risk:** Embed Step 2's `**Merge risk: ...**` block verbatim under top-level `## Merge risk`.
4. **Output path:** Write the brief outside any git repository — to the host's artifact directory when available, otherwise `/tmp/pr-<n>-brief.md` — and return the file path/link.

**Done:** Local brief is written outside any git repository (host artifact directory or `/tmp/pr-<n>-brief.md`), opens with the compact metadata header, rewrites the body from the actual diff per `body-format.md` (shorter than the diff, zero raw command dumps, only the layout's headings, existing PR visuals in the media section or omitted when absent), embeds Step 2's verbatim `**Merge risk: ...**` block, leaves repository/git/GitHub state untouched, and returns the artifact path.
