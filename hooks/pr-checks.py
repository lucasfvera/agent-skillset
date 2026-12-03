#!/usr/bin/env python3
"""Stamp green lint/typecheck/test runs and block `gh pr create` until HEAD is green."""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from shutil import which

STATE_DIR = Path(
    os.environ.get("BMO_HOOKS_STATE_DIR")
    or (Path.home() / ".cache" / "bmo-hooks" / "pr-checks")
)

FAMILIES = ("lint", "typecheck", "test")
SCRIPT_NAMES = {
    "lint": ("lint", "lint:check", "eslint"),
    "typecheck": ("type-check", "typecheck", "tsc", "types"),
    "test": ("test", "test:unit", "test:ci", "test:all"),
}
NAME_FAMILY = {name: family for family, names in SCRIPT_NAMES.items() for name in names}
SKIP_SCRIPTS = {"lint:fix", "test:watch", "test:e2e", "test:coverage"}
# Scripts that never count as a check: dev servers, installs, formatters, fixers, watchers, e2e.
IGNORED_SCRIPT_RE = re.compile(
    r"^(?:dev|start|serve|preview|prepare|install|postinstall|preinstall|format)$"
    r"|(?:^|:)(?:fix|watch|e2e|coverage)$",
    re.I,
)
WATCH_RE = re.compile(r"(?:--watch\b|\s-w\b)")
# Tools a script or recipe can run, by family. Matched inside script bodies and recipes,
# never against a typed command (`grep eslint` must not count as a lint run).
TOOL_RE = {
    "lint": re.compile(
        r"(?:^|[\s;&|(\"'/])(?:eslint|oxlint|biome\s+(?:check|lint|ci)|next\s+lint"
        r"|ruff\s+check|golangci-lint|cargo\s+clippy)\b",
        re.I,
    ),
    "typecheck": re.compile(
        r"(?:^|[\s;&|(\"'/])(?:tsc|vue-tsc|svelte-check|mypy|pyright)\b", re.I
    ),
    "test": re.compile(
        r"(?:^|[\s;&|(\"'/])(?:vitest|jest|mocha|ava|node\s+--test|pytest|go\s+test|cargo\s+test)\b",
        re.I,
    ),
}
# Runners whose arguments name scripts, tasks or binaries: `pnpm check`, `run-s lint test`,
# `turbo run lint`, `make test`, `concurrently "yarn lint" "yarn tsc"`.
RUNNER_RE = re.compile(
    r"(?:^|[\s;&|(\"'])(npm|pnpm|yarn|bun|turbo|nx|lerna|run-s|run-p|npm-run-all|make|just)"
    r"\b([^;&|\"')\n]*)"
)
WORD_RE = re.compile(r"[A-Za-z0-9_][\w:.*\-]*")

_PM_OPT = (
    r"""(?:\s+(?:--cwd|--dir|--prefix|-C|--filter|-F|-w|--workspace)"""
    r"""(?:=|\s+)(?:'[^']*'|"[^"]*"|\S+))*"""
)
_PM = (
    rf"(?:npm|pnpm|yarn|bun){_PM_OPT}\s+(?:run\s+)?"
    r"(?:workspace(?:s)?\s+\S+\s+(?:run\s+)?)?"
)
_NPX = r"(?:npx|pnpm\s+exec|yarn\s+dlx|bunx)\s+"


def _cmd_re(*alts: str) -> re.Pattern[str]:
    return re.compile(rf"(?:^|[\s;&|])(?:{'|'.join(alts)})", re.I)


FAMILY_RE = {
    "lint": _cmd_re(
        rf"{_PM}lint(?!:fix)\b",
        rf"{_NPX}eslint\b",
        r"make\s+lint\b",
        r"turbo(?:\s+run)?\s+lint\b",
        r"biome\s+check\b",
        r"golangci-lint\b",
        r"ruff\s+check\b",
    ),
    "typecheck": _cmd_re(
        rf"{_PM}(?:type-check|typecheck|tsc|types)\b",
        rf"{_NPX}tsc\b",
        r"make\s+(?:type-check|typecheck)\b",
        r"turbo(?:\s+run)?\s+(?:type-check|typecheck)\b",
    ),
    "test": _cmd_re(
        rf"{_PM}test(?!:watch|:e2e|:coverage)\b",
        rf"{_NPX}(?:vitest|jest)\b",
        r"make\s+test\b",
        r"turbo(?:\s+run)?\s+test\b",
        r"go\s+test\b",
        r"pytest\b",
        r"cargo\s+test\b",
    ),
}

