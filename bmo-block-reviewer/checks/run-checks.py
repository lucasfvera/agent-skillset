#!/usr/bin/env python3
"""Portable, diff-scoped ast-grep runner for bmo-block-reviewer.

Auto-detects active rule profiles from the target repo's manifests
(package.json, tsconfig.json, go.mod, go.work) and scanned source files
(read-only), runs ast-grep on changed files/lines (or the full repo with --all),
and prints findings in bmo-block-reviewer format.

Exit codes:
  0  Zero [issue] findings (may still report [style] warnings unless --fail-on-style)
  1  At least one [issue] finding (or [style] with --fail-on-style)
  2  ast-grep unavailable or invalid invocation (caller should fall back to prose rules)
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

CHECKS_DIR = Path(__file__).resolve().parent
RULES_DIR = CHECKS_DIR / "rules"
SGCONFIG_PATH = CHECKS_DIR / "sgconfig.yml"

JS_TS_WEB_EXTS = {".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs", ".html", ".css", ".scss"}
GO_EXTS = {".go"}
SUPPORTED_EXTS = JS_TS_WEB_EXTS | GO_EXTS
IGNORED_PARTS = {
    ".worktrees",
    "node_modules",
    "dist",
    "build",
    "coverage",
    ".angular",
    ".next",
    ".git",
    "vendor",
}
GENERATED_GO_SUFFIXES = (".pb.go", ".pb.gw.go", "_gen.go", "_generated.go")
LANGUAGE_EXTS: dict[str, frozenset[str]] = {
    "typescript": frozenset({".ts", ".mts", ".cts"}),
    "tsx": frozenset({".tsx"}),
    "javascript": frozenset({".js", ".jsx", ".mjs", ".cjs"}),
    "html": frozenset({".html"}),
    "css": frozenset({".css", ".scss"}),
    "go": frozenset({".go"}),
}
TSCONFIG_WALK_IGNORED_DIRS = IGNORED_PARTS | {
    "target",
    "vendor",
    "out",
    "venv",
    "__pycache__",
    ".venv",
    ".cache",
    ".turbo",
    ".nx",
    ".yarn",
    ".pnpm-store",
    ".nuxt",
    ".svelte-kit",
    ".output",
}
ALL_PROFILES = (
    "universal",
    "angular",
    "angular-v19",
    "react",
    "jasmine",
    "testing-library",
    "firestore",
    "zod",
    "path-aliases",
    "go",
)
PINNED_AST_GREP_PKG = "@ast-grep/cli@0.51.0"


TS_JS_EXTENSIONS = (".d.ts", ".mts", ".cts", ".tsx", ".ts", ".jsx", ".js")
NODE_RUNTIME_EXTENSIONS = (".cjs", ".mjs")
NON_TS_ASSET_EXTENSIONS = (
    ".css",
    ".scss",
    ".sass",
    ".less",
    ".json",
    ".svg",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".gif",
    ".ico",
    ".wasm",
    ".txt",
    ".md",
    ".html",
    ".xml",
    ".yaml",
    ".yml",
    ".graphql",
    ".gql",
)


def strip_jsonc(text: str) -> str:
    """Strip // comments, /* */ comments, and trailing commas without touching strings."""
    no_comments: list[str] = []
    i = 0
    n = len(text)
    in_str = False
    while i < n:
        ch = text[i]
        if in_str:
            no_comments.append(ch)
            if ch == "\\" and i + 1 < n:
                no_comments.append(text[i + 1])
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            no_comments.append(ch)
            i += 1
        elif ch == "/" and i + 1 < n and text[i + 1] == "/":
            i += 2
            while i < n and text[i] != "\n":
                i += 1
        elif ch == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
        else:
            no_comments.append(ch)
            i += 1

    cleaned = "".join(no_comments)
    out: list[str] = []
    i = 0
    n = len(cleaned)
    in_str = False
    while i < n:
        ch = cleaned[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(cleaned[i + 1])
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
            i += 1
        elif ch == ",":
            j = i + 1
            while j < n and cleaned[j] in " \t\r\n":
                j += 1
            if j < n and cleaned[j] in "}]":
                i += 1
                continue
            out.append(ch)
            i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def load_jsonc(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        data = json.loads(strip_jsonc(path.read_text(encoding="utf-8-sig")))
        return data if isinstance(data, dict) else {}
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        sys.stderr.write(f"warning: failed to parse {path.name}: {exc}\n")
        return {}


def _strip_dot_slash(path_str: str) -> str:
    s = path_str.replace("\\", "/")
    while s.startswith("./"):
        s = s[2:]
    return s


def _norm_pattern_path(path_str: str) -> str:
    return os.path.normpath(path_str).replace("\\", "/")


def _strip_ts_js_ext(path_str: str) -> str:
    lower = path_str.lower()
    for ext in TS_JS_EXTENSIONS:
        if lower.endswith(ext):
            return path_str[: -len(ext)]
    return path_str


def _glob_to_regex(pattern: str) -> re.Pattern[str]:
    parts: list[str] = ["^"]
    i = 0
    n = len(pattern)
    while i < n:
        ch = pattern[i]
        if ch == "*":
            if i + 1 < n and pattern[i + 1] == "*":
                if i + 2 < n and pattern[i + 2] == "/":
                    parts.append("(?:.*/)?")
                    i += 3
                else:
                    parts.append(".*")
                    i += 2
            else:
                parts.append("[^/]*")
                i += 1
        elif ch == "?":
            parts.append("[^/]")
            i += 1
        else:
            parts.append(re.escape(ch))
            i += 1
    parts.append("(?:/.*)?$")
    return re.compile("".join(parts))


def _is_excluded_by_tsconfig(
    file_path: Path, exclude_raw: list[str] | None, exclude_dir: Path | None
) -> bool:
    if not exclude_raw or exclude_dir is None:
        return False
    try:
        rel = file_path.relative_to(exclude_dir).as_posix()
    except ValueError:
        return False
    for raw_pat in exclude_raw:
        pat = _strip_dot_slash(raw_pat).rstrip("/")
        if not pat:
            continue
        if any(ch in pat for ch in "*?"):
            if _glob_to_regex(pat).match(rel):
                return True
        elif rel == pat or rel.startswith(pat + "/"):
            return True
    return False


def _resolve_extends_target(
    base_dir: Path, spec: str, allow_bare_relative: bool = False
) -> Path | None:
    if not spec:
        return None
    if not allow_bare_relative and not (
        spec.startswith("./") or spec.startswith("../") or spec in (".", "..")
    ):
        return None
    cand = base_dir / spec
    if cand.is_file():
        return cand.resolve()
    if not spec.endswith(".json"):
        with_json = Path(str(cand) + ".json")
        if with_json.is_file():
            return with_json.resolve()
    if cand.is_dir() and (cand / "tsconfig.json").is_file():
        return (cand / "tsconfig.json").resolve()
    return None


def _compile_path_aliases(
    paths_raw: dict | None,
    paths_declaring_dir: Path | None,
    base_url_spec: str | None,
    base_url_declaring_dir: Path | None,
    owner_dir: Path,
) -> list[tuple[str, str]]:
    if not isinstance(paths_raw, dict) or not paths_raw or paths_declaring_dir is None:
        return []

    if base_url_spec is not None and base_url_declaring_dir is not None:
        if "${configDir}" in base_url_spec:
            paths_base_dir = Path(_norm_pattern_path(base_url_spec.replace("${configDir}", str(owner_dir))))
        else:
            paths_base_dir = Path(_norm_pattern_path(str(base_url_declaring_dir / base_url_spec)))
    else:
        paths_base_dir = paths_declaring_dir

    compiled: list[tuple[str, str]] = []
    for alias_pattern, targets_val in paths_raw.items():
        if not isinstance(alias_pattern, str) or not isinstance(targets_val, list):
            continue
        alias_clean = alias_pattern.strip()
        if not alias_clean or alias_clean == "*" or alias_clean.count("*") > 1:
            continue
        norm_alias = _strip_dot_slash(alias_clean)
        for raw_target in targets_val:
            if not isinstance(raw_target, str):
                continue
            target_clean = raw_target.strip()
            if (
                not target_clean
                or target_clean.count("*") > 1
                or ("*" in alias_clean) != ("*" in target_clean)
            ):
                continue
            if "${configDir}" in target_clean:
                abs_target = _norm_pattern_path(target_clean.replace("${configDir}", str(owner_dir)))
                identity_anchor = owner_dir
            else:
                abs_target = _norm_pattern_path(str(paths_base_dir / target_clean))
                identity_anchor = paths_declaring_dir
            try:
                rel_from_anchor = _strip_dot_slash(os.path.relpath(abs_target, str(identity_anchor)))
            except ValueError:
                rel_from_anchor = ""
            # Skip workspace-root identity pass-throughs (e.g. "workspace/*": ["./workspace/*"]).
            if rel_from_anchor == norm_alias:
                continue
            compiled.append((alias_clean, abs_target))
    return compiled


def resolve_tsconfig(
    tsconfig_path: Path, cache: dict[Path, dict], visiting: set[Path] | None = None
) -> dict:
    key = tsconfig_path.resolve()
    if key in cache:
        return cache[key]
    if visiting is None:
        visiting = set()
    if key in visiting:
        return {}

    visiting.add(key)
    try:
        raw = load_jsonc(key)
        if not raw:
            result = {
                "types": None,
                "base_url_spec": None,
                "base_url_declaring_dir": None,
                "paths_raw": None,
                "paths_declaring_dir": None,
                "exclude_raw": None,
                "exclude_declaring_dir": None,
                "own_aliases": [],
                "ref_configs": [],
                "aliases": [],
            }
            cache[key] = result
            return result

        types: list[str] | None = None
        base_url_spec: str | None = None
        base_url_declaring_dir: Path | None = None
        paths_raw: dict | None = None
        paths_declaring_dir: Path | None = None
        exclude_raw: list[str] | None = None
        exclude_declaring_dir: Path | None = None

        ext_raw = raw.get("extends")
        ext_specs = (
            [ext_raw]
            if isinstance(ext_raw, str)
            else ([e for e in ext_raw if isinstance(e, str)] if isinstance(ext_raw, list) else [])
        )
        for spec in ext_specs:
            parent_path = _resolve_extends_target(key.parent, spec)
            if parent_path is None:
                continue
            parent = resolve_tsconfig(parent_path, cache, visiting)
            if parent.get("types") is not None:
                types = parent["types"]
            if parent.get("base_url_spec") is not None:
                base_url_spec = parent["base_url_spec"]
                base_url_declaring_dir = parent["base_url_declaring_dir"]
            if parent.get("paths_raw") is not None:
                paths_raw = parent["paths_raw"]
                paths_declaring_dir = parent["paths_declaring_dir"]
            if parent.get("exclude_raw") is not None:
                exclude_raw = parent["exclude_raw"]
                exclude_declaring_dir = parent["exclude_declaring_dir"]

        opts = raw.get("compilerOptions")
        if isinstance(opts, dict):
            if isinstance(opts.get("types"), list):
                types = opts["types"]
            if isinstance(opts.get("baseUrl"), str):
                base_url_spec = opts["baseUrl"]
                base_url_declaring_dir = key.parent
            if "paths" in opts and isinstance(opts["paths"], dict):
                paths_raw = opts["paths"]
                paths_declaring_dir = key.parent

        if "exclude" in raw and isinstance(raw["exclude"], list):
            exclude_raw = [e for e in raw["exclude"] if isinstance(e, str)]
            exclude_declaring_dir = key.parent

        own_aliases = _compile_path_aliases(
            paths_raw, paths_declaring_dir, base_url_spec, base_url_declaring_dir, key.parent
        )
        aliases = list(own_aliases)
        ref_configs: list[tuple[list[tuple[str, str]], list[str] | None, Path | None]] = []

        # Solution-style tsconfig.json ("files": [], "references": [...]) without own paths:
        # pull only same-directory split configs (e.g. tsconfig.app.json); subdirectory project
        # references resolve directly via find_tsconfig_for_file for files inside them.
        if (
            paths_raw is None
            and raw.get("files") == []
            and isinstance(raw.get("references"), list)
        ):
            for ref in raw["references"]:
                if not isinstance(ref, dict) or not isinstance(ref.get("path"), str):
                    continue
                ref_path = _resolve_extends_target(key.parent, ref["path"], allow_bare_relative=True)
                if ref_path is None or ref_path.parent != key.parent:
                    continue
                ref_cfg = resolve_tsconfig(ref_path, cache, visiting)
                ref_own = ref_cfg.get("own_aliases") or []
                if ref_own:
                    ref_configs.append(
                        (ref_own, ref_cfg.get("exclude_raw"), ref_cfg.get("exclude_declaring_dir"))
                    )
                for nested_ref in ref_cfg.get("ref_configs") or []:
                    if nested_ref not in ref_configs:
                        ref_configs.append(nested_ref)
                for entry in ref_cfg.get("aliases") or []:
                    if entry not in aliases:
                        aliases.append(entry)

        result = {
            "types": types,
            "base_url_spec": base_url_spec,
            "base_url_declaring_dir": base_url_declaring_dir,
            "paths_raw": paths_raw,
            "paths_declaring_dir": paths_declaring_dir,
            "exclude_raw": exclude_raw,
            "exclude_declaring_dir": exclude_declaring_dir,
            "own_aliases": own_aliases,
            "ref_configs": ref_configs,
            "aliases": aliases,
        }
        cache[key] = result
        return result
    finally:
        visiting.discard(key)


def find_tsconfig_for_file(
    file_path: Path, repo_root: Path, cache: dict[Path, dict]
) -> dict | None:
    resolved_parent = file_path.parent.resolve() if file_path.parent.exists() else Path(_norm_pattern_path(str(file_path.parent)))
    resolved_file = resolved_parent / file_path.name
    resolved_root = repo_root.resolve()
    cur = resolved_parent
    within_repo = cur == resolved_root or cur.is_relative_to(resolved_root)

    while True:
        candidate: Path | None = None
        for name in ("tsconfig.json", "tsconfig.base.json"):
            p = cur / name
            if p.is_file():
                candidate = p
                break
        if candidate is not None:
            cfg = resolve_tsconfig(candidate, cache)
            if _is_excluded_by_tsconfig(
                resolved_file, cfg.get("exclude_raw"), cfg.get("exclude_declaring_dir")
            ):
                return None
            ref_configs = cfg.get("ref_configs")
            if ref_configs:
                filtered_aliases: list[tuple[str, str]] = list(cfg.get("own_aliases") or [])
                for ref_aliases, ref_excl_raw, ref_excl_dir in ref_configs:
                    if _is_excluded_by_tsconfig(resolved_file, ref_excl_raw, ref_excl_dir):
                        continue
                    for entry in ref_aliases:
                        if entry not in filtered_aliases:
                            filtered_aliases.append(entry)
                return {**cfg, "aliases": filtered_aliases}
            return cfg
        if within_repo and cur == resolved_root:
            return None
        if cur.parent == cur:
            return None
        cur = cur.parent


def _iter_tsconfig_files_in_dir(root_dir: Path) -> Iterator[Path]:
    for dirpath, dirnames, filenames in os.walk(root_dir, followlinks=False):
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d not in TSCONFIG_WALK_IGNORED_DIRS
            and not d.startswith("bazel-")
            and not os.path.islink(os.path.join(dirpath, d))
        )
        if "tsconfig.json" in filenames:
            yield Path(dirpath) / "tsconfig.json"
        elif "tsconfig.base.json" in filenames:
            yield Path(dirpath) / "tsconfig.base.json"


def _strip_ts_comments(text: str) -> str:
    """Strip // and /* */ comments from a TS import snippet while keeping quotes intact."""
    out: list[str] = []
    i = 0
    n = len(text)
    quote: str | None = None
    while i < n:
        ch = text[i]
        if quote is not None:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in ("'", '"'):
            quote = ch
            out.append(ch)
            i += 1
        elif ch == "/" and i + 1 < n and text[i + 1] == "/":
            i += 2
            while i < n and text[i] != "\n":
                i += 1
            out.append(" ")
        elif ch == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
            out.append(" ")
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def extract_import_specifier(text: str) -> str | None:
    cleaned = _strip_ts_comments(text)
    from_matches = list(re.finditer(r"""\bfrom\s*(['"])(\.\./[^'"]*)\1""", cleaned, re.S))
    if from_matches:
        return from_matches[-1].group(2)
    side_effect = re.search(r"""^\s*import\s*(['"])(\.\./[^'"]*)\1""", cleaned, re.S)
    if side_effect:
        return side_effect.group(2)
    fallback = list(re.finditer(r"""(['"])(\.\./[^'"]*)\1""", cleaned))
    return fallback[-1].group(2) if fallback else None


def match_path_alias(
    file_path: Path, import_spec: str, aliases: list[tuple[str, str]]
) -> str | None:
    if not import_spec.startswith("../") or not aliases:
        return None
    if import_spec.lower().endswith(NODE_RUNTIME_EXTENSIONS):
        return None

    resolved_str = _norm_pattern_path(str(file_path.parent / import_spec))
    resolved_path = Path(resolved_str)
    lower_resolved = resolved_str.lower()
    if (
        not lower_resolved.endswith(TS_JS_EXTENSIONS + NODE_RUNTIME_EXTENSIONS)
        and not resolved_path.is_file()
    ):
        has_node_only_target = any(
            Path(resolved_str + ext).is_file() for ext in NODE_RUNTIME_EXTENSIONS
        )
        if has_node_only_target:
            has_ts_or_js_target = any(
                Path(resolved_str + ext).is_file() for ext in TS_JS_EXTENSIONS
            ) or any(
                (resolved_path / f"index{ext}").is_file() for ext in TS_JS_EXTENSIONS
            )
            if not has_ts_or_js_target:
                return None

    best_score = -1
    best_suggestion: str | None = None

    for alias_pattern, abs_target in aliases:
        if "*" in abs_target:
            t_prefix, t_suffix = abs_target.split("*", 1)
            if not resolved_str.startswith(t_prefix):
                continue
            remainder = resolved_str[len(t_prefix) :]
            matched_star: str | None = None
            if t_suffix == "":
                if remainder:
                    matched_star = remainder
            else:
                stripped_suffix = _strip_ts_js_ext(t_suffix)
                lower_rem = remainder.lower()
                if stripped_suffix == "":
                    # Pure-extension suffix (e.g. "./src/app/*.ts"): match same extension or
                    # extensionless TS module; reject mismatched extensions like .js/.tsx/.css.
                    if lower_rem.endswith(t_suffix.lower()):
                        cand_star = remainder[: -len(t_suffix)]
                        if cand_star:
                            matched_star = cand_star
                    elif (
                        remainder
                        and not lower_rem.endswith(
                            TS_JS_EXTENSIONS + NODE_RUNTIME_EXTENSIONS + NON_TS_ASSET_EXTENSIONS
                        )
                        and not resolved_path.is_file()
                    ):
                        has_exact_ext_file = Path(resolved_str + t_suffix).is_file()
                        has_other_ts_file = any(
                            Path(resolved_str + ext).is_file() for ext in TS_JS_EXTENSIONS
                        )
                        if has_exact_ext_file or (not has_other_ts_file and not resolved_path.is_dir()):
                            matched_star = remainder
                elif stripped_suffix == "/index":
                    # Barrel-index suffix (e.g. "./libs/*/index.ts"): match explicit /index[.<ext>]
                    # or a directory barrel, never nested non-index files under the directory.
                    if remainder.endswith(t_suffix) and len(remainder) > len(t_suffix):
                        matched_star = remainder[: -len(t_suffix)]
                    elif remainder.endswith("/index") and len(remainder) > len("/index"):
                        matched_star = remainder[: -len("/index")]
                    elif lower_rem.endswith(TS_JS_EXTENSIONS):
                        rem_no_ext = _strip_ts_js_ext(remainder)
                        if rem_no_ext.endswith("/index") and len(rem_no_ext) > len("/index"):
                            matched_star = rem_no_ext[: -len("/index")]
                    elif remainder and not lower_rem.endswith(
                        TS_JS_EXTENSIONS + NODE_RUNTIME_EXTENSIONS + NON_TS_ASSET_EXTENSIONS
                    ):
                        has_barrel = Path(resolved_str + t_suffix).is_file() or any(
                            (resolved_path / f"index{ext}").is_file() for ext in TS_JS_EXTENSIONS
                        )
                        has_non_index_file = resolved_path.is_file() or any(
                            Path(resolved_str + ext).is_file() for ext in TS_JS_EXTENSIONS
                        )
                        if has_barrel or (not has_non_index_file and "/" not in remainder):
                            matched_star = remainder
                else:
                    suffix_candidates = [t_suffix]
                    if stripped_suffix != t_suffix:
                        suffix_candidates.append(stripped_suffix)
                    if stripped_suffix.endswith("/index"):
                        suffix_candidates.append(stripped_suffix[: -len("/index")])
                    for suf in suffix_candidates:
                        if remainder.endswith(suf) and len(remainder) > len(suf):
                            matched_star = remainder[: -len(suf)]
                            break
                    if matched_star is None and lower_rem.endswith(TS_JS_EXTENSIONS):
                        rem_no_ext = _strip_ts_js_ext(remainder)
                        if rem_no_ext.endswith(stripped_suffix) and len(rem_no_ext) > len(stripped_suffix):
                            matched_star = rem_no_ext[: -len(stripped_suffix)]
            if matched_star is None:
                continue
            a_prefix, a_suffix = alias_pattern.split("*", 1)
            suggestion = f"{a_prefix}{matched_star}{a_suffix}"
            score = len(t_prefix) + len(t_suffix)
        else:
            stripped = _strip_ts_js_ext(abs_target)
            exact_candidates = {abs_target, stripped}
            if stripped.endswith("/index"):
                exact_candidates.add(stripped[: -len("/index")])
            is_exact_match = resolved_str in exact_candidates
            if not is_exact_match and lower_resolved.endswith(TS_JS_EXTENSIONS):
                is_exact_match = _strip_ts_js_ext(resolved_str) in exact_candidates
            if not is_exact_match:
                continue
            suggestion = alias_pattern
            score = len(abs_target) + 1000

        if score > best_score:
            best_score = score
            best_suggestion = suggestion

    return best_suggestion


def parse_major_version(spec: str) -> int | None:
    match = re.search(r"(\d+)", spec or "")
    return int(match.group(1)) if match else None


def collect_deps(repo_root: Path) -> dict[str, str]:
    deps: dict[str, str] = {}
    candidates = [repo_root / "package.json"]
    for sub in ("packages", "apps"):
        subdir = repo_root / sub
        if subdir.is_dir():
            candidates.extend(sorted(subdir.glob("*/package.json")))
    for pkg_path in candidates:
        pkg = load_jsonc(pkg_path)
        for section in ("dependencies", "devDependencies", "peerDependencies"):
            block = pkg.get(section)
            if isinstance(block, dict):
                for name, ver in block.items():
                    if name not in deps and isinstance(ver, str):
                        deps[name] = ver
    return deps


def is_generated_go_filename(name: str) -> bool:
    lower = name.lower()
    return lower.endswith(GENERATED_GO_SUFFIXES) or (
        lower.startswith("zz_generated.") and lower.endswith(".go")
    )


def is_ignored_path(rel_path: Path) -> bool:
    return bool(set(rel_path.parts) & IGNORED_PARTS) or is_generated_go_filename(rel_path.name)


def _relative_for_ignore(repo_root: Path, path: Path) -> Path:
    if path.is_absolute():
        try:
            return path.relative_to(repo_root)
        except ValueError:
            try:
                return path.resolve().relative_to(repo_root.resolve())
            except ValueError:
                return Path(path.name)
    return path


def _walk_supported_exts(root_dir: Path, stop_when: set[str] | None = None) -> set[str]:
    exts: set[str] = set()
    for dirpath, dirnames, filenames in os.walk(root_dir, followlinks=False):
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d not in TSCONFIG_WALK_IGNORED_DIRS
            and not d.startswith("bazel-")
            and not os.path.islink(os.path.join(dirpath, d))
        )
        for fname in filenames:
            if is_generated_go_filename(fname):
                continue
            ext = Path(fname).suffix.lower()
            if ext in SUPPORTED_EXTS:
                exts.add(ext)
                if stop_when is not None and stop_when <= exts:
                    return exts
    return exts


