---
name: bmo-stack-prs
description: Infers stacked branch order from git history, pushes out-of-sync stack heads, and creates missing stacked GitHub PRs.
disable-model-invocation: true
---

# Stack PRs

## When to use

Apply this skill when opening **multiple PRs** where each PR targets the **previous branch** (or `main` for the first), and the order must match **real git history**, not branch-name sorting.

## Preconditions

- `gh` installed and authenticated (`gh auth status`).
- Remote is `origin` unless the user specifies otherwise.
- Default integration branch is usually `main`; use the repo default if different.

## Minimum input and automation

**The user should not have to list which branches to push or which PRs to create.** Derive everything from git + GitHub as follows.

**Required input (at most):**

1. **Stack tip** — The newest branch in the stack (contains all work to ship). If the user does not name one, use the **current branch** (`git branch --show-current`).
2. **Default base name** for GitHub (e.g. `main`) — Infer from `gh repo view --json defaultBranchRef` when not specified.

**Optional inputs:** an explicit ordered branch list (§1 — use only when the user provides it; do not reorder by name) and an optional plan file path (e.g. passed by `bmo-builder`) for per-slice **Checks** manifests (§5).

**Automatic outputs (do not ask the user to enumerate these):**

| Output | Rule |
|--------|------|
| **Ordered stack branches** | From §1 discovery along `ROOT..TIP`, or the explicit list. |
| **Planned PR slices** | Consecutive pairs `(base_i, head_i)` from default branch through the tip. |
| **Branches to push** | Computed **after §5** (so §5 fix commits are included): every stack head (`head_i`) where `origin/<name>` does not exist **or** `git rev-parse <name> != git rev-parse origin/<name>`. This keeps the remote chain consistent for downstream PRs without the user naming branches. |
| **PRs to create** | Only **gaps** from §3 (no open PR for `head_i`, or open PR with wrong base—see confirmation). |

Then execute §2 → §3 → §4 (checks) → §5 (draft, merge risk, and pre-publish fixes for gap heads) → §6 (recompute push-set, push, and `gh pr create` bottom-up).

**When to confirm with the user (stop automation until resolved):**

- **Ancestry check (§2) fails** — non-stackable history; do not push or create until fixed or the user overrides with a corrected explicit list.
- **Not a single line** from `ROOT` to `TIP` (merges, multiple parents) — ask how to slice or which first-parent line to use.
- **Open PR base mismatch (§3)** for a `head_i` — report PR number and bases; suggest `gh pr edit`; do not create a second PR without user direction.
- **Diverged branch** (local and `origin/<name>` both have unique commits, not fast-forward) — do not `--force` push; ask how to reconcile.
- **Ambiguous tip** — e.g. current branch not on the intended line, or discovery includes branches the user did not expect: show the **computed ordered list** and one-line rationale (tips on `ROOT..TIP`); ask only if something is off or unusually broad.

**When not to ask:** If §2 passes and §3 is only satisfied rows + plain gaps with no diverged remotes, **proceed** through §4–§6 for gaps and report what happened.

## 1. Define the stack (history-first)

**Inputs:** stack **tip** branch (newest work; default **current branch**), default base name for GitHub (e.g. `main`), optional explicit ordered list of branch names.

**If the user gave an explicit list:** validate it in step 2. Do not reorder by name.

**If discovering branches:**

1. `git fetch origin` (or the relevant remote).
2. Let `ROOT` = remote default tip, e.g. `origin/main` (resolve with `gh repo view --json defaultBranchRef` if unsure).
3. Let `TIP` = the stack tip branch.
4. List commits on the path: `git log --reverse --oneline "$ROOT..$TIP"` (must be a **single line** of history for a simple stack; if not, stop and ask how to handle merges).
5. Map **local** branch tips to commits on that line (`git rev-parse branch` for each candidate). Include only branches whose tip SHA appears on that path.
6. Sort those branches **chronologically** along `ROOT..TIP` (order of first appearance of each tip commit in the reversed log, or equivalently increasing ancestry depth from `ROOT`).

**Include** intermediate branches (e.g. `chore/*`, `refactor/*`) if their tips sit on the path—**do not** skip from `feat/n` to `tip` if named branches exist between them.

## 2. Verify ancestry (required)

