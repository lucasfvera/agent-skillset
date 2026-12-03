#!/usr/bin/env python3
"""Stamp green lint/typecheck/test runs and block `gh pr create` until HEAD is green."""

from __future__ import annotations

import contextlib
import fnmatch
import hashlib
import io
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
# Scripts/targets that never count as a check: dev servers, installs, formatters, fixers,
# watchers, e2e, coverage, deploys, releases, publishes, or destructive/setup tasks.
IGNORED_SCRIPT_RE = re.compile(
    r"^(?:dev|start|serve|preview|prepare|install|postinstall|preinstall|format"
    r"|clean|migrate|seed|reset)(?:[:\-_].*)?$"
    r"|(?:^|[:\-_])(?:fix|autofix|watch|e2e|coverage|deploy|release|publish"
    r"|prepublish|prepublishOnly)(?:$|[:\-_])",
    re.I,
)
WATCH_RE = re.compile(
    r"--watch(?:All)?\b(?!=false\b|=0\b)"
    r"|\b(?:tsc|vue-tsc|mocha)\b[^;&|\n]*\s-w\b",
    re.I,
)
MUTATING_RE = re.compile(r"(?:^|\s)(?:--fix(?:-unsafe)?|--write)(?=$|[\s;&|)\"'])", re.I)
# Tools a script or recipe can run, by family. Matched inside script bodies and recipes,
# never against a typed command (`grep eslint` must not count as a lint run).
TOOL_RE = {
    "lint": re.compile(
        r"(?:^|[\s;&|(\"'/])(?:eslint|oxlint|biome\s+(?:check|lint|ci)|next\s+lint"
        r"|ruff\s+check|golangci-lint|cargo\s+clippy)(?=$|[\s;&|)\"'])",
        re.I,
    ),
    "typecheck": re.compile(
        r"(?:^|[\s;&|(\"'/])(?:tsc|vue-tsc|svelte-check|mypy|pyright)(?=$|[\s;&|)\"'])",
        re.I,
    ),
    "test": re.compile(
        r"(?:^|[\s;&|(\"'/])(?:vitest|jest|mocha|ava|node\s+--test|pytest"
        r"|go\s+test|cargo\s+test)(?=$|[\s;&|)\"'])",
        re.I,
    ),
}
_CMD_POS = (
    r"(?:^|&&|\|\||[;&|\n(]|\b(?:then|else|do)\b)\s*"
    r"(?:(?:[A-Za-z_]\w*=\S*|sudo|env|time|command|exec)\s+)*"
)
_BODY_RUNNER_POS = (
    r"(?:^|&&|\|\||[;&|\n(]|(?P<q>[\"'])|\b(?:then|else|do)\b)\s*"
    r"(?:(?:[A-Za-z_]\w*=\S*|sudo|env|time|command|exec|npx|bunx)\s+)*"
)
_RUNNERS = r"(npm-run-all2?|npm|pnpm|yarn|bun|turbo|nx|lerna|run-s|run-p|make|just)"
# Runners whose arguments name scripts, tasks or binaries: `pnpm check`, `run-s lint test`,
# `turbo run lint`, `make test`, `concurrently "yarn lint" "yarn tsc"`.
# Match only the runner token so scanning never swallows a later quoted runner on the same line.
TYPED_RUNNER_RE = re.compile(rf"{_CMD_POS}(?P<runner>{_RUNNERS})(?=$|[\s;&|)])")
BODY_RUNNER_RE = re.compile(rf"{_BODY_RUNNER_POS}(?P<runner>{_RUNNERS})(?=$|[\s;&|)\"'])")
SEGMENT_END_RE = re.compile(r"[;&|\n)]")
WORD_RE = re.compile(r"[A-Za-z0-9_][\w:.*\-]*")
ARG_TOKEN_RE = re.compile(r"""(?:[^\s"']+|'[^']*'|"[^"]*")+|["']""")

PM_RUNNERS = {"npm", "pnpm", "yarn", "bun"}
TASK_RUNNERS = {"make", "just"}
MULTI_RUNNERS = {"run-s", "run-p", "npm-run-all", "npm-run-all2", "turbo", "nx", "lerna"}
PM_REJECT_FLAGS = {"-h", "--help", "--dry-run", "-v", "--version"}
PM_VAL_FLAGS = {"--cwd", "--dir", "--prefix", "-C", "--filter", "-F", "--workspace"}
PM_NON_SCRIPT_SUBCOMMANDS = {
    "add", "install", "i", "ci", "remove", "rm", "uninstall", "un", "up", "update",
    "upgrade", "why", "info", "view", "show", "help", "list", "ls", "audit", "publish",
    "pack", "exec", "dlx", "create", "init", "login", "logout", "whoami", "config",
    "cache", "link", "unlink", "outdated", "prune", "dedupe", "rebuild", "doctor",
    "search", "version", "set", "get", "patch", "store", "env", "setup", "bin",
    "root", "prefix", "explore", "fund", "explain", "query", "diff", "ping", "pkg",
    "x", "node",
}
MAKE_REJECT_FLAGS = {
    "-n", "--dry-run", "--just-print", "--recon", "-q", "--question",
    "-h", "--help", "-p", "--print-data-base", "-v", "--version",
}
MAKE_VAL_FLAGS = {
    "-f", "--file", "--makefile", "-C", "--directory", "-I", "--include-dir",
    "-o", "--old-file", "--assume-old", "-W", "--what-if", "--new-file", "--assume-new",
    "-E", "--eval",
}
JUST_REJECT_FLAGS = {
    "-n", "--dry-run", "-s", "--show", "-l", "--list", "--summary", "--evaluate",
    "--dump", "-h", "--help", "-V", "--version", "--choose", "--edit", "--fmt",
    "--init", "--variables",
}
JUST_VAL_FLAGS = {
    "-f", "--justfile", "-d", "--working-directory", "--shell", "--shell-arg",
    "--dotenv-filename", "--dotenv-path", "--color", "--chooser", "--command-color",
    "--dump-format", "--list-heading", "--list-prefix", "--list-submodules",
}
MULTI_REJECT_FLAGS = {"-h", "--help", "--dry-run", "--dry"}
MULTI_VAL_FLAGS = {
    "--filter", "-F", "--cwd", "--max-parallel", "--concurrency", "--scope",
    "--ignore", "--base", "--head",
}
MULTI_SUBCOMMANDS = {"run", "run-many", "affected"}

