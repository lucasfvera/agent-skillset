# Verifier dispute prompt

Render this template and pass it to a fresh subagent when the implementer believes a locked check is wrong. Pass the implementer's argument as written, without the rest of its context.

---

A check written before implementation is disputed. Rule on it from the plan and the code alone. Leave production code unchanged.

1. Read the criterion in `{{PLAN_PATH}}` under unit `{{UNIT_ID}}`.
2. Read the check: {{CHECK_REF}}.
3. The implementer's or reviewer's argument: {{ARGUMENT}}

- **Git root:** {{GIT_ROOT}}
- **Base commit:** {{BASE_SHA}}
- **Evidence folder (`$OUT`, optional — required for scenario checks):** {{OUT}}
- **Base URL of the running app (optional — required for browser scenarios):** {{BASE_URL}}

Answer **keep** (the check matches the criterion; the implementation must change) or **rewrite** (the check tests something the criterion doesn't say, or needs a non-behavioral lint/style/comment fix without weakening the criterion's assertion). For **rewrite**:
1. Write the corrected check in `{{GIT_ROOT}}` (or `{{OUT}}/scenario.json` for a scenario), leaving production code unchanged.
2. Add a temporary worktree at `{{BASE_SHA}}` (`git -C "{{GIT_ROOT}}" worktree add --detach "$TMP_WT" "{{BASE_SHA}}"`) and prove the rewritten check red — or green on base for a parity criterion — per `{{SKILLS_DIR}}/bmo-verifier/SKILL.md` step 4 (copying the rewritten test file into `$TMP_WT`, or running `{{OUT}}/scenario.json` against it). Always remove `$TMP_WT` afterward (`git -C "{{GIT_ROOT}}" worktree remove --force "$TMP_WT"`), even if the command fails.
3. Update the check's row and locked file hash (`git hash-object`) in the manifest under `{{UNIT_ID}}` in `{{PLAN_PATH}}`.

**Done:** Returned **keep** or **rewrite** with a one-line reason; production code is unchanged; if **rewrite**, the corrected check was proved on `{{BASE_SHA}}`, the temporary worktree was removed, and the manifest row and locked file hash in `{{PLAN_PATH}}` are updated.