def _walk_lang_presence(root_dir: Path, need_js_ts: bool, need_go: bool) -> tuple[bool, bool]:
    found_js_ts = not need_js_ts
    found_go = not need_go
    if found_js_ts and found_go:
        return True, True
    for dirpath, dirnames, filenames in os.walk(root_dir, followlinks=False):
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d not in TSCONFIG_WALK_IGNORED_DIRS
            and not d.startswith("bazel-")
            and not os.path.islink(os.path.join(dirpath, d))
        )
        for fname in filenames:
            if is_generated_go_filename(fname):
                continue
            ext = Path(fname).suffix.lower()
            if not found_js_ts and ext in JS_TS_WEB_EXTS:
                found_js_ts = True
            elif not found_go and ext in GO_EXTS:
                found_go = True
            if found_js_ts and found_go:
                return True, True
    return found_js_ts, found_go


def collect_target_exts(repo_root: Path, targets: list[Path]) -> set[str]:
    exts: set[str] = set()
    for target in targets:
        rel = _relative_for_ignore(repo_root, target)
        if target.is_file():
            if is_ignored_path(rel):
                continue
            ext = target.suffix.lower()
            if ext in SUPPORTED_EXTS:
                exts.add(ext)
        elif target.is_dir():
            if set(rel.parts) & IGNORED_PARTS:
                continue
            exts.update(_walk_supported_exts(target, stop_when=SUPPORTED_EXTS))
            if exts >= SUPPORTED_EXTS:
                break
    return exts


