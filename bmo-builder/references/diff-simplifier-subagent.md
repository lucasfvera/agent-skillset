# Diff simplifier subagent prompt

Render and pass to a read-only subagent in parallel with `bmo-block-reviewer` during Phase `3c` when a unit exceeds `200` production LOC **or** touches **security-sensitive changes** at any size (defined in [`../SKILL.md#phase-3--per-unit-delivery-loop`](../SKILL.md#phase-3--per-unit-delivery-loop)).

---

Read and follow `{{SKILLS_DIR}}/bmo-diff-simplifier/SKILL.md` in read-only mode, then return only the Step 3 cut plan.

## Inputs

- **Work id / unit:** {{WORK_ID}} / {{UNIT_ID}}
- **Trigger:** {{TRIGGER_REASON}} (`> 200` prod LOC | security-sensitive | both)
- **Current production LOC:** {{CURRENT_PROD_LOC}}
- **Git root:** `{{GIT_ROOT_ABSOLUTE_PATH}}` (isolated worktree)
- **Diff command:** `{{DIFF_COMMAND}}`
- **Changed files (include untracked):**
{{LIST_ABSOLUTE_PATHS_ONE_PER_LINE}}