_PM_VAL_OPT = (
    r"""(?:--cwd|--dir|--prefix|-C|--filter|-F|--workspace)"""
    r"""(?:=|\s+)(?:'[^']*'|"[^"]*"|\S+)"""
)
_PM_BOOL_OPT = r"""(?:--workspace-root|--silent|-s|-W|-r|--recursive|--if-present)"""
_NPM_OPT = rf"""(?:\s+(?:{_PM_VAL_OPT}|-w(?:=|\s+)(?:'[^']*'|"[^"]*"|\S+)|{_PM_BOOL_OPT}))*"""
_OTHER_PM_OPT = rf"""(?:\s+(?:{_PM_VAL_OPT}|-w|{_PM_BOOL_OPT}))*"""
_PM = (
    rf"(?:npm{_NPM_OPT}|(?:pnpm|yarn|bun){_OTHER_PM_OPT})\s+"
    r"(?:(?:workspace\s+\S+|workspaces)\s+)?"
    r"(?:(?:run|run-script)\s+)?"
)
_NPX = r"(?:npx|pnpm\s+exec|yarn\s+dlx|bunx)\s+"
_NO_PM_DRY = r"(?![^;&|\n]*\s(?:-h|--help|--dry-run)(?=$|\s))"
_NO_MAKE_DRY = (
    r"(?![^;&|\n]*\s(?:-n|--dry-run|--just-print|--recon|-q|--question|-h|--help)(?=$|\s))"
)
_NO_JUST_DRY = (
    r"(?![^;&|\n]*\s(?:-n|--dry-run|-s|--show|-l|--list|--summary|--evaluate|--dump|-h|--help)(?=$|\s))"
)
_END = r"(?=$|[\s;&|)])"


def _cmd_re(*alts: str) -> re.Pattern[str]:
    return re.compile(rf"{_CMD_POS}(?:{'|'.join(alts)})", re.I)


FAMILY_RE = {
    "lint": _cmd_re(
        rf"{_PM}lint(?!(?:[:\-_][\w:\-_]*)?[:\-_](?:fix|autofix|watch|e2e|coverage)(?=$|[:\-_\s;&|)]))(?:[:\-_][\w:\-_]*)?{_END}{_NO_PM_DRY}",
        rf"{_PM}eslint{_END}{_NO_PM_DRY}",
        rf"{_NPX}(?:eslint|oxlint|biome\s+(?:check|lint|ci)){_END}",
        rf"make\s+lint{_END}{_NO_MAKE_DRY}",
        rf"just\s+lint{_END}{_NO_JUST_DRY}",
        rf"turbo(?:\s+run)?\s+lint{_END}",
        rf"biome\s+(?:check|lint|ci){_END}",
        rf"oxlint{_END}",
        rf"golangci-lint{_END}",
        rf"ruff\s+check{_END}",
        rf"cargo\s+clippy{_END}",
    ),
    "typecheck": _cmd_re(
        rf"{_PM}(?:type-check|typecheck|tsc|types){_END}{_NO_PM_DRY}",
        rf"{_NPX}(?:tsc|vue-tsc|svelte-check){_END}",
        rf"make\s+(?:type-check|typecheck){_END}{_NO_MAKE_DRY}",
        rf"just\s+(?:type-check|typecheck){_END}{_NO_JUST_DRY}",
        rf"turbo(?:\s+run)?\s+(?:type-check|typecheck){_END}",
        rf"(?:vue-tsc|svelte-check|mypy|pyright){_END}",
    ),
    "test": _cmd_re(
        rf"{_PM}test(?!(?:[:\-_][\w:\-_]*)?[:\-_](?:watch|e2e|coverage|fix|autofix)(?=$|[:\-_\s;&|)]))(?:[:\-_][\w:\-_]*)?{_END}{_NO_PM_DRY}",
        rf"{_NPX}(?:vitest|jest|mocha|ava){_END}",
        rf"make\s+test{_END}{_NO_MAKE_DRY}",
        rf"just\s+test{_END}{_NO_JUST_DRY}",
        rf"turbo(?:\s+run)?\s+test{_END}",
        rf"go\s+test{_END}",
        rf"pytest{_END}",
        rf"cargo\s+test{_END}",
        rf"node\s+--test{_END}",
    ),
}