For each consecutive pair `(base_ref, head_ref)`:

- PR1: `base_ref = main` (GitHub base name), `head_ref` = first branch. For **local** checks use `origin/main` if local `main` may diverge: `git merge-base --is-ancestor origin/main "$head_ref"`.
- PRi (i>1): `base_ref` = previous **head** branch name, `head_ref` = current branch.

Run:

```bash
git merge-base --is-ancestor "$base_ref" "$head_ref"
```

for each pair using the **local ref** that matches what will be pushed (e.g. use `origin/main` only when comparing into `main` for correctness). If any check fails, **stop** and report which pair breaks; do not open PRs until the stack is fixed.

**Common mistake:** assuming lexical order of branch names equals stack order. **History** decides (e.g. a `chore/*` or `refactor/*` branch may be the base for a later `feat/*` if the feat tip is a descendant of that tip).

## 3. Compare plan to GitHub (incremental / existing stack)

Before pushing or creating anything, **reconcile** the ordered stack from §1 with **open** PRs in this repo.

**Expected stacked PR:** For each slice `i`, you have an expected pair `(base_i, head_i)` where `base_1` is the default branch name (e.g. `main`) and `head_i` is branch `i` on the stack; for `i>1`, `base_i` is the **previous stack branch name** (same string you will pass to `gh pr create --base`).

**Fetch GitHub state** (after `git fetch origin`):

```bash
gh pr list --state open --limit 200 --json number,url,baseRefName,headRefName
```

(Adjust `--limit` if the repo has many open PRs; filter client-side by `headRefName` in the planned stack.)

**For each planned `(base_i, head_i)`:**

| Condition | Action |
|-----------|--------|
| Open PR exists with `headRefName == head_i` **and** `baseRefName == base_i` | **Satisfied.** Do not create a duplicate. Optionally mention PR number/URL in the summary. |
| Open PR exists for `head_i` but `baseRefName != base_i` | **Mismatch.** Stop creating for that head; report the conflict (wrong base vs stacked expectation). Suggest fixing with `gh pr edit <n> --base <base_i>` after user confirms, or ask how to proceed—do not open a second PR for the same head. |
| No open PR for `head_i` | **Gap.** This slice needs checks (§4), draft/evidence/merge-risk (§5), then push + `gh pr create` (§6). |

**Merged-only or absent:** If there is **no open** PR for `head_i`, treat the slice as **missing** and create it (unless the user said “do not recreate closed PRs”). Do not assume an old merged PR means the branch is “done” for a new stacking run—only **open** PRs satisfy the stack for automation.

**Summary for the user:** List (a) slices already satisfied on GitHub, (b) slices with base mismatch, (c) branches that still need **push**, (d) slices that need **PR create**. This is the answer to “what already exists vs what we need to do.”

## 4. Verify pre-PR checks

Ensure the repository's `lint`, `typecheck`, and `test` checks are green on the committed stack tip (`TIP`) per [`../hooks/pr-checks.md`](../hooks/pr-checks.md) (skip re-running only if `bmo-builder` Phase 4b just passed on this exact `HEAD`). Defer pushing to §6 until §5 merge-risk fixes settle.

## 5. Draft, assess merge risk, and resolve pre-publish fixes

Follow [`bmo-pr/SKILL.md`](../bmo-pr/SKILL.md) (`## 1` LOC cap, `## 3`, `## 4`, and `## 5`) as the single source of truth for every gap slice, with these stack-specific rules:

