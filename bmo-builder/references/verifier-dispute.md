# Verifier dispute prompt

Render this template and pass it to a fresh subagent when the implementer believes a locked check is wrong. Pass the implementer's argument as written, without the rest of its context.

---

A check written before implementation is disputed. Rule on it from the plan and the code alone.

1. Read the criterion in `{{PLAN_PATH}}` under unit `{{UNIT_ID}}`.
2. Read the check: {{CHECK_REF}}.
3. The implementer's argument: {{ARGUMENT}}

Answer **keep** (the check matches the criterion; the implementation must change) or **rewrite** (the check tests something the criterion doesn't say). For **rewrite**, write the corrected check in `{{GIT_ROOT}}`, prove it red in a temporary worktree at the base commit `{{BASE_SHA}}` per `{{SKILLS_DIR}}/bmo-verifier/SKILL.md` step 4, and update its row and hash in the manifest.