PR_CREATE_RE = re.compile(
    r"(?:^|&&|\|\||[;&\n]|\b(?:then|else|do)\b)\s*(?:sudo\s+)?gh\s+pr\s+create\b",
    re.I,
)
PR_CREATE_HELP_RE = re.compile(r"\bgh\s+pr\s+create\b.*(?:-h|--help)\b", re.I)
HEREDOC_RE = re.compile(r"""<<[-]?\s*['\"]?(\w+)['\"]?[\s\S]*?^\s*\1\s*$""", re.M)
SHELL_STRIP_RE = re.compile(
    r"('[^']*'|\"(?:\\.|[^\"\\])*\")|(?:^|(?<=[\s;&|(]))#[^\n]*"
)
_ARG_PATH = r"""(?:'([^']+)'|"([^"]+)"|([^\s;|&'"]+))"""
DIR_RES = (
    re.compile(rf"(?:^|[;&|]\s*)cd\s+{_ARG_PATH}"),
    re.compile(rf"\b(?:git|pnpm)\s+-C\s+{_ARG_PATH}"),
    re.compile(rf"\b(?:yarn|pnpm|npm|bun)\s+(?:--cwd|--dir|--prefix)(?:=|\s+){_ARG_PATH}"),
)


def effective_shell(command: str) -> str:
    stripped = HEREDOC_RE.sub(" ", command)
    # Replace quoted strings with an inert placeholder token `@` so value-taking flags
    # (`--dir "/tmp/wt" test`) still consume one argument without leaking quoted text,
    # and strip unquoted `#` comments while keeping trailing newlines as separators.
    return SHELL_STRIP_RE.sub(lambda m: "@" if m.group(1) else "", stripped)


def strip_shell_comments(text: str) -> str:
    return SHELL_STRIP_RE.sub(lambda m: m.group(1) or "", text)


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
PIPEFAIL_LEAD_RE = re.compile(r"^set\s+-(?:[a-z]*o|o)\s+pipefail\s*(?:;|&&|\n)\s*")
DISABLE_PIPEFAIL_RE = re.compile(r"\bset\s+\+[a-z]*o\s+pipefail\b")
STANDALONE_AMP_RE = re.compile(r"(?<![&>|])&(?![&>])")
NEGATED_CMD_RE = re.compile(r"(?:^|&&|\|)\s*!\s")


def has_hidden_exit(effective: str) -> bool:
    """True when a shell construct can mask a failing check's non-zero exit code."""
    s = effective.strip()
    pipefail = False
    match = PIPEFAIL_LEAD_RE.match(s)
    if match:
        pipefail = True
        s = s[match.end() :]
    if DISABLE_PIPEFAIL_RE.search(s):
        return True
    if "||" in s or ";" in s or "\n" in s:
        return True
    if STANDALONE_AMP_RE.search(s) or NEGATED_CMD_RE.search(s):
        return True
    return not pipefail and "|" in s


def classify(command: str) -> list[str]:
    if WATCH_RE.search(command):
        return []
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


def _tokenize_args(tail: str, quote: str | None = None) -> list[str]:
    if quote:
        end = tail.find(quote)
        if end != -1:
            tail = tail[:end]
    seg = SEGMENT_END_RE.search(tail)
    if seg:
        tail = tail[: seg.start()]
    tokens: list[str] = []
    for match in ARG_TOKEN_RE.finditer(tail):
        tok = match.group(0)
        if tok in ("'", '"'):
            break
        if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in ("'", '"'):
            tok = tok[1:-1] or "@"
        tokens.append(tok)
    return tokens


def _parse_pm_args(runner: str, tokens: list[str]) -> list[str]:
    val_flags = PM_VAL_FLAGS | ({"-w"} if runner == "npm" else set())
    first: str | None = None
    seen_run = False
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok == "--":
            break
        if tok.startswith("-"):
            flag = tok.split("=", 1)[0]
            if flag in PM_REJECT_FLAGS:
                return []
            if "=" not in tok and flag in val_flags:
                i += 2
                continue
            i += 1
            continue
        if first is not None:
            i += 1
            continue
        if tok == "workspace":
            i += 2
            continue
        if tok == "workspaces":
            i += 1
            continue
        if tok in ("run", "run-script") and not seen_run:
            seen_run = True
            i += 1
            continue
        if not seen_run and tok.lower() in PM_NON_SCRIPT_SUBCOMMANDS:
            return []
        if "=" in tok or "/" in tok or not WORD_RE.fullmatch(tok):
            return []
        first = tok
        i += 1
    return [first] if first else []


