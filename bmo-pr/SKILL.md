---
name: bmo-pr
description: Opens or updates concise GitHub pull requests with pre-PR checks, visual evidence, and a subagent merge-risk assessment.
disable-model-invocation: true
metadata:
  credits:
    - skill: merge-risk
      author: Warp
      url: "https://github.com/warpdotdev/common-skills/blob/main/.agents/skills/merge-risk/SKILL.md"
    - skill: pr
      author: Matt Pocock
      url: "https://github.com/mattpocock/skills/blob/main/skills/engineering/pr/SKILL.md"
---

# Pull requests (GitHub)

Give the reviewer what the diff cannot: why the change exists, any rejected alternative worth knowing, proof it works, and an independent merge-risk check. Keep the body shorter than the diff.

## 1. Inspect branch, commits, and slice size

1. Fetch refs, check remote divergence, and inspect history, open PRs, and diff stats (`<base>` defaults to `main` or the repo default; for stacked slices, `<base>` is the parent branch; resolve `<base_ref>` to `origin/<base>` when remote `<base>` exists, else local `<base>`):

   ```bash
   git fetch origin <base> 2>/dev/null || true
   git fetch origin <branch> 2>/dev/null || true
   git --no-pager log <base_ref>..HEAD
   git --no-pager diff --stat <base_ref>...HEAD
   gh pr list --head <branch> --base <base> --state open
   ```

   When `origin/<branch>` exists, verify `git merge-base --is-ancestor origin/<branch> HEAD`; on divergence, stop early and report so the user can reconcile before checks or edits.
2. Read commit bodies before the diff for motivation, then verify every claim against the code (including deleted lines when fixing a bug).
3. **Slice size (hard cap 400 production LOC):** Compute production LOC via `git --no-pager diff --numstat <base_ref>...HEAD` (excluding tests, lockfiles, snapshots, SVGs, and generated code), keeping tests in the same PR as the code they verify. Target ~100–200 production LOC. Whenever **any** PR slice (standalone or stacked) exceeds **400 production LOC** without explicit user approval, **stop before publishing**, show the per-file LOC breakdown, and ask the user whether to split via [`bmo-stack-prs`](../bmo-stack-prs/SKILL.md) or approve the oversized PR (if approved, record why in one bullet under `## Decisions`).
4. **Checks manifest (optional):** Accept an optional plan file path (and unit id when stacked) from the caller (`bmo-builder`, `bmo-stack-prs`, or user). When present, read the unit's **Checks** manifest (applying any **Revision** overrides for that unit) and note its `$OUT` evidence folder.

**Done:** Remote divergence is ruled out; commit history, diff, production LOC count (≤ 400 or user-approved), open PRs, and any checks manifest are inspected; every claim planned for the body is verified in code.

---

## 2. Run pre-PR checks

Run the repository's `lint`, `typecheck`, and `test` commands on the committed `HEAD` per [`../hooks/pr-checks.md`](../hooks/pr-checks.md) until every present family exits `0` (skip only if every required check family already passed on this exact committed `HEAD` with a clean working tree). When the plan has a **Checks** manifest for this branch's unit, also verify that every executable non-scenario check (unit, integration, or CLI command) in that manifest exited `0` on the committed `HEAD` (running any command not already covered by `pr-checks.md`) so the `After` column reflects `HEAD`.

**Done:** All discovered check families and any executable non-scenario manifest checks exited `0` on the committed `HEAD`.

---

## 3. Record evidence when behavior is observable

- **Observable behavior:** the change alters something a person can see by running the system, such as a page, copy, a request's response, stored data, CLI output, or logs. A server-only change counts too (a refused request, a row written or not). Read [`../bmo-record-evidence/SKILL.md`](../bmo-record-evidence/SKILL.md) and follow it from step 1. It records before/after video, stills, and assertions, then uploads media through [`attach-media.md`](attach-media.md).
- **Checks manifest:** when the plan has a `bmo-verifier` **Checks** manifest for this branch's unit and it wrote `$OUT/scenario.json`, `bmo-record-evidence` still runs step 2 to pick the recording mode, skips authoring a new scenario (step 3), and runs the verifier's scenario as written in step 4 so the recording proves the same criteria the implementation was built against.
- **Nothing observable:** for example docs, types only, or test-only changes. Put short behavior or test proof under `## Verification` in Step 4.

**Done:** Media is ready per `attach-media.md` for `## Screenshots & recordings` (uploaded via Path B, or referenced for Step 6 `--attach` via Path A), or `## Verification` has the `Skipped` or `Blocked` line `bmo-record-evidence` wrote, or the change has nothing observable and goes straight to Step 4.

---

## 4. Draft title and body

### Title