def _has_js_ts_manifest(root_dir: Path) -> bool:
    for name in ("package.json", "tsconfig.json", "tsconfig.base.json"):
        if (root_dir / name).is_file():
            return True
    for sub in ("packages", "apps"):
        subdir = root_dir / sub
        if subdir.is_dir():
            if any(subdir.glob("*/package.json")) or any(subdir.glob("*/tsconfig.json")):
                return True
    return False


def _has_go_manifest(root_dir: Path) -> bool:
    return (root_dir / "go.mod").is_file() or (root_dir / "go.work").is_file()


def detect_profiles(repo_root: Path, targets: list[Path] | None = None) -> list[str]:
    want_js_ts = False
    want_go = False

    if targets:
        target_exts = collect_target_exts(repo_root, targets)
        has_dir_target = any(t.is_dir() for t in targets)
        if target_exts:
            want_js_ts = bool(target_exts & JS_TS_WEB_EXTS)
            want_go = bool(target_exts & GO_EXTS)
        if has_dir_target or not target_exts:
            for target in targets:
                if target.is_dir():
                    if _has_js_ts_manifest(target):
                        want_js_ts = True
                    if _has_go_manifest(target):
                        want_go = True
            if not target_exts and not has_dir_target:
                if _has_js_ts_manifest(repo_root):
                    want_js_ts = True
                if _has_go_manifest(repo_root):
                    want_go = True
    else:
        want_js_ts = _has_js_ts_manifest(repo_root)
        want_go = _has_go_manifest(repo_root)
        if not (want_js_ts and want_go):
            want_js_ts, want_go = _walk_lang_presence(
                repo_root, need_js_ts=not want_js_ts, need_go=not want_go
            )

    profiles: list[str] = []
    if want_js_ts:
        profiles.append("universal")
        deps = collect_deps(repo_root)

        angular_ver = deps.get("@angular/core")
        if angular_ver is not None:
            profiles.append("angular")
            major = parse_major_version(angular_ver)
            if major is not None and major >= 19:
                profiles.append("angular-v19")

        if "react" in deps:
            profiles.append("react")

        has_jasmine = any(k in deps for k in ("jasmine", "jasmine-core", "@types/jasmine"))
        has_paths = False
        tsconfig_cache: dict[Path, dict] = {}

        def record_cfg(cfg: dict | None) -> None:
            nonlocal has_jasmine, has_paths
            if not cfg:
                return
            if cfg.get("aliases"):
                has_paths = True
            types = cfg.get("types")
            if isinstance(types, list) and "jasmine" in types:
                has_jasmine = True

        if targets:
            for target in targets:
                if target.is_file():
                    record_cfg(find_tsconfig_for_file(target, repo_root, tsconfig_cache))
                elif target.is_dir():
                    record_cfg(find_tsconfig_for_file(target / "_", repo_root, tsconfig_cache))
                    if not has_paths:
                        for ts_path in _iter_tsconfig_files_in_dir(target):
                            record_cfg(resolve_tsconfig(ts_path, tsconfig_cache))
                            if has_paths:
                                break
                if has_paths and has_jasmine:
                    break
        else:
            root_cfg_path = (
                repo_root / "tsconfig.json"
                if (repo_root / "tsconfig.json").is_file()
                else (repo_root / "tsconfig.base.json" if (repo_root / "tsconfig.base.json").is_file() else None)
            )
            if root_cfg_path is not None:
                record_cfg(resolve_tsconfig(root_cfg_path, tsconfig_cache))
            for sub in ("packages", "apps"):
                subdir = repo_root / sub
                if subdir.is_dir():
                    for ts_path in sorted(subdir.glob("*/tsconfig.json")):
                        record_cfg(resolve_tsconfig(ts_path, tsconfig_cache))

        if has_jasmine:
            profiles.append("jasmine")

        if any(k.startswith("@testing-library/") for k in deps):
            profiles.append("testing-library")

        if any(k in deps for k in ("firebase", "@angular/fire", "@google-cloud/firestore")):
            profiles.append("firestore")

        if "zod" in deps:
            profiles.append("zod")

        if has_paths:
            profiles.append("path-aliases")

    if want_go:
        profiles.append("go")

    if not profiles:
        profiles.append("universal")

    return profiles


def resolve_ast_grep() -> list[str] | None:
    override = os.environ.get("BMO_AST_GREP_BIN")
    if override:
        if override.lower() == "none":
            return None
        return [override]

    for candidate in ("ast-grep", "sg"):
        binary = shutil.which(candidate)
        if not binary:
            continue
        try:
            probe = subprocess.run(
                [binary, "--version"], capture_output=True, text=True, timeout=5
            )
            if probe.returncode == 0 and "ast-grep" in (probe.stdout + probe.stderr).lower():
                return [binary]
        except (OSError, subprocess.SubprocessError):
            continue

    npx = shutil.which("npx")
    if npx:
        try:
            probe = subprocess.run(
                [npx, "-y", "-p", PINNED_AST_GREP_PKG, "ast-grep", "--version"],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if probe.returncode == 0 and "ast-grep" in (probe.stdout + probe.stderr).lower():
                return [npx, "-y", "-p", PINNED_AST_GREP_PKG, "ast-grep"]
        except (OSError, subprocess.SubprocessError):
            pass
    return None


def git(repo_root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo_root), *args], capture_output=True, text=True
    )