def _parse_task_args(runner: str, tokens: list[str]) -> list[str]:
    reject_flags = MAKE_REJECT_FLAGS if runner == "make" else JUST_REJECT_FLAGS
    val_flags = MAKE_VAL_FLAGS if runner == "make" else JUST_VAL_FLAGS
    out: list[str] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok == "--":
            break
        if tok.startswith("-"):
            flag = tok.split("=", 1)[0]
            if flag in reject_flags:
                return []
            if (
                runner == "make"
                and not tok.startswith("--")
                and len(tok) > 2
                and tok[1] not in "fCIoWEjlO"
                and any(ch in "nqhpv" for ch in tok[1:])
            ):
                return []
            if (
                runner == "just"
                and not tok.startswith("--")
                and len(tok) > 2
                and tok[1] not in "fd"
                and any(ch in "nslhV" for ch in tok[1:])
            ):
                return []
            if runner == "just" and tok == "--set":
                i += 3
                continue
            if runner == "make" and tok == "-j" and i + 1 < len(tokens) and tokens[i + 1].isdigit():
                i += 2
                continue
            if "=" not in tok and flag in val_flags:
                i += 2
                continue
            i += 1
            continue
        if "=" in tok or "/" in tok or tok.startswith("."):
            i += 1
            continue
        if WORD_RE.fullmatch(tok):
            out.append(tok)
        i += 1
    return out


def _parse_multi_args(tokens: list[str]) -> list[str]:
    out: list[str] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok == "--":
            break
        if tok.startswith("-"):
            flag = tok.split("=", 1)[0]
            if flag in MULTI_REJECT_FLAGS:
                return []
            if "=" not in tok and flag in MULTI_VAL_FLAGS:
                i += 2
                continue
            i += 1
            continue
        if tok in MULTI_SUBCOMMANDS:
            i += 1
            continue
        if "=" in tok or "/" in tok:
            i += 1
            continue
        if WORD_RE.fullmatch(tok):
            out.append(tok)
        i += 1
    return out


def runner_words(text: str, *, body: bool = False) -> list[tuple[str, str]]:
    """(runner, word) for each script/task word invoked by a recognized runner."""
    pattern = BODY_RUNNER_RE if body else TYPED_RUNNER_RE
    out: list[tuple[str, str]] = []
    for match in pattern.finditer(text):
        runner = match.group("runner").lower()
        quote = match.group("q") if body else None
        tokens = _tokenize_args(text[match.end() :], quote=quote)
        if runner in PM_RUNNERS:
            words = _parse_pm_args(runner, tokens)
        elif runner in TASK_RUNNERS:
            words = _parse_task_args(runner, tokens)
        else:
            words = _parse_multi_args(tokens)
        for word in words:
            out.append((runner, word))
    return out


def load_package(base: Path) -> tuple[dict, dict, str | None]:
    """Read package.json → (package_dict, scripts_dict, error_message)."""
    path = base / "package.json"
    try:
        raw = path.read_text()
    except FileNotFoundError:
        return {}, {}, None
    except OSError as exc:
        return {}, {}, f"Could not read {path}: {exc}"
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        return {}, {}, f"Invalid JSON in {path}: {exc}"
    if not isinstance(data, dict):
        return {}, {}, f"{path} must contain a JSON object"
    if "scripts" not in data:
        return data, {}, None
    scripts = data["scripts"]
    if not isinstance(scripts, dict):
        return data, {}, f'"scripts" in {path} must be a JSON object'
    return data, scripts, None


def parse_tasks(path: Path, kind: str) -> tuple[dict[str, tuple[list[str], str]], str | None]:
    """Makefile or justfile targets → ({name: (dependencies, recipe text)}, error_message)."""
    try:
        lines = path.read_text(errors="ignore").splitlines()
    except FileNotFoundError:
        return {}, None
    except OSError as exc:
        return {}, f"Could not read {path}: {exc}"
    head = (
        re.compile(r"^([A-Za-z0-9_.\-]+)\s*:(?!=|:=)\s*([^#]*)")
        if kind == "make"
        else re.compile(r"^@?([A-Za-z0-9_\-]+)(?:\s+[^:=]*)?:(?!=|:=)\s*([^#]*)")
    )
    tasks: dict[str, tuple[list[str], str]] = {}
    current = None
    for line in lines:
        match = head.match(line)
        if match and not line[:1].isspace():
            name = match.group(1)
            if name.startswith("."):
                current = None
                continue
            current = name
            deps = [d for d in match.group(2).split() if WORD_RE.fullmatch(d) and not d.startswith(".")]
            prev_deps, prev_body = tasks.get(current, ([], ""))
            merged_deps = list(dict.fromkeys([*prev_deps, *deps]))
            tasks[current] = (merged_deps, prev_body)
        elif current and line[:1] in ("\t", " ") and line.strip():
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            # Strip make/just quiet (`@`) and recursive (`+` in make) prefixes, keeping `-`
            # (which ignores non-zero exit codes and must not count as a gated check).
            stripped = stripped.lstrip("@+" if kind == "make" else "@").lstrip()
            stripped = strip_shell_comments(stripped).strip()
            if not stripped:
                continue
            deps, body = tasks[current]
            tasks[current] = (deps, body + stripped + "\n")
        elif line.strip() and not line[:1].isspace():
            current = None
    return tasks, None


