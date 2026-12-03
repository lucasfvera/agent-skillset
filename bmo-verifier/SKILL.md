---
name: bmo-verifier
description: Writes the checks for one plan unit before any implementation, from its acceptance criteria alone, and proves each one fails on the current code.
disable-model-invocation: true
argument-hint: "[plan file and unit, e.g. .plans/x.plan.md U2]"
---

# Verifier

Write the checks first, from the plan alone. Each acceptance criterion gets one check, and every check must go **red** on the current code before anyone implements: a check that already passes proves nothing about the change. The implementer's job is then to turn them green without editing them.

The verifier works from a fresh context: the plan unit, the repository, and its test conventions. It never sees the implementer's reasoning or a draft of the code, so the checks test what the plan asked for, not what got built.

A human reviews these checks more closely than the implementation. Write each one so a reviewer can read it and see the behavior it proves.

**Inputs:** the plan file and unit id, the git root (`GIT_ROOT`) to work in, `SKILLS_DIR`, and the evidence folder `$OUT` defined in [`../bmo-record-evidence/SKILL.md`](../bmo-record-evidence/SKILL.md) for the current branch.

## 1. Read the criteria

Read the unit's **Acceptance criteria** in the plan, plus its scope and touchpoints. A criterion is checkable when it names a behavior a test or a person can observe.

**Done:** Every criterion is listed as checkable, or reported back as not checkable with the reason. A criterion that isn't checkable gets no invented check; the plan needs fixing first.

## 2. Pick the strongest check per criterion

Take the highest rung the repository supports:

| The criterion is… | Check | How |
|---|---|---|
| Seen by a person (a page, copy, a flow) | **Recording scenario** with an `assert` per claim | Run `node "$SKILLS_DIR/bmo-record-evidence/record.mjs" --check --out "$OUT" [--base-url "$BASE_URL"]` first; on `recording: ready`, follow [`../bmo-record-evidence/scenario-format.md`](../bmo-record-evidence/scenario-format.md) and write `scenario.json` to `$OUT` |
| Server or data behavior (a stored row, a refused request, a query result) | **Integration test** against a real database | [`../bmo-integration-tests/SKILL.md`](../bmo-integration-tests/SKILL.md), using the repo's existing harness |
| Pure logic (a formatter, a mapping, a rule) | **Unit test** | The repo's test runner and file conventions |

When a rung's harness is missing (`record.mjs --check` returns `recording: skipped` or `recording: blocked`, no integration setup, or no runnable app), drop one rung and say which harness was missing. When the repo has no test runner or the unit is non-executable (docs or config only), use a direct shell/CLI check if one can test the criterion; otherwise record `no test runner / non-executable unit — skipped` in the manifest rather than inventing a harness. A criterion seen by a person can take both a scenario and an integration test when the data behind the screen is the risky part.

**Done:** Every checkable criterion has a check type (or an explicit `no test runner / non-executable unit — skipped` entry), and every dropped rung names the missing harness.

## 3. Write the checks

- Name each test for the behavior it proves, in plain words. The test name is what a reviewer reads first.
- Test through the surface the plan names (an exported function, a route, a page). When the plan introduces that surface, write against the name and signature the plan gives it.
- Seed only synthetic data, and reuse the repo's fixtures and factories.
- Give every scenario `assert` a `label` that states its criterion.

**Done:** Every checkable criterion has a written check, and each check traces to exactly one criterion.

## 4. Prove each check red

Run every executable check on the current code. For a scenario, run:

```bash
node "$SKILLS_DIR/bmo-record-evidence/record.mjs" --scenario "$OUT/scenario.json" --side before --out "$OUT" --video off [--base-url "$BASE_URL"]
```

Pass `--base-url "$BASE_URL"` when the scenario has browser steps. `record.mjs` always exits `0`, so inspect `$OUT/before.json` for its verdict.

A check is **red** when it fails for the reason the criterion predicts: a non-zero test/CLI exit with a failed assertion or refused request, or for a scenario, `$OUT/before.json` showing `aborted != null` or `passed < total` on the predicted assertion/element. When the plan introduces the surface, a missing export or route counts as red only for the surface the plan names.

**Behavior-preserving refactors (parity):** When the unit refactors existing behavior without changing observable outcomes, checks covering preserved behavior should pass on the base commit. Record them as **green on base (parity)** instead of `already true`; they must remain green after implementation.

For non-parity criteria, a check that passes is either wrong or proves the behavior already exists. Fix a wrong check and run it again. When the behavior truly exists, report that criterion as already true.

**Done:** Every executable check ran on the current code and is red for its predicted reason, recorded as **green on base (parity)** for a refactor criterion, or reported as already true; any non-executable / no-runner criterion is marked `no test runner / non-executable unit — skipped`.

## 5. Write the checks manifest

Append a **Checks** section under the unit in the plan file (when `Un` spans 2+ repos, label each heading `#### Checks (bmo-verifier — <repo>)`):

```markdown
#### Checks (bmo-verifier)
| Criterion | Check | Command | Base result |
|---|---|---|---|
| <criterion text> | `<test name>` in `<path>`, or scenario step `<label>` | `<command>` | <one-line failure, `green on base (parity)`, or `no test runner / non-executable unit — skipped`> |

**Locked files:** `<path>` `<git hash-object of the file>`, one per line, including `$OUT/scenario.json` when written (or `None` if all criteria were skipped).
**Not checkable / already true / dropped rungs / skipped:** <one line each, or None>
```

**Done:** The manifest lists every criterion, and every locked file has its hash. Report the plan path back to the caller.
