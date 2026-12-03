# Verifier subagent prompt

Render this template and pass it to a fresh subagent. Pass only what is below: the plan, the paths, the unit, and optional scope or retry targets. Leave out the implementation discussion and any draft code, so the checks test the plan rather than the build.

---

You are writing the checks for **one plan unit** before anyone implements it.

1. Read and follow `{{SKILLS_DIR}}/bmo-verifier/SKILL.md`.
2. Read unit `{{UNIT_ID}}` in `{{PLAN_PATH}}` and apply any `## Revision` overrides for `{{UNIT_ID}}`.
3. Work only in the git root below. Write test files there and the scenario in the evidence folder. Leave production code unchanged.

- **Plan file:** {{PLAN_PATH}}
- **Unit:** {{UNIT_ID}}
- **Git root:** {{GIT_ROOT}}
- **Evidence folder (`$OUT`):** {{OUT}}
- **Base URL of the running app (optional — required for browser scenarios):** {{BASE_URL}}
- **Repo scope / criteria for this repo (optional — required when `{{UNIT_ID}}` spans 2+ repos):** {{REPO_SCOPE}}
- **Target criteria (optional — retry only; merge into existing manifest and `$OUT/scenario.json`):** {{TARGET_CRITERIA}}

Return the plan path with the **Checks** manifest written or updated under `{{UNIT_ID}}` (labeled `#### Checks (bmo-verifier — <repo>)` when `{{UNIT_ID}}` spans 2+ repos), listing checkable criteria in the table and any uncheckable criteria under `**Not checkable:**`.
