---
name: bmo-builder
description: Builds a feature or bug end to end: plan, isolated worktrees, per-unit deliver with block review, commit, green checks, then PRs.
disable-model-invocation: true
argument-hint: "[feature or bug]"
---

CRITICAL: Execute every phase below **in order**. Do not implement code before a written plan exists **and** Phase 2 isolation is proven. Do not skip block review or commit between units.

Start at planning. Do not run `bmo-triage` or stop because the work looks medium or high.

When invoking child skills, **read their `SKILL.md` first** from the sibling directory (`../<name>/SKILL.md`) and follow them, except where this builder **overrides** pacing (autopilot `continue` between units; see [Overrides](#overrides-to-child-skills)).

**Input:** `$ARGUMENTS` is the work to build: a feature or bug in the user's words, a spec, an existing `.plan.md` path, or a handoff from `bmo-issue-pipeline` (identifier, title, type, AC, repos, gaps). If missing, ask once for the work, then stop until provided. When this builder runs inside a subagent, the brief supplies the work and the environment (paths, branch names, gh setup, attribution); verification and evidence follow this builder's phases, even when the brief offers its own fallback.

---

## Phase 0 — Record run context

Derive and note:

- **SKILLS_DIR:** absolute path to the parent skills directory containing `bmo-builder` (resolved from this `SKILL.md` path; passed to subagents).
- **Identifier:** first issue reference in the input (`[A-Z]{2,10}-\d+` such as `DEV-3311`, or `owner/repo#\d+` / `#\d+` normalized to `gh-<n>` for branch/worktree slugs). Else a kebab slug from the title / first line (lowercase, non-alphanumerics to hyphens, ≤48 chars, trim on a hyphen).
- **Title:** from the handoff, or the first line / sentence of `$ARGUMENTS`.
- **Type:** from the handoff, or `Bug` if the user said bug/fix, `Chore` if they said chore, else `Feature`.
- **Link:** URL in the input if present, else none.
- **Work statement:** 1–2 sentences of what to build (from the input; do not invent scope).
- **Branch name:** (filled in Phase 2)
- **WORKTREE_ID:** (filled in Phase 2)
- **Worktrees:** `REPO_ROOT → WORKTREE_PATH` per affected repo (filled in Phase 2)
- **Plan file path:** (filled in Phase 1)
- **Repos (n):** from the plan (filled in Phase 1)
- **Current unit:** (filled in Phase 3 loop)
- **Run status:** `running` | `stopped` | `done`

**Done:** `SKILLS_DIR`, identifier, title, type, and work statement are recorded; status is `running`.

---

## Phase 1 — Plan (`bmo-step-planner`)

Phase 1 writes only the plan file and edits zero source files.

**Existing plan.** If `$ARGUMENTS` names a `.plan.md` that exists on disk, skip authoring, record that path, and parse its `U1`, `U2`, … units in order.

**Otherwise:**

1. Read and follow [`bmo-step-planner`](../bmo-step-planner/SKILL.md) using the work statement (title, AC, repos, gaps when the handoff has them).
2. Write the plan file per that skill (`U1`, `U2`, … mandatory when 2+ units).

### Gate — Plan must exist

- **Stop** if no plan file was written (or the named file is missing). Status `stopped`.
- **Record** the absolute path to the plan file.
- Parse the list of implementation units (`U1`, `U2`, …) in order from the plan.
- **Acceptance criteria check (required for 3a):** Verify every unit `U1..Uk` has a concrete **Acceptance criteria** line. When an existing `.plan.md` omits **Acceptance criteria** on any unit, backfill them in the plan's **Revision** section from the unit's scope and inputs before Phase 2.
- Record **Repos (n)** from the git roots named in the plan.
- **LOC gate (hard cap 400 production LOC per unit):** Check every unit's `Estimated production LOC` (excluding tests, lockfiles, snapshots, SVGs, and generated code). When any unit exceeds **400** production LOC, split the plan into stacked `U1..Uk` units before Phase 2. If the user explicitly asked for a single unit/PR and the estimate still exceeds 400 production LOC, **stop after Phase 1** (status `stopped`) and ask the user once to choose between splitting into stacked PRs or approving the oversized slice—even when `defaults: yes` is set.

If the plan has **Open questions (blocked)** with no `defaults: yes` from the user, **stop** and list blockers. Do not implement. Status `stopped`.

**Done:** Plan file exists on disk, every `U*` is listed in order with **Acceptance criteria** and ≤ 400 estimated production LOC (or explicit user approval for an oversized slice), repos count is recorded, and there are no unresolved blocked questions.

---

## Phase 2 — Worktrees (mandatory before deliver)

All implementation happens in **isolated worktrees**. Phase 3 does not start on a recorded path that is the user's main checkout.

**Affected repos** = union of git roots named in the plan (all units). One worktree per repo, **same branch name** in each.

### Branch name

Infer branch prefix in order:

1. Explicit branch name or prefix passed by the user.
2. Documented repo branch convention in `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, or `CONTRIBUTING.md`.
3. Default prefix `feature/`:
   - Issue identifier: `<prefix>[id-lowercase]-[slug-from-title]` (with `/` or `#` normalized to `-`), e.g. `feature/dev-3311-pending-deposit-repeated-3-times`.
   - Slug-only identifier: `<prefix>[slug]`.

If this session already has an isolated worktree for this identifier, reuse that **WORKTREE_PATH** (still run Proof). A branch checked out in `REPO_ROOT` is not a worktree; create a worktree for that branch instead.

### Setup

1. Pick one **WORKTREE_ID** for the run: `[compact-id]-$(openssl rand -hex 4)` where compact-id is the identifier with non-alphanumerics stripped (e.g. `dev3311-a1b2c3d4`).
2. For **each** affected `REPO_ROOT`, add a worktree under `~/.worktrees/$WORKTREE_ID/<repo-name>` (or `<REPO_ROOT>/.worktrees/$WORKTREE_ID` if `~/.worktrees` is not writable): `git -C "$REPO_ROOT" worktree add "$WORKTREE_PATH" -b "$BRANCH"` from `main` (or the repo's default / existing remote branch). Keep `REPO_ROOT` on its current checkout.
3. Run each repo's worktree bootstrap config or setup script once inside `WORKTREE_PATH` if present (e.g. `.worktrees.json`, `.cursor/worktrees.json`, `.gemini/worktrees.json`, or documented bootstrap command).
4. Record `REPO_ROOT → WORKTREE_PATH`.

Isolation is path-scoped: keep the workspace root unchanged, and target `WORKTREE_PATH` directly in every command and file operation.

### Isolation (holds through Phase 4)

For each affected repo, every file edit, shell working directory (`cwd`), `git add` / `commit` / `push`, and verification command targets that repo's `WORKTREE_PATH`. Reviewer `GIT_ROOT` is `WORKTREE_PATH`. Child skills (`bmo-step-deliver`, `bmo-commit`, `bmo-pr`) inherit this: their git root is the worktree, not `REPO_ROOT`.

### Proof (gate)

Run for **every** affected repo. Stop before Phase 3 (status `stopped`) if any check fails:

```bash
test "$(realpath "$WORKTREE_PATH")" != "$(realpath "$REPO_ROOT")"
test -d "$WORKTREE_PATH"
test "$(realpath "$(git -C "$WORKTREE_PATH" rev-parse --show-toplevel)")" = "$(realpath "$WORKTREE_PATH")"
git -C "$REPO_ROOT" worktree list --porcelain | grep -F "$(realpath "$WORKTREE_PATH")"
```

Then print the table:

```markdown
## Worktrees: [IDENTIFIER]

**Branch:** `feature/…` · **WORKTREE_ID:** `dev3311-…`

| Repo | Path |
|------|------|
| web | `~/.worktrees/…/web` |
| api | `~/.worktrees/…/api` |
```

Cleanup after merge: `git -C "$REPO_ROOT" worktree remove "$WORKTREE_PATH"`.

**Done:** Every Proof check passed; the worktrees table was printed. The workspace root may remain `REPO_ROOT`.

---

## Phase 3 — Per-unit delivery loop

Repeat for **each** unit `U1`, `U2`, … in plan order until all units are done.

**Stacked branches by default (when 2+ units touch a repo):**
- If a repo has only **1 unit** in the plan, keep it on `$BRANCH`.
- If a repo has **2+ units** in the plan (`U1 .. Uk`), give each unit its own stacked branch so each unit opens as a focused, self-contained PR (~100–200 production LOC target, 400 production LOC hard cap, with its tests included):
  - Before starting `U1` in that repo: `git -C "$WORKTREE_PATH" checkout -B "${BRANCH}-u1"` (from `main`/base).
  - Before starting `Un` (`n > 1`) in that repo: `git -C "$WORKTREE_PATH" checkout -b "${BRANCH}-u${n}"` on top of the committed tip of the previous unit's branch in that repo.

For the current unit `Un`:

### 3a — Checks first (`bmo-verifier`)

Spawn one fresh subagent with your host's subagent tool for each repo **in scope for `Un`** (run them **sequentially** when `Un` spans 2+ repos, labeling each manifest heading `#### Checks (bmo-verifier — <repo>)`, so subagents never race writing to `PLAN_PATH`), rendering [references/verifier-subagent.md](references/verifier-subagent.md) with `PLAN_PATH`, `UNIT_ID`, `GIT_ROOT` = that repo's `WORKTREE_PATH`, `SKILLS_DIR`, `OUT` (the `bmo-record-evidence` folder for the unit's branch), and `BASE_URL` when the app runs. The prompt carries only the plan and paths, never this run's reasoning about the implementation. Without a subagent tool, run [`bmo-verifier`](../bmo-verifier/SKILL.md) yourself before opening any code for `Un`.

- A criterion reported **not checkable**: rewrite it once in the plan's **Revision** block and spawn the verifier again for that criterion (**max 1 retry per criterion**; if still not checkable, stop with status `stopped` and ask the user to clarify it).
- A criterion reported **already true** (non-parity): move it to the unit's **Scope out** in the plan. Behavior-preserving refactor criteria remain in the manifest as **green on base (parity)** checks.
- A criterion in a repo with no test runner or a non-executable unit (docs/config only) without a shell/CLI check: recorded in the manifest as `no test runner / non-executable unit — skipped`.
- A unit appended by [4b](#4b--checks-gate-before-any-pr) skips this step. Its checks are the commands that were red.

**Done for 3a:** The plan has a **Checks** manifest for `Un` (for each repo in scope) in which every criterion has a check that ran red on the current commit, is recorded as **green on base (parity)**, is moved to **Scope out** as already true, or is explicitly marked `no test runner / non-executable unit — skipped`; and every locked file has its hash.

### 3b — Deliver one unit (`bmo-step-deliver`)

1. Read [`bmo-step-deliver`](../bmo-step-deliver/SKILL.md).
2. Implement **exactly `Un`** in each repo's **WORKTREE_PATH** from Phase 2 until every executable check in `Un`'s **Checks** manifest is **green**:
   - **Test / CLI commands:** command exits `0`.
   - **Recording scenarios (`$OUT/scenario.json`):** `node "$SKILLS_DIR/bmo-record-evidence/record.mjs" --scenario "$OUT/scenario.json" --side after --out "$OUT" --video off [--base-url "$BASE_URL"]` exits `0` **and** `$OUT/after.json` reports `aborted === null && passed === total && total > 0`.

   Locked files stay byte-identical (`git hash-object <path>` matches the manifest). When a check looks wrong, spawn a fresh subagent with [references/verifier-dispute.md](references/verifier-dispute.md) (**max 1 dispute per check**; pass `OUT` and `BASE_URL` for scenarios) and follow its ruling. A locked file changes only through a **rewrite** ruling. A **keep** ruling is final: if still blocked, the criterion is contradictory, or the host has no subagent tool to rule independently, stop (`stopped`) and report the conflict to the user. Add any extra narrow tests the implementation needs per that skill, in the same unit.
3. Produce **How to run** and the mandatory **`## Review digest`** (including **Decisions & backing docs**, **Failure modes & boundary risks**, and **Unverified gaps**) with blocks **Block A**, **Block B**, …

Do not wait for the user to type `continue` before the review sub-phase. This builder supplies autopilot `continue` (see [Overrides](#overrides-to-child-skills)).

**Done for 3b:** The review digest lists every changed file in some block; every executable check in `Un`'s manifest is green (test/CLI exit `0`; scenarios `--side after --video off` with `$OUT/after.json` reporting `aborted === null && passed === total && total > 0`) and every locked file's `git hash-object` matches the manifest; every digest path is under a recorded `WORKTREE_PATH`; `git -C "$REPO_ROOT" diff --name-only` and `git -C "$REPO_ROOT" diff --cached --name-only` show no implementation files.

### 3c — Deterministic pre-scan, parallel block review & diff simplification

1. **Deterministic `ast-grep` pre-scan (before spawning AI subagents):** For each affected repo worktree, run:
   ```bash
   python3 "$SKILLS_DIR/bmo-block-reviewer/checks/run-checks.py" --repo "$WORKTREE_PATH"
   ```
   - Exit `1` (`[issue]` hits) or `[style]` warnings: fix every `[issue]` and actionable `[style]` hit under `WORKTREE_PATH` (never editing locked verifier files directly — route any required fix on a locked file through [references/verifier-dispute.md](references/verifier-dispute.md) so its manifest hash updates via `rewrite`) and re-run until zero `[issue]` hits remain (`exit 0`). Record the `Checked rules:` list so subagents skip those rules.
   - Exit `2` (`ast-grep` unavailable): record `unavailable (prose fallback)` so subagents evaluate every prose rule as backup.

2. **Parallel block review (one subagent per block):** From the **Review digest**, identify each `### Block X — …` section (A, B, C, …).

For **each block**, spawn **one** read-only background subagent in parallel using your host's subagent tool:

- **Mode:** read-only (review only; no file edits)
- **Prompt:** render [references/block-reviewer-subagent.md](references/block-reviewer-subagent.md) with `SKILLS_DIR`, block name, block text, file paths, work id, `DETERMINISTIC_SCAN_SUMMARY` (the `Checked rules:` line from step 1, or `unavailable — evaluate all prose rules`, plus `bmo-no-comments runs in parallel (skip [comment-keep-list])`), and `GIT_ROOT` = that repo's `WORKTREE_PATH` (never `REPO_ROOT`).

Each subagent reads [`bmo-block-reviewer/SKILL.md`](../bmo-block-reviewer/SKILL.md), loads only the domain catalogs (`frontend`, `backend`, `database`, `testing`) matching the block's changed files, skips rule IDs already verified by `run-checks.py`, and inspects the **actual diff** in two passes (`[issue]` first, `[style]` second).

3. **Diff simplifier (`> 150` production LOC trigger):** Measure the unit's uncommitted production LOC via `git -C "$WORKTREE_PATH" diff --numstat` plus untracked production files (same exclusions as `3e`). When `> 150` production LOC, spawn **one** read-only subagent in parallel with step 2 using [references/diff-simplifier-subagent.md](references/diff-simplifier-subagent.md) (runs [`bmo-diff-simplifier`](../bmo-diff-simplifier/SKILL.md)). Skip when `≤ 150`.

4. **Comments ([`bmo-no-comments`](../bmo-no-comments/SKILL.md)):** spawn **one** read-only subagent in parallel with step 2. Its prompt is [`../bmo-no-comments/references/comment-hunter.md`](../bmo-no-comments/references/comment-hunter.md) verbatim, scoped to `Un`'s uncommitted diff **plus untracked new files** in `WORKTREE_PATH` (untouched lines and untouched legacy files stay out of scope).

**Await** all subagent results before continuing. (If the host has no subagent tool, run `bmo-block-reviewer`, `bmo-no-comments`, and, when triggered, `bmo-diff-simplifier` sequentially inline.)

**Done for 3c:** `run-checks.py` exited `0` (or explicit `unavailable` fallback recorded); every digest block has a reviewer verdict with `Catalog:` populated; `bmo-diff-simplifier` returned a cut plan or `lean` verdict whenever production LOC exceeded `150`; and the comment hunter returned a verdict for every comment `Un` adds (including untracked new files).

### 3d — Apply review fixes & feasible simplifications

1. Merge findings from all block reviewers, prioritizing `[issue]` findings before `[style]` findings.
2. **Comment verdicts:** check and apply the comment hunter's report per `bmo-no-comments` steps 2–3 (excluding locked verifier files from direct edits; route any required locked-file fix through [references/verifier-dispute.md](references/verifier-dispute.md)). Record any open `ENCODE` rules and `REVIEW` items in `Un`'s **Review digest** (`Unverified gaps`) and carry them into the `4d` summary.
3. **Feasibility-check simplifications (when `bmo-diff-simplifier` ran):** Verify each proposed cut against upstream/sibling source, typecheck/lint rules, and accessibility/visual constraints. Adopt `low`-fragility cuts; adopt `medium`-fragility cuts only when verified against repo tests/lint without private-internal coupling; reject `high`-fragility cuts with a one-line reason.
4. **Apply** every `[issue]` fix, actionable `[style]` fix, and accepted simplification in the orchestrator, same unit scope, only under `WORKTREE_PATH`, keeping locked verifier files byte-identical (route any required fix on a locked file through [references/verifier-dispute.md](references/verifier-dispute.md) so its manifest hash updates via `rewrite`). Keep fixes proportional—prefer local edits over adding new helper modules or fallback frameworks.
5. Re-run `Un`'s manifest checks (using `3b`'s green definition) and narrow tests when edits touched behavior or structure.

**Done for 3d:** Every `[issue]` and actionable `[style]` finding is fixed or deferred with a reason; every `bmo-diff-simplifier` cut is applied or rejected with a verified reason; every accepted comment verdict is applied and any open `ENCODE` rules or `REVIEW` items are recorded in `Un`'s Review digest (`Unverified gaps`); every locked verifier file's `git hash-object` still matches `Un`'s manifest; edits landed only under `WORKTREE_PATH`; verification re-ran when behavior or structure changed.

### 3e — Commit unit (`bmo-commit`)

1. Read [`bmo-commit`](../bmo-commit/SKILL.md).
2. Stage **only** files changed for **`Un`** in that repo's **WORKTREE_PATH** (`git -C "$WORKTREE_PATH" add <paths>` or shell `cwd` = `WORKTREE_PATH`). This builder **explicitly authorizes** staging for the completed unit.
3. **Pre-commit LOC gate (hard cap 400 production LOC):** Run `git -C "$WORKTREE_PATH" diff --cached --numstat` and sum added+deleted lines across production files (excluding `*.test.*`, `*.spec.*`, lockfiles, snapshots, `*.svg`, and generated files). If the total exceeds **400** production LOC without prior user approval for an oversized slice, unstage the uncoupled files into `Un+1` (commit `Un` at ≤ 400 production LOC, then deliver `Un+1` on `${BRANCH}-u<n+1>`) or **stop and ask the user** before committing.
4. Run `/bmo-commit` on that worktree's index. If the index is empty after staging, stop and report. Do not skip commit silently. Status `stopped`.

**Done for 3e:** Staged production LOC verified ≤ 400 (or explicitly user-approved); every locked verifier file's `git hash-object` matches `Un`'s manifest; each worktree in scope for `Un` has a new commit (hash from `git -C "$WORKTREE_PATH" log -1`); no commit was created in any `REPO_ROOT`. Or this run stopped because the index was empty.

### 3f — Advance

- Mark `Un` complete in run context.
- If more units remain → next iteration at **3a** for `Un+1`.
- If `Un` was the last unit → go to [Phase 4](#phase-4--done).

**Hard rule:** Never start `Un+1` in the same deliver sub-step as `Un` without completing **3c → 3d → 3e** for `Un` first.

---

## Phase 4 — Done

### 4a — Final quality check (deterministic scan + parallel domain fan-out)

After all units are committed, run a **domain-scoped final review** before any PR:

1. For **each affected repo** (`WORKTREE_PATH`), run `python3 "$SKILLS_DIR/bmo-block-reviewer/checks/run-checks.py" --repo "$WORKTREE_PATH" --base <base>` against the full branch diff. Fix any `[issue]` or actionable `[style]` hit before spawning domain subagents (record `unavailable` fallback on exit `2`).
2. Partition the full branch diff (`git -C "$WORKTREE_PATH" diff --name-only origin/main...HEAD` or the chosen base) into touched domains:
   - `frontend` (UI components, hooks, state, styles)
   - `backend` (handlers, routes, services, wire schemas/protos, generated clients)
   - `database` (SQL queries, repositories/stores, DB transactions, migrations)
   - `testing` (`*.test.*`, `*.spec.*`, test harnesses/fixtures — always include whenever production files changed, even with zero test files in the diff, passing changed production paths plus any test paths and explicitly loading `references/testing.md` so missing-coverage rules like `[test-new-branches-and-attributes]` still run)
   - `core` (shared utilities/configs not covered above, if any)
3. For **each non-empty domain** (including `testing` whenever production files changed) in that repo, spawn **one** parallel read-only subagent using [references/block-reviewer-subagent.md](references/block-reviewer-subagent.md) with block name `Final diff — <domain>`, `DETERMINISTIC_SCAN_SUMMARY`, and the changed file paths belonging to that domain.
4. Merge findings across all domain subagents (`[issue]` first, then `[style]`), fix every actionable finding **in that `WORKTREE_PATH`**, re-run the narrowest affected verification, and commit the final quality fixes in that worktree before moving on.

**Done for 4a:** Deterministic branch-diff scan exited `0` (or explicit fallback recorded); every touched domain (and `testing` whenever production files changed) in every affected repo has a final-diff verdict; all `[issue]` and actionable `[style]` findings are fixed and committed.

### 4b — Checks (gate before any PR)

Run this after 4a. [4c](#4c--pull-requests-bmo-pr--bmo-stack-prs) starts only when the done line below is met. No `git push` and no `gh pr create` in this step.

For **each** affected repo, in that `WORKTREE_PATH`:

1. Discover, record, and run the repository's `lint`, `typecheck`, and `test` **checks** per [`../hooks/pr-checks.md`](../hooks/pr-checks.md). A check is **green** when the command exits 0.

When every recorded check is green on the committed `HEAD` of every affected worktree, go to 4c.

When any check is red, the red set from this pass is the next implementation unit:

1. Append `Un+1` to the plan file, using the plan's existing unit headings. **Scope in** is every check that exited non-zero on this pass, including the command output. **Verification (narrowest)** is those same commands, in the worktree they failed in, each exiting 0.
2. Run [Phase 3](#phase-3--per-unit-delivery-loop) for that unit only: **3b → 3c → 3d → 3e**. Autopilot applies. Isolation still holds.
3. Re-run each command that was red this pass on the new `HEAD`. All exit 0 → run this step again from the top (full check set). Any of them still red with the same test name or error → status `stopped`. Report the command and output. Leave that failure without another unit, and leave the PR unopened. A new test name or error is the next pass.

**Done for 4b:** Every recorded check exited 0 on the committed `HEAD` of each affected `WORKTREE_PATH`. No PR exists yet for this run.

### 4c — Pull requests (`bmo-pr` / `bmo-stack-prs`)

After 4b is green:

1. Read [`bmo-pr`](../bmo-pr/SKILL.md) (and [`bmo-stack-prs`](../bmo-stack-prs/SKILL.md) when a repo has 2+ stacked unit branches).
2. **Per affected repo** (each `WORKTREE_PATH`):
   - **Single-unit repo (`1` unit):** Run `bmo-pr` on `$BRANCH` in `WORKTREE_PATH` (it owns evidence, draft, merge-risk + reviewed pre-publish fixes, push, and ready-for-review PR creation).
   - **Multi-unit repo (`2+` units — stacked by default):** If Phase 4a/4b added a fix commit on the tip that belongs to an earlier slice, rebase the stack with `git rebase --update-refs` (see [`bmo-git-stack-update-refs-push`](../bmo-git-stack-update-refs-push/SKILL.md)) first, then run `bmo-stack-prs` from the stack tip (`${BRANCH}-u<k>`) in `WORKTREE_PATH` (it owns per-slice evidence, drafts, merge-risk + reviewed pre-publish fixes, push, and bottom-up PR creation).
3. **Builder overrides on every PR:** Keep `GIT_ROOT` = `WORKTREE_PATH` (authorizing path-scoped `git add <exact-fix-paths>` + `bmo-commit` for any `bmo-pr` Step 5 `[code]` fix); feed real trade-offs from each unit's `## Review digest` into `## Decisions`; append `Refs [IDENTIFIER]` (or `Closes #<n>` on the final slice when appropriate) only when the identifier came from an issue tracker; **label `agent-built`** when the repo has that exact label (`gh label list --search agent-built`: `--label agent-built` on create, `--add-label agent-built` on update; otherwise open without the flag and record `agent-built label not in repo` on the 4d **PRs** line—leave label creation to maintainers).
4. **Checks manifests:** pass the plan path to `bmo-pr` / `bmo-stack-prs`. Its evidence step reruns the verifier's scenario, and `## Verification` is the criterion table from each unit's manifest.
5. Record each PR's URL and its evidence result per repo in run context.

If a Step 5 post-fix check, push, or `gh` fails for a repo, stop without pushing or opening that PR and report it in the 4d summary. Do not fail silently.

**Done for 4c:** Every affected repo has its PR URL(s) (single or stacked) or a recorded failure reason. Every PR has an evidence result from `bmo-pr` Step 3: recorded with assertion counts or stills, a `Skipped` or `Blocked` line naming the preflight line, or nothing observable with the reason. Every pushed `HEAD` is green on `pr-checks.md` (4b unchanged or re-verified in 4c after a Step 5 fix).

### 4d — Summary

Output:

```markdown
# Builder complete: [IDENTIFIER]

**Work:** [title](link-or-plain) · **Type:** [Bug / Feature / Chore]
**Branch:** `feature/…` · **WORKTREE_ID:** `…`
**Repos (n):** [repo → what changed, one line each]
**Worktrees:** [repo → path]
**Plan:** [absolute path]
**Units delivered:** U1 … Un
**Commits:** [hash + subject per repo, including any 4c fix commit]
**PRs:** [repo → url, or "failed: …"]
**Evidence:** [PR → recorded (assertion counts or stills) | Skipped or Blocked — <preflight line>, plus user command or install hint when applicable | nothing observable — <why>]

## Problem
[Bug: what was broken and why. Non-bug: what was missing / requested.]

## Fix
[What we changed and why it resolves the problem. 2–4 bullets max.]

## Verification
[Per criterion: its check, base result (red or parity), green on HEAD (from the manifests). Then the 4b check commands and exit codes, plus any 4c re-check after a Step 5 fix, per repo. List any open `ENCODE` rules or `REVIEW` comment items recorded during 3d, or None.]
```

If the handoff included a triage verdict, append:

```markdown
## Triage (reference)
Proceed · Pickup: Yes · Complexity: [Low / Medium] · Repos (n): [same as above]
```

Set run status to `done`.

**Done:** The summary is in chat; status is `done`.

---

## Overrides to child skills

| Child skill | Normal behavior | Under this builder |
|-------------|-----------------|---------------------|
| `bmo-step-deliver` | Pause after each unit; wait for user `continue` | **Autopilot:** after 3c–3e, immediately start next unit. No user message required. |
| `bmo-step-deliver` | Verify with the narrowest proof it picks | **Checks first:** `Un` is verified by the `bmo-verifier` checks from 3a, kept byte-identical, plus any narrow tests the implementation adds |
| `bmo-step-deliver` | Commit only on explicit user ask or `continue` | **Autopilot:** 3e commits each completed unit after review fixes |
| `bmo-commit` | Default: commit staged only; no `git add` | **Autopilot:** orchestrator may `git add` exact paths for the current unit (3e) or a `bmo-pr` Step 5 `[code]` fix before commit |
| `bmo-step-planner` | Planning only | Unchanged. Still no code in Phase 1. |
| `bmo-pr` / `bmo-stack-prs` | User invokes separately | **Autopilot:** Phase 4c runs `bmo-pr` (1 unit) or `bmo-stack-prs` (2+ units, default) per affected repo worktree after 4b is green—letting Step 5/§5 finish reviewed pre-publish fixes and checks before Step 6/§6 pushes and opens PRs |

Single-unit plans: still run **3a → 3e** once, then Phase 4.

Multi-repo plans: commit **per git root** per unit; never commit repo B because repo A was committed in the same unit unless both were in scope for `Un`.

---

## Failure handling

| Situation | Action |
|-----------|--------|
| Worktree setup fails for a required repo | Stop before Phase 3; report which repo failed |
| Unit plan or staged diff exceeds 400 production LOC | Split into stacked `U1..Uk` units; if single-PR was requested or splitting is blocked, stop and ask the user for explicit approval |
| Criterion remains `not checkable` after 1 rewrite retry in 3a | Stop (status `stopped`); report the criterion and verifier's reason to the user |
| Locked check still blocks after `keep` ruling, 1-dispute cap reached, contradictory criterion, or no subagent tool to rule | Stop (status `stopped`); report the check, criterion, and dispute outcome to the user |
| Verification fails after deliver or fixes | Fix within unit if small; otherwise stop with smallest next action |
| Subagent tool unavailable | Run `bmo-verifier` inline before opening code, and review blocks (`bmo-block-reviewer`, `bmo-no-comments`, `bmo-diff-simplifier`) **sequentially** inline. Do not skip review; stop on locked-check disputes (cannot rule independently). |
| Plan revision needed mid-flight | Update plan file **Revision** section per `bmo-step-deliver`, restate scope, then continue current or next unit |
| User interrupts with "stop" / "abort" | Halt; summarize done vs remaining units. Status `stopped` |
| Final quality check finds issues | Fix, verify, and commit before the 4b checks |
| A 4b check is red | Append one plan unit for the red set and run Phase 3 (3b–3e), then re-run 4b. Open the PR only after every recorded check exits 0 |
| The same check failure remains after that unit's commit | Stop. Status `stopped`. Report the command and output. Leave the PR unopened |
| Step 5 post-fix check is red in 4c | Stop without pushing or opening that repo's PR; report command and output in the 4d summary; other repos' PRs still proceed |
| PR push or `gh` fails | Report in the 4d summary; other repos' PRs still proceed |

---

## What this builder does **not** do

- Triage issues or refuse work by complexity (`/bmo-issue-pipeline`, `/bmo-triage`)
- Force-push to shared branches
- Replace human review for large or ambiguous work

---

## Quick invoke

```
/bmo-builder Fix duplicate pending-deposit notifications when the user retries
```
