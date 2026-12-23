---
name: bmo-builder
description: Builds a feature or bug end to end: plan, isolated worktrees, checks-first verification, per-unit delivery with block review and comment pass, commit, green checks, then PRs.
disable-model-invocation: true
argument-hint: "[feature or bug]"
---

Execute every phase below **in order**, starting directly at Phase 1 planning regardless of complexity. Never write implementation code before a plan exists **and** Phase 2 isolation is proven, and complete review and commit on each unit before starting the next.

**Child skills & autopilot overrides:** Before running any sibling skill, read `../<name>/SKILL.md`. This builder supplies autopilot overrides:
- `bmo-step-deliver`: runs without pausing for user `continue`, verifies against `3a`'s locked checks plus any narrow tests it adds, and commits in `3e`.
- `bmo-commit`: receives builder-authorized path-scoped `git add` for `Un` (`3e`) or a `bmo-pr` Step 5 `[code]` fix.
- `bmo-pr` / `bmo-stack-prs`: run automatically in `4c` after `4b` is green.
- Single-unit plans still run `3a → 3e` once before Phase 4; multi-repo plans commit per git root only for repos in scope for `Un`.

**No-subagent fallback:** When the host has no subagent tool, run `bmo-verifier` inline before opening code for `Un`, run `3c` (`bmo-block-reviewer`, `bmo-no-comments`, and triggered `bmo-diff-simplifier`) and `4a` final review (`Final diff — cross-unit & contracts`, plus `Final diff — security` on security-sensitive diffs, when not skipped) sequentially inline, and stop on behavioral locked-check disputes and skip post-green pruning of locked checks (cannot rule independently).

**Interrupts & mid-flight revisions:** If the user sends "stop" or "abort", halt with status `stopped` and summarize done vs remaining units. If scope shifts mid-flight, update the plan's **Revision** section per `bmo-step-deliver`, restate scope, and continue.

**Input:** `$ARGUMENTS` is the work to build: a feature or bug in the user's words, a spec, an existing `.plan.md` path, or a handoff from `bmo-issue-pipeline` (identifier, title, type, AC, repos, gaps). If missing, ask once for the work, then stop until provided. When this builder runs inside a subagent, the brief supplies the work and environment (paths, branch names, `gh` setup, attribution); verification and evidence follow this builder's phases even when the brief offers its own fallback.

---

## Phase 0 — Record run context

Derive and note:

- **SKILLS_DIR:** absolute path to the parent skills directory containing `bmo-builder` (resolved from this `SKILL.md` path; passed to subagents).
- **Identifier:** first issue reference in the input (`[A-Z]{2,10}-\d+` such as `DEV-3311`, or `owner/repo#\d+` / `#\d+` normalized to `gh-<n>` for branch/worktree slugs). Else a kebab slug from the title / first line (lowercase, non-alphanumerics to hyphens, ≤48 chars, trim on a hyphen).
- **Title / Type / Link / Work statement:** from the handoff or `$ARGUMENTS` (`Type` defaults to `Bug` on bug/fix, `Chore` on chore, else `Feature`; `Work statement` is 1–2 sentences without inventing scope).
- **Filled in later phases:** `Plan file path`, `Repos (n)` (Phase 1); `Branch name`, `WORKTREE_ID`, `Worktrees` (`REPO_ROOT → WORKTREE_PATH`) (Phase 2); `Current unit` and per-unit/per-repo `BASE_SHA` (Phase 3); `Run status` (`running` | `stopped` | `done`).

**Done:** `SKILLS_DIR`, identifier, title, type, and work statement are recorded; status is `running`.

---

## Phase 1 — Plan (`bmo-step-planner`)

Phase 1 writes only the plan file and edits zero source files.

- **Existing plan:** If `$ARGUMENTS` names a `.plan.md` on disk, skip authoring, record that path, and parse `U1`, `U2`, … in order.
- **Otherwise:** Read and follow [`bmo-step-planner`](../bmo-step-planner/SKILL.md) using the work statement (plus title, AC, repos, gaps when present) and write the plan file (`U1`, `U2`, … mandatory for 2+ units).

### Gate — Plan must exist