def git_checked(repo_root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    res = git(repo_root, *args)
    if res.returncode != 0:
        detail = res.stderr.strip() or res.stdout.strip() or f"exit {res.returncode}"
        raise RuntimeError(f"git {' '.join(args)} failed: {detail}")
    return res


def default_base_ref(repo_root: Path) -> str | None:
    sym = git(repo_root, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")
    if sym.returncode == 0 and sym.stdout.strip():
        return sym.stdout.strip().removeprefix("refs/remotes/")
    for ref in ("origin/main", "origin/master", "main", "master"):
        if git(repo_root, "rev-parse", "--verify", "--quiet", ref).returncode == 0:
            return ref
    return None


def parse_diff_added_lines(diff_text: str) -> dict[str, set[int]]:
    """Return 1-based line numbers added/modified in unified -U0 git diff output."""
    added: dict[str, set[int]] = {}
    current_file: str | None = None
    for line in diff_text.splitlines():
        if line.startswith("+++ b/"):
            current_file = line[6:]
            added.setdefault(current_file, set())
        elif line.startswith("+++ /dev/null"):
            current_file = None
        elif current_file and line.startswith("@@ "):
            match = re.search(r"\+(\d+)(?:,(\d+))?", line)
            if match:
                start = int(match.group(1))
                count = 1 if match.group(2) is None else int(match.group(2))
                if count > 0:
                    added[current_file].update(range(start, start + count))
    return added


def collect_diff_targets(
    repo_root: Path, base_ref: str | None, staged_only: bool = False
) -> tuple[list[Path], dict[str, set[int]] | None, str]:
    """Return (existing supported file paths, added 1-based lines map or None, scope label)."""
    added_lines: dict[str, set[int]] = {}
    whole_files: set[str] = set()

    if staged_only:
        res = git_checked(repo_root, "diff", "--cached", "-U0", "--diff-filter=ACMR")
        for rel, lines in parse_diff_added_lines(res.stdout).items():
            added_lines.setdefault(rel, set()).update(lines)
        label = "staged diff"
    else:
        if base_ref:
            merge_base = git_checked(repo_root, "merge-base", base_ref, "HEAD").stdout.strip()
            # Diff merge-base directly against the working tree so committed, staged,
            # and unstaged edits all resolve to exact working-tree line numbers.
            res = git_checked(repo_root, "diff", "-U0", "--diff-filter=ACMR", merge_base)
            diffs = [res.stdout]
        elif git(repo_root, "rev-parse", "--verify", "--quiet", "HEAD").returncode == 0:
            res = git_checked(repo_root, "diff", "-U0", "--diff-filter=ACMR", "HEAD")
            diffs = [res.stdout]
        else:
            diffs = [
                git_checked(repo_root, "diff", "--cached", "-U0", "--diff-filter=ACMR").stdout,
                git_checked(repo_root, "diff", "-U0", "--diff-filter=ACMR").stdout,
            ]
        for text in diffs:
            for rel, lines in parse_diff_added_lines(text).items():
                added_lines.setdefault(rel, set()).update(lines)

        untracked = git_checked(repo_root, "ls-files", "--others", "--exclude-standard")
        for rel in untracked.stdout.splitlines():
            if rel.strip():
                whole_files.add(rel.strip())
        label = f"diff vs {base_ref}" if base_ref else "working tree diff"

    rel_paths = sorted(set(added_lines.keys()) | whole_files)
    targets: list[Path] = []
    filtered_lines: dict[str, set[int]] = {}
    for rel in rel_paths:
        if is_ignored_path(Path(rel)):
            continue
        full = repo_root / rel
        if not full.is_file() or full.suffix.lower() not in SUPPORTED_EXTS:
            continue
        targets.append(full)
        if rel in whole_files:
            line_count = len(full.read_text(encoding="utf-8", errors="ignore").splitlines())
            filtered_lines[rel] = set(range(1, line_count + 1))
        else:
            filtered_lines[rel] = added_lines.get(rel, set())
    return targets, filtered_lines, label


def parse_rule_top_language(yaml_text: str) -> str:
    match = re.search(r"^language:\s*([A-Za-z0-9_+-]+)", yaml_text, re.M)
    return match.group(1).strip() if match else "TypeScript"


def parse_rule_languages(yaml_text: str) -> list[str]:
    match = re.search(r"^\s*languages:\s*\[([^\]]+)\]", yaml_text, re.M)
    if match:
        langs = [item.strip().strip("'\"") for item in match.group(1).split(",") if item.strip()]
        if langs:
            return langs
    return [parse_rule_top_language(yaml_text)]


def parse_rule_id(yaml_text: str) -> str:
    match = re.search(r"^id:\s*([A-Za-z0-9_-]+)", yaml_text, re.M)
    return match.group(1) if match else ""


def parse_rule_coverage(yaml_text: str) -> str:
    match = re.search(r"^\s*coverage:\s*(full|partial)\b", yaml_text, re.M)
    return match.group(1) if match else "full"


def _language_matches_exts(lang: str, target_exts: set[str]) -> bool:
    exts = LANGUAGE_EXTS.get(lang.lower())
    if exts is None:
        return True
    return bool(exts & target_exts)


def materialize_rules(
    profiles: list[str], temp_dir: Path, target_exts: set[str] | None = None
) -> tuple[Path, list[str], list[str]]:
    """Copy active profile rules into temp_dir, expanding multi-language variants.

    When target_exts is provided, only rules (and language variants) matching
    at least one scanned file extension are materialized and reported.

    Returns (sgconfig_path, full_rule_ids, partial_rule_ids).
    """
    rule_out = temp_dir / "rules"
    rule_out.mkdir(parents=True, exist_ok=True)
    full_ids: list[str] = []
    partial_ids: list[str] = []

    for profile in profiles:
        src_dir = RULES_DIR / profile
        if not src_dir.is_dir():
            continue
        for rule_file in sorted(src_dir.glob("*.yml")):
            raw = rule_file.read_text(encoding="utf-8")
            base_id = parse_rule_id(raw)
            if not base_id:
                continue
            langs = parse_rule_languages(raw)
            active_langs = (
                langs
                if target_exts is None
                else [lang for lang in langs if _language_matches_exts(lang, target_exts)]
            )
            if not active_langs:
                continue
            if parse_rule_coverage(raw) == "partial":
                partial_ids.append(base_id)
            else:
                full_ids.append(base_id)
            top_lang = parse_rule_top_language(raw)
            for idx, lang in enumerate(active_langs):
                if idx == 0 and lang.lower() == top_lang.lower():
                    dest = rule_out / f"{base_id}.yml"
                    dest.write_text(raw, encoding="utf-8")
                elif idx == 0:
                    variant = re.sub(
                        r"^language:\s*\S+",
                        f"language: {lang}",
                        raw,
                        count=1,
                        flags=re.M,
                    )
                    dest = rule_out / f"{base_id}.yml"
                    dest.write_text(variant, encoding="utf-8")
                else:
                    suffix = lang.lower()
                    variant = re.sub(
                        r"^id:\s*[A-Za-z0-9_-]+",
                        f"id: {base_id}__{suffix}",
                        raw,
                        count=1,
                        flags=re.M,
                    )
                    variant = re.sub(
                        r"^language:\s*\S+",
                        f"language: {lang}",
                        variant,
                        count=1,
                        flags=re.M,
                    )
                    dest = rule_out / f"{base_id}__{suffix}.yml"
                    dest.write_text(variant, encoding="utf-8")

    cfg = temp_dir / "sgconfig.yml"
    cfg.write_text("ruleDirs:\n  - rules\n", encoding="utf-8")
    return cfg, sorted(set(full_ids)), sorted(set(partial_ids))


def normalize_rule_id(rule_id: str) -> str:
    return rule_id.split("__", 1)[0]


def tier_from_match(item: dict) -> str:
    meta = item.get("metadata") or {}
    if isinstance(meta, dict) and meta.get("tier") in ("issue", "style"):
        return str(meta["tier"])
    return "issue" if item.get("severity") == "error" else "style"


def run_scan(
    sg_cmd: list[str],
    repo_root: Path,
    profiles: list[str],
    targets: list[Path],
    line_filter: dict[str, set[int]] | None,
) -> tuple[list[dict], list[str], list[str]]:
    if not targets:
        return [], [], []

    target_exts = collect_target_exts(repo_root, targets)
    if not target_exts:
        return [], [], []

    with tempfile.TemporaryDirectory(prefix="bmo-ast-grep-") as tmp:
        cfg, full_ids, partial_ids = materialize_rules(profiles, Path(tmp), target_exts=target_exts)
        if not full_ids and not partial_ids:
            return [], [], []

        rel_targets = [str(t.relative_to(repo_root)) if t.is_relative_to(repo_root) else str(t) for t in targets]
        cmd = [
            *sg_cmd,
            "scan",
            "-c",
            str(cfg),
            "--json=compact",
            "--include-metadata",
            *rel_targets,
        ]
        proc = subprocess.run(cmd, cwd=str(repo_root), capture_output=True, text=True)
        if proc.returncode not in (0, 1):
            raise RuntimeError(
                f"ast-grep scan exited {proc.returncode}: {proc.stderr.strip() or proc.stdout.strip()}"
            )
        raw_out = proc.stdout.strip()
        if not raw_out:
            return [], full_ids, partial_ids
        try:
            matches = json.loads(raw_out)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"Failed to parse ast-grep JSON output: {exc}\n{proc.stderr}") from exc

    findings: list[dict] = []
    seen: set[tuple[str, str, int, int]] = set()
    tsconfig_cache: dict[Path, dict] = {}
    resolved_repo_root = repo_root.resolve()
    for item in matches:
        file_rel = str(item.get("file") or "").removeprefix("./")
        if is_ignored_path(Path(file_rel)):
            continue
        start = ((item.get("range") or {}).get("start") or {})
        end = ((item.get("range") or {}).get("end") or {})
        start_line = int(start.get("line", 0)) + 1
        end_line = int(end.get("line", start_line - 1)) + 1
        col = int(start.get("column", 0)) + 1

        if line_filter is not None:
            allowed = line_filter.get(file_rel)
            if allowed is not None and not any(ln in allowed for ln in range(start_line, end_line + 1)):
                continue

        rule_id = normalize_rule_id(str(item.get("ruleId") or ""))
        note = str(item.get("note") or "").strip()
        if rule_id == "use-path-aliases-not-relative-parents":
            cand_abs = (
                Path(file_rel)
                if Path(file_rel).is_absolute()
                else Path(_norm_pattern_path(str(resolved_repo_root / file_rel)))
            )
            file_abs = cand_abs.resolve() if cand_abs.exists() else cand_abs
            cfg = find_tsconfig_for_file(file_abs, resolved_repo_root, tsconfig_cache)
            aliases = (cfg or {}).get("aliases") or []
            if not aliases:
                continue
            spec = extract_import_specifier(str(item.get("text") or item.get("lines") or ""))
            if not spec:
                continue
            suggested = match_path_alias(file_abs, spec, aliases)
            if suggested is None:
                continue
            note = f"Replace `{spec}` with `{suggested}` (from `tsconfig.json` `compilerOptions.paths`)."

        dedupe_key = (rule_id, file_rel, start_line, col)
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)

        meta = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
        findings.append(
            {
                "rule_id": rule_id,
                "tier": tier_from_match(item),
                "domain": str(meta.get("domain") or "core"),
                "file": file_rel,
                "line": start_line,
                "column": col,
                "snippet": str(item.get("lines") or "").strip(),
                "message": str(item.get("message") or "").strip(),
                "note": note,
            }
        )

    findings.sort(key=lambda f: (0 if f["tier"] == "issue" else 1, f["file"], f["line"], f["rule_id"]))
    return findings, full_ids, partial_ids


