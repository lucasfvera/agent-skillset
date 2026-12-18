---
name: bmo-step-planner
description: Authors a sliced markdown implementation plan with U1/U2+ units, observable acceptance criteria, narrow verification, rollback seams, and review handoff hints.
disable-model-invocation: true
---

# Step-planner (bmo)

This skill defines how to **author a plan** that matches **bmo-step-deliver**: each unit is **easy to review**, **easy to validate**, and **easy to roll back**. It does **not** implement code—only the plan artifact and, if needed, clarifying questions.

## When to use

- Work is **multi-step**, **cross-layer**, or **cross-repo**.
- The user wants **U1 / U2 / …** pacing with explicit **continue** boundaries later.
- Scope is still fuzzy: planning **reduces** invention of defaults (unanswered items stay **blocked**).

## Output location

Write a **single markdown plan file**:

1. **Prefer** `<git-workspace-root>/.plans/<name>.plan.md` when the change primarily lands in one checked-out repository that should own the plan (reuse an existing repo plan directory such as `docs/plans/` if the project already stores plans there).
2. Otherwise use `~/.agents/plans/<name>.plan.md` (e.g. multi-root workspace or repo-agnostic work).

If both are plausible, **ask one forced-choice question** before writing.

**Filename:** `kebab-case-topic` plus optional short disambiguator (e.g. `order-webhook-retry_a1b2c3d4.plan.md`). Avoid overwriting an existing file unless the user asked to revise it; prefer a new filename or a **Revision** section inside the same file if they asked to update in place.

## Hard rules

1. **Planning only** — no implementation, no drive-by refactors, no “quick fix” patches in this mode.
2. **Mandatory units (`U1`, `U2`, …) & stacked PR default** — every plan with more than one delivery step must use **`U1`, `U2`, …`** (in order). Each unit is one **natural pause** for `bmo-step-deliver` and maps to **one stacked PR** by default when built via `bmo-builder`.
3. **Vertical slicing & LOC budget (≤ 200 default target, 400 hard cap)** — scope each **`U*`** as a **self-contained vertical slice** (or a single domain prerequisite such as a schema/migration when ordering requires it) targeting **≤ 200 production LOC** by default (excluding tests, lockfiles, snapshots, SVGs, and generated code) so human review friction drops sharply, with a **400 production LOC hard cap** per unit. Whenever work exceeds 400 production LOC, split it into stacked `U1`, `U2`, … units (each buildable and verifiable on its own). If the user prompt asks for a single unit/PR that still exceeds 400 estimated production LOC, record the overrun under **Open questions (blocked)** so execution pauses for explicit approval before implementing.
4. **Keep tests in the same unit/PR** — every `U*` must include the unit/integration tests that prove its behavior. **Never split tests into a separate unit or separate PR** to stay under the LOC ceiling; each PR must be meaningful and verifiable on its own.
5. **No invented defaults** — if a decision matters and is unknown, list it under **Open questions (blocked)** with a forced-choice line or require an explicit token such as `defaults: yes` before any dependent slice is treated as decided (same spirit as bmo-step-deliver).
6. **User-visible checkpoints with live callers** — every `U*` leaves the tree shippable (build and tests pass on that slice alone) and delivers an observable product or behavior change (UI, API, CLI, or exercised contract). Every helper, style rule, dependency, and build target added in `U*` must have a **live caller** in `U*`; defer scaffolding to the first unit that calls it.
7. **Reuse ladder (`configure/style → wrap → custom`)** — before planning a new component override, wrapper, or helper module, inspect existing framework, library, and sibling code; prefer configuring or styling built-ins first, thin wrappers second, and custom code last, recording what was checked under **Decisions & backing docs**.

## Plan template (copy into the file)

Use this structure; keep prose tight.

```markdown
# <Title>

## Goal
<one paragraph>

## Non-goals
- …

## Context
- Repos / packages involved:
- Contracts & backing docs (specs, ADRs, schemas, queues, flags):

## Open questions (blocked)
- … (if none, write **None**)

## Dependencies & order
- e.g. schema prerequisite in U1 before vertical feature slices in U2/U3 — **or** “none”

## Implementation units

### U1 — <short name (Part 1 of k)>
- **Scope in (vertical slice + tests):** …
- **Acceptance criteria:** one observable behavior per line, true once this unit lands and false (or absent) before it — or marked `(parity)` for behavior-preserving refactors that must stay true on both sides. Whenever a unit introduces a new surface (exported function, route, CLI command, or page), name its exact identifier and signature or path so checks test the planned contract (e.g. “A customer whose order has shipped sees no Cancel button on `/orders/:id`” or “`formatTotal(cents, currency)` returns `$12.34` (parity)”).
- **Scope out:** …
- **Estimated production LOC:** ~<N> LOC (excluding tests/codegen/locks/SVGs; default target ≤ 200, hard cap 400)
- **Likely touchpoints (tentative):** paths or packages
- **Decisions & backing docs:** key trade-offs/assumptions and the spec, schema, or sibling file backing them
- **Failure modes & boundary risks:** contracts, status mappings, transactions, or race states for human review
- **Verification (narrowest):** commands or checks (e.g. `yarn --cwd "<abs>" test path/to.spec.ts`)
- **Rollback seam:** what to revert / feature flag / deploy note

### U2 — <short name (Part 2 of k)>
…

## After planning
Attach **bmo-step-deliver** for execution (or run via **bmo-builder** for stacked PR delivery). One **U*** per assistant turn unless the user opts into single-pass.
```

## Quality bar

- Each **U*** maps to **one reviewable vertical slice (with its tests)** targeting ≤ 200 production LOC by default (hard cap 400; never “misc fixes” or a test-only follow-up PR).
- Every acceptance criterion names something a test or a person can observe (a screen, a response, a stored row, an output), marks preserved refactor behavior `(parity)`, and names any newly introduced exported surface or signature. Under **bmo-builder**, `bmo-verifier` turns each one into a check before implementation.
- Verification lines must respect **correct workspace** (prefer `yarn --cwd "<absolute-path>"` in multi-root setups).
- Call out **multi-git-root** work: which unit belongs to which repo and that **commits need explicit approval per repo** during manual delivery.

## Relationship to bmo-step-deliver

- **This skill** → produces the **plan file** and **U*** boundaries.
- **bmo-step-deliver** → executes **one U*** per turn with handoff + verify + pause.

Do not duplicate the full delivery checklist here; reference it at execution time.