1. **Slice diff range & stack line:** Scope each slice strictly to `<base_i>...<head_i>`, using `origin/<default>` for slice 1 and local `<head_{i-1}>` for `i > 1` (parent slices may still be unpushed). Place `Part i of k — depends on #<prev>.` (or `Part 1 of k.`) below the what/why opening; after creating a child PR, append `Followed by #<child>.` to the parent body when useful.
2. **Checks manifests & `$OUT` handoff (when a plan path is provided):** Map each gap slice `<head_i>` to its corresponding plan unit `Ui` (via `-u<i>` suffix or unit scope), read `Ui`'s **Checks** manifest (applying any **Revision** overrides), and pass the plan path, `Ui`, and slice-specific `$OUT` (`${BMO_EVIDENCE_DIR:-$HOME/bmo-evidence}/<repo>/<head_i-slug>`) into `bmo-pr` Steps 2–4 so each slice verifies its own manifest checks and scenario on `<head_i>` and renders its own Verification criterion table per [`../bmo-pr/references/body-format.md`](../bmo-pr/references/body-format.md).
3. **Initial merge risk (parallel):** Spawn one read-only subagent per gap slice in parallel using [`../bmo-pr/references/merge-risk-subagent.md`](../bmo-pr/references/merge-risk-subagent.md) (`Pass: initial`) against `<base_i>...<head_i>`.
4. **Pre-publish fixes (max 1 pass per `bmo-pr` Step 5):**
   - `[body]` and `[evidence]` fixes apply to any gap slice.
   - Apply `[code]` fixes **bottom-up** only on gap slices with no already-pushed downstream branch (`origin/<head_j>` absent for all `j > i`): `git checkout <head_i>`, run the `bmo-pr` Step 5 `[code]` reviewed-fix gate (`run-checks.py --staged` + 1 `bmo-block-reviewer` subagent + `bmo-commit`) in-place on `<head_i>`, then `git checkout <TIP> && git rebase --update-refs <head_i>` (on rebase conflict, run `git rebase --abort`, stop, and ask the user). Leave `[code]` findings on slices with pushed downstream branches in the report (or stop and ask before rewriting remote history via [`bmo-git-stack-update-refs-push`](../bmo-git-stack-update-refs-push/SKILL.md)).
5. **Post-fix verification & final merge risk:** After any `[code]` fix, stay on `<TIP>`, re-run full [`../hooks/pr-checks.md`](../hooks/pr-checks.md) ignoring any prior `4b` skip (stop without pushing/publishing if red), re-run any remaining executable manifest checks and `bmo-pr` Step 3 on slices with changed behavior, and refresh affected drafts. Then run `Pass: final` **only** on gap slices whose code diff (`<base_i>...<head_i>`) changed (from a `[code]` fix or a rebase onto a fixed parent slice); slices with only `[body]` or `[evidence]` edits keep their initial `**Merge risk: ...**` block verbatim (stripping `### Pre-publish fixes`).

**Done:** Every gap slice has a temporary body file with its stack line, any required evidence (and its Verification criterion table when a plan manifest exists), and its verbatim `**Merge risk: ...**` block (`Pass: final` when its code diff changed, else `Pass: initial`; zero `### Pre-publish fixes` text); `<TIP>` is checked out and green on `pr-checks.md`.

## 6. Push branches and create PRs (gaps only)

1. **Recompute and push the push-set (after §5):** Recompute every stack `head_i` whose local SHA differs from `origin/<head_i>` or lacks a remote branch (do **not** wait for the user to name these branches), and push each fast-forward ref:

   ```bash
   git push -u origin "<branch>"
   ```

   If any branch is not fast-forward (diverged), stop and follow **When to confirm**. Do **not** use `--force` unless the user explicitly requests it.

   **Incremental example:** Stack is `main <- feat-1 <- feat-2 <- feat-3`. Open PRs already exist for `feat-1` and `feat-2` with matching bases. **Create:** only `feat-3` (gap). **Push:** any of `feat-1`, `feat-2`, `feat-3` whose local SHA differs from `origin/<name>` after §5 (e.g. new work on `feat-3` only → push just `feat-3`).

2. **Create PRs bottom-up (gaps only):** In bottom-up stack order (so parent PR numbers exist before child bodies reference them), run **`gh pr create` only for slices marked as gaps** in §3, ready for review by default (pass `--draft` only when requested):

   ```bash
   gh pr create --base <base> --head <head> --title "<Title>" --body-file <file> --assignee @me
   ```

   - PR1: `--base main` (or repo default).
   - Later PRs: `--base` = previous branch name **as it exists on the remote**.

**Assignee:** Use the user’s GitHub login (e.g. from `gh auth status`) unless they specify another.

**Do not** create a new PR for a `head` that already has an open PR with the **matching** `base` (§3).

## 7. After creation

Tell the user the **merge order** (PR1 → `main`, then PR2, …), which PRs were **already present**, which were **created**, and that each merge or rebase may require updating downstream PR bases if GitHub does not auto-retarget.

## Reference

For a worked ordering table, incremental example, and command snippets, see [reference.md](reference.md).
