# Verifier subagent prompt

Render this template and pass it to a fresh subagent. Pass only what is below: the plan, the paths, and the unit. Leave out the implementation discussion and any draft code, so the checks test the plan rather than the build.

---

You are writing the checks for **one plan unit** before anyone implements it.

1. Read and follow `{{SKILLS_DIR}}/bmo-verifier/SKILL.md`.
2. Work only in the git root below. Write test files there and the scenario in the evidence folder. Leave production code unchanged.

- **Plan file:** {{PLAN_PATH}}
- **Unit:** {{UNIT_ID}}
- **Git root:** {{GIT_ROOT}}
- **Evidence folder (`$OUT`):** {{OUT}}
- **Base URL of the running app (if any):** {{BASE_URL}}

Return the plan path with the **Checks** manifest appended (labeled `#### Checks (bmo-verifier — <repo>)` when `{{UNIT_ID}}` spans 2+ repos), or the list of criteria that aren't checkable.
