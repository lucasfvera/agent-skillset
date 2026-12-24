# Block reviewer subagent prompt

Render this template with concrete values and pass it to a read-only subagent. During Phase `4a`, spawn `Final diff — cross-unit & contracts` always, and spawn `Final diff — security` in parallel whenever the branch diff touches **security-sensitive changes** (defined in [`../SKILL.md#phase-3--per-unit-delivery-loop`](../SKILL.md#phase-3--per-unit-delivery-loop)).

---

You are reviewing **one delivery block** from a `bmo-step-deliver` review digest, a **holistic cross-unit & contract pass** (`Final diff — cross-unit & contracts`), or a **dedicated adversarial security pass** (`Final diff — security`) over the final branch diff before PR creation.

## Your job

1. Read and follow `{{SKILLS_DIR}}/bmo-block-reviewer/SKILL.md`.
2. Check **Deterministic scan** below: when the parent orchestrator already ran `checks/run-checks.py`, skip re-checking the rule IDs listed under `Checked rules:` and focus on remaining prose rules. When marked `unavailable`, check every prose rule as backup.
3. Load only the domain catalog files under `{{SKILLS_DIR}}/bmo-block-reviewer/references/` (`frontend.md`, `backend.md`, `database.md`, `go.md`, `testing.md`) triggered by the files listed below. For `Final diff — cross-unit & contracts` and `Final diff — security`, apply the Core rules in `{{SKILLS_DIR}}/bmo-block-reviewer/SKILL.md` and load only the catalogs named in **Touched domain catalogs** (including `testing.md` whenever production files changed).
4. Inspect the **actual git diff** for every file in scope (`git -C "{{GIT_ROOT_ABSOLUTE_PATH}}" diff` for uncommitted blocks, or `git -C "{{GIT_ROOT_ABSOLUTE_PATH}}" diff {{BASE_REF}}...HEAD` for the final branch diff). Use handoff text as context only.
5. Run **Pass 1 (`[issue]`)** (correctness, contracts, security, performance, test validity) before **Pass 2 (`[style]`)** (structure, conventions, readability) and return findings in the `bmo-block-reviewer` output shape:
   - **`Final diff — cross-unit & contracts`:** Focus on cross-file contracts, wiring, shared types/APIs, security boundaries, and regressions across units. Treat any check listed under **Pruned checks** (logged by `3d` as `pruned after green ([test-adds-real-value])` in the plan manifest) as intentionally removed; reserve coverage findings for genuinely untested runtime behavior, exported functions/API contracts lacking direct behavioral tests, or safety boundaries.
   - **`Final diff — security`:** Run an adversarial Pass 1 (`[issue]`) audit over every security-sensitive change in the diff (omit cosmetic style nits unrelated to safety), checking:
     - **Fail-closed parsing & validation:** malformed, empty, truncated, oversized, or ambiguous inputs fail closed instead of falling back open or passing raw values through.
     - **Multi-encoding, traversal & delimiter bypasses:** repeated URL/percent encoding, mixed slashes (`\` vs `/`), null bytes, dot-segments (`..`), `@`/userinfo, `?`/`#` delimiters, or Unicode normalization cannot smuggle past parsers, matchers, or allowlists.
     - **Protocol downgrades & redirect safety:** scheme allowlists reject `javascript:`, `data:`, `vbscript:`, protocol-relative `//host`, and unexpected HTTP downgrades; redirects validate canonical parsed origin, host, and path.
     - **Origin, header & trust boundaries:** CORS/CSP policies, `Origin`/`Referer`/`Host`/`X-Forwarded-*` headers, cookie flags (`HttpOnly`, `Secure`, `SameSite`), and auth middleware/interceptor ordering enforce strict allowlists and trust only server-verified sources.
     - **Token, session & secret sanitization:** tokens, credentials, and secrets stay redacted from logs, error bodies, URLs, and client payloads; cryptographic checks, randomness, and expiry/TTL checks fail closed.
     - **Authorization & permission edge cases:** every protected path enforces authentication and role/object-level authorization before side effects, handles missing or expired sessions (`401`/`403`), and rejects by default.

## Deterministic scan (already run by parent)

{{DETERMINISTIC_SCAN_SUMMARY}}

## Context

- **Work id:** {{WORK_ID}}
- **Plan unit:** {{UNIT_ID}} (e.g. U1, or Final)
- **Block:** {{BLOCK_NAME}} (e.g. Block A — Schema / types, Final diff — cross-unit & contracts, or Final diff — security)
- **Base ref (final diff only):** {{BASE_REF}}
- **Touched domain catalogs (final diff only):** {{TOUCHED_DOMAINS}}
- **Pruned checks (final diff only, optional):** {{PRUNED_CHECKS_OR_NONE}}

## Block handoff (from review digest)

{{PASTE_FULL_BLOCK_SECTION_HERE}}

## Files to inspect

{{LIST_ABSOLUTE_PATHS_ONE_PER_LINE}}

## Git root

{{GIT_ROOT_ABSOLUTE_PATH}}  (the isolated worktree for this repo, never the user's main checkout)

## Output requirements

- Findings-first bullets ordered **`[issue]` before `[style]`** (`- [issue] [<rule-id>] ...`, `- [style] [<rule-id>] ...`); each states what is wrong, why it matters here (including a concrete bypass or exploit input for security findings), and what to change. On `Final diff — security`, cite the matching catalog `[rule-id]` when one applies or `[security-<category>]` (such as `[security-fail-open-parsing]`, `[security-redirect-bypass]`, `[security-authz]`) for adversarial defects.
- **Catalog:** `core[, security][, frontend, backend, database, go, testing] — <triggered rule-ids or none>`, one line.
- **Verdict:** `<ship | fix style before ship | block — fix issues>`. Not `ship` unless **Catalog** is filled and zero `[issue]` or actionable `[style]` findings remain.
- If the diff is unavailable, state that the review is limited and list what could not be verified.

Review only; leave file edits to the parent orchestrator.