class Sources:
    """Everything a check can be reached through in one repo: package scripts and task files."""

    def __init__(self, root: str, cwd: str | None = None):
        base = Path(root)
        here = Path(cwd) if cwd else base
        self.errors: list[str] = []
        base_pkg, base_scripts, base_err = load_package(base)
        self.package = base_pkg
        if base_err:
            self.errors.append(base_err)
        if here != base:
            _, here_scripts, here_err = load_package(here)
            if here_err:
                self.errors.append(here_err)
            self.scripts = here_scripts or base_scripts
        else:
            self.scripts = base_scripts

        self.make, make_err = parse_tasks(base / "Makefile", "make")
        if make_err:
            self.errors.append(make_err)

        just, just_err = parse_tasks(base / "justfile", "just")
        if just_err:
            self.errors.append(just_err)
        if not just and not just_err:
            just, just_err2 = parse_tasks(base / "Justfile", "just")
            if just_err2:
                self.errors.append(just_err2)
        self.just = just

    def task_ignored(self, name: str) -> bool:
        return name.startswith(".") or name in SKIP_SCRIPTS or bool(IGNORED_SCRIPT_RE.search(name))

    def script_ignored(self, name: str) -> bool:
        if name in SKIP_SCRIPTS or IGNORED_SCRIPT_RE.search(name):
            return True
        # npm lifecycle hooks (pretest, postlint) run as part of their main script.
        return any(name.startswith(p) and name[len(p):] in self.scripts for p in ("pre", "post"))

    def word_families(self, runner: str, word: str, seen: set) -> set[str]:
        """A word after a runner: a script, a task, a binary, or a known check name."""
        if runner in TASK_RUNNERS:
            tasks = self.make if runner == "make" else self.just
            if word in tasks:
                return set() if self.task_ignored(word) else self.task_families(runner, word, seen)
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
        for runner, word in runner_words(body, body=True):
            found |= self.word_families(runner, word, seen)
        return found

    def script_families(self, name: str, seen: set) -> set[str]:
        key = ("script", name)
        if key in seen:
            return set()
        seen.add(key)
        raw_body = str(self.scripts.get(name) or "")
        if WATCH_RE.search(raw_body):
            return set()
        if name not in NAME_FAMILY and MUTATING_RE.search(raw_body):
            return set()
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
        if WATCH_RE.search(body):
            return set()
        if name not in NAME_FAMILY and MUTATING_RE.search(body):
            return set()
        found = {NAME_FAMILY[name]} if name in NAME_FAMILY else set()
        if name == "type-check":
            found.add("typecheck")
        for dep in deps:
            if not self.task_ignored(dep):
                found |= self.task_families(kind, dep, seen)
        normalized = body.replace("$(MAKE)", "make").replace("${MAKE}", "make")
        return found | self.body_families(normalized, seen)

    def command_families(self, command: str) -> set[str]:
        """Checks a typed command runs, resolving scripts and targets it calls."""
        if WATCH_RE.search(command):
            return set()
        found = set()
        for runner, word in runner_words(command, body=False):
            if runner in TASK_RUNNERS:
                tasks = self.make if runner == "make" else self.just
                if word in tasks and not self.task_ignored(word):
                    found |= self.task_families(runner, word, set())
            elif runner in MULTI_RUNNERS and "*" in word:
                for name in fnmatch.filter(self.scripts, word):
                    if not self.script_ignored(name):
                        found |= self.script_families(name, set())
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


def discover(root: str, src: Sources | None = None) -> list[tuple[str, str]]:
    base = Path(root)
    src = src or Sources(root)
    layers = []
    if src.scripts:
        pm = detect_pm(root, src.package)
        prefix = "npm run " if pm == "npm" else f"{pm} "
        coverage = {
            name: src.script_families(name, set())
            for name in src.scripts
            if not src.script_ignored(name)
        }
        layers.append((prefix, coverage))
    for kind, tasks in (("make", src.make), ("just", src.just)):
        if tasks:
            coverage = {
                name: src.task_families(kind, name, set())
                for name in tasks
                if not src.task_ignored(name)
            }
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


def missing_families(
    root: str, stamp: dict, required: list[tuple[str, str]] | None = None
) -> list[tuple[str, str]]:
    required = discover(root) if required is None else required
    green = set(stamp.get("families") or {})
    return [(family, command) for family, command in required if family not in green]


def format_status(
    root: str, head: str, stamp: dict, required: list[tuple[str, str]] | None = None
) -> str:
    required = discover(root) if required is None else required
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
    src = Sources(root)
    if src.errors:
        details = "\n".join(f"- {err}" for err in src.errors)
        return deny(
            "Checks hook could not read or parse repository check configuration, "
            f"so `gh pr create` stays blocked.\n\n{details}\n\n"
            "Fix the unreadable or malformed config file and retry.",
            user_message="PR create blocked: check configuration could not be read or parsed.",
        )
    required = discover(root, src)
    if not required:
        message = NO_CHECKS_MESSAGE.format(root=root)
        emit({"permission": "allow", "user_message": message, "agent_message": message})
        return 0
    stamp = load_stamp(root, head, dirty)
    missing = missing_families(root, stamp, required)
    if not missing:
        return allow()

    commands = "\n".join(f"- `{command}`" for _, command in missing)
    return deny(
        "Checks are not green on this committed HEAD, so `gh pr create` stays blocked.\n\n"
        f"{format_status(root, head, stamp, required)}\n\n"
        "Run every missing command in that git root until each exits 0, then retry "
        "`gh pr create`. If HEAD moves, every check is un-green.\n\n"
        f"Missing:\n{commands}"
    )