- **Stop** (`stopped`) if no plan file exists, or if **Open questions (blocked)** remain without `defaults: yes` from the user.
- Record the absolute plan path, ordered units `U1..Uk`, and **Repos (n)** from the plan's git roots.
- **Acceptance criteria check (required for 3a):** Verify every unit `U1..Uk` has concrete **Acceptance criteria**. When an existing `.plan.md` omits them on any unit, backfill them in place under `### Un`'s **Acceptance criteria** and log the change in **Revision** before Phase 2.
- **LOC gate (default target ≤ 200, hard cap 400 production LOC per unit):** Check every unit's `Estimated production LOC` (excluding tests, lockfiles, snapshots, SVGs, and generated code); aim for **≤ 200 production LOC** per unit when slicing so human review stays tight. Split any unit exceeding 400 production LOC into stacked `U1..Uk` units before Phase 2; if the user explicitly asked for a single unit/PR and it still exceeds 400 production LOC, **stop** (`stopped`) and ask once to choose between stacked PRs or approving the oversized slice—even when `defaults: yes` is set.

**Done:** Plan file exists on disk; every `U*` is listed in order with **Acceptance criteria** and ≤ 400 estimated production LOC (or explicit user approval); repos count is recorded; zero unresolved blocked questions remain.

---

## Phase 2 — Worktrees & preflight (mandatory before deliver)

Read and follow [`references/worktrees.md`](references/worktrees.md) to pick the branch name and `WORKTREE_ID`, create or reuse one isolated worktree per affected repo, run repo bootstrap if present, pass every Proof check, and pass the fast (≤ 5s) **Environment preflight** (manifest-matched package manager/build runner on `PATH` per worktree, plus `gh auth status` once). Stop before Phase 3 with status `stopped` and the exact missing tool or auth fix if setup, Proof, or preflight fails.

### Isolation (holds through Phase 4)

For each affected repo, every file edit, shell working directory (`cwd`), `git add` / `commit` / `push`, reviewer `GIT_ROOT`, and verification command targets that repo's `WORKTREE_PATH`, never `REPO_ROOT`. Child skills (`bmo-step-deliver`, `bmo-commit`, `bmo-pr`, `bmo-stack-prs`) inherit `WORKTREE_PATH` as their git root.

**Done:** Every Proof check and Environment preflight check in `references/worktrees.md` passed (including `gh auth status` once) and the worktrees table was printed.

---

## Phase 3 — Per-unit delivery loop

Repeat for **each** unit `U1`, `U2`, … in plan order until all units are done.

**Stacked branches (2+ units in a repo):** Keep single-unit repos on `$BRANCH`. When 2+ units touch a repo, give each unit a stacked branch (≤ 200 production LOC default target, 400 hard cap, tests included): before `U1`, run `git -C "$WORKTREE_PATH" checkout -B "${BRANCH}-u1"`; before `Un` (`n > 1`), run `git -C "$WORKTREE_PATH" checkout -b "${BRANCH}-u${n}"` on top of the previous unit's committed tip.

**Unit baseline (`BASE_SHA`):** Right before `3a`, record `BASE_SHA=$(git -C "$WORKTREE_PATH" rev-parse HEAD)` for each repo in scope for `Un`.

