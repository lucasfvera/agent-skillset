# PR body format

The PR body's pieces, its two layouts, and its pruning rules, shared by [`bmo-pr`](../SKILL.md) and [`bmo-pr-brief`](../../bmo-pr-brief/SKILL.md). Keep the body shorter than the diff.

**Layout:** when the repository has a PR template, use [Repository template](#repository-template); otherwise use the [Default template](#default-template). The pieces and pruning rules are the same in both. A PR template is a file named `pull_request_template` in any letter case, with no extension or `.md` / `.txt`, in `.github/`, `docs/`, or the repository root, or a file inside a `pull_request_template/` folder in one of those places (with several, use the one whose headings the PR already follows, else the first), per [GitHub's template rules](https://docs.github.com/en/communities/using-templates-to-encourage-useful-issues-and-pull-requests/about-issue-and-pull-request-templates#pull-request-templates).

## Default template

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
<When recording was Skipped or Blocked, replace Before/After with that single line — see Pruning rules.>

</details>

## Screenshots & recordings
<!-- Top-level section (same level as Merge risk). Include ONLY when at least one screen recording or screenshot is attached; omit this entire section otherwise. -->
<attached video or | Before | After | screenshot table>

## Merge risk
<the **Merge risk: ...** block the merge-risk subagent returned, verbatim>
```

## Repository template

The template's headings are the **frame**: keep every applicable heading it has, with its exact name and in its order, and fill each one with the pieces from the default template:

| Template heading | Gets |
|---|---|
| The overview (its first heading, such as "Scope of the change" or "Summary") | The opening sentences and stack line, then the criterion table as `### Verification` (checks manifest only, when the template has no testing/verification heading), then the `More details` accordion |
| Testing or verification | The Verification piece (criterion table with a checks manifest, or 1–2 short proof / `Skipped` / `Blocked` lines without) — omit `## Verification` inside `More details` |
| A checklist | Each item ticked or answered on its own line, in one short phrase. An item asking how you tested points to Verification. |
| Context or links | `Fixes #<n>` and any out-of-scope note, one line each |
| Screenshots or media | The media from [`attach-media.md`](../attach-media.md), under the template's own heading name |

Then add `## Merge risk` last. Add `## Screenshots & recordings` before it only when media is attached and the template has no media heading. Every other piece sits inside a template heading, so the kept frame headings plus those additions are the body's only top-level headings.

Write answers in place of the template's prompt text, strip its instructional HTML comments while keeping machine-read markers and trailers, and drop sections the template marks optional when they don't apply. If the template has no markdown headings (prompt text, checklist, or trailers only), use the [Default template](#default-template) layout while carrying the template's checklist, machine-read markers, and trailers.

## Pruning rules

- **Opening:** One sentence for what changes and 1–2 for why, in either layout. Code names, file paths, edge cases and per-form detail go in `More details` or are cut.
- **Screenshots & recordings:** Place every screen recording and screenshot outside `More details`, under `## Screenshots & recordings` (at the same heading level as `## Merge risk`) or under the repository template's own media heading. Omit the section when there are no screen recordings or screenshots (including when capture was `Skipped` or `Blocked`).
- **Accordion (`More details`):** Leave a blank line after `</summary>` and before `</details>` so GitHub renders Markdown inside it; omit the `<details>` block when none of sketch, `## Decisions`, or `## Verification` apply.
- **Sketch (optional):** Load [`sketches.md`](sketches.md) only when control flow, UI hierarchy, module layout, or cross-service interaction changed in a way the opening sentences hide; include at most one compact sketch (≤ 12 lines).
- **Decisions:** Write plain-English trade-offs only (`Choice over alternative — why`), max 3 short bullets (≤ 20 words each), free of file lists, symbol names, or exit codes. Omit `## Decisions` when no real alternative was rejected.
- **Verification (with a checks manifest):** Reviewers read this before the code, so place it in the repository template's testing/verification heading when one exists; otherwise place it right after the opening sentences (and the `Part i of k` stack line, if any) — top-level `## Verification` in the default template, or `### Verification` inside a repository template's overview heading. Write it as a table: `| Criterion | Check | Before | After |`. One row per criterion, in plain words: the check is the test name or scenario label, Before is the base result the manifest recorded (red or green-on-base parity), After is the result on `HEAD`. When the manifest records a check as `pruned after green ([test-adds-real-value])`, name a surviving check only when it directly exercises that criterion's contract (a caller test or compiler check does not prove an unimported export); otherwise describe what was verified without naming any deleted test case or file and report `After` as `verified green; pruned as static check ([test-adds-real-value])`. List criteria recorded as already true, not checkable, or skipped below the table, one line each. Place any `bmo-pr` Step 3 or [`attach-media.md`](../attach-media.md) `Skipped` or `Blocked` line directly below the table — never add a second `## Verification` inside `More details`.
- **Verification (without a checks manifest):** Place it in the repository template's testing/verification heading when one exists (omitting `## Verification` inside `More details`), otherwise place `## Verification` inside `More details`. Keep it to 1–2 short lines (omit `**Before:**` on net-new additions). Use observed before/after assertion counts when present; replace `**Before:**`/`**After:**` with the single `Skipped` or `Blocked` line when capture was skipped or blocked; otherwise write concise test, CI, or behavior proof.
- **Failures outside the diff:** A check that also fails on the base gets one line naming the suite and saying the base fails the same way.
- **Merge risk:** Place the `**Merge risk: ...**` block the `bmo-pr` Step 5 merge-risk subagent returned verbatim at the end under top-level `## Merge risk`. A body without that returned block is a draft, not ready to publish.
- **Brevity & tone:** Omit raw shell command invocations, CLI flags, exit-code logs, test totals, file-by-file walkthroughs, and `N/A` placeholder sections. Keep prose direct and free of tool-marketing footers.