def format_markdown(
    findings: list[dict],
    profiles: list[str],
    checked_rules: list[str],
    partial_rules: list[str],
    scope_label: str,
    file_count: int,
) -> str:
    issues = [f for f in findings if f["tier"] == "issue"]
    styles = [f for f in findings if f["tier"] == "style"]
    lines: list[str] = []

    if not findings:
        lines.append("No deterministic findings.")
    else:
        for f in findings:
            loc = f"`{f['file']}:{f['line']}`"
            note = f" Fix: {f['note']}" if f["note"] else ""
            lines.append(f"- [{f['tier']}] [{f['rule_id']}] {loc} — {f['message']}{note}")

    verdict = (
        "block — fix issues"
        if issues
        else ("fix style before ship" if styles else "ship")
    )
    lines.append("")
    lines.append(f"Profiles: {', '.join(profiles)}")
    checked_display = ", ".join(checked_rules) if checked_rules else "none"
    lines.append(f"Checked rules ({len(checked_rules)}): {checked_display}")
    if partial_rules:
        lines.append(f"Partial rules ({len(partial_rules)}, keep semantic AI pass): {', '.join(partial_rules)}")
    lines.append(f"Scope: {scope_label} ({file_count} target(s))")
    lines.append(f"Summary: {len(issues)} issue(s), {len(styles)} style(s)")
    lines.append(f"Verdict: {verdict}")
    return "\n".join(lines)