PR_CREATE_RE = re.compile(
    r"(?:^|&&|\|\||[;&\n]|\b(?:then|else|do)\b)\s*(?:sudo\s+)?gh\s+pr\s+create\b",
    re.I,
)
PR_CREATE_HELP_RE = re.compile(r"\bgh\s+pr\s+create\b.*(?:-h|--help)\b", re.I)
HEREDOC_RE = re.compile(r"""<<[-]?\s*['\"]?(\w+)['\"]?[\s\S]*?^\s*\1\s*$""", re.M)
QUOTE_RES = (
    re.compile(r"'(?:\\'|[^'])*'"),
    re.compile(r'"(?:\\.|[^"\\])*"'),
)
_ARG_PATH = r"""(?:'([^']+)'|"([^"]+)"|([^\s;|&'"]+))"""
DIR_RES = (
    re.compile(rf"(?:^|[;&|]\s*)cd\s+{_ARG_PATH}"),
    re.compile(rf"\b(?:git|pnpm)\s+-C\s+{_ARG_PATH}"),
    re.compile(rf"\b(?:yarn|pnpm|npm|bun)\s+(?:--cwd|--dir|--prefix)(?:=|\s+){_ARG_PATH}"),
)


def effective_shell(command: str) -> str:
    stripped = HEREDOC_RE.sub(" ", command)
    for pattern in QUOTE_RES:
        stripped = pattern.sub(" ", stripped)
    return stripped