def record_check(payload: dict) -> int:
    command = command_text(payload)
    effective = effective_shell(command)
    families = set(classify(effective))
    if not families and not TYPED_RUNNER_RE.search(effective):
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
    if code == 0 and has_hidden_exit(effective):
        return tell(
            f"Checks hook: `{command}` passed, but an unguarded pipe, `||`, `;`, background `&`, "
            "or `!` negation can hide a failing check's exit code, so nothing was recorded. "
            "Run the check standalone or chained with `&&` (or prefix with `set -o pipefail;` when piping)."
        )
    if code != 0:
        return tell(
            f"Checks hook: `{command}` exited {code}. Not green.\n{format_status(root, head, stamp)}"
        )

    for family in families:
        stamp.setdefault("families", {})[family] = {"command": command}
    save_stamp(stamp)
    root_src = Sources(root)
    if root_src.errors:
        details = "; ".join(root_src.errors)
        return tell(
            f"Checks hook: recorded green {', '.join(families)} for {root} ({head[:12]}), "
            f"but check config has errors ({details}); `gh pr create` stays blocked until fixed."
        )
    missing = missing_families(root, stamp, discover(root, root_src))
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


def _run_hook(payload: dict) -> dict:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        dispatch(payload)
    raw = buf.getvalue().strip()
    return json.loads(raw) if raw else {}


def _init_git_repo(root: Path) -> None:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    subprocess.run(["git", "-C", str(root), "init", "-q"], check=True, env=env)
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True, env=env)
    subprocess.run(
        ["git", "-C", str(root), "commit", "-q", "--allow-empty", "-m", "init"],
        check=True,
        env=env,
    )


