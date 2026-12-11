# PR body format

Default PR body template and pruning rules shared by [`bmo-pr`](../SKILL.md) and [`bmo-pr-brief`](../../bmo-pr-brief/SKILL.md). Keep the body shorter than the diff.

## Template

```markdown
<1 sentence: what changes at the behavior level, without file lists or flag names.>

<1–2 sentences: why — who needs it and what fails or stays blocked without it. Link the issue or design doc when present.>

<Stacked PRs only: Part i of k — depends on #<prev> and/or followed by #<next>.>

<With a checks manifest only: place top-level ## Verification criterion table here and omit ## Verification inside More details.>

<details>
<summary>More details</summary>

<Optional sketch — see Pruning rules>

## Decisions
- **<Choice> over <rejected alternative>:** <1 short plain-English reason> (<doc/issue link if any>).

## Verification
- **Before:** <prior observed output or failing behavior>
- **After:** <observed assertion counts, or test/CI proof>
<When recording was Skipped or Blocked, replace Before/After with that single line — see Pruning rules for bmo-pr-brief.>

</details>

## Screenshots & recordings
<!-- Top-level section (same level as Merge risk). Include ONLY when at least one screen recording or screenshot is attached; omit this entire section otherwise. -->
<attached video, | Before | After | screenshot table, or existing PR visuals>

## Merge risk
<verbatim **Merge risk: ...** block>
```

## Pruning rules

- **Screenshots & recordings:** Place every screen recording and screenshot at the top level under `## Screenshots & recordings` (outside `More details`, at the same heading level as `## Merge risk`). Omit the entire `## Screenshots & recordings` section when there are no screen recordings or screenshots (including when capture was `Skipped` or `Blocked`).
- **Accordion (`More details`):** Leave a blank line after `</summary>` and before `</details>` so GitHub renders Markdown inside it; omit the `<details>` block when none of sketch, `## Decisions`, or `## Verification` apply.
- **Sketch (optional):** Load [`sketches.md`](sketches.md) only when control flow, UI hierarchy, module layout, or cross-service interaction changed in a way the opening sentences hide; include at most one compact sketch (≤ 12 lines).
- **Decisions:** Write plain-English trade-offs only (`Choice over alternative — why`), max 3 short bullets (≤ 20 words each), free of file lists, symbol names, or exit codes. Omit `## Decisions` when no real alternative was rejected.
- **Verification (with a checks manifest):** Reviewers read this before the code, so place `## Verification` at the top level, right after the opening sentences (and the `Part i of k` stack line, if any), as a table: `| Criterion | Check | Before | After |`. One row per criterion, in plain words: the check is the test name or scenario label, Before is the base result the manifest recorded (red or green-on-base parity), After is the result on `HEAD`. List criteria recorded as already true, not checkable, or skipped below the table, one line each. Place any `bmo-pr` Step 3 or [`attach-media.md`](../attach-media.md) `Skipped` or `Blocked` line directly below the table — never add a second `## Verification` inside `More details`.
- **Verification (without a checks manifest):** Place `## Verification` inside `More details`, kept to 1–2 short lines (omit `**Before:**` on net-new additions). Use observed before/after assertion counts when present; in `bmo-pr`, replace `**Before:**`/`**After:**` with the single `Skipped` or `Blocked` line when capture was skipped or blocked; otherwise write concise test, CI, or behavior proof. In `bmo-pr-brief`, keep diff-verified test/CI proof alongside any author-recorded `Skipped`/`Blocked` visual-capture line instead of replacing it, and omit `## Verification` when none exist.
- **Merge risk:** Place the verbatim `**Merge risk: ...**` block at the end under top-level `## Merge risk`.
- **Brevity & tone:** Omit raw shell command invocations, CLI flags, exit-code logs, file-by-file walkthroughs, and `N/A` placeholder sections. Keep prose direct and free of tool-marketing footers.
