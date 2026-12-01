# Diff simplifier subagent prompt

Render and pass to a read-only subagent in parallel with `bmo-block-reviewer` during Phase `3b` when a unit exceeds `150` production LOC.

---

Read and follow `{{SKILLS_DIR}}/bmo-diff-simplifier/SKILL.md` in read-only mode, then return only the Step 3 cut plan.

## Inputs

- **Work id / unit:** {{WORK_ID}} / {{UNIT_ID}}
- **Current production LOC:** {{CURRENT_PROD_LOC}}
- **Git root:** `{{GIT_ROOT_ABSOLUTE_PATH}}` (isolated worktree)
- **Diff command:** `{{DIFF_COMMAND}}`
- **Changed files (include untracked):**
{{LIST_ABSOLUTE_PATHS_ONE_PER_LINE}}