def emit(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")


def allow() -> int:
    emit({"permission": "allow"})
    return 0


def deny(agent_message: str, user_message: str | None = None) -> int:
    emit(
        {
            "permission": "deny",
            "agent_message": agent_message,
            "user_message": user_message or "PR create blocked: checks are not green on this HEAD.",
        }
    )
    return 0


def tell(message: str) -> int:
    emit({"additional_context": message})
    return 0


def as_dict(value: object) -> dict:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return {}
    return value if isinstance(value, dict) else {}


def command_text(payload: dict) -> str:
    if payload.get("command"):
        return str(payload["command"])
    raw = payload.get("tool_input") or {}
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return raw
    return str(as_dict(raw).get("command") or "")


def command_dirs(command: str) -> list[str]:
    dirs: list[str] = []
    for pattern in DIR_RES:
        for match in pattern.finditer(command):
            val = next((g for g in match.groups() if g), "")
            if val:
                dirs.append(val)
    return dirs


def tool_cwd(payload: dict) -> str:
    tool_input = as_dict(payload.get("tool_input"))
    explicit_cwds = [
        *(str(payload[key]) for key in ("cwd",) if payload.get(key)),
        *(
            str(tool_input[key])
            for key in ("working_directory", "workingDirectory", "cwd")
            if tool_input.get(key)
        ),
    ]
    base_dir = explicit_cwds[0] if explicit_cwds else os.getcwd()
    cmd_dirs = []
    for raw_dir in command_dirs(command_text(payload)):
        p = Path(raw_dir)
        cmd_dirs.append(str(p if p.is_absolute() else (Path(base_dir) / p)))

    # Command-scoped paths (`cd`, `git -C`, `pnpm --dir`, `yarn --cwd`) take precedence
    # over ambient workspace roots so isolated worktree commands resolve to WORKTREE_PATH.
    candidates = [
        *cmd_dirs,
        *explicit_cwds,
        *(str(root) for root in (payload.get("workspace_roots") or [])),
        os.getcwd(),
    ]
    return next((path for path in candidates if git_root(path)), candidates[0])


def exit_code(payload: dict) -> int | None:
    raw = payload.get("tool_output")
    data = as_dict(raw) if raw is not None else {}
    for source in (data, payload):
        for key in ("exitCode", "exit_code", "code"):
            if source.get(key) is not None:
                return int(source[key])
    if isinstance(raw, str):
        match = re.search(r"\bexit\s*code:\s*(-?\d+)", raw, re.I)
        if match:
            return int(match.group(1))
    return None


def git(root: str, *args: str) -> str:
    result = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else ""


def git_root(cwd: str) -> str:
    return git(cwd, "rev-parse", "--show-toplevel") if cwd else ""


def stamp_path(root: str, head: str, dirty: str) -> Path:
    key = hashlib.sha256(f"{root}\n{head}\n{dirty}".encode()).hexdigest()[:16]
    return STATE_DIR / key / f"{head}.json"


def empty_stamp(root: str, head: str, dirty: str) -> dict:
    return {"git_root": root, "head": head, "dirty": dirty, "families": {}}


def load_stamp(root: str, head: str, dirty: str) -> dict:
    stamp = empty_stamp(root, head, dirty)
    try:
        data = json.loads(stamp_path(root, head, dirty).read_text())
    except (OSError, json.JSONDecodeError):
        return stamp
    stamp["families"] = as_dict(as_dict(data).get("families"))
    return stamp


def save_stamp(stamp: dict) -> None:
    path = stamp_path(stamp["git_root"], stamp["head"], stamp["dirty"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(stamp, indent=2, ensure_ascii=False) + "\n")


NO_CHECKS_MESSAGE = (
    "Checks hook: no lint, typecheck or test command found in {root}, so `gh pr create` "
    "is allowed without checks. If the repo has checks the hook doesn't know about, run them first."
)
# A check's exit code is lost behind a pipe, `||`, `;`, a newline or a background `&`.
HIDDEN_EXIT_RE = re.compile(r"\||;|\n|(?<![&>])&(?![&>])")


def classify(command: str) -> list[str]:
    return [family for family, pattern in FAMILY_RE.items() if pattern.search(command)]


def detect_pm(root: str, package: dict) -> str:
    field = str(package.get("packageManager") or "")
    for name in ("yarn", "pnpm", "bun", "npm"):
        if field.startswith(name):
            return name
    base = Path(root)
    if (base / "yarn.lock").exists():
        return "yarn"
    if (base / "pnpm-lock.yaml").exists():
        return "pnpm"
    if (base / "bun.lockb").exists() or (base / "bun.lock").exists():
        return "bun"
    return "npm"


def tool_families(text: str) -> set[str]:
    return {family for family, pattern in TOOL_RE.items() if pattern.search(text)}


def runner_words(text: str) -> list[tuple[str, str]]:
    """(runner, word) for every bare word after a runner, flags dropped."""
    out = []
    for match in RUNNER_RE.finditer(text):
        for word in match.group(2).split():
            if word.startswith("-") or "=" in word or "/" in word:
                continue
            if WORD_RE.fullmatch(word):
                out.append((match.group(1).lower(), word))
    return out


def load_scripts(base: Path) -> dict:
    try:
        return as_dict(as_dict(json.loads((base / "package.json").read_text())).get("scripts"))
    except (OSError, json.JSONDecodeError):
        return {}


def parse_tasks(path: Path, kind: str) -> dict[str, tuple[list[str], str]]:
    """Makefile or justfile targets → (dependencies, recipe text)."""
    try:
        lines = path.read_text(errors="ignore").splitlines()
    except OSError:
        return {}
    head = (
        re.compile(r"^([A-Za-z0-9_.\-]+)\s*:(?!=)\s*([^#]*)")
        if kind == "make"
        else re.compile(r"^@?([A-Za-z0-9_\-]+)(?:\s+[^:=]*)?:(?!=)\s*([^#]*)")
    )
    tasks: dict[str, tuple[list[str], str]] = {}
    current = None
    for line in lines:
        match = head.match(line)
        if match and not line[:1].isspace():
            current = match.group(1)
            deps = [d for d in match.group(2).split() if WORD_RE.fullmatch(d)]
            tasks[current] = (deps, "")
        elif current and line[:1] in ("\t", " ") and line.strip():
            deps, body = tasks[current]
            tasks[current] = (deps, body + line.strip() + "\n")
        elif line.strip() and not line[:1].isspace():
            current = None
    return tasks


class Sources:
    """Everything a check can be reached through in one repo: package scripts and task files."""

    def __init__(self, root: str, cwd: str | None = None):
        base = Path(root)
        here = Path(cwd) if cwd else base
        self.scripts = load_scripts(here) or load_scripts(base)
        self.make = parse_tasks(base / "Makefile", "make")
        self.just = parse_tasks(base / "justfile", "just") or parse_tasks(base / "Justfile", "just")

    def script_ignored(self, name: str) -> bool:
        if name in SKIP_SCRIPTS or IGNORED_SCRIPT_RE.search(name):
            return True
        # npm lifecycle hooks (pretest, postlint) run as part of their main script.
        return any(name.startswith(p) and name[len(p):] in self.scripts for p in ("pre", "post"))

    def word_families(self, runner: str, word: str, seen: set) -> set[str]:
        """A word after a runner: a script, a task, a binary, or a known check name."""
        if runner in ("make", "just"):
            tasks = self.make if runner == "make" else self.just
            if word in tasks:
                return self.task_families(runner, word, seen)
        elif "*" in word:
            hits = set()
            for name in fnmatch.filter(self.scripts, word):
                if not self.script_ignored(name):
                    hits |= self.script_families(name, seen)
            return hits
        elif word in self.scripts:
            return set() if self.script_ignored(word) else self.script_families(word, seen)
        # Not a script here: a workspace task (`turbo run test`) or a binary (`yarn tsc`).
        hits = {NAME_FAMILY[word]} if word in NAME_FAMILY else set()
        return hits | tool_families(" " + word)

    def body_families(self, body: str, seen: set) -> set[str]:
        if WATCH_RE.search(body):
            return set()
        found = tool_families(body)
        for runner, word in runner_words(body):
            found |= self.word_families(runner, word, seen)
        return found

    def script_families(self, name: str, seen: set) -> set[str]:
        key = ("script", name)
        if key in seen:
            return set()
        seen.add(key)
        found = {NAME_FAMILY[name]} if name in NAME_FAMILY else set()
        for hook in ("pre" + name, name, "post" + name):
            if hook in self.scripts:
                found |= self.body_families(str(self.scripts[hook]), seen)
        return found

    def task_families(self, kind: str, name: str, seen: set) -> set[str]:
        key = (kind, name)
        if key in seen:
            return set()
        seen.add(key)
        tasks = self.make if kind == "make" else self.just
        deps, body = tasks.get(name, ([], ""))
        found = {NAME_FAMILY[name]} if name in NAME_FAMILY else set()
        if name == "type-check":
            found.add("typecheck")
        for dep in deps:
            found |= self.task_families(kind, dep, seen)
        return found | self.body_families(body.replace("$(MAKE)", "make"), seen)

    def command_families(self, command: str) -> set[str]:
        """Checks a typed command runs, resolving scripts and targets it calls."""
        found = set()
        for runner, word in runner_words(command):
            if runner in ("make", "just"):
                tasks = self.make if runner == "make" else self.just
                if word in tasks:
                    found |= self.task_families(runner, word, set())
            elif word in self.scripts and not self.script_ignored(word):
                found |= self.script_families(word, set())
        return found


def pick(coverage: dict[str, set[str]], family: str) -> str | None:
    """The command to suggest for a family: its conventional name first, else the narrowest."""
    candidates = [name for name, fams in coverage.items() if family in fams]
    if not candidates:
        return None
    for name in SCRIPT_NAMES[family] + (("type-check",) if family == "typecheck" else ()):
        if name in candidates:
            return name
    return min(candidates, key=lambda name: (len(coverage[name]), len(name), name))


def discover(root: str) -> list[tuple[str, str]]:
    base = Path(root)
    src = Sources(root)
    layers = []
    if src.scripts:
        package = {}
        try:
            package = as_dict(json.loads((base / "package.json").read_text()))
        except (OSError, json.JSONDecodeError):
            pass
        pm = detect_pm(root, package)
        prefix = "npm run " if pm == "npm" else f"{pm} "
        coverage = {
            name: src.script_families(name, set())
            for name in src.scripts
            if not src.script_ignored(name)
        }
        layers.append((prefix, coverage))
    for kind, tasks in (("make", src.make), ("just", src.just)):
        if tasks:
            coverage = {name: src.task_families(kind, name, set()) for name in tasks}
            layers.append((f"{kind} ", coverage))
    for prefix, coverage in layers:
        found = [(family, prefix + name) for family in FAMILIES if (name := pick(coverage, family))]
        if found:
            return found

    if (base / "go.mod").is_file():
        checks = [("test", "go test ./...")]
        if which("golangci-lint") or (base / ".golangci.yml").exists():
            checks.append(("lint", "golangci-lint run"))
        return checks
    if (base / "Cargo.toml").is_file():
        return [("test", "cargo test"), ("lint", "cargo clippy -- -D warnings")]
    if (base / "pyproject.toml").is_file() or (base / "pytest.ini").is_file():
        return [("test", "pytest")]
    return []


def snapshot(cwd: str) -> tuple[str, str, str] | None:
    root = git_root(cwd)
    head = git(root, "rev-parse", "HEAD") if root else ""
    if not root or not head:
        return None
    return root, head, git(root, "status", "--porcelain")


def missing_families(root: str, stamp: dict) -> list[tuple[str, str]]:
    required = discover(root)
    green = set(stamp.get("families") or {})
    return [(family, command) for family, command in required if family not in green]


def format_status(root: str, head: str, stamp: dict) -> str:
    required = discover(root)
    green = stamp.get("families") or {}
    lines = [f"git root: {root}", f"HEAD: {head[:12]}"]
    for family, command in required:
        if family in green:
            lines.append(f"- {family}: green (`{green[family].get('command', command)}`)")
        else:
            lines.append(f"- {family}: missing → `{command}`")
    return "\n".join(lines)


def gate_pr_create(payload: dict) -> int:
    command = command_text(payload)
    effective = effective_shell(command)
    if not PR_CREATE_RE.search(effective) or PR_CREATE_HELP_RE.search(effective):
        return allow()

    snap = snapshot(tool_cwd(payload))
    if snap is None:
        return deny(
            "Run `gh pr create` from the git root (or worktree) you are opening. "
            "The checks hook could not resolve a repository from the command cwd."
        )

    root, head, dirty = snap
    if not discover(root):
        message = NO_CHECKS_MESSAGE.format(root=root)
        emit({"permission": "allow", "user_message": message, "agent_message": message})
        return 0
    stamp = load_stamp(root, head, dirty)
    missing = missing_families(root, stamp)
    if not missing:
        return allow()

    commands = "\n".join(f"- `{command}`" for _, command in missing)
    return deny(
        "Checks are not green on this committed HEAD, so `gh pr create` stays blocked.\n\n"
        f"{format_status(root, head, stamp)}\n\n"
        "Run every missing command in that git root until each exits 0, then retry "
        "`gh pr create`. If HEAD moves, every check is un-green.\n\n"
        f"Missing:\n{commands}"
    )


def record_check(payload: dict) -> int:
    command = command_text(payload)
    effective = effective_shell(command)
    families = set(classify(effective))
    if not families and not RUNNER_RE.search(effective):
        return 0

    cwd = tool_cwd(payload)
    snap = snapshot(cwd)
    if snap is None:
        return tell("Checks hook: no git root for that command; nothing recorded.") if families else 0

    root, head, dirty = snap
    families |= Sources(root, cwd).command_families(effective)
    if not families:
        return 0
    families = sorted(families)
    stamp = load_stamp(root, head, dirty)
    code = exit_code(payload)
    if code == 0 and HIDDEN_EXIT_RE.search(effective.strip()) and "pipefail" not in effective:
        return tell(
            f"Checks hook: `{command}` passed, but a pipe, `||` or `;` can hide a failing "
            "check's exit code, so nothing was recorded. Run the check on its own "
            "(`cd dir && cmd` is fine), or add `set -o pipefail;` first."
        )
    if code != 0:
        return tell(
            f"Checks hook: `{command}` exited {code}. Not green.\n{format_status(root, head, stamp)}"
        )

    for family in families:
        stamp.setdefault("families", {})[family] = {"command": command}
    save_stamp(stamp)
    missing = missing_families(root, stamp)
    if missing:
        left = ", ".join(family for family, _ in missing)
        return tell(
            f"Checks hook: recorded green {', '.join(families)} for {root} "
            f"({head[:12]}). Still missing: {left}."
        )
    return tell(
        f"Checks hook: all required checks are green for {root} ({head[:12]}). "
        "`gh pr create` is unblocked."
    )


def dispatch(payload: dict) -> int:
    event = payload.get("hook_event_name") or ""
    if event == "beforeShellExecution":
        return gate_pr_create(payload)
    if event == "postToolUse":
        return record_check(payload)
    return 0


def main(argv: list[str]) -> int:
    if argv[1:] == ["--self-test"]:
        return self_test()
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        if sys.stdin.isatty():
            sys.stderr.write("usage: pr-checks.py reads hook JSON on stdin\n")
            return 1
        return deny("Checks hook received invalid JSON.")
    if not isinstance(payload, dict):
        return deny("Checks hook received a non-object payload.")
    return dispatch(payload)


def self_test() -> int:
    for command, family in (
        ("yarn lint", "lint"),
        ("yarn --cwd packages/shared lint", "lint"),
        ("yarn workspace api lint", "lint"),
        ("pnpm --dir \"/tmp/worktree/web\" test", "test"),
        ("pnpm --filter @acme/web typecheck", "typecheck"),
        ("npm --prefix apps/api run lint:check", "lint"),
        ("yarn type-check", "typecheck"),
        ("yarn test", "test"),
        ("yarn test:unit", "test"),
    ):
        assert family in classify(command), command
    assert "test" not in classify("yarn test:watch")
    assert "lint" not in classify("yarn lint:fix")
    assert classify("echo hello") == []

    assert PR_CREATE_RE.search(effective_shell("gh pr create --title x"))
    assert PR_CREATE_RE.search(effective_shell("cd /tmp/worktree && gh pr create --title x"))
    assert not PR_CREATE_RE.search(effective_shell("gh pr list"))
    assert not PR_CREATE_RE.search(effective_shell("python3 << 'PY'\nprint('gh pr create')\nPY"))
    assert not PR_CREATE_RE.search(effective_shell("echo 'gh pr create'"))
    assert PR_CREATE_HELP_RE.search("gh pr create --help")
    assert command_dirs("cd /tmp/worktree && gh pr create --title x") == ["/tmp/worktree"]
    assert command_dirs('git -C "/tmp/repo" status') == ["/tmp/repo"]
    assert command_dirs('pnpm --dir "/tmp/wt/app" test') == ["/tmp/wt/app"]

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "yarn.lock").write_text("")
        (root / "package.json").write_text(
            json.dumps({"scripts": {"lint": "eslint .", "type-check": "tsc --noEmit", "test": "vitest run"}})
        )
        found = dict(discover(str(root)))
        assert found == {
            "lint": "yarn lint",
            "typecheck": "yarn type-check",
            "test": "yarn test",
        }, found

        pnpm_root = root / "pnpm-app"
        pnpm_root.mkdir()
        (pnpm_root / "pnpm-lock.yaml").write_text("")
        (pnpm_root / "package.json").write_text(
            json.dumps({"scripts": {"lint:check": "eslint .", "test:unit": "vitest"}})
        )
        found_pnpm = dict(discover(str(pnpm_root)))
        assert found_pnpm == {
            "lint": "pnpm lint:check",
            "test": "pnpm test:unit",
        }, found_pnpm


    assert HIDDEN_EXIT_RE.search("pnpm test | tail -5")
    assert HIDDEN_EXIT_RE.search("pnpm test || true")
    assert HIDDEN_EXIT_RE.search("pnpm test; echo done")
    assert not HIDDEN_EXIT_RE.search("cd /tmp/x && pnpm lint && pnpm test 2>&1")
    assert classify(effective_shell("cat <<'EOF'\npytest\nEOF")) == []

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "yarn.lock").write_text("")
        scripts = {
            "check": "yarn tsc && run-s lint:* && yarn jest",
            "lint:js": "eslint .",
            "lint:fix": "eslint . --fix",
            "dev": "next dev",
            "build": "next build",
        }
        (root / "package.json").write_text(json.dumps({"scripts": scripts}))
        found = dict(discover(str(root)))
        assert found == {"lint": "yarn lint:js", "typecheck": "yarn check", "test": "yarn check"}, found
        src = Sources(str(root))
        assert src.command_families("yarn check") == {"lint", "typecheck", "test"}
        assert src.command_families("yarn dev") == set()
        assert src.command_families("grep eslint package.json") == set()

        (root / "package.json").write_text(json.dumps({"scripts": {"verify": "npm-run-all typecheck test", "typecheck": "vue-tsc --noEmit", "test": "vitest run", "pretest": "eslint ."}}))
        assert Sources(str(root)).command_families("npm run verify") == {"lint", "typecheck", "test"}
        assert dict(discover(str(root)))["lint"] == "yarn test"

        (root / "package.json").write_text(json.dumps({"scripts": {"test:watch": "jest --watch", "start": "node ."}}))
        assert discover(str(root)) == []

        (root / "package.json").unlink()
        (root / "Makefile").write_text("check: lint test\n\nlint:\n\truff check .\n\ntest:\n\tpytest -q\n")
        assert dict(discover(str(root))) == {"lint": "make lint", "test": "make test"}
        assert Sources(str(root)).command_families("make check") == {"lint", "test"}

        (root / "Makefile").unlink()
        (root / "justfile").write_text("ci: types\n    go test ./...\n\ntypes:\n    mypy src\n")
        assert dict(discover(str(root))) == {"typecheck": "just types", "test": "just ci"}
        assert Sources(str(root)).command_families("just ci") == {"typecheck", "test"}
    sys.stderr.write("pr-checks self-test passed\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