def self_test() -> int:
    global STATE_DIR
    for command, family in (
        ("yarn lint", "lint"),
        ("yarn --cwd packages/shared lint", "lint"),
        ("yarn workspace api lint", "lint"),
        ('pnpm --dir "/tmp/worktree/web" test', "test"),
        ("pnpm --filter @acme/web typecheck", "typecheck"),
        ("npm --prefix apps/api run lint:check", "lint"),
        ("yarn type-check", "typecheck"),
        ("yarn test", "test"),
        ("yarn test:unit", "test"),
        ("cargo clippy -- -D warnings", "lint"),
        ("biome check .", "lint"),
        ("biome lint .", "lint"),
        ("biome ci .", "lint"),
        ("oxlint .", "lint"),
        ("mypy src", "typecheck"),
        ("pyright", "typecheck"),
        ("vue-tsc --noEmit", "typecheck"),
        ("svelte-check", "typecheck"),
        ("node --test", "test"),
        ("pnpm -w lint", "lint"),
    ):
        assert family in classify(command), command
        assert family in classify(effective_shell(command)), f"effective: {command}"

    for ignored_cmd in (
        "yarn test:watch",
        "yarn test-e2e",
        "yarn lint:fix",
        "yarn lint-fix",
        "yarn lint:eslint:fix",
        "echo hello",
        "echo npm run test",
        "echo ok # npm run test",
        "npm help test",
        "make -n test",
        "just --dry-run test",
        "just --show test",
        "! npm run test",
    ):
        assert classify(effective_shell(ignored_cmd)) == [], ignored_cmd

    assert classify(effective_shell("npm run test lint")) == ["test"]
    assert classify(effective_shell("npm run lint -- test")) == ["lint"]
    assert classify(effective_shell("pnpm --filter types lint")) == ["lint"]

    assert PR_CREATE_RE.search(effective_shell("gh pr create --title x"))
    assert PR_CREATE_RE.search(effective_shell("cd /tmp/worktree && gh pr create --title x"))
    assert not PR_CREATE_RE.search(effective_shell("gh pr list"))
    assert not PR_CREATE_RE.search(effective_shell("python3 << 'PY'\nprint('gh pr create')\nPY"))
    assert not PR_CREATE_RE.search(effective_shell("echo 'gh pr create'"))
    assert PR_CREATE_HELP_RE.search("gh pr create --help")
    assert command_dirs("cd /tmp/worktree && gh pr create --title x") == ["/tmp/worktree"]
    assert command_dirs('git -C "/tmp/repo" status') == ["/tmp/repo"]
    assert command_dirs('pnpm --dir "/tmp/wt/app" test') == ["/tmp/wt/app"]

    # Exit-hiding & comments
    assert not has_hidden_exit(effective_shell("cd /tmp/x && pnpm lint && pnpm test 2>&1"))
    assert not has_hidden_exit(effective_shell("set -o pipefail; npm run test | tail -5"))
    assert not has_hidden_exit(effective_shell("set -euo pipefail && npm run test |& tail -5"))
    for bad_exit_cmd in (
        "pnpm test | tail -5",
        "pnpm test || true",
        "pnpm test; echo done",
        "pnpm test &",
        "set -o pipefail; npm run test || true",
        "set -o pipefail; npm run lint; npm run test",
        "set +o pipefail; npm run test | tail -5",
        "npm run test || echo pipefail",
        "npm run test | tail # pipefail",
        "! npm run test",
        "cd /tmp/x && ! npm run test",
    ):
        assert has_hidden_exit(effective_shell(bad_exit_cmd)), bad_exit_cmd
    assert classify(effective_shell("cat <<'EOF'\npytest\nEOF")) == []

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

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "yarn.lock").write_text("")
        scripts = {
            "check": "yarn tsc && run-s lint:* && yarn jest",
            "lint:js": "eslint .",
            "lint:fix": "eslint . --fix",
            "fix:lint": "eslint . --fix",
            "e2e:ci": "playwright test",
            "release": "yarn test && changeset publish",
            "deploy": "yarn lint && ./deploy.sh",
            "tidy": "eslint . --fix",
            "setup-a": "cp vitest.config.ts dist/",
            "setup-b": "npm i eslint-config-next",
            "dev": "next dev",
            "build": "next build",
        }
        (root / "package.json").write_text(json.dumps({"scripts": scripts}))
        found = dict(discover(str(root)))
        assert found == {"lint": "yarn lint:js", "typecheck": "yarn check", "test": "yarn check"}, found
        src = Sources(str(root))
        assert src.command_families("yarn check") == {"lint", "typecheck", "test"}
        assert src.command_families("yarn dev") == set()
        assert src.command_families("yarn fix:lint") == set()
        assert src.command_families("yarn release") == set()
        assert src.command_families("yarn deploy") == set()
        assert src.command_families("yarn e2e:ci") == set()
        assert src.command_families("yarn tidy") == set()
        assert src.command_families("yarn setup-a") == set()
        assert src.command_families("yarn setup-b") == set()
        assert src.command_families("grep eslint package.json") == set()
        assert src.command_families("echo npm run check") == set()
        assert src.command_families("npm help check") == set()

        # Runner-arg precision: only first positional script, skip value-taking flags
        (root / "package.json").write_text(
            json.dumps(
                {
                    "scripts": {
                        "lint": "eslint .",
                        "test": "vitest run",
                        "types": "tsc --noEmit",
                    }
                }
            )
        )
        src = Sources(str(root))
        assert src.command_families(effective_shell("npm run test lint")) == {"test"}
        assert src.command_families(effective_shell("npm run lint -- test")) == {"lint"}
        assert src.command_families(effective_shell("pnpm --filter types lint")) == {"lint"}
        assert src.command_families(effective_shell("echo npm run test")) == set()
        assert src.command_families(effective_shell("npm help test")) == set()

        # WATCH_RE precision: pnpm -w and jest -w 4 are NOT watch; vitest --watch IS watch
        (root / "package.json").write_text(
            json.dumps(
                {
                    "scripts": {
                        "check": "pnpm -w lint && pnpm -w test",
                        "lint": "eslint .",
                        "test": "vitest run",
                    }
                }
            )
        )
        assert Sources(str(root)).command_families("pnpm check") == {"lint", "test"}

        (root / "package.json").write_text(
            json.dumps({"scripts": {"check": "jest -w 4 && tsc --noEmit && eslint ."}})
        )
        assert Sources(str(root)).command_families("yarn check") == {"lint", "typecheck", "test"}
        assert dict(discover(str(root))) == {
            "lint": "yarn check",
            "typecheck": "yarn check",
            "test": "yarn check",
        }

        (root / "package.json").write_text(
            json.dumps({"scripts": {"test": "vitest --watch", "start": "node ."}})
        )
        assert discover(str(root)) == []

        (root / "package.json").write_text(
            json.dumps(
                {
                    "scripts": {
                        "verify": "npm-run-all typecheck test",
                        "typecheck": "vue-tsc --noEmit",
                        "test": "vitest run",
                        "pretest": "eslint .",
                    }
                }
            )
        )
        assert Sources(str(root)).command_families("npm run verify") == {"lint", "typecheck", "test"}
        assert dict(discover(str(root)))["lint"] == "yarn test"

        (root / "package.json").write_text(
            json.dumps({"scripts": {"test:watch": "jest --watch", "start": "node ."}})
        )
        assert discover(str(root)) == []

        # Makefile edge cases: .PHONY, @-prefixed recipes, # comments, split targets, release/deploy
        (root / "package.json").unlink()
        (root / "Makefile").write_text(
            "VAR ::= value\n"
            ".PHONY: verify release deploy\n"
            "verify:\n"
            "\t@ruff check .\n"
            "\t@mypy src\n"
            "\t@pytest -q\n"
            "verify: build\n"
            "notes:\n"
            "\t# pytest\n"
            "\techo ok # ruff check .\n"
            "release: verify\n"
            "\t./scripts/release.sh\n"
            "deploy:\n"
            "\tpytest && ./deploy.sh\n"
        )
        assert dict(discover(str(root))) == {
            "lint": "make verify",
            "typecheck": "make verify",
            "test": "make verify",
        }, discover(str(root))
        src = Sources(str(root))
        assert src.command_families("make verify") == {"lint", "typecheck", "test"}
        assert src.command_families("make .PHONY") == set()
        assert src.command_families("make notes") == set()
        assert src.command_families("make release") == set()
        assert src.command_families("make deploy") == set()
        assert src.command_families("make -n verify") == set()

        (root / "Makefile").unlink()
        (root / "justfile").write_text("ci: types\n    go test ./...\n\ntypes:\n    mypy src\n")
        assert dict(discover(str(root))) == {"typecheck": "just types", "test": "just ci"}
        src = Sources(str(root))
        assert src.command_families("just ci") == {"typecheck", "test"}
        assert src.command_families("just --dry-run ci") == set()
        assert src.command_families("just --show ci") == set()

    # End-to-end hook tests: fail-closed config errors, zero-check allow, Rust cargo clippy, pipefail
    orig_state_dir = STATE_DIR
    try:
        with tempfile.TemporaryDirectory() as tmp:
            STATE_DIR = Path(tmp) / "state"

            # 1. Fail-closed on malformed package.json, non-object package.json/scripts, unreadable Makefile
            for name, setup_fn in (
                ("bad-json", lambda r: (r / "package.json").write_text("{ invalid json")),
                ("list-pkg", lambda r: (r / "package.json").write_text("[]")),
                ("list-scripts", lambda r: (r / "package.json").write_text('{"scripts": []}')),
            ):
                repo = Path(tmp) / name
                repo.mkdir()
                setup_fn(repo)
                _init_git_repo(repo)
                res = _run_hook(
                    {"hook_event_name": "beforeShellExecution", "cwd": str(repo), "command": "gh pr create"}
                )
                assert res.get("permission") == "deny", (name, res)

            unreadable_repo = Path(tmp) / "unreadable-makefile"
            unreadable_repo.mkdir()
            mk = unreadable_repo / "Makefile"
            mk.write_text("test:\n\tpytest\n")
            _init_git_repo(unreadable_repo)
            mk.chmod(0)
            try:
                if os.geteuid() != 0:
                    res = _run_hook(
                        {
                            "hook_event_name": "beforeShellExecution",
                            "cwd": str(unreadable_repo),
                            "command": "gh pr create",
                        }
                    )
                    assert res.get("permission") == "deny", res
            finally:
                mk.chmod(0o644)

            # 2. Zero-check valid repos allow with NO_CHECKS_MESSAGE
            for name, pkg in (
                ("no-scripts", {"name": "bmo-agent-skills"}),
                ("only-watch", {"scripts": {"start": "node .", "test:watch": "vitest --watch"}}),
            ):
                repo = Path(tmp) / name
                repo.mkdir()
                (repo / "package.json").write_text(json.dumps(pkg))
                _init_git_repo(repo)
                res = _run_hook(
                    {"hook_event_name": "beforeShellExecution", "cwd": str(repo), "command": "gh pr create"}
                )
                assert res.get("permission") == "allow", (name, res)
                assert "no lint, typecheck or test command found" in res.get("agent_message", ""), (name, res)

            # 3. Rust repo: cargo test + cargo clippy -- -D warnings unblock gh pr create
            rust_repo = Path(tmp) / "rust-app"
            rust_repo.mkdir()
            (rust_repo / "Cargo.toml").write_text('[package]\nname = "demo"\nversion = "0.1.0"\n')
            _init_git_repo(rust_repo)
            res = _run_hook(
                {"hook_event_name": "beforeShellExecution", "cwd": str(rust_repo), "command": "gh pr create"}
            )
            assert res.get("permission") == "deny", res
            _run_hook(
                {
                    "hook_event_name": "postToolUse",
                    "cwd": str(rust_repo),
                    "command": "cargo test",
                    "exitCode": 0,
                }
            )
            res = _run_hook(
                {"hook_event_name": "beforeShellExecution", "cwd": str(rust_repo), "command": "gh pr create"}
            )
            assert res.get("permission") == "deny", res
            _run_hook(
                {
                    "hook_event_name": "postToolUse",
                    "cwd": str(rust_repo),
                    "command": "cargo clippy -- -D warnings",
                    "exitCode": 0,
                }
            )
            res = _run_hook(
                {"hook_event_name": "beforeShellExecution", "cwd": str(rust_repo), "command": "gh pr create"}
            )
            assert res.get("permission") == "allow", res

            # 4. Pipefail allowed vs exit-hiding rejected in postToolUse
            js_repo = Path(tmp) / "js-app"
            js_repo.mkdir()
            (js_repo / "package.json").write_text(json.dumps({"scripts": {"test": "vitest run"}}))
            _init_git_repo(js_repo)
            for bad_cmd in (
                "set -o pipefail; npm run test || true",
                "npm run test | tail # pipefail",
                "! npm run test",
            ):
                _run_hook(
                    {"hook_event_name": "postToolUse", "cwd": str(js_repo), "command": bad_cmd, "exitCode": 0}
                )
            res = _run_hook(
                {"hook_event_name": "beforeShellExecution", "cwd": str(js_repo), "command": "gh pr create"}
            )
            assert res.get("permission") == "deny", res
            _run_hook(
                {
                    "hook_event_name": "postToolUse",
                    "cwd": str(js_repo),
                    "command": "set -o pipefail; npm run test | tail -5",
                    "exitCode": 0,
                }
            )
            res = _run_hook(
                {"hook_event_name": "beforeShellExecution", "cwd": str(js_repo), "command": "gh pr create"}
            )
            assert res.get("permission") == "allow", res
    finally:
        STATE_DIR = orig_state_dir

    sys.stderr.write("pr-checks self-test passed\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