**Locked checks (holds 3b → 4c):** Every locked verifier file stays byte-identical (`git hash-object <path>` matches `Un`'s manifest) through `3b`, `3c`, `3d`, `3e`, and `4a` (including `run-checks.py --base` and `4a` final review findings), split strictly by edit type:
- **Behavioral edits (changing, relaxing, skipping, or deleting any existing assertion, query/matcher, expected value, test input, setup/fixture, mock/fake contract, test body/case, or `$OUT/scenario.json` step — other than post-green pruning below, and whenever in doubt):** Route through a fresh [`references/verifier-dispute.md`](references/verifier-dispute.md) subagent passing `PLAN_PATH`, `UNIT_ID`, `CHECK_REF`, `ARGUMENT`, `SKILLS_DIR`, `GIT_ROOT` = `WORKTREE_PATH`, that unit's recorded `BASE_SHA`, plus `OUT` and `BASE_URL` for scenarios (**max 1 dispute per check**; a **keep** ruling is final; if still blocked, contradictory, or no subagent tool exists to rule, stop with `stopped` and report the conflict).
- **Non-behavioral edits to locked test files (`3c`, `3d`, `4a`, never `$OUT/scenario.json` — removing narrating comments, pure formatting/lint/import/type-only nits, pure `it(...)` / `describe(...)` / test-function title renames such as `[test-names-describe-behavior]` changing only the title with zero changes to modifiers, test body, setup, fixtures, queries, or assertions, or adding *new* test cases without altering, skipping, or relaxing any existing test body, assertion, query/matcher, expected value, input, setup/fixture, or mock/fake contract):** Apply directly in the builder parent, compare against the pre-edit content (tool edit diff or pre-edit copy when untracked in `3c`/`3d`; `git -C "$WORKTREE_PATH" diff -- <path>` when tracked in `4a`) to confirm every existing test body, assertion, query/matcher, fixture, and mock contract stayed intact, verify the locked test file exits `0` with all existing cases executed, refresh `git hash-object <path>` in `Un`'s manifest, and log `non-behavioral hash refresh: <reason>` in `Un`'s manifest.
- **Post-green pruning of low-value tests (`3d`, `4a`, never `3b`, never `$OUT/scenario.json`):** Only when an independent reviewer subagent (`3c` `bmo-block-reviewer` or `4a` final reviewer) explicitly flags a locked test case or file **for deletion** under `[test-adds-real-value]` ([`testing.md`](../bmo-block-reviewer/references/testing.md)) **after** it already passed green in `3b`, delete only the cited test case (leaving every other case intact, or delete the entire file only if every case in it was cited), confirm remaining tests exit `0`, update `Un`'s manifest (refresh `git hash-object <path>`, or remove the deleted file from `**Locked files:**`), and log `pruned after green ([test-adds-real-value]): <check/file> — <reason>` in `Un`'s manifest. When a reviewer instead flags a coverage gap or weak assertion **to strengthen** under `[test-adds-real-value]`, keep the locked check intact and either add a new behavioral test case via the non-behavioral additive path above or rewrite the existing assertion via [`references/verifier-dispute.md`](references/verifier-dispute.md).

**Green check:** Test/CLI commands exit `0`; recording scenarios (`$OUT/scenario.json`) pass when `node "$SKILLS_DIR/bmo-record-evidence/record.mjs" --scenario "$OUT/scenario.json" --side after --out "$OUT" --video off [--base-url "$BASE_URL"]` exits `0` **and** `$OUT/after.json` reports `aborted === null && passed === total && total > 0`.

**Security-sensitive changes (holds 3c → 4a):** Any diff touching authentication, tokens, sessions, cookies, URL/origin/path parsing, redirects, permissions/authorization, secrets, CORS/CSP, cryptography, or auth middleware/interceptors — by file path or logic (when in doubt, treat as security-sensitive).

For the current unit `Un`:

### 3a — Checks first (`bmo-verifier`)

Spawn one fresh subagent per repo **in scope for `Un`** (run **sequentially** when `Un` spans 2+ repos, passing `REPO_SCOPE` for that repo's criteria and labeling each heading `#### Checks (bmo-verifier — <repo>)` so subagents never race writing `PLAN_PATH`), rendering [`references/verifier-subagent.md`](references/verifier-subagent.md) with `PLAN_PATH`, `UNIT_ID`, `GIT_ROOT` = `WORKTREE_PATH`, `SKILLS_DIR`, `OUT` (the `bmo-record-evidence` folder for this unit's branch), `BASE_URL` when the app runs, and `REPO_SCOPE` if multi-repo. Pass only the plan and paths, never implementation reasoning.

- **`not checkable`:** Rewrite the criterion once in place under `### Un`'s **Acceptance criteria** (logging the change in **Revision**), then re-spawn the verifier with `TARGET_CRITERIA` set to the rewritten criterion(s) so it merges into the existing manifest and `$OUT/scenario.json` (**max 1 retry per criterion**; if still not checkable, stop with `stopped` and ask the user).
- **Missing scenario:** When a criterion seen by a person has no scenario step and the manifest names no missing harness (`recording: skipped` or `blocked`, no `BASE_URL`, unreachable state), re-spawn the verifier with `TARGET_CRITERIA` set to that criterion and a note that a `run` step between browser steps can simulate the race or the other user, or a `block` step can make a request fail (**max 1 retry per criterion**; after that, keep the manifest's reason).
- **`already true` (non-parity):** Move it to `Un`'s **Scope out** in the plan. Behavior-preserving refactor criteria remain as **green on base (parity)**.
- **Non-executable / no runner:** Recorded in the manifest as `skipped (<reason>)` per `bmo-verifier` Step 2.
- **4b-appended unit:** Skip `3a`; its checks are the commands that were red in `4b`.

**Done for 3a:** Every repo in scope for `Un` has a **Checks** manifest where every criterion ran red on `BASE_SHA`, is **green on base (parity)**, moved to **Scope out**, or marked `skipped (<reason>)`; every remaining criterion seen by a person has a scenario step or a named missing harness; and every locked file has its hash.

### 3b — Deliver one unit (`bmo-step-deliver`)

1. Read [`bmo-step-deliver`](../bmo-step-deliver/SKILL.md).
2. Implement **exactly `Un`** in each repo's `WORKTREE_PATH` until every executable check in `Un`'s **Checks** manifest is **green** (honoring **Locked checks** above), adding any extra narrow tests the implementation needs in the same unit. If verification fails and isn't a small in-unit fix, stop (`stopped`) with the smallest next action.
3. Produce **How to run** and the mandatory **`## Review digest`** (including **Decisions & backing docs**, **Failure modes & boundary risks**, and **Unverified gaps**) with blocks **Block A**, **Block B**, …

**Done for 3b:** Every changed file is listed in some digest block under a recorded `WORKTREE_PATH`; every executable manifest check is **green** and every locked file hash matches the manifest; `git -C "$REPO_ROOT" diff --name-only` and `--cached` show zero implementation files.

### 3c — Pre-scan, block review, comments & simplification

1. **Deterministic `ast-grep` pre-scan (before spawning AI subagents):** Per affected `WORKTREE_PATH`, run `python3 "$SKILLS_DIR/bmo-block-reviewer/checks/run-checks.py" --repo "$WORKTREE_PATH"`. On exit `1` or `[style]` hits, fix every `[issue]` and actionable `[style]` hit under `WORKTREE_PATH` (honoring **Locked checks**) and re-run until exit `0`, recording `Checked rules:`. On exit `2`, record `unavailable (prose fallback)`.
2. **Parallel block review (one read-only subagent per digest block):** Render [`references/block-reviewer-subagent.md`](references/block-reviewer-subagent.md) with `SKILLS_DIR`, block name/text, file paths, work id, `DETERMINISTIC_SCAN_SUMMARY` (`Checked rules:` or `unavailable — evaluate all prose rules`, plus `bmo-no-comments runs in parallel (skip [comment-keep-list])`), and `GIT_ROOT` = `WORKTREE_PATH`.
3. **Diff simplifier (`> 200` production LOC or security-sensitive trigger):** Measure uncommitted production LOC (`git -C "$WORKTREE_PATH" diff --numstat` + untracked prod files, same exclusions as `3e`) per repo in scope; when `> 200` **or** the unit touches **security-sensitive changes** (any size), spawn **one** read-only subagent in parallel via [`references/diff-simplifier-subagent.md`](references/diff-simplifier-subagent.md) with `TRIGGER_REASON`. Skip only when `≤ 200` and zero security-sensitive changes are touched.
4. **Comments ([`bmo-no-comments`](../bmo-no-comments/SKILL.md)):** Per repo in scope for `Un`, run `bmo-no-comments` Step 1's 0-comment pre-filter over `git -C "$WORKTREE_PATH" diff HEAD` plus untracked new files in `WORKTREE_PATH` (matching `--` only in `.sql`/`.lua`/`.hs`/`.elm`/`.ada`, keeping `<!--`/`-->` for HTML/XML); if zero comment-syntax lines match, record `0` comments and skip spawning; otherwise spawn **one** read-only subagent in parallel with step 2 using [`../bmo-no-comments/references/comment-hunter.md`](../bmo-no-comments/references/comment-hunter.md) verbatim.

**Await** all subagent results before continuing.

**Done for 3c:** `run-checks.py` exited `0` (or explicit `unavailable` fallback recorded); every digest block has a verdict with `Catalog:` populated; `bmo-diff-simplifier` returned a cut plan or `lean` verdict wherever prod LOC exceeded `200` or security-sensitive changes were touched; the comment hunter returned verdicts (or the 0-comment pre-filter confirmed `0` comments) for every in-scope repo.

### 3d — Apply review fixes, comments & simplifications

1. Merge block-reviewer findings, prioritizing `[issue]` before `[style]`.
2. **Comments:** Read [`../bmo-no-comments/SKILL.md`](../bmo-no-comments/SKILL.md) and follow steps 2–3 (skip when `3c` recorded `0` comments; honor **Locked checks**). Record any open `ENCODE` rules and `REVIEW` items in `Un`'s **Review digest** (`Unverified gaps`) and carry them into `4d`.
3. **Simplifications (when triggered):** Verify each cut against upstream/sibling source, typecheck/lint, and a11y/visual constraints. Adopt `low`-fragility cuts; adopt `medium`-fragility cuts only when verified without private-internal coupling; reject `high`-fragility cuts with a one-line reason.
4. **Apply** every `[issue]` fix, actionable `[style]` fix, and accepted simplification in the orchestrator under `WORKTREE_PATH`, honoring **Locked checks** and keeping fixes proportional. Re-run `Un`'s remaining manifest checks (using the **Green check** definition) and narrow tests when edits touched behavior or structure (stop with smallest next action if a failure isn't a small in-unit fix).

**Done for 3d:** Every `[issue]`, actionable `[style]`, accepted simplification, and accepted comment verdict is applied (or deferred/rejected with a reason); open `ENCODE` rules and `REVIEW` items are recorded in `Un`'s Review digest; every remaining locked file hash matches `Un`'s manifest (with any removed test/file logged as `pruned after green`); edits stayed under `WORKTREE_PATH`; verification re-ran when behavior or structure changed.

### 3e — Commit unit (`bmo-commit`)

1. Read [`bmo-commit`](../bmo-commit/SKILL.md).
2. Stage **only** files changed for `Un` in each in-scope repo's `WORKTREE_PATH`.
3. **Pre-commit LOC gate (hard cap 400 production LOC):** Sum added+deleted lines from `git -C "$WORKTREE_PATH" diff --cached --numstat` across production files (excluding `*.test.*`, `*.spec.*`, `*_test.go`, lockfiles, snapshots, `*.svg`, generated files). If over 400 without prior user approval, unstage uncoupled files into `Un+1` (committing `Un` at ≤ 400) or **stop and ask** before committing.
4. Run `/bmo-commit` on that worktree's index. If the index is empty after staging, stop (`stopped`) and report.

**Done for 3e:** Staged prod LOC ≤ 400 (or user-approved); every remaining locked file hash matches `Un`'s manifest (with any removed test/file logged as `pruned after green`); each in-scope worktree has a new commit (`git -C "$WORKTREE_PATH" log -1`); zero commits landed in `REPO_ROOT`.

### 3f — Advance

Mark `Un` complete in run context. Complete `3c → 3d → 3e` for `Un` before starting `Un+1`. If more units remain, loop to **3a** for `Un+1`; otherwise proceed to [Phase 4](#phase-4--done).

---

## Phase 4 — Done

### 4a — Final quality check (gated holistic cross-unit & security review)

**Skip `4a`** (recording `4a skipped`) only when **all four** hold across the run (`<base>...HEAD`):
1. Single unit (`U1` only, no `U2+`),
2. `≤ 5` changed production files total (same exclusions as `3e`),
3. Zero **security-sensitive changes** touched, and
4. `3c` `bmo-block-reviewer` returned `0` `[issue]` findings **and** `3d` made zero edits to production files.

Otherwise, run final review per affected repo (`WORKTREE_PATH`), honoring **Locked checks**:

1. Run `python3 "$SKILLS_DIR/bmo-block-reviewer/checks/run-checks.py" --repo "$WORKTREE_PATH" --base <base>`, where `<base>` is the repo's integration base ref (e.g. `origin/main`, not `Un`'s `BASE_SHA`). Fix any `[issue]` or actionable `[style]` hit before spawning reviewers (record `unavailable` on exit `2`).
2. Determine touched domains from `git -C "$WORKTREE_PATH" diff --name-only <base>...HEAD` (`frontend`, `backend`, `database`, `go` whenever `*.go`/`go.mod`/`go.work` changed, plus `testing` whenever test **or** production files changed) and check whether `<base>...HEAD` touches **security-sensitive changes** (by path or diff logic).
3. Spawn read-only reviewer subagent(s) via [`references/block-reviewer-subagent.md`](references/block-reviewer-subagent.md) with `BASE_REF` = `<base>`, `TOUCHED_DOMAINS` = touched `references/<domain>.md` files, `DETERMINISTIC_SCAN_SUMMARY`, any `pruned after green ([test-adds-real-value])` manifest entries (`PRUNED_CHECKS_OR_NONE`, so `4a` does not ask to re-add pruned static checks), and all changed paths:
   - **Always:** `Final diff — cross-unit & contracts`, targeting cross-file contracts, wiring, shared types/APIs, security boundaries, and regressions across units.
   - **In parallel when `<base>...HEAD` touches security-sensitive changes:** a dedicated adversarial `Final diff — security` reviewer applying `bmo-block-reviewer/SKILL.md` Core rules + `TOUCHED_DOMAINS`, auditing fail-closed parsing, multi-encoding/traversal/delimiter bypasses, protocol downgrades, origin/header trust boundaries, token/secret sanitization, and authz edge cases.
4. Await all spawned reviewers, merge findings (`[issue]` first, then `[style]`), fix actionable findings in `WORKTREE_PATH` (honoring **Locked checks**), narrow-verify, and commit the final quality fixes.

**Done for 4a:** Either skipped with all four skip conditions met (`U1`, `≤ 5` changed prod files, zero security-sensitive changes, `0` `[issue]` in `3c` and zero `3d` prod edits), or branch-diff scan exited `0` (or explicit fallback recorded), `Final diff — cross-unit & contracts` (plus `Final diff — security` in parallel whenever security-sensitive changes were touched) returned verdicts covering every touched domain (plus `testing` whenever prod files changed), all actionable findings are fixed and committed, and every remaining locked file hash still matches its unit's manifest (with any removed test/file logged as `pruned after green`).

### 4b — Checks (gate before any PR)

Run after `4a`. [4c](#4c--pull-requests-bmo-pr--bmo-stack-prs) starts only when this step's done line is met. No `git push` or `gh pr create` here.

For **each** affected repo in `WORKTREE_PATH`, discover, record, and run `lint`, `typecheck`, and `test` checks per [`../hooks/pr-checks.md`](../hooks/pr-checks.md). When every recorded check exits `0` on committed `HEAD` across all affected worktrees, go to `4c`.

When any check is red:
1. Append `Un+1` to the plan file (`Scope in` = red checks + output; `Verification (narrowest)` = those commands exiting `0` in their worktrees).
2. Run [Phase 3](#phase-3--per-unit-delivery-loop) (**3b → 3c → 3d → 3e**) for `Un+1` only.
3. Re-run the red commands on the new `HEAD`: all exit `0` → re-run `4b` from the top; same test name or error still red → stop (`stopped`), report command and output, leave the PR unopened; new error → next pass.

**Done for 4b:** Every recorded check exited `0` on committed `HEAD` in every affected `WORKTREE_PATH`; no PR exists yet.

### 4c — Pull requests (`bmo-pr` / `bmo-stack-prs`)

1. Read [`bmo-pr`](../bmo-pr/SKILL.md) in full (and [`bmo-stack-prs`](../bmo-stack-prs/SKILL.md) when a repo has 2+ stacked unit branches) before drafting any body.
2. **Per affected repo (`WORKTREE_PATH`):**
   - **1 unit:** Run `bmo-pr` on `$BRANCH` in `WORKTREE_PATH`.
   - **2+ units (stacked):** If `4a`/`4b` added a tip fix commit belonging to an earlier slice, rebase with `git rebase --update-refs` (see [`bmo-git-stack-update-refs-push`](../bmo-git-stack-update-refs-push/SKILL.md)) first, then run `bmo-stack-prs` from `${BRANCH}-u<k>` in `WORKTREE_PATH`.
3. **Builder overrides:** Keep `GIT_ROOT` = `WORKTREE_PATH`; feed real trade-offs from each unit's `## Review digest` into `## Decisions`; append `Refs [IDENTIFIER]` (or `Closes #<n>` on the final slice when appropriate) only for tracker identifiers; apply `--label agent-built` / `--add-label agent-built` only when `gh label list --search agent-built` shows that exact label (else omit the flag and record `agent-built label not in repo` on the `4d` **PRs** line).
4. **Checks manifests:** Pass `PLAN_PATH` (and per-unit `$OUT` mapping) to `bmo-pr` / `bmo-stack-prs` so evidence reruns each unit's verifier scenario and the Verification section renders each unit's criterion table per [`../bmo-pr/references/body-format.md`](../bmo-pr/references/body-format.md).
5. Record each PR URL and evidence result per repo. If a Step 5 post-fix check, push, or `gh` fails for one repo, stop without pushing or opening that repo's PR, report it in `4d`, and let other repos proceed.

**Done for 4c:** Every affected repo has its PR URL(s) or a recorded failure reason; every PR body carries the `**Merge risk: ...**` block the `bmo-pr` Step 5 subagent returned, verbatim; every PR has an evidence result from `bmo-pr` Step 3 (recorded with assertion counts or stills, `Skipped`/`Blocked` naming the preflight line, or nothing observable with reason); every pushed `HEAD` is green on `pr-checks.md` (`4b` unchanged or re-verified in `4c` after a Step 5 fix).

### 4d — Summary

Read [`references/summary-template.md`](references/summary-template.md), output the completed summary in chat (appending `## Triage (reference)` when the handoff included a triage verdict), and set run status to `done`.

**Done:** Summary is in chat; status is `done`.
