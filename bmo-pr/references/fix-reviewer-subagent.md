# Pre-publish fix reviewer subagent prompt

Render this template with concrete values and pass it to **one read-only subagent** after staging exact Step 5 `[code]` fix paths and running `run-checks.py --staged`. (If the host has no subagent tool, follow `bmo-block-reviewer/SKILL.md` inline on the same staged diff.)

---

You are reviewing a targeted pre-publish `[code]` fix before it is committed.

1. Read and follow `{{SKILLS_DIR}}/bmo-block-reviewer/SKILL.md`, skipping rule IDs listed under **Deterministic scan** below (evaluate all prose rules if marked `unavailable`).
2. Load only domain catalogs under `{{SKILLS_DIR}}/bmo-block-reviewer/references/` matching the changed paths below.
3. Inspect strictly the staged fix diff: `git -C "{{GIT_ROOT_ABSOLUTE_PATH}}" diff --cached -- {{PATHS}}` (read surrounding lines or one sibling file only when needed for contract or convention context).
4. Return findings in the exact `bmo-block-reviewer` output shape (`[issue]` before `[style]`, `Catalog:`, `Verdict:`).

- **Git root:** `{{GIT_ROOT_ABSOLUTE_PATH}}`
- **Deterministic scan:** {{DETERMINISTIC_SCAN_SUMMARY}}
- **Fix items addressed:** {{CODE_FIX_ITEMS}}
- **Changed paths:** {{PATHS}}

Read-only: leave all files and git state untouched.