def self_test() -> int:
    # 1. JSONC stripping with //, /* */, strings containing //, /*, and ,}/,], trailing commas
    raw_ts = """{
      // comment with "quotes"
      "compilerOptions": {
        "paths": { "@app/*": ["./src/app/*"], },
        "url": "https://example.com/*", /* block comment */
        "blockInStr": "keep /* comment */ and // slash and ,} and ,]",
      },
    }"""
    parsed = json.loads(strip_jsonc(raw_ts))
    assert parsed["compilerOptions"]["paths"] == {"@app/*": ["./src/app/*"]}, parsed
    assert parsed["compilerOptions"]["url"] == "https://example.com/*", parsed
    assert parsed["compilerOptions"]["blockInStr"] == "keep /* comment */ and // slash and ,} and ,]", parsed

    # 2. Angular major version parsing
    assert parse_major_version("^22.0.0") == 22
    assert parse_major_version("~18.2.3") == 18
    assert parse_major_version(">=19.0.0") == 19
    assert parse_major_version("") is None

    # 3. Unified diff hunk parsing
    diff = (
        "+++ b/src/app/foo.ts\n"
        "@@ -10,0 +11,3 @@\n"
        "+line11\n+line12\n+line13\n"
        "@@ -20,1 +23 @@\n"
        "+line23\n"
        "@@ -30,2 +33,0 @@\n"
        "-deleted\n"
    )
    lines_map = parse_diff_added_lines(diff)
    assert lines_map == {"src/app/foo.ts": {11, 12, 13, 23}}, lines_map

    # 4. Profile detection on synthetic repo
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "package.json").write_text(
            json.dumps(
                {
                    "dependencies": {
                        "@angular/core": "^20.0.0",
                        "firebase": "12.0.0",
                        "react": "^19.0.0",
                        "zod": "^3.24.0",
                    },
                    "devDependencies": {
                        "@types/jasmine": "~5.0.0",
                        "@testing-library/react": "^16.0.0",
                    },
                }
            )
        )
        (root / "tsconfig.json").write_text(
            '{\n  // paths\n  "compilerOptions": { "paths": { "@app/*": ["./src/*"] } }\n}\n'
        )
        (root / "go.mod").write_text("module example.com/demo\n\ngo 1.24\n")
        profs = detect_profiles(root)
        assert profs == list(ALL_PROFILES), profs
        _, full_ids, partial_ids = materialize_rules(profs, root / "mat")
        assert len(full_ids) + len(partial_ids) == 55, (len(full_ids), len(partial_ids))
        assert not (set(full_ids) & set(partial_ids))
        assert parse_rule_languages("id: demo\nlanguage: Go\n") == ["Go"]
        assert parse_rule_languages("id: demo\n") == ["TypeScript"]

    # 5. Run ast-grep test on all bundled rules
    sg_cmd = resolve_ast_grep()
    if sg_cmd is None:
        sys.stderr.write("ast-grep unavailable; cannot run rule tests\n")
        return 2
    res = subprocess.run(
        [*sg_cmd, "test", "--skip-snapshot-tests", "-c", str(SGCONFIG_PATH)],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        sys.stderr.write(res.stdout + "\n" + res.stderr + "\n")
        return res.returncode

    # 6. Verify every materialized language variant (TS, TSX, JS, HTML, CSS, Go) parses and scans
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "a.ts").write_text("const ok = a === b;\n")
        (root / "b.tsx").write_text("export const C = () => <div />;\n")
        (root / "c.js").write_text("const bad = a == b;\n")
        (root / "d.html").write_text('<img src="x.png" width="10" height="10" />\n')
        (root / "e.css").write_text(".box { color: #ff0000; }\n")
        (root / "f.go").write_text("package demo\n\nvar x interface{}\n")
        targets = [root / n for n in ("a.ts", "b.tsx", "c.js", "d.html", "e.css", "f.go")]
        findings, _, _ = run_scan(sg_cmd, root, list(ALL_PROFILES), targets, None)
        hit_ids = {f["rule_id"] for f in findings}
        for expected in (
            "strict-equality",
            "use-ng-optimized-image",
            "preserve-semantic-roles-and-a11y",
            "prefer-design-tokens",
            "go-use-any",
        ):
            assert expected in hit_ids, (expected, hit_ids)

    # 7. Verify diff-line filtering tracks working-tree coordinates when unstaged edits
    #    insert lines above committed branch edits (while still ignoring unchanged base lines)
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp)
        git_checked(repo, "init")
        git_checked(repo, "checkout", "-B", "main")
        sample = repo / "sample.ts"
        sample.write_text("const keep = 1;\nconst preExisting = a == b;\nconst tail = 2;\n")
        git_checked(repo, "add", "sample.ts")
        git_checked(repo, "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "base")

        git_checked(repo, "checkout", "-b", "feat")
        sample.write_text(
            "const keep = 1;\nconst preExisting = a == b;\nconst tail = 2;\nconst committedBad = c == d;\n"
        )
        git_checked(repo, "add", "sample.ts")
        git_checked(repo, "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "feat")

        # Insert 3 clean lines at the top and 1 unstaged violation at the bottom.
        # preExisting shifts from line 2 -> 5 (must stay ignored);
        # committedBad shifts from line 4 -> 7 (must still be flagged at line 7);
        # unstagedBad is on line 8 (must be flagged at line 8).
        sample.write_text(
            "const top1 = 1;\n"
            "const top2 = 2;\n"
            "const top3 = 3;\n"
            "const keep = 1;\n"
            "const preExisting = a == b;\n"
            "const tail = 2;\n"
            "const committedBad = c == d;\n"
            "const unstagedBad = e == f;\n"
        )
        diff_targets, diff_lines, _ = collect_diff_targets(repo, "main")
        diff_findings, checked_ids, _ = run_scan(sg_cmd, repo, ["universal"], diff_targets, diff_lines)
        eq_lines = sorted(f["line"] for f in diff_findings if f["rule_id"] == "strict-equality")
        assert eq_lines == [7, 8], (eq_lines, diff_lines, diff_findings)
        assert "strict-equality" in checked_ids, checked_ids

        # 8. Verify non-JS/TS-only diff reports zero checked rules (so AI does not skip them)
        git_checked(repo, "checkout", "--", "sample.ts")
        git_checked(repo, "checkout", "-b", "docs-only", "main")
        (repo / "notes.py").write_text("print('hi')\n")
        py_targets, py_lines, _ = collect_diff_targets(repo, "main")
        assert py_targets == [], py_targets
        _, py_checked, py_partial = run_scan(sg_cmd, repo, ["universal"], py_targets, py_lines)
        assert py_checked == [] and py_partial == [], (py_checked, py_partial)

        # 9. Verify failed git diff, unknown profile, missing path, and unavailable ast-grep exit 2
        with contextlib.redirect_stdout(io.StringIO()):
            assert main(["--repo", str(repo), "--base", "nonexistent-ref", "--format", "json"]) == 2
            assert main(["--repo", str(repo), "--profiles", "universal,bogus", "--format", "json"]) == 2
            assert main(["--repo", str(repo), "does-not-exist.ts", "--format", "json"]) == 2

            prev_bin = os.environ.get("BMO_AST_GREP_BIN")
            try:
                os.environ["BMO_AST_GREP_BIN"] = "none"
                assert main(["--repo", str(repo), "--format", "json"]) == 2
            finally:
                if prev_bin is None:
                    os.environ.pop("BMO_AST_GREP_BIN", None)
                else:
                    os.environ["BMO_AST_GREP_BIN"] = prev_bin

    # 10. Path-alias scoping: JSONC + extends (array, extensionless, external, cycles), no/empty
    #     paths, monorepo per-package scoping, identity pass-through exclusion, exact-file aliases,
    #     and .cjs/.mjs skipping.
    with tempfile.TemporaryDirectory() as tmp:
        # 10a. JSONC comments + array/extensionless/external extends + strings with // and /* -> flags ../../foo
        ext_repo = Path(tmp) / "ext-repo"
        (ext_repo / "src" / "app" / "feat" / "sub").mkdir(parents=True)
        (ext_repo / "src" / "remark").mkdir(parents=True)
        (ext_repo / "src" / "remark" / "nodePlugin.cjs").write_text("module.exports = {};\n")
        (ext_repo / "tsconfig.base.json").write_text(
            '{\n'
            '  // Base config with URL string containing // and /*\n'
            '  "compilerOptions": {\n'
            '    "types": ["jasmine"],\n'
            '    "paths": {\n'
            '      "@app/*": ["src/app/*"], // trailing comma + /* inside string\n'
            '    },\n'
            '  },\n'
            '  "docsUrl": "https://example.com/a/*b",\n'
            '}\n'
        )
        (ext_repo / "tsconfig.override.json").write_text(
            '{\n  "compilerOptions": { "strict": true }\n}\n'
        )
        (ext_repo / "tsconfig.json").write_text(
            '{\n'
            '  /* TS 5+ array extends with external pkg + extensionless local paths */\n'
            '  "extends": ["@tsconfig/strictest/tsconfig.json", "./tsconfig.base", "./tsconfig.override"],\n'
            '}\n'
        )
        target_ts = ext_repo / "src" / "app" / "feat" / "sub" / "view.ts"
        target_ts.write_text(
            "import { foo } from '../../shared/foo';\n"
            "import { outside } from '../../../../scripts/helper';\n"
            "import plugin from '../../../remark/nodePlugin.cjs';\n"
            "import bareNode from '../../../remark/nodePlugin';\n"
            "import { ok } from '@app/shared/ok';\n"
        )
        ext_profs = detect_profiles(ext_repo, [target_ts])
        assert "path-aliases" in ext_profs and "jasmine" in ext_profs, ext_profs
        ext_findings, _, _ = run_scan(sg_cmd, ext_repo, ext_profs, [target_ts], None)
        ext_alias_hits = [f for f in ext_findings if f["rule_id"] == "use-path-aliases-not-relative-parents"]
        assert len(ext_alias_hits) == 1 and ext_alias_hits[0]["line"] == 1, ext_alias_hits
        assert "@app/shared/foo" in ext_alias_hits[0]["note"], ext_alias_hits[0]

        # 10b. Cyclic extends terminates safely without infinite recursion
        cyc_repo = Path(tmp) / "cyc-repo"
        cyc_repo.mkdir()
        (cyc_repo / "tsconfig.json").write_text('{"extends": "./tsconfig.b.json"}\n')
        (cyc_repo / "tsconfig.b.json").write_text('{"extends": "./tsconfig.json"}\n')
        assert "path-aliases" not in detect_profiles(cyc_repo)

        # 10c. Repo with no paths, empty paths: {}, child paths: {} override, or identity paths -> 0 hits
        for name, base_cfg, child_cfg in (
            ("no-paths", None, '{"compilerOptions": {"strict": true}}\n'),
            ("empty-paths", None, '{"compilerOptions": {"paths": {}}}\n'),
            (
                "override-empty",
                '{"compilerOptions": {"paths": {"@app/*": ["./src/*"]}}}\n',
                '{"extends": "./tsconfig.base.json", "compilerOptions": {"paths": {}}}\n',
            ),
            (
                "identity-only",
                None,
                '{"compilerOptions": {"paths": {"workspace/*": ["./workspace/*"], "*": ["./types/*"]}}}\n',
            ),
        ):
            r = Path(tmp) / name
            (r / "workspace" / "a" / "b").mkdir(parents=True)
            if base_cfg is not None:
                (r / "tsconfig.base.json").write_text(base_cfg)
            (r / "tsconfig.json").write_text(child_cfg)
            f = r / "workspace" / "a" / "b" / "x.ts"
            f.write_text("import { y } from '../../c/y';\n")
            profs = detect_profiles(r, [f])
            assert "path-aliases" not in profs, (name, profs)
            forced_findings, _, _ = run_scan(sg_cmd, r, ["universal", "path-aliases"], [f], None)
            assert [x for x in forced_findings if x["rule_id"] == "use-path-aliases-not-relative-parents"] == [], (
                name,
                forced_findings,
            )

        # 10d. Monorepo: pkg-a has paths, pkg-b has tsconfig without paths, web-app inherits root
        #      identity mapping, ui has exact-file alias only, excluded_pkg is excluded by root.
        mono = Path(tmp) / "mono"
        (mono / "packages" / "pkg-a" / "src" / "feat").mkdir(parents=True)
        (mono / "packages" / "pkg-b" / "src" / "feat").mkdir(parents=True)
        (mono / "packages" / "ui" / "src" / "chat").mkdir(parents=True)
        (mono / "workspace" / "web-app" / "src" / "app" / "home").mkdir(parents=True)
        (mono / "excluded_pkg" / "src" / "a").mkdir(parents=True)

        (mono / "tsconfig.json").write_text(
            '{\n'
            '  "compilerOptions": {\n'
            '    "paths": {\n'
            '      "workspace/*": ["./workspace/*"],\n'
            '      "@sdk/*": ["./packages/sdk/src/*"]\n'
            '    }\n'
            '  },\n'
            '  "exclude": ["excluded_pkg"]\n'
            '}\n'
        )
        (mono / "packages" / "pkg-a" / "tsconfig.json").write_text(
            '{"compilerOptions": {"paths": {"@a/*": ["./src/*"]}}}\n'
        )
        (mono / "packages" / "pkg-b" / "tsconfig.json").write_text(
            '{"compilerOptions": {"strict": true}}\n'
        )
        (mono / "packages" / "ui" / "tsconfig.json").write_text(
            '{"compilerOptions": {"paths": {"@ui/button": ["./kit/button/src/index.ts"]}}}\n'
        )

        a_file = mono / "packages" / "pkg-a" / "src" / "feat" / "a.ts"
        a_file.write_text("import { util } from '../shared/util';\n")
        b_file = mono / "packages" / "pkg-b" / "src" / "feat" / "b.ts"
        b_file.write_text("import { util } from '../shared/util';\n")
        ui_file = mono / "packages" / "ui" / "src" / "chat" / "chat.ts"
        ui_file.write_text(
            "import { auth } from '../auth/signin';\n"
            "import { Btn } from '../../kit/button/src/index';\n"
        )
        web_file = mono / "workspace" / "web-app" / "src" / "app" / "home" / "home.ts"
        web_file.write_text(
            "import { env } from '../../environments';\n"
            "import { auth } from '../auth/auth_service';\n"
            "import { sdk } from '../../../../../packages/sdk/src/math';\n"
        )
        excl_file = mono / "excluded_pkg" / "src" / "a" / "x.ts"
        excl_file.write_text("import { sdk } from '../../../packages/sdk/src/math';\n")

        # Scanning pkg-b alone does not activate path-aliases and produces 0 hits
        assert "path-aliases" not in detect_profiles(mono, [b_file])

        # Scanning entire monorepo flags only genuine covered aliases
        mono_profs = detect_profiles(mono, [mono])
        assert "path-aliases" in mono_profs, mono_profs
        mono_findings, _, _ = run_scan(sg_cmd, mono, mono_profs, [mono], None)
        mono_alias = sorted(
            (f["file"], f["line"])
            for f in mono_findings
            if f["rule_id"] == "use-path-aliases-not-relative-parents"
        )
        assert mono_alias == [
            ("packages/pkg-a/src/feat/a.ts", 1),
            ("packages/ui/src/chat/chat.ts", 2),
            ("workspace/web-app/src/app/home/home.ts", 3),
        ], mono_alias

        # 10e. Wildcard-with-suffix (./libs/*/index.ts, ./src/app/*.ts + dir barrel exclusion),
        #      directory globs & literal [id] in exclude, same-dir solution references + ref
        #      exclude + subdir ref isolation, dotted .cjs targets, ESM/exact extensions,
        #      asymmetric wildcards, comments inside imports, UTF-8 BOM, non-UTF-8 resilience,
        #      ignored walk dirs, and symlinks.
        edge = Path(tmp) / "edge"
        (edge / "libs" / "auth" / "internal").mkdir(parents=True)
        (edge / "libs" / "auth" / "index.ts").write_text("export const auth = 1;\n")
        (edge / "libs" / "auth" / "internal" / "secret.ts").write_text("export const s = 1;\n")
        (edge / "src" / "app" / "feat").mkdir(parents=True)
        (edge / "src" / "app" / "utils").mkdir(parents=True)
        (edge / "src" / "app" / "utils" / "index.ts").write_text("export const u = 1;\n")
        (edge / "src" / "app" / "excluded_by_ref").mkdir(parents=True)
        (edge / "src" / "app" / "remark").mkdir(parents=True)
        (edge / "src" / "app" / "remark" / "github.alerts.cjs").write_text("module.exports = {};\n")
        (edge / "packages" / "sub" / "src" / "feat").mkdir(parents=True)
        (edge / "scripts").mkdir(parents=True)
        (edge / "build_dev").mkdir(parents=True)
        (edge / "app" / "[id]").mkdir(parents=True)
        (edge / "real_pkg" / "src" / "feat").mkdir(parents=True)
        symlink_ok = False
        try:
            os.symlink(edge / "real_pkg", edge / "linked_pkg")
            symlink_ok = True
        except OSError:
            pass

        # Solution-style root tsconfig with UTF-8 BOM + same-dir ref + subdir ref
        (edge / "tsconfig.json").write_bytes(
            b"\xef\xbb\xbf"
            + (
                '{\n'
                '  "files": [],\n'
                '  "references": [{ "path": "tsconfig.app.json" }, { "path": "./packages/sub" }],\n'
                '  "exclude": ["build_*", "app/[id]"]\n'
                '}\n'
            ).encode("utf-8")
        )
        (edge / "tsconfig.app.json").write_text(
            '{\n'
            '  "compilerOptions": {\n'
            '    "paths": {\n'
            '      "@libs/*": ["./libs/*/index.ts"],\n'
            '      "@ext/*": ["./src/app/*.ts"],\n'
            '      "@remark/*": ["./src/app/remark/*"],\n'
            '      "@env": ["./src/env.ts"],\n'
            '      "@env2": ["./src/env2"],\n'
            '      "@stub/*": ["./src/stub.ts"],\n'
            '      "@real/*": ["./real_pkg/src/*"]\n'
            '    }\n'
            '  },\n'
            '  "exclude": ["src/app/excluded_by_ref"]\n'
            '}\n'
        )
        (edge / "packages" / "sub" / "tsconfig.json").write_text(
            '{"compilerOptions": {"paths": {"@sub/*": ["./src/*"]}}}\n'
        )

        # Wildcard /index.ts and /*.ts (incl. dir barrel) + exact ESM/TS + dotted .cjs under covered alias + asymmetric wildcard + comment in import
        edge_file = edge / "src" / "app" / "feat" / "index.ts"
        edge_file.write_text(
            "import { a } from '../../../libs/auth';\n"
            "import { s } from '../../../libs/auth/internal/secret';\n"
            "import { s2 } from '../../../libs/auth/internal/secret.ts';\n"
            "import { okTs } from '../helper';\n"
            "import { okTsExt } from '../helper.ts';\n"
            "import { badJs } from '../helper.js';\n"
            "import { badTsx } from '../helper.tsx';\n"
            "import '../styles.css';\n"
            "import { e1 } from '../../env.js';\n"
            "import { e2 } from '../../env2.ts';\n"
            "import { st } from '../../stub';\n"
            "import alerts from '../remark/github.alerts';\n"
            "import {\n  // moved from '../wrong'\n  realThing,\n} from '../real';\n"
            "import { u } from '../utils';\n"
        )
        (edge / "build_dev" / "gen.ts").write_text("import { a } from '../libs/auth';\n")
        (edge / "app" / "[id]" / "page.ts").write_text("import { a } from '../../libs/auth';\n")
        ref_excl_file = edge / "src" / "app" / "excluded_by_ref" / "skip.ts"
        ref_excl_file.write_text("import { okTs } from '../helper';\n")
        root_script = edge / "scripts" / "build.ts"
        root_script.write_text("import { foo } from '../packages/sub/src/foo';\n")
        sub_file = edge / "packages" / "sub" / "src" / "feat" / "use.ts"
        sub_file.write_text("import { foo } from '../foo';\n")

        edge_targets = [
            edge_file,
            edge / "build_dev" / "gen.ts",
            edge / "app" / "[id]" / "page.ts",
            ref_excl_file,
            root_script,
            sub_file,
        ]
        expected_hits = [
            ("packages/sub/src/feat/use.ts", 1),
            ("src/app/feat/index.ts", 1),
            ("src/app/feat/index.ts", 4),
            ("src/app/feat/index.ts", 5),
            ("src/app/feat/index.ts", 9),
            ("src/app/feat/index.ts", 10),
            ("src/app/feat/index.ts", 13),
        ]
        if symlink_ok:
            linked_file = edge / "linked_pkg" / "src" / "feat" / "view.ts"
            linked_file.write_text("import { x } from '../shared/x';\n")
            edge_targets.append(linked_file)
            expected_hits.insert(0, ("linked_pkg/src/feat/view.ts", 1))

        edge_profs = detect_profiles(edge, edge_targets)
        assert "path-aliases" in edge_profs, edge_profs
        edge_findings, _, _ = run_scan(sg_cmd, edge, edge_profs, edge_targets, None)
        edge_hits = [
            (f["file"], f["line"], f["note"])
            for f in edge_findings
            if f["rule_id"] == "use-path-aliases-not-relative-parents"
        ]
        assert [(f, ln) for f, ln, _ in edge_hits] == expected_hits, edge_hits
        notes_by_line = {ln: note for f, ln, note in edge_hits if f == "src/app/feat/index.ts"}
        assert "@libs/auth" in notes_by_line[1], notes_by_line
        assert "@ext/helper" in notes_by_line[4] and "@ext/helper" in notes_by_line[5], notes_by_line
        assert "`@env`" in notes_by_line[9] and "`@env2`" in notes_by_line[10], notes_by_line
        assert "@ext/real" in notes_by_line[13], notes_by_line
        sub_note = next(note for f, _, note in edge_hits if f == "packages/sub/src/feat/use.ts")
        assert "@sub/foo" in sub_note, sub_note

        # Pruned walk dirs (.venv, target) do not activate path-aliases, and non-UTF-8 JSONC degrades cleanly
        walk_repo = Path(tmp) / "walk-repo"
        (walk_repo / ".venv").mkdir(parents=True)
        (walk_repo / "target").mkdir(parents=True)
        (walk_repo / ".venv" / "tsconfig.json").write_text(
            '{"compilerOptions": {"paths": {"@v/*": ["./*"]}}}\n'
        )
        (walk_repo / "target" / "tsconfig.json").write_text(
            '{"compilerOptions": {"paths": {"@t/*": ["./*"]}}}\n'
        )
        assert "path-aliases" not in detect_profiles(walk_repo, [walk_repo])
        bad_utf8 = walk_repo / "bad.json"
        bad_utf8.write_bytes(b"\xff\xfe\x00\x01")
        with contextlib.redirect_stderr(io.StringIO()):
            assert load_jsonc(bad_utf8) == {}

        # 10f. compilerOptions.baseUrl (relative and ${configDir}) + inherited ${configDir} paths
        base_repo = Path(tmp) / "baseurl-repo"
        (base_repo / "src" / "feat").mkdir(parents=True)
        (base_repo / "packages" / "alpha" / "src" / "feat").mkdir(parents=True)
        (base_repo / "packages" / "beta" / "src" / "feat").mkdir(parents=True)
        (base_repo / "tsconfig.json").write_text(
            '{"compilerOptions": {"baseUrl": "./src", "paths": {"@core/*": ["core/*"]}}}\n'
        )
        (base_repo / "tsconfig.base.json").write_text(
            '{"compilerOptions": {"paths": {"@pkg/*": ["${configDir}/src/*"]}}}\n'
        )
        (base_repo / "tsconfig.baseurl.json").write_text(
            '{"compilerOptions": {"baseUrl": "${configDir}/src", "paths": {"@mod/*": ["mod/*"]}}}\n'
        )
        (base_repo / "packages" / "alpha" / "tsconfig.json").write_text(
            '{"extends": "../../tsconfig.base.json"}\n'
        )
        (base_repo / "packages" / "beta" / "tsconfig.json").write_text(
            '{"extends": "../../tsconfig.baseurl.json"}\n'
        )
        root_f = base_repo / "src" / "feat" / "page.ts"
        root_f.write_text("import { auth } from '../core/auth';\n")
        alpha_f = base_repo / "packages" / "alpha" / "src" / "feat" / "view.ts"
        alpha_f.write_text(
            "import { fmt } from '../util/fmt';\n"
            "import { wrong } from '../../../../src/util/fmt';\n"
        )
        beta_f = base_repo / "packages" / "beta" / "src" / "feat" / "view.ts"
        beta_f.write_text("import { item } from '../mod/item';\n")

        base_targets = [root_f, alpha_f, beta_f]
        base_profs = detect_profiles(base_repo, base_targets)
        assert "path-aliases" in base_profs, base_profs
        base_findings, _, _ = run_scan(sg_cmd, base_repo, base_profs, base_targets, None)
        base_hits = [
            (f["file"], f["line"], f["note"])
            for f in base_findings
            if f["rule_id"] == "use-path-aliases-not-relative-parents"
        ]
        assert [(f, ln) for f, ln, _ in base_hits] == [
            ("packages/alpha/src/feat/view.ts", 1),
            ("packages/beta/src/feat/view.ts", 1),
            ("src/feat/page.ts", 1),
        ], base_hits
        base_notes = {f: note for f, _, note in base_hits}
        assert "@pkg/util/fmt" in base_notes["packages/alpha/src/feat/view.ts"], base_notes
        assert "@mod/item" in base_notes["packages/beta/src/feat/view.ts"], base_notes
        assert "@core/auth" in base_notes["src/feat/page.ts"], base_notes

    # 11. Go support: Go-only (go.mod), Bazel-style without go.mod, mixed TS+Go, vendor & generated
    #     Go ignoring, zero cross-language checked-rule leakage, JS-only variant rewrite, and
    #     diff-line ratchet on .go / *_test.go files.
    with tempfile.TemporaryDirectory() as tmp:
        # 11a. Go-only repo with go.mod + vendor/ + generated files
        go_repo = Path(tmp) / "go-only"
        (go_repo / "vendor" / "dep").mkdir(parents=True)
        (go_repo / "pkg").mkdir(parents=True)
        (go_repo / "go.mod").write_text("module example.com/svc\n\ngo 1.24\n")
        clean_go = go_repo / "pkg" / "clean.go"
        clean_go.write_text(
            "package pkg\n\n"
            "import (\n"
            '  "context"\n'
            '  "fmt"\n'
            ")\n\n"
            "func Load(ctx context.Context, id string) (any, error) {\n"
            "  defer func() { _ = ctx.Err() }()\n"
            "  if err := ctx.Err(); err != nil {\n"
            '    return nil, fmt.Errorf("load %q: %w", id, err)\n'
            "  }\n"
            "  return id, nil\n"
            "}\n"
        )
        # Generated & vendor files with intentional violations must never fire
        for gen_rel in (
            "vendor/dep/dep.go",
            "pkg/api.pb.go",
            "pkg/api.pb.gw.go",
            "pkg/wire_gen.go",
            "pkg/mocks_generated.go",
            "pkg/zz_generated.deepcopy.go",
        ):
            (go_repo / gen_rel).write_text(
                'package dep\nimport . "fmt"\nvar x interface{}\nconst BAD_CONST = 1\n'
            )

        assert detect_profiles(go_repo) == ["go"], detect_profiles(go_repo)
        assert detect_profiles(go_repo, [clean_go]) == ["go"]
        # Even when universal+go are both passed, Go-only targets must leak ZERO non-Go rules
        go_findings, go_checked, go_partial = run_scan(
            sg_cmd, go_repo, ["universal", "go"], [go_repo], None
        )
        assert go_findings == [], go_findings
        all_go_reported = set(go_checked) | set(go_partial)
        assert len(all_go_reported) == 16, (len(all_go_reported), sorted(all_go_reported))
        assert all(r.startswith("go-") for r in all_go_reported), sorted(all_go_reported)

        # Generated-only target reports zero checked rules and zero findings
        gen_findings, gen_checked, gen_partial = run_scan(
            sg_cmd, go_repo, ["go"], [go_repo / "pkg" / "api.pb.go"], None
        )
        assert gen_findings == [] and gen_checked == [] and gen_partial == []

        # cmd/app/main.go (package main) allows blank imports, while cmd/app/internal/db/db.go
        # (non-main library package under cmd/) must still flag go-no-blank-import-in-lib.
        (go_repo / "cmd" / "app" / "internal" / "db").mkdir(parents=True)
        cmd_main = go_repo / "cmd" / "app" / "main.go"
        cmd_main.write_text('package main\n\nimport _ "net/http/pprof"\n\nfunc main() {}\n')
        cmd_lib = go_repo / "cmd" / "app" / "internal" / "db" / "db.go"
        cmd_lib.write_text('package db\n\nimport _ "github.com/lib/pq"\n')
        cmd_findings, _, _ = run_scan(sg_cmd, go_repo, ["go"], [cmd_main, cmd_lib], None)
        assert [(f["file"], f["rule_id"]) for f in cmd_findings] == [
            ("cmd/app/internal/db/db.go", "go-no-blank-import-in-lib"),
        ], cmd_findings

        # 11b. Go repo without go.mod (Bazel/monorepo style)
        bazel_repo = Path(tmp) / "bazel-go"
        (bazel_repo / "services" / "billing").mkdir(parents=True)
        (bazel_repo / "BUILD.bazel").write_text("# root\n")
        bazel_go = bazel_repo / "services" / "billing" / "handler.go"
        bazel_go.write_text('package billing\n\nconst MAX_RETRIES = 3\n')
        assert detect_profiles(bazel_repo) == ["go"], detect_profiles(bazel_repo)
        assert detect_profiles(bazel_repo, [bazel_repo]) == ["go"]
        bz_findings, bz_checked, bz_partial = run_scan(
            sg_cmd, bazel_repo, detect_profiles(bazel_repo), [bazel_repo], None
        )
        assert [f["rule_id"] for f in bz_findings] == ["go-no-screaming-snake-const"], bz_findings
        assert all(r.startswith("go-") for r in set(bz_checked) | set(bz_partial))

        # 11c. Mixed TS + Go repo: per-target scoping + JS-only variant rewrite
        mixed = Path(tmp) / "mixed"
        mixed.mkdir()
        (mixed / "package.json").write_text('{"dependencies": {"zod": "^3.24.0"}}\n')
        (mixed / "go.mod").write_text("module example.com/mixed\n\ngo 1.24\n")
        ts_file = mixed / "app.ts"
        ts_file.write_text("const bad = a == b;\n")
        js_file = mixed / "script.js"
        js_file.write_text("const bad = a == b;\n")
        go_file = mixed / "svc.go"
        go_file.write_text("package svc\n\nvar payload interface{}\n")

        full_mixed_profs = detect_profiles(mixed)
        assert "universal" in full_mixed_profs and "go" in full_mixed_profs and "zod" in full_mixed_profs, full_mixed_profs
        assert detect_profiles(mixed, [go_file]) == ["go"]
        ts_only_profs = detect_profiles(mixed, [ts_file])
        assert "universal" in ts_only_profs and "go" not in ts_only_profs, ts_only_profs

        _, ts_checked, ts_partial = run_scan(sg_cmd, mixed, full_mixed_profs, [ts_file], None)
        ts_all = set(ts_checked) | set(ts_partial)
        assert not any(r.startswith("go-") for r in ts_all), sorted(ts_all)
        assert "prefer-design-tokens" not in ts_all and "preserve-semantic-roles-and-a11y" not in ts_all

        js_findings, js_checked, js_partial = run_scan(sg_cmd, mixed, ["universal"], [js_file], None)
        assert "strict-equality" in {f["rule_id"] for f in js_findings}, js_findings
        assert "strict-equality" in js_checked and "no-any" not in (set(js_checked) | set(js_partial))

        mix_findings, mix_checked, mix_partial = run_scan(
            sg_cmd, mixed, full_mixed_profs, [ts_file, go_file], None
        )
        mix_hits = {f["rule_id"] for f in mix_findings}
        assert {"strict-equality", "go-use-any"} <= mix_hits, mix_hits
        mix_all = set(mix_checked) | set(mix_partial)
        assert "strict-equality" in mix_all and "go-use-any" in mix_all

        # 11d. Diff-line ratchet (--base) on .go and *_test.go files
        git_go = Path(tmp) / "git-go"
        git_go.mkdir()
        git_checked(git_go, "init")
        git_checked(git_go, "checkout", "-B", "main")
        (git_go / "go.mod").write_text("module example.com/ratchet\n\ngo 1.24\n")
        svc = git_go / "svc.go"
        svc.write_text(
            "package ratchet\n\n"
            'import "context"\n\n'
            "var preExisting interface{}\n\n"
            "func Keep(ctx context.Context) error {\n"
            "  return ctx.Err()\n"
            "}\n"
        )
        git_checked(git_go, "add", "go.mod", "svc.go")
        git_checked(git_go, "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "base")

        git_checked(git_go, "checkout", "-b", "feat")
        # Shift preExisting down by 2 lines, add committed context.TODO(), add *_test.go violation,
        # plus vendor/ and *.pb.go noise that must be ignored.
        svc.write_text(
            "package ratchet\n\n"
            'import "context"\n'
            'import "fmt"\n\n'
            "// clean header\n"
            "var preExisting interface{}\n\n"
            "func Keep(ctx context.Context) error {\n"
            "  defer func() { _ = ctx.Err() }()\n"
            "  if err := ctx.Err(); err != nil {\n"
            '    return fmt.Errorf("keep: %w", err)\n'
            "  }\n"
            "  return nil\n"
            "}\n\n"
            "func Added() context.Context {\n"
            "  return context.TODO()\n"
            "}\n"
        )
        svc_test = git_go / "svc_test.go"
        svc_test.write_text(
            "package ratchet\n\n"
            'import "testing"\n\n'
            "func TestWorker(t *testing.T) {\n"
            "  go func() {\n"
            '    t.Fatalf("bad in goroutine")\n'
            "  }()\n"
            "}\n"
        )
        (git_go / "vendor" / "ext").mkdir(parents=True)
        (git_go / "vendor" / "ext" / "ext.go").write_text("package ext\nvar x interface{}\n")
        (git_go / "api.pb.go").write_text("package ratchet\nvar pb interface{}\n")
        git_checked(git_go, "add", "svc.go", "svc_test.go", "vendor/ext/ext.go", "api.pb.go")
        git_checked(git_go, "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "feat")

        diff_targets, diff_lines, _ = collect_diff_targets(git_go, "main")
        assert sorted(t.name for t in diff_targets) == ["svc.go", "svc_test.go"], diff_targets
        diff_profs = detect_profiles(git_go, diff_targets)
        assert diff_profs == ["go"], diff_profs
        diff_findings, diff_checked, diff_partial = run_scan(
            sg_cmd, git_go, diff_profs, diff_targets, diff_lines
        )
        hit_pairs = [(f["file"], f["line"], f["rule_id"]) for f in diff_findings]
        assert hit_pairs == [
            ("svc_test.go", 7, "go-no-t-fatal-in-goroutine"),
            ("svc.go", 18, "go-no-context-todo"),
        ], (hit_pairs, diff_lines)
        assert all(r.startswith("go-") for r in set(diff_checked) | set(diff_partial))

    sys.stderr.write(res.stdout.strip() + "\nrun-checks self-test passed\n")
    return 0


def emit_error(msg: str, as_json: bool) -> int:
    if as_json:
        print(json.dumps({"status": "error", "message": msg}))
    else:
        sys.stderr.write(f"error: {msg}\n")
    return 2


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Run portable ast-grep checks for bmo-block-reviewer.")
    parser.add_argument("paths", nargs="*", help="Optional files or directories to scan (relative to --repo).")
    parser.add_argument("--repo", default=".", help="Target repository or worktree root (default: cwd).")
    parser.add_argument("--base", default=None, help="Git base ref for diff mode (default: origin/main or HEAD).")
    parser.add_argument("--staged", action="store_true", help="Scan only staged changes.")
    parser.add_argument("--all", action="store_true", help="Scan the entire repository (ignores git diff filter).")
    parser.add_argument("--whole-files", action="store_true", help="Report matches on all lines of changed files, not just diff lines.")
    parser.add_argument("--profiles", default=None, help=f"Comma-separated profile override ({','.join(ALL_PROFILES)}).")
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown", help="Output format.")
    parser.add_argument("--fail-on-style", action="store_true", help="Exit 1 on [style] findings in addition to [issue].")
    parser.add_argument("--self-test", action="store_true", help="Run built-in unit tests and ast-grep rule tests.")
    args = parser.parse_args(argv)

    if args.self_test:
        return self_test()

    as_json = args.format == "json"
    repo_root = Path(args.repo).resolve()
    if not repo_root.is_dir():
        return emit_error(f"repo directory does not exist: {repo_root}", as_json)

    sg_cmd = resolve_ast_grep()
    if sg_cmd is None:
        msg = (
            "ast-grep unavailable (install `@ast-grep/cli` or ensure `npx` is reachable). "
            "Fall back to prose checks in bmo-block-reviewer."
        )
        if as_json:
            print(json.dumps({"status": "unavailable", "message": msg}))
        else:
            print(msg)
        return 2

    profiles_override: list[str] | None = None
    if args.profiles:
        profiles_override = [p.strip() for p in args.profiles.split(",") if p.strip()]
        unknown = [p for p in profiles_override if p not in ALL_PROFILES]
        if not profiles_override or unknown:
            return emit_error(
                f"unknown profile(s): {', '.join(unknown) or '(empty)'}; expected subset of {', '.join(ALL_PROFILES)}",
                as_json,
            )

    line_filter: dict[str, set[int]] | None = None
    try:
        if args.all:
            targets = [repo_root]
            scope_label = "full repo"
        elif args.paths:
            resolved = [(repo_root / p).resolve() if not Path(p).is_absolute() else Path(p) for p in args.paths]
            missing = [str(p) for p in resolved if not p.exists()]
            if missing:
                return emit_error(f"path(s) do not exist: {', '.join(missing)}", as_json)
            targets = resolved
            scope_label = "explicit paths"
        else:
            base_ref = args.base or default_base_ref(repo_root)
            targets, line_filter, scope_label = collect_diff_targets(repo_root, base_ref, staged_only=args.staged)
            if args.whole_files:
                line_filter = None

        profiles = (
            profiles_override
            if profiles_override is not None
            else detect_profiles(repo_root, targets or None)
        )
        findings, checked_rules, partial_rules = run_scan(sg_cmd, repo_root, profiles, targets, line_filter)
    except RuntimeError as exc:
        return emit_error(str(exc), as_json)

    issues_count = sum(1 for f in findings if f["tier"] == "issue")
    styles_count = sum(1 for f in findings if f["tier"] == "style")

    if args.format == "json":
        payload = {
            "status": "ok",
            "repo": str(repo_root),
            "profiles": profiles,
            "checked_rules": checked_rules,
            "partial_rules": partial_rules,
            "scope": scope_label,
            "targets": len(targets),
            "summary": {"issue": issues_count, "style": styles_count},
            "verdict": (
                "block — fix issues"
                if issues_count
                else ("fix style before ship" if styles_count else "ship")
            ),
            "findings": findings,
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print(format_markdown(findings, profiles, checked_rules, partial_rules, scope_label, len(targets)))

    if issues_count > 0 or (args.fail_on_style and styles_count > 0):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