**Title gate first.** Find the check that validates PR titles or commit headers: a PR-title workflow (`.github/workflows/*title*`, or any workflow running commitlint or a semantic-PR action) and its config (`.commitlintrc*`, `commitlint.config.*`, `"commitlint"` in `package.json`). Its rules (allowed types, scope format, subject case, maximum header length) are hard constraints over every source below: on squash-merge repos the PR title becomes the commit on `<base>`, so a failing title blocks CI and release tooling.

Within those constraints, match repository convention in order: (1) explicit user request, (2) repo docs or PR workflows (`AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `CONTRIBUTING.md`, `.github/workflows/`), (3) dominant pattern in `git log -n 20 <base_ref> --oneline`, (4) Conventional Commits (`<type>(<optional-scope>): <subject>`, subject starting lower-case). Use imperative present tense, ≤ 72 characters (or the gate's lower maximum), no trailing period. Reuse a single commit's subject when it states the outcome and passes the gate. When a user-supplied title lacks a valid type prefix, prepend the type that matches the diff.

**Done for the title:** Every rule found in the title gate is checked against the final title (type in the allowed list, subject case, length, no trailing period), or no gate exists.

### Body

1. **Repository PR template first:** If `.github/pull_request_template.md` (or `.github/PULL_REQUEST_TEMPLATE/`) exists, follow its headings and instructions in order. Answer directly under each heading without repeating template prompt text, strip instructional HTML comments while preserving machine-read markers/trailers, and place Step 5's merge-risk output at the end.
2. **Default template** (when no repo template exists):

   ```markdown
   <1 sentence: what changes at the behavior level, without file lists or flag names.>

   <1–2 sentences: why — who needs it and what fails or stays blocked without it. Link the issue or design doc when present.>

   <Stacked PRs only: Part i of k — depends on #<prev>.>

   <details>
   <summary>More details</summary>

   <Optional sketch — read references/sketches.md only when control flow, UI hierarchy, or module layout changed in a way the opening sentences hide.>

   ## Decisions
   - **<Choice> over <rejected alternative>:** <1 short plain-English reason> (<doc/issue link if any>).

   ## Verification
   - **Before:** <prior observed output or failing behavior>
   - **After:** <assertion counts from Step 3 (or replace Before/After with Step 3's `Skipped`/`Blocked` line); unit-test proof only when Step 3 found nothing observable>
   <With a checks manifest, omit ## Verification here and place it at the top level right after the opening sentences and stack line (see Pruning rules).>

   </details>

   ## Screenshots & recordings
   <!-- Top-level section (same level as Merge risk). Include ONLY when at least one screen recording or screenshot is attached; omit this entire section otherwise. -->
   <attached video or | Before | After | screenshot table from attach-media.md>

   ## Merge risk
   <output from Step 5>
   ```

3. **Pruning rules:**
   - **Screenshots & recordings:** Place every screen recording and screenshot at the top level under `## Screenshots & recordings` (outside `More details`, at the same heading level as `## Merge risk`). Omit the entire `## Screenshots & recordings` section when the PR has no screen recordings or screenshots (including when capture was `Skipped` or `Blocked`).
   - **Accordion (`More details`):** Leave a blank line after `</summary>` and before `</details>` so GitHub renders Markdown inside it; omit the `<details>` block when none of sketch, `## Decisions`, or `## Verification` apply.
   - **Decisions:** Write plain-English trade-offs only (`Choice over alternative — why`), max 3 short bullets (≤ 20 words each), free of file lists, symbol names, or exit codes. Omit `## Decisions` when no real alternative was rejected.
   - **Verification (with a checks manifest):** Reviewers read this before the code, so place `## Verification` at the top level, right after the opening sentences (and the `Part i of k` stack line, if any), as a table: `| Criterion | Check | Before | After |`. One row per criterion, in plain words: the check is the test name or scenario label, Before is the base result the manifest recorded (red or green-on-base parity), After is the result on `HEAD`. List criteria recorded as already true, not checkable, or skipped below the table, one line each. Place any Step 3 or `attach-media.md` `Skipped` or `Blocked` line directly below the table — never add a second `## Verification` inside `More details`.
   - **Verification (without a checks manifest):** Place `## Verification` inside `More details`. Use what Step 3 produced: the per-side assertion counts, or its `Skipped` or `Blocked` line. Only when Step 3 found nothing observable, write unit-test or behavior proof instead. Keep it to 1–2 short lines; omit `**Before:**` on net-new additions.
   - Omit raw shell command invocations, CLI flags, exit-code logs, file-by-file walkthroughs, and `N/A` placeholder sections.
   - Keep prose direct and free of tool-marketing footers.
   - When updating an open PR after new commits, re-run Step 2 (and Step 3 if observable behavior changed), refresh any stale lines, and add a brief `Updates:` line only when scope changed.

**Done:** Draft title and body file exist in a temporary path outside the repository, scaled shorter than the diff, with top-level `## Verification` rendered as the criterion table when a checks manifest exists (and zero duplicate `## Verification` inside `More details`), any screenshots or recordings at top-level `## Screenshots & recordings` (omitted when absent), and zero raw command dumps.

---

## 5. Run merge-risk subagent and resolve pre-publish fixes

1. Spawn one read-only subagent via [`references/merge-risk-subagent.md`](references/merge-risk-subagent.md) (`Pass: initial`, supplying `SKILLS_DIR`, `GIT_ROOT`, `<base_ref>`, `<head>`, draft title/body, and any source issue/plan; inline fallback follows both it and [`../bmo-merge-risk/SKILL.md`](../bmo-merge-risk/SKILL.md)). If `### Pre-publish fixes` is `None`, strip that section, embed `**Merge risk: ...**` verbatim under `## Merge risk`, and go to Step 6.
2. Otherwise run **at most one fix pass** across items preserving intended scope and ≤ 400 production LOC (document intentional choices under `## Decisions`; leave out-of-scope or over-cap items for the reviewer):
   - **`[body]`:** Update `<temp-path>` (bypasses code review, commit, and checks).
   - **`[evidence]`** (skip when Step 3 recorded `Skipped` or `Blocked`): Run Step 3 and update `<temp-path>` (bypasses code review, commit, and checks).
   - **`[code]`:** Verify empty index (`git diff --cached --stat`) and clean target files (else stop and ask); edit in `GIT_ROOT` and narrow-verify; explicitly authorize and stage exact fix paths (`git add <paths>`); run `python3 "<SKILLS_DIR>/bmo-block-reviewer/checks/run-checks.py" --repo "<GIT_ROOT>" --staged` until exit `0` (record `unavailable` on exit `2`); spawn 1 read-only `bmo-block-reviewer` subagent per [`references/fix-reviewer-subagent.md`](references/fix-reviewer-subagent.md), apply `[issue]` and actionable `[style]` fixes once, re-stage exact paths, re-run `run-checks.py --staged` until exit `0` (when available), and narrow-verify; re-check ≤ 400 production LOC across committed + staged (`git diff --cached --numstat $(git merge-base <base_ref> HEAD)`) if prod files changed (stop and ask if over); create a **new commit** via [`../bmo-commit/SKILL.md`](../bmo-commit/SKILL.md) (never `--amend`); re-run full Step 2 checks on the new `HEAD` for both create and edit (stop without pushing/publishing if red); re-run Step 3 (`--side after` for `bmo-record-evidence`) if observable behavior changed; refresh affected `<temp-path>` lines.
3. Spawn **one** final read-only subagent (`Pass: final`) on the updated `HEAD` and `<temp-path>`, embed its returned `**Merge risk: ...**` block verbatim under `## Merge risk`, and stop fixing regardless of remaining `👀`/`⚠️` verdicts.

**Done:** `<temp-path>` embeds only verbatim `**Merge risk: ...**` (zero `### Pre-publish fixes` text); ≤ 1 fix pass ran; any `[code]` fix passed `run-checks.py --staged`, 1 `bmo-block-reviewer` pass, and a green Step 2 run on a clean `HEAD` (≤ 400 production LOC or approved) matching the final scored diff.

---

## 6. Push and publish on GitHub

1. **Push first** (required before `gh pr create`, `gh pr edit`, and the `gh`-unavailable fallback): push `<branch>` when remote is missing or behind: `git push -u origin <branch>`. On a non-fast-forward rejection, stop and report so the user can reconcile.
2. **Open PRs ready for review by default** (pass `--draft` only when the user explicitly asks for a draft):

```bash
gh pr create --base <base> --head <branch> \
  --title "<Title>" \
  --assignee @me \
  --body-file <temp-path>
```

When [`attach-media.md`](attach-media.md) chose Path A, pass one `--attach "<path>"` per media file (using the same absolute path referenced in `<temp-path>`) to `gh pr create` or `gh pr edit`. After publishing, complete [`attach-media.md`](attach-media.md) Step 3 (`gh pr view <n> --json body -q .body`) whenever media was attached, delete `<temp-path>`, and reply with the PR URL.

**Update an existing PR:**

```bash
gh pr edit <n> --body-file <temp-path> --add-assignee @me
```

Add one `--attach "<path>"` per media file when Path A applies, and include `--title "<Title>"` if scope changed. If `gh pr edit` fails on deprecated GraphQL fields, patch via REST: `gh api -X PATCH repos/<owner>/<repo>/pulls/<n> -F body=@<temp-path>`.

**Fallback when `gh` is unavailable or unauthenticated:** Push `<branch>` in step 1 first, then ask the user to run `gh auth login` and write the draft + compare URL (`https://github.com/<org>/<repo>/compare/<base>...<branch>?expand=1`) to a scratch file.

**Done:** `<branch>` is pushed, PR is open (or updated) on GitHub with the embedded merge-risk block, `attach-media.md` Step 3 (`gh pr view`) passed whenever media was attached, `<temp-path>` is deleted, and the canonical PR URL is printed.
