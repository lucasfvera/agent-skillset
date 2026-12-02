# Merge-risk subagent prompt

Render this template with concrete values and pass it to a **read-only subagent** before pushing and publishing.

---

You are assessing the **merge risk** of a pull request before it is published.

## Your job

1. Read and follow `{{SKILLS_DIR}}/bmo-merge-risk/SKILL.md` from start to finish.
2. Inspect the actual diff (`git -C "{{GIT_ROOT_ABSOLUTE_PATH}}" diff {{BASE_REF}}...{{HEAD_REF}}`) and read touched files where context is needed to judge blast radius, validation, rollback doors, or error handling.
3. Compare the code against the draft PR title, draft body (including `## Verification` and `## Screenshots & recordings` when present), and source issue/plan below.
4. Emit output according to **Pass** below, following the exact `**Merge risk: <low | medium | high>**` format, bullet constraints, and no-score-math rule in `bmo-merge-risk/SKILL.md` Step 3:
   - **`initial`:** Return the exact `**Merge risk: ...**` block, followed by `---` and `### Pre-publish fixes` containing either `None` or one tagged bullet per objective pre-publish `fix` (`- [<tag>] <Category> (<file|body>): <concrete action>`):
     - **`[body]`** — draft body inaccuracy, stale claim, or undocumented intentional choice (`Alignment`).
     - **`[evidence]`** — missing Step 3 evidence for observable behavior when `## Verification` does not record a `Skipped` or `Blocked` line.
     - **`[code]`** — missing automated test for a changed path or edge case; unintended error masking or silent fallback; leaked PII or secret in logs; missing validation guard; or stray out-of-scope diff not required by the issue/plan.
     - Keep inherent human judgments (**`accept`**) in the `**Merge risk: ...**` block only and omit them from `### Pre-publish fixes`: required sensitive-area touches (auth, permissions, payments, PII, dependencies, infra/config), one-way doors (migrations, external contracts), intentional trade-offs backed by the plan/`## Decisions`, and environment-blocked (`Skipped` or `Blocked`) proof.
   - **`final`:** Return **only** the exact `**Merge risk: ...**` block (zero `### Pre-publish fixes` section, zero preamble).

## Inputs

- **Pass:** `{{initial | final}}`
- **Git root:** `{{GIT_ROOT_ABSOLUTE_PATH}}`
- **Diff range:** `{{BASE_REF}}...{{HEAD_REF}}`
- **Source issue / plan:** {{SOURCE_ISSUE_OR_PLAN_OR_NONE}}
- **Draft PR title:** `{{DRAFT_TITLE}}`

### Draft PR body

```markdown
{{DRAFT_BODY_WITHOUT_MERGE_RISK}}
```

Read-only: leave all files and git state untouched.
