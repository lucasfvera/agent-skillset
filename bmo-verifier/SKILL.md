---
name: bmo-verifier
description: Writes the checks for one plan unit before any implementation, from its acceptance criteria alone, and proves each one fails on the current code.
disable-model-invocation: true
argument-hint: "[plan file and unit, e.g. .plans/x.plan.md U2]"
---

# Verifier

Write the checks first, from the plan alone. Each acceptance criterion gets at least one check, and every check must go **red** on the current code before anyone implements (except behavior-preserving refactor criteria recorded as **green on base (parity)**): a check that already passes proves nothing about a behavior change. The implementer's job is then to turn them green without editing them. **Leave production code unchanged.**

Work from the plan unit, the repository, and its test conventions alone—never from implementation reasoning or draft code—so the checks test what the plan asked for, not what got built.

A human reviews these checks more closely than the implementation. Write each one so a reviewer can read it and see the behavior it proves.

**Inputs:**

- **Plan file & unit id:** `PLAN_PATH` and `UNIT_ID`.
- **`GIT_ROOT`:** target git root (standalone default: `git rev-parse --show-toplevel`).
- **`SKILLS_DIR`:** parent skills directory (standalone default: parent folder of this `SKILL.md`).
- **`$OUT`:** evidence folder per [`../bmo-record-evidence/SKILL.md`](../bmo-record-evidence/SKILL.md) (standalone default: `${BMO_EVIDENCE_DIR:-$HOME/bmo-evidence}/<repo>/<current-branch-slug>`).
- **`BASE_URL` (optional):** running app URL; required for browser scenarios.
- **`Repo scope` (optional):** criteria owned by `GIT_ROOT` when `UNIT_ID` spans 2+ repos.
- **`Target criteria` (optional — retry mode):** specific rewritten criterion/criteria to add and merge into an existing manifest and `$OUT/scenario.json`.

## 1. Read the criteria

Read the unit's **Acceptance criteria** in the plan—applying any **Revision** overrides for `UNIT_ID`—plus its scope and touchpoints. When `UNIT_ID` spans 2+ repos, scope strictly to the criteria owned by `GIT_ROOT` (from `Repo scope`, or by matching unit touchpoints to `GIT_ROOT`). When `Target criteria` is provided, process only those criteria. A criterion is checkable when it names a behavior a test or a person can observe.

**Done:** Every criterion in scope for `GIT_ROOT` is listed as checkable, or marked not checkable with the reason. A criterion that isn't checkable gets no invented check; the plan needs fixing first.

## 2. Pick the strongest check per criterion

Take the highest rung the repository supports:

| The criterion is… | Check | How |
|---|---|---|
| Seen by a person (a page, copy, a flow) | **Recording scenario** with an `assert` per claim | Run `node "$SKILLS_DIR/bmo-record-evidence/record.mjs" --check --out "$OUT" --base-url "$BASE_URL"` first (for browser criteria, `--base-url` is required—without it, `--check` skips the app-up probe and reports `recording: ready` even when no server runs; if no `BASE_URL` is available, drop a rung); proceed on `recording: ready` |
| Server or data behavior (a stored row, a refused request, a query result) | **Integration test** against a real database | [`../bmo-integration-tests/SKILL.md`](../bmo-integration-tests/SKILL.md), using the repo's existing harness |
| Pure logic (a formatter, a mapping, a rule) | **Unit test** | The repo's test runner and file conventions |

When a rung's harness is missing (`record.mjs --check` returns `recording: skipped` or `recording: blocked`, no integration setup, or no runnable app / `BASE_URL`), drop one rung and say which harness was missing. When the repo has no test runner or the unit is non-executable (docs or config only), use a direct shell/CLI check if one can test the criterion; otherwise record **`skipped (<reason>)`** (e.g. `skipped (no test runner)` or `skipped (non-executable unit)`) in the manifest rather than inventing a harness.

**Seen by a person means a scenario.** A toast, message, reload, or any other on-screen outcome gets a recording scenario; a unit or integration test can sit beside it as extra proof. **Simulate** what one browser can't do alone inside that one scenario: a `run` step between browser steps plays the other user or the race (bump the row's `updatedAt`, insert the competing record, expire the session), and a `block` step makes a request fail. The scenario rung drops only for a missing harness: `recording: skipped` or `blocked`, no `BASE_URL`, or a state no `run`, `block`, or browser step can reach. Name which one in the manifest.

**Done:** Every checkable criterion in scope has a check type (or an explicit `skipped (<reason>)` entry), every checkable criterion seen by a person has a scenario (or a dropped rung naming one of the reasons above), and every dropped rung names the missing harness.

## 3. Write the checks

Write test files in `GIT_ROOT` and write recording scenarios to `$OUT/scenario.json` following [`../bmo-record-evidence/scenario-format.md`](../bmo-record-evidence/scenario-format.md). Leave production code unchanged.

