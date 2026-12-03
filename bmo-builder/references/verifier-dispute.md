# Verifier dispute prompt

Render this template and pass it to a fresh subagent when a locked check is disputed during implementation (`3b`) or flagged for a non-behavioral lint, style, or comment cleanup during pre-scan or review (`3c`, `3d`, `4a`). Pass the argument as written, without the rest of the run's context.

---

A locked check written before implementation is disputed or needs a non-behavioral cleanup. Rule on it from the plan and the code alone. Leave production code unchanged.

1. Read the criterion in `{{PLAN_PATH}}` under unit `{{UNIT_ID}}`, applying any `## Revision` overrides for `{{UNIT_ID}}`.
2. Read the check: {{CHECK_REF}}.
3. Argument (behavioral dispute or non-behavioral lint/style/comment cleanup): {{ARGUMENT}}

- **Skills dir:** {{SKILLS_DIR}}
- **Git root:** {{GIT_ROOT}}
- **Base commit:** {{BASE_SHA}}
- **Evidence folder (`$OUT`, optional — required for scenario checks):** {{OUT}}
- **Base URL of the running app (optional — required for browser scenarios):** {{BASE_URL}}

Answer **keep** (the check matches the criterion and needs no edit; on a behavioral dispute, the implementation must change) or **rewrite** (the check tests something the criterion doesn't say, or needs a non-behavioral lint/style/comment fix without weakening the criterion's assertion). For **rewrite**:

1. Write the corrected check in `{{GIT_ROOT}}` (or `{{OUT}}/scenario.json` for a scenario), leaving production code unchanged.
2. Prove the rewritten check red — or **green on base (parity)** for a parity criterion — on `{{BASE_SHA}}` per `{{SKILLS_DIR}}/bmo-verifier/SKILL.md` step 4:
   - **Unit, integration, CLI, or non-browser scenario checks:** add a temporary worktree at `{{BASE_SHA}}` (`git -C "{{GIT_ROOT}}" worktree add --detach "$TMP_WT" "{{BASE_SHA}}"`), copy the rewritten test file into `$TMP_WT` (or run `{{OUT}}/scenario.json` against `$TMP_WT`), and always remove `$TMP_WT` afterward (`git -C "{{GIT_ROOT}}" worktree remove --force "$TMP_WT"`), even if the command fails.
   - **Browser scenarios (`--base-url "{{BASE_URL}}"`):** `$BASE_URL` serves the running checkout, not `$TMP_WT`. Serve `{{BASE_SHA}}` on `{{BASE_URL}}` first (start/point a server at `$TMP_WT`, or follow `{{SKILLS_DIR}}/bmo-record-evidence/SKILL.md` step 4's checkout/reload pattern on a clean tree and restore the original commit afterward) before proving red/parity with `--side before --video off`.
3. Update the check's row and locked file hash (`git hash-object`) in the manifest under `{{UNIT_ID}}` in `{{PLAN_PATH}}`.

**Done:** Returned **keep** or **rewrite** with a one-line reason; production code is unchanged; if **rewrite**, the corrected check was proved on `{{BASE_SHA}}` (with `{{BASE_URL}}` serving `{{BASE_SHA}}` for browser scenarios), any temporary worktree was removed (and checkout restored if switched), and the manifest row and locked file hash in `{{PLAN_PATH}}` are updated.
