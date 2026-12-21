---
name: bmo-diff-simplifier
description: Audits a diff for removable production LOC via upstream reuse, DRY consolidation, and KISS cuts while preserving behavior.
disable-model-invocation: true
argument-hint: "[optional pr number/url or base ref]"
---

# Diff simplifier (`bmo-diff-simplifier`)

Read-only audit that identifies production lines to delete or simplify while preserving observable behavior, accessibility, contrast, SSR/hydration safety, and test coverage. Runs standalone (`/bmo-diff-simplifier [pr | base]`) or as a read-only subagent in [`bmo-builder`](../bmo-builder/SKILL.md#phase-3--per-unit-delivery-loop) Phase `3c` when a unit exceeds `200` production LOC (excluding tests, lockfiles, snapshots, SVGs, and generated files) **or** touches **security-sensitive changes** at any size (defined in `bmo-builder`).

## 1. Measure the diff and inspect source

1. **Load diff and production LOC per file** (excluding `*.test.*`, `*.spec.*`, `*_test.go`, lockfiles, snapshots, `*.svg`, and generated files):
   - **Subagent handoff:** Run the provided diff command (`git -C "<GIT_ROOT>" diff` + untracked files, or `<base>...HEAD`) with `--numstat`.
   - **Standalone PR (`<number|url>`):** Run `gh pr diff <pr>` and `gh pr view <pr> --json files`.
   - **Standalone branch (`[base]`, default `main`):** Run `git diff --numstat origin/<base>...HEAD` plus any uncommitted changes.
2. **Ground against real source:** For every new file, framework override/eject, wrapper, helper module, security-sensitive hunk, or diff hunk `> 50` production LOC, read the actual upstream library/framework source (`node_modules`, base theme, stdlib) or closest sibling file in the repo to verify what already exists.

**Done:** Every changed production file is accounted for with its `--numstat` LOC, and every new override, helper, security-sensitive hunk, or `> 50`-LOC hunk has been checked against real upstream or sibling files on disk.

## 2. Audit four passes (in order)

1. **Reuse ladder (`configure/style → wrap → custom`):**
   - Replace full overrides or custom modules with config/styling alone, or shrink them to thin wrappers around upstream components/functions.
   - Replace hand-rolled loops, listeners, state timers, or parsers with built-in framework primitives, native platform APIs, or stdlib helpers.
   - Drop newly added dependencies or lockfile entries made redundant by removing custom imports.
2. **DRY (in-diff repetition):**
   - Consolidate repeated style rules, inherited declarations, duplicated hooks/branches, and lookup-table entries that match default transforms (such as identity casing).
3. **KISS (indirection & dead code):**
   - Inline single-use wrappers that add no reuse or testability boundary.
   - Flag any added helper, style rule, dependency, or build target without a **live caller** in this diff.
   - Trim speculative fallbacks and redundant guards not backed by a concrete failure mode (keeping real contract, accessibility, contrast, and SSR guards).
4. **Diff churn:**
   - Leave untouched blocks in place so the diff contains only intentional edits.

**Done:** Every candidate cut names a read file path and symbol/line from this workspace (zero cuts from memory), respects repo lint/typecheck/accessibility constraints, and rates any cut depending on private library internals as `high` fragility.

## 3. Emit the cut plan

Order rows by largest safe LOC saved. When total `low`/`medium`-fragility savings are `< 25` production LOC (and no cut replaces custom security-sensitive logic with a platform/stdlib primitive), output only the `Production LOC` line and `Verdict: lean — no meaningful cuts`.

```markdown
**Production LOC:** <current> → ~<projected> (-<saved>, -<pct>%)

| Target | Action | Verified source | Est. LOC | Fragility |
|--------|--------|-----------------|---------:|-----------|
| `<path>` | delete / wrap / reuse / consolidate / inline — <short change> | `<file:symbol>` | -<N> | low / medium / high — <trade-off> |

### Notes (only for cuts needing multi-step instructions or caveats)
1. **<Target>:** <constraint or edge case the orchestrator must verify before applying>.

Verdict: <trim before commit | lean — no meaningful cuts>
```

**Done:** Output matches the template; every cut cites a verified workspace path/symbol and fragility level; repository files remain untouched.
