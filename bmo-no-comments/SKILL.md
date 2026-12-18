---
name: bmo-no-comments
description: Deletes the comments a diff adds unless they fit a short keep-list, reshapes code that needs explaining, and encodes rule comments as types or tests.
disable-model-invocation: true
argument-hint: "[files, diff, or base ref]"
metadata:
  credits:
    - skill: no-comments
      author: poteto (pstack)
      url: "https://github.com/backnotprop/pstack/blob/main/skills/no-comments/SKILL.md"
---

# No comments

Code explains itself through names, types, and tests. A comment earns its place only when it carries something the code can't: an outside constraint, a public contract, a license, or a link. Everything else is deleted, and code that needed the comment is reshaped until it doesn't.

A fresh-context subagent, the **comment hunter**, judges the comments. Its fresh perspective is the point: the agent that wrote a comment believes it.

**Scope:** the comment lines added or changed in the caller's files or diff, including untracked new files in the working tree. Without an explicit scope, inspect the working-tree diff against the base branch (default `main`) plus untracked new files. Untouched lines and untouched legacy files stay out of scope, so a PR never grows into a cleanup of old code.

## Steps

1. **Pre-filter & hunt.** Run a deterministic **0-comment diff pre-filter** before spawning a subagent: strip the leading `+` from every added (`+`) line in the scoped diff (excluding `+++ ` file headers) and check those lines **plus** every line of any untracked new files in scope for comment syntax (`//`, `/*`, `*/`, `#`, `<!--`, `-->`, `"""`, `'''`, or `^\s*\*`; plus `--` **only** in `--`-comment files: `.sql`, `.lua`, `.hs`, `.elm`, `.ada`, so CSS custom properties like `--color-*` and BEM modifiers like `.card--active` in CSS/SCSS/TS/JS/HTML stay skipped), **and** treat any diff hunk whose context lines contain block-comment delimiters (`/*`, `*/`, `<!--`, `-->`, `"""`, `'''`) as a match.
   - **Zero matches (and pre-filter succeeded):** Record `No in-scope comments. Counts: 0`, skip spawning the subagent, and skip steps 2–3.
   - **Any match (or pre-filter inconclusive):** Spawn one read-only subagent with your host's subagent tool. Its prompt is [`references/comment-hunter.md`](references/comment-hunter.md) verbatim, then the scope (git root, base ref, and file list). Without a subagent tool, run that prompt yourself as a separate pass over the diff.

   **Done:** Either the pre-filter confirmed zero comment-syntax lines across all added diff lines and untracked new files in scope, or the comment hunter returned a verdict line for every in-scope comment.

2. **Check the report.** Validate every verdict before applying it:
   - Comment outside scope → **drop** (leave untouched).
   - `DELETE`, `RESHAPE`, or `ENCODE` targeting a valid keep-list comment → **reclassify as `KEEP <entry>`**.
   - `RESHAPE` or `ENCODE` naming a symbol outside the diff → **re-target** to the in-diff symbol when one exists; otherwise reclassify `RESHAPE` as `DELETE` (if the comment only narrates) or `KEEP`/`REVIEW`, and reclassify `ENCODE` as an open rule (leave the comment per step 3).
   - `KEEP` on keep-list entry 2 resting on `IMPORTANT` or `do not remove` alone → trace the named symbol yourself; if the claim doesn't hold, reclassify as `DELETE` (or `REVIEW` if unverifiable).

   **Done:** Every verdict is accepted, reclassified, or dropped with a one-line reason.

3. **Apply.**
   - DELETE: remove the comment.
   - RESHAPE: remove the comment and make the smallest rename, extraction, type, or constant change in scope that makes the behavior obvious.
   - ENCODE: add the guard the report named (a shared constant, a type, a test, or a lint rule), then remove the comment. When the guard is out of scope or bigger than the change itself, keep the comment (linking an existing issue per keep-list entry 4 when one exists—never invent a placeholder issue link) and list the rule as open in the report.
   - REVIEW and KEEP: leave the comment.

   Re-run the narrowest verification when a RESHAPE or ENCODE changed code.

   **Locked verifier test files (`bmo-builder`):** `DELETE` (removing narrating comments) and strictly non-behavioral `RESHAPE`/`ENCODE` edits (never `$OUT/scenario.json`: pure formatting/lint/import/type-only nits, pure symbol renames/constant extraction, pure `it(...)` / `describe(...)` / test-function title renames such as `[test-names-describe-behavior]` changing only the title with zero changes to modifiers, test body, setup, fixtures, queries, or assertions, or adding *new* test cases without altering, skipping, or relaxing any existing test body, assertion, query/matcher, expected value, input, setup/fixture, or mock/fake contract) apply directly—compare against pre-edit content (tool edit diff or pre-edit copy when untracked in `3c`/`3d`; `git -C "$WORKTREE_PATH" diff -- <path>` when tracked in `4a`) to confirm every existing test body, assertion, query/matcher, fixture, and mock contract stayed intact, verify the locked test file exits `0` with all existing cases executed, refresh `git hash-object <path>` in `Un`'s manifest, and log `non-behavioral hash refresh: <reason>` in `Un`'s manifest. Route any `RESHAPE` or `ENCODE` that alters, relaxes, skips, or deletes an existing test body, assertion, query/matcher, expected value, input, setup/fixture, mock/fake contract, or test case (and any doubtful case) through `bmo-builder`'s [`verifier-dispute.md`](../bmo-builder/references/verifier-dispute.md) subagent.

   **Done:** Every accepted DELETE, RESHAPE, and encoded ENCODE comment is gone from the diff; every out-of-scope ENCODE comment is kept and listed as an open rule; verification re-ran after any code change; any edited locked test file still passes and has a refreshed manifest hash.

4. **Report.** Counts per verdict, each RESHAPE and ENCODE with its in-diff symbol, open rules, and REVIEW comments with the rule each claims.

   **Done:** Report lists counts per verdict, every applied RESHAPE and ENCODE with its in-diff symbol, all open ENCODE rules, and all REVIEW comments with their claimed rules.
