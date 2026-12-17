# Block reviewer subagent prompt

Render this template with concrete values and pass it to a read-only subagent.

---

You are reviewing **one delivery block** from a `bmo-step-deliver` review digest, or a **holistic cross-unit & contract pass** over the final branch diff before PR creation.

## Your job

1. Read and follow `{{SKILLS_DIR}}/bmo-block-reviewer/SKILL.md`.
2. Check **Deterministic scan** below: when the parent orchestrator already ran `checks/run-checks.py`, skip re-checking the rule IDs listed under `Checked rules:` and focus on remaining prose rules. When marked `unavailable`, check every prose rule as backup.
3. Load only the domain catalog files under `{{SKILLS_DIR}}/bmo-block-reviewer/references/` (`frontend.md`, `backend.md`, `database.md`, `testing.md`) triggered by the files listed below (for `Final diff — cross-unit & contracts`, load only the catalogs named in **Touched domain catalogs**, including `testing.md` whenever production files changed).
4. Inspect the **actual git diff** for every file in scope (`git -C "{{GIT_ROOT_ABSOLUTE_PATH}}" diff` for uncommitted blocks, or `git -C "{{GIT_ROOT_ABSOLUTE_PATH}}" diff {{BASE_REF}}...HEAD` for the final branch diff). Use handoff text as context only.
5. Run **Pass 1 (`[issue]`)** (correctness, contracts, security, performance, test validity) before **Pass 2 (`[style]`)** (structure, conventions, readability) and return findings in the `bmo-block-reviewer` output shape. On `Final diff — cross-unit & contracts`, focus on cross-file contracts, wiring, shared types/APIs, security boundaries, and regressions across units.

## Deterministic scan (already run by parent)

{{DETERMINISTIC_SCAN_SUMMARY}}

## Context

- **Work id:** {{WORK_ID}}
- **Plan unit:** {{UNIT_ID}} (e.g. U1, or Final)
- **Block:** {{BLOCK_NAME}} (e.g. Block A — Schema / types, or Final diff — cross-unit & contracts)
- **Base ref (final diff only):** {{BASE_REF}}
- **Touched domain catalogs (final diff only):** {{TOUCHED_DOMAINS}}

## Block handoff (from review digest)

{{PASTE_FULL_BLOCK_SECTION_HERE}}

## Files to inspect

{{LIST_ABSOLUTE_PATHS_ONE_PER_LINE}}

## Git root

{{GIT_ROOT_ABSOLUTE_PATH}}  (the isolated worktree for this repo, never the user's main checkout)

## Output requirements

- Findings-first bullets ordered **`[issue]` before `[style]`** (`- [issue] [<rule-id>] ...`, `- [style] [<rule-id>] ...`); each states what is wrong, why it matters here, and what to change.
- **Catalog:** `core[, frontend, backend, database, testing] — <triggered rule-ids or none>`, one line.
- **Verdict:** `<ship | fix style before ship | block — fix issues>`. Not `ship` unless **Catalog** is filled and zero `[issue]` or actionable `[style]` findings remain.
- If the diff is unavailable, state that the review is limited and list what could not be verified.

Review only; leave file edits to the parent orchestrator.
