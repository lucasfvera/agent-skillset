# Verifier dispute prompt

Render this template and pass it to a fresh subagent **strictly for behavioral edits** to a locked check (changing, relaxing, skipping, or deleting any existing assertion, query/matcher, expected value, test input, setup/fixture, mock/fake contract, test body/case, or `$OUT/scenario.json` step — other than reviewer-authorized post-green pruning below, and whenever in doubt). Non-behavioral edits to locked test files (never `$OUT/scenario.json`: removing narrating comments, pure formatting/lint/import/type-only nits, pure `it(...)` / `describe(...)` / test-function title renames such as `[test-names-describe-behavior]` changing only the title with zero changes to modifiers, test body, setup, fixtures, queries, or assertions, or adding *new* test cases without altering, skipping, or relaxing any existing test body, assertion, query/matcher, expected value, input, setup/fixture, or mock/fake contract) are handled directly by the builder parent per [`../SKILL.md`](../SKILL.md) (confirming pre-edit diff preserves every existing test body, assertion, query/matcher, fixture, and mock contract, verifying exit `0` with all existing cases executed, and logging `non-behavioral hash refresh: <reason>` in `Un`'s manifest). Reviewer-authorized post-green pruning of locked test cases or files explicitly flagged **for deletion** under `[test-adds-real-value]` by an independent `3c`/`4a` reviewer subagent (never `3b`, never `$OUT/scenario.json`) is likewise handled directly by the builder parent per [`../SKILL.md`](../SKILL.md), never via a dispute subagent (findings flagged **to strengthen** still route here when rewriting an existing assertion). Pass the argument as written, without the rest of the run's context.

---

A locked check written before implementation has a **behavioral dispute**. Rule on it from the plan and the code alone. Leave production code unchanged.

1. Read the criterion in `{{PLAN_PATH}}` under unit `{{UNIT_ID}}`, applying any `## Revision` overrides for `{{UNIT_ID}}`.
2. Read the check: {{CHECK_REF}}.
3. Behavioral dispute argument: {{ARGUMENT}}

- **Skills dir:** {{SKILLS_DIR}}
- **Git root:** {{GIT_ROOT}}
- **Base commit:** {{BASE_SHA}}
- **Evidence folder (`$OUT`, optional — required for scenario checks):** {{OUT}}
- **Base URL of the running app (optional — required for browser scenarios):** {{BASE_URL}}

Answer **keep** (the check matches the criterion and the implementation must change) or **rewrite** (the check tests something the criterion doesn't say, or its assertion/mock contract is flawed for that criterion). For **rewrite**:

1. Write the corrected check in `{{GIT_ROOT}}` (or `{{OUT}}/scenario.json` for a scenario), leaving production code unchanged.
2. Prove the rewritten check red — or **green on base (parity)** for a parity criterion — on `{{BASE_SHA}}` per `{{SKILLS_DIR}}/bmo-verifier/SKILL.md` step 4:
   - **Unit, integration, CLI, or non-browser scenario checks:** add a temporary worktree at `{{BASE_SHA}}` (`git -C "{{GIT_ROOT}}" worktree add --detach "$TMP_WT" "{{BASE_SHA}}"`), copy the rewritten test file into `$TMP_WT` (or run `{{OUT}}/scenario.json` against `$TMP_WT`), and always remove `$TMP_WT` afterward (`git -C "{{GIT_ROOT}}" worktree remove --force "$TMP_WT"`), even if the command fails.
   - **Browser scenarios (`--base-url "{{BASE_URL}}"`):** `$BASE_URL` serves the running checkout, not `$TMP_WT`. Serve `{{BASE_SHA}}` on `{{BASE_URL}}` first (start/point a server at `$TMP_WT`, or follow `{{SKILLS_DIR}}/bmo-record-evidence/SKILL.md` step 4's checkout/reload pattern on a clean tree and restore the original commit afterward) before proving red/parity with `--side before --video off`.
3. Update the check's row and locked file hash (`git hash-object`) in the manifest under `{{UNIT_ID}}` in `{{PLAN_PATH}}`.

**Done:** Returned **keep** or **rewrite** with a one-line reason; production code is unchanged; if **rewrite**, the corrected check was proved on `{{BASE_SHA}}` (with `{{BASE_URL}}` serving `{{BASE_SHA}}` for browser scenarios), any temporary worktree was removed (and checkout restored if switched), and the manifest row and locked file hash in `{{PLAN_PATH}}` are updated.
