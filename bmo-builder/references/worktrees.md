# Worktrees (Phase 2 setup & proof)

All implementation happens in **isolated worktrees**, never the user's main checkout (`REPO_ROOT`).

**Affected repos** = union of git roots named in the plan (all units). One worktree per repo, **same branch name** in each.

## Branch name

Infer branch prefix in order:

1. Explicit branch name or prefix passed by the user.
2. Documented repo branch convention in `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, or `CONTRIBUTING.md`.
3. Default prefix `feature/`:
   - Issue identifier: `<prefix>[id-lowercase]-[slug-from-title]` (with `/` or `#` normalized to `-`), e.g. `feature/dev-3311-pending-deposit-repeated-3-times`.
   - Slug-only identifier: `<prefix>[slug]`.

If this session already has an isolated worktree for this identifier, reuse that `WORKTREE_PATH` (still run Proof below). A branch checked out in `REPO_ROOT` is not a worktree; create a worktree for that branch instead.

## Setup

1. Pick one `WORKTREE_ID` for the run: `[compact-id]-$(openssl rand -hex 4)` where `compact-id` is the identifier with non-alphanumerics stripped (e.g. `dev3311-a1b2c3d4`).
2. For **each** affected `REPO_ROOT`, add a worktree under `~/.worktrees/$WORKTREE_ID/<repo-name>` (or `<REPO_ROOT>/.worktrees/$WORKTREE_ID` if `~/.worktrees` is not writable):

   ```bash
   git -C "$REPO_ROOT" worktree add "$WORKTREE_PATH" -b "$BRANCH"
   ```

   Base it on `main` (or the repo's default / existing remote branch). Keep `REPO_ROOT` on its current checkout.
3. Run each repo's worktree bootstrap config or setup script once inside `WORKTREE_PATH` if present (`.worktrees.json`, `.cursor/worktrees.json`, `.gemini/worktrees.json`, or documented bootstrap command).
4. Record `REPO_ROOT → WORKTREE_PATH`.

Isolation is path-scoped: keep the workspace root unchanged, and target `WORKTREE_PATH` directly in every command and file operation.

## Proof (gate)

Run for **every** affected repo. Stop before Phase 3 (status `stopped`, reporting which repo failed) if setup or any check fails:

```bash
test "$(realpath "$WORKTREE_PATH")" != "$(realpath "$REPO_ROOT")"
test -d "$WORKTREE_PATH"
test "$(realpath "$(git -C "$WORKTREE_PATH" rev-parse --show-toplevel)")" = "$(realpath "$WORKTREE_PATH")"
git -C "$REPO_ROOT" worktree list --porcelain | grep -F "$(realpath "$WORKTREE_PATH")"
```

Then print the table:

```markdown
## Worktrees: [IDENTIFIER]

**Branch:** `feature/…` · **WORKTREE_ID:** `dev3311-…`

| Repo | Path |
|------|------|
| web | `~/.worktrees/…/web` |
| api | `~/.worktrees/…/api` |
```

Cleanup after merge: `git -C "$REPO_ROOT" worktree remove "$WORKTREE_PATH"`.

**Done:** Every Proof check passed for every affected repo, and the worktrees table was printed.
