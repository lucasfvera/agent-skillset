---
name: bmo-pr-brief
description: Rebuilds someone else's GitHub PR locally through the bmo-pr flow (checks, review, evidence, body, merge risk) as the PR you would have opened, plus what to raise with its author. Nothing is pushed.
disable-model-invocation: true
argument-hint: "<pr-url-or-number>"
---

# Pull request brief

Take another person's PR and build the **shadow PR**: the PR [`bmo-pr`](../bmo-pr/SKILL.md) would have opened if `bmo-builder` had written this exact diff. Every piece is produced fresh on a local checkout of the PR's head (checks run, code reviewed, behavior recorded, body written, merge risk scored), so the reviewer reads it as their own PR. The original PR's description, screenshots and checklist are claims to verify, never content to carry over.

Below the shadow PR, the brief adds **For the author**: what the reviewer raises on the original PR.

**Local only:** the worktree, the evidence folder and the brief stay on this machine. `gh` only reads: the shadow PR is never pushed, and nothing is posted to the original PR.

## 1. Check out the PR's head

1. **Resolve the PR:** accept a PR URL or a bare number (from a bare number, resolve `<owner>/<repo>` with `gh repo view --json nameWithOwner -q .nameWithOwner`; outside a repository, ask for the URL). `REPO_ROOT` is the local clone of `<owner>/<repo>`: the current git root when it matches, otherwise ask for its path.
2. **Read the PR:**

   ```bash
   gh pr view <n> -R <owner>/<repo> \
     --json number,url,title,body,author,baseRefName,headRefName,headRefOid,mergeCommit,state,isDraft,additions,deletions,changedFiles,commits,files,statusCheckRollup
   ```

   Fetch a linked GitHub issue when the body or commits reference one (skip stack references such as `depends on #`, `followed by #`, or `Part i of k`) via `gh issue view <id> -R <issue-owner>/<issue-repo> --json number,title,body,url` (defaulting `<issue-owner>/<issue-repo>` to `<owner>/<repo>` for bare `#<id>`) or `gh issue view <issue-url> --json number,title,body,url` without `-R` for full URLs, discarding any result whose `url` contains `/pull/`.
3. **Worktree:** follow **Setup** in [`../bmo-builder/references/worktrees.md`](../bmo-builder/references/worktrees.md) with `WORKTREE_ID` = `pr<n>-<hex>`, creating the worktree on the PR's head in place of a new branch:

   ```bash
   git -C "$REPO_ROOT" fetch origin "<baseRefName>"
   git -C "$REPO_ROOT" fetch origin "pull/<n>/head"
   git -C "$REPO_ROOT" worktree add --detach "$WORKTREE_PATH" FETCH_HEAD
   ```

   Then run its **Proof**. From here, `GIT_ROOT` = `WORKTREE_PATH` and `<base_ref>` = `origin/<baseRefName>`. When `state` is `MERGED` and `git -C "$WORKTREE_PATH" merge-base --is-ancestor HEAD "origin/<baseRefName>"`, fetch `mergeCommit.oid` (`git -C "$REPO_ROOT" fetch origin "<mergeCommit.oid>"`) and set `<base_ref>` = `<mergeCommit.oid>^1` (quote `^1` in zsh) so `<base_ref>...HEAD` stays non-empty.

**Done:** `WORKTREE_PATH` passes Proof with `HEAD` = `headRefOid`, and the PR metadata and any linked issue are read.

## 2. Run the bmo-pr flow in review mode

Run [`bmo-pr`](../bmo-pr/SKILL.md) Steps 1–5 in `WORKTREE_PATH`. Review mode turns every fix into a **finding** for step 3, and changes these points:

- **Step 1:** skip `bmo-pr` Step 1's ref fetch, `origin/<branch>` divergence check, and `gh pr list` (Step 1 above already checked out `headRefOid` detached, and fork or deleted branches won't exist on `origin`). The 400-LOC stop becomes the header's size flag. A claim in the original description that the diff doesn't back is a finding.
- **Step 2:** a red check is a finding. Run it on `<base_ref>` too, then check out `headRefOid` detached again (`git -C "$WORKTREE_PATH" checkout --detach "<headRefOid>"`): when the base fails the same way, it gets the one-line "fails on the base too" note per [`body-format.md`](../bmo-pr/references/body-format.md) instead.
- **Review (after Step 2):** on `<base_ref>...HEAD`, run two read-only subagents in parallel (inline fallback when no subagent tool exists): one following [`../bmo-block-reviewer/SKILL.md`](../bmo-block-reviewer/SKILL.md) (pass `bmo-no-comments runs in parallel` so it skips `[comment-keep-list]`), and [`../bmo-no-comments/SKILL.md`](../bmo-no-comments/SKILL.md) steps 1–2 (spawn the step 1 comment-hunter subagent, then run step 2 to check its report without applying). Their accepted `[issue]`, `[style]`, `DELETE`, `RESHAPE` and `ENCODE` verdicts are findings.
- **Step 3:** record evidence with [`bmo-record-evidence`](../bmo-record-evidence/SKILL.md), skipping [`attach-media.md`](../bmo-pr/attach-media.md) (never upload via `gh image` or `gh --attach`, and never skip media for a missing upload path): keep media local in `$OUT` and reference files by absolute path in the media section. An assertion that fails on the PR's side is a finding.
- **Step 4:** write the title and body from the diff and this run's evidence. Preserve stack lineage (`Part i of k`, `depends on`, `followed by`) from the original PR body, and expand bare `#<n>` PR/issue refs to full GitHub URLs (`https://github.com/<owner>/<repo>/pull/<n>` or `/issues/<n>`). If the original title fails the repo's title gate, record a finding.
- **Step 5:** run the `initial` merge-risk pass only. Its `### Pre-publish fixes` are findings, and its `**Merge risk: ...**` block goes into the body verbatim.