- Name each test for the behavior it proves, in plain words. The test name is what a reviewer reads first.
- Test through the surface the plan names (an exported function, a route, a page). When the plan introduces that surface, write against the name and signature the plan gives it.
- Seed only synthetic data, reuse the repo's fixtures and factories, keep assertions directly in each test body with fixed canned fakes, and handle authenticated browser scenarios per [`../bmo-record-evidence/SKILL.md#logins`](../bmo-record-evidence/SKILL.md#logins) (never hardcode credentials).
- Give every scenario `assert` a `label` that states its criterion.
- **Retry merge (`Target criteria` set):** Add new test cases alongside existing tests and merge new scenario steps into existing `$OUT/scenario.json` rather than overwriting earlier criteria's checks or steps.

**Done:** Every checkable criterion in scope has at least one written check, each check traces to a criterion, and production code is unchanged.

## 4. Prove each check red

Run every executable check on the current code. For a scenario, run:

```bash
node "$SKILLS_DIR/bmo-record-evidence/record.mjs" --scenario "$OUT/scenario.json" --side before --out "$OUT" --video off [--base-url "$BASE_URL"]
```

Pass `--base-url "$BASE_URL"` when the scenario has browser steps. `record.mjs` exits `0` whenever the scenario runs (passing, failing, or aborted)—inspect `$OUT/before.json` for its verdict. A non-zero exit (`1` setup/arg error, `3` Playwright missing, `4` missing secrets) is a broken harness, never a red check: fix the harness error or drop a rung.

A check is **red** when it fails for the reason the criterion predicts: a non-zero test/CLI exit with a failed assertion or refused request, or for a scenario, `$OUT/before.json` showing `aborted != null` or `passed < total` on the predicted assertion/element. When the plan introduces the surface, a missing export or route counts as red only for the surface the plan names.

**Behavior-preserving refactors (parity):** When the unit refactors existing behavior without changing observable outcomes, checks covering preserved behavior should pass on the base commit. Record them as **green on base (parity)** instead of `already true`; they must remain green after implementation.

For non-parity criteria, a check that passes is either wrong or proves the behavior already exists. Fix a wrong check and run it again. When the behavior truly exists, **delete the check file (or remove the scenario step) you just wrote** so no orphaned test remains in `GIT_ROOT`, and report that criterion as `already true`.

**Done:** Every executable check in scope ran on the current code and is red for its predicted reason, recorded as **green on base (parity)**, or deleted and reported as `already true`; any non-executable or no-runner criterion is marked `skipped (<reason>)`.

## 5. Write the checks manifest

Before taking `git hash-object` for the manifest, clean the written test files in `GIT_ROOT` so locked tests enter implementation clean:

1. Run `python3 "$SKILLS_DIR/bmo-block-reviewer/checks/run-checks.py" --repo "$GIT_ROOT" --base HEAD` and fix every `[issue]` and actionable `[style]` hit on your written test files (on exit `2`, continue).
2. Apply [`../bmo-no-comments/references/comment-hunter.md`](../bmo-no-comments/references/comment-hunter.md)'s keep-list to every comment you added in those test files: keep only justified keep-list comments and remove narrating or restating comments.
3. If cleanup edited any test file, re-run its check on the current code to confirm it stays red (or **green on base (parity)**) before hashing.

Always write a **Checks** section under `UNIT_ID` in `PLAN_PATH` (when `UNIT_ID` spans 2+ repos, label each heading `#### Checks (bmo-verifier — <repo>)`), listing checkable criteria in the table and any uncheckable criteria under `**Not checkable:**`. When `Target criteria` is set (retry), **update the existing `#### Checks` section in place** (merge new rows, refresh `**Locked files:**` hashes, and remove resolved items from `**Not checkable:**`) rather than appending a duplicate heading.

```markdown
#### Checks (bmo-verifier)
| Criterion | Check | Command | Base result |
|---|---|---|---|
| <criterion text> | `<test name>` in `<path>`, or scenario step `<label>` | `<command>` | <one-line failure, `green on base (parity)`, or `skipped (<reason>)`> |

**Locked files:** `<path>` `<git hash-object of the file>`, one per line, including `$OUT/scenario.json` when written (or `None` if all criteria were skipped).
**Not checkable:** <one line per uncheckable criterion with reason, or None>
**Already true / dropped rungs / skipped:** <one line each, or None>
```

**Done:** Written test files passed pre-lock hygiene (`run-checks.py --base HEAD` when available plus `bmo-no-comments` keep-list) and still match their recorded base result; the manifest covers every criterion in scope for `GIT_ROOT`, lists any uncheckable criteria under `**Not checkable:**`, and hashes every locked file. Report `PLAN_PATH` back to the caller.