The worktree stays as fetched: review mode makes no edits and no commits.

**Done:** The shadow PR's title and body pass every `bmo-pr` Step 4 rule, with media from this run only and the verbatim merge-risk block; both review subagents returned; `HEAD` still equals `headRefOid` with a clean working tree; every finding is listed with its source.

## 3. Write the brief

Write `<owner>-<repo>-pr-<n>.md` to the host's artifact directory when it has one, otherwise to `/tmp`, in this order:

1. **Header:**
   - **Verdict:** `<Request changes | Comment | Approve>` · `<b> blocking · <c> to post · <f> follow-ups` · `Merge risk: <level>`. The verdict is the GitHub review you'd submit: **Request changes** with any Blocking finding, **Comment** with only comments to post or follow-ups, **Approve** with none. Each non-zero count links to its `###` heading (`#blocking`, `#comments-to-post`, `#follow-ups`).
   - **PR:** `[#<n> <original title>](<url>)` by `@<author>` · `<base> <- <head>` · `<Open | Draft | Merged | Closed>`
   - **Size:** `+<add> / -<del>` across `<changedFiles>` files (`<prod>` prod LOC, `<other>` test/generated LOC; `⚠️ > 400 prod LOC` when over)
   - **CI on GitHub:** `<passed>/<total> passing`, naming failing or pending checks (latest run per check name), or `None reported`
   - **Evidence:** `<videos> videos, <stills> stills` (or assertion counts when `--video off` ran server-only), or `None:` with the `Skipped`/`Blocked` line or `nothing observable`
   - **Worktree:** `WORKTREE_PATH`
2. **The shadow PR:** its title as a heading, then its body exactly as step 2 wrote it.
3. **`## For the author`**, after a horizontal rule. Every finding goes in exactly one group, and an empty group is left out:
   - **`### Blocking`:** red checks, `[issue]` findings, failed evidence assertions, and merge-risk `[code]` fixes. Each opens with a bold one-line title naming the problem, then one line on why it blocks (the impact and the evidence behind it, such as a probe or a red check). When it points at a line, its `path:line` and ready-to-paste comment follow and carry the detail.
   - **`### Comments to post`:** the other findings that point at a line (`[style]`, comment-hunter verdicts). Each is a ready-to-paste review comment under its `path:line`.
   - **`### Follow-ups`:** the rest the reviewer raises or checks, one line each: merge-risk `[body]` and `[evidence]` fixes, description claims the diff doesn't back, and an original title that fails the repo's title gate. A check that passed leaves nothing to raise.

   End every finding with its **source**: `checks`, `review`, `comment hunter`, `evidence` or `merge risk`. A finding several sources raised is listed once, naming each source.

   Write every ready-to-paste comment to the author in plain words: the problem, then the change you'd suggest.

   Give every ready-to-paste comment a **comment link**, worked out from the hunks of `git diff <base_ref>...HEAD`:
   - **In the diff** (the line sits inside a hunk): `https://github.com/<owner>/<repo>/pull/<n>/files#diff-<sha256>R<line>`, where `<sha256>` is the lowercase hex SHA-256 of the repo-relative path with no trailing newline (`printf '%s' "<path>" | shasum -a 256`; new path for renames, old path for deleted files), with `R<line>` for a line on the PR's head and `L<line>` for a deleted line on the base. GitHub's docs don't cover this anchor; it is how github.com builds its diff links.
   - **Outside the diff** (an untouched file, or a line outside every hunk): GitHub takes inline review comments only on diff lines, so the link is the PR's Conversation tab, `https://github.com/<owner>/<repo>/pull/<n>`, and the comment's first line is its `path:line`.

**Done:** The brief has the header, the full shadow PR, and every step 2 finding in exactly one **For the author** group with its source, each ready-to-paste comment with its comment link, and a verdict and counts that match the groups; the reply gives the brief's path, `WORKTREE_PATH`, and its cleanup command (`git -C "$REPO_ROOT" worktree remove "$WORKTREE_PATH"`), and asks the reviewer to confirm the first in-diff comment link lands on its line (when there is one).
