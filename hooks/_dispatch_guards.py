"""Write-hygiene lint and live personal-data-dir guards for hooks/dispatch.py."""
from __future__ import annotations

import fnmatch
import json
import os
import re
from pathlib import Path

from agentic.guard import norm

READ_TOOLS = {"Read", "read_file", "view_file"}
WRITE_TOOLS = {
    "Edit",
    "Write",
    "MultiEdit",
    "NotebookEdit",
    "write_file",
    "write_to_file",
    "edit_file",
    "replace_file_content",
    "multi_replace_file_content",
}
CMD_TOOLS = {"Bash", "PowerShell", "Monitor", "run_command"}

_HYGIENE_SKIP_EXTS = {".md", ".txt", ".json", ".jsonc", ".toml", ".yaml", ".yml"}
_HARDCODED_HOME_RE = re.compile(r"(?<![A-Za-z0-9_])(?:/Users/[A-Za-z0-9._-]+/|C:\\Users\\[A-Za-z0-9._-]+\\)")
_PY310_TOMLLIB_RE = re.compile(r"(?m)^import\s+tomllib\b")
_PY310_MATCH_RE = re.compile(r"(?m)^[ \t]*match\s+[^:\n]+:\s*$")
_LIVE_DATA_RE = re.compile(
    r"(?:/library/application support/backup321(?:/|$)|/appdata/local/backup321(?:/|$)"
    r"|%localappdata%[/\\]backup321(?:[/\\]|$)|(?:^|/)(?:users/[^/]+|home/[^/]+)/backup321(?:/|$))",
    re.I,
)
_LIVE_DATA_CMD_RE = re.compile(
    r"(?:(?:^|\s)(?:>>?|tee|cp|mv|rm|remove-item|set-content)\b|\bsed\s+-i)",
    re.I,
)
_LIVE_DATA_PATH_RE = re.compile(
    r"(?:library[/\\]application support[/\\]backup321|appdata[/\\]local[/\\]backup321"
    r"|%localappdata%[/\\]backup321|(?:~|\$HOME|\$\{HOME\}|/users/[^/\s'\"]+|/home/[^/\s'\"]+)[/\\]backup321)",
    re.I,
)
_SHARED_MEMORY_SUB = re.compile(r"backup321[/\\]common[/\\]agentic-memory(?:[/\\]|$)", re.I)


def extract_target_and_text(ti: dict) -> tuple[str, str]:
    raw_p = str(
        ti.get("file_path")
        or ti.get("notebook_path")
        or ti.get("Path")
        or ti.get("AbsolutePath")
        or ti.get("TargetFile")
        or ""
    )
    chunks: list[str] = [
        ti[k] for k in ("content", "new_string", "Content", "CodeContent", "Replacement", "ReplacementContent")
        if isinstance(ti.get(k), str) and ti.get(k)
    ]
    for k in ("edits", "ReplacementChunks"):
        items = ti.get(k)
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            chunks.extend(
                item[sk] for sk in ("new_string", "ReplacementContent", "Replacement")
                if isinstance(item.get(sk), str) and item.get(sk)
            )
    return raw_p, "\n".join(chunks)


def _find_repo_lint_cfg(target_path: str, cwd: str) -> Path | None:
    starts = ([Path(norm(target_path, cwd)).parent] if target_path else []) + ([Path(norm(cwd))] if cwd else [])
    seen: set[Path] = set()
    for start in starts:
        cur = start
        for _ in range(6):
            if cur in seen:
                break
            seen.add(cur)
            cand = cur / ".agentic-lint.json"
            if cand.is_file():
                return cand
            if (cur / ".git").exists() or cur.parent == cur:
                break
            cur = cur.parent
    return None


def _check_py39_compat(p_low: str, base: str, text: str, repo_root: Path) -> str | None:
    if os.environ.get("AGENTIC_ALLOW_PY310") == "1":
        return None
    repo_low = norm(str(repo_root)).lower().rstrip("/")
    is_py39_dir = (
        "/agenticcontext/scripts/" in p_low
        or ("/agenticcontext/.rulesync/skills/" in p_low and "/scripts/" in p_low)
        or p_low.startswith(f"{repo_low}/scripts/")
        or (p_low.startswith(f"{repo_low}/.rulesync/skills/") and "/scripts/" in p_low)
    )
    if not is_py39_dir:
        return None
    if _PY310_TOMLLIB_RE.search(text) and "try:" not in text:
        return f"unguarded `import tomllib` in Python 3.9-compatible {base}; guard with try/except (or set AGENTIC_ALLOW_PY310=1)."
    if _PY310_MATCH_RE.search(text):
        return f"Python 3.10+ match/case in Python 3.9-compatible {base} (or set AGENTIC_ALLOW_PY310=1)."
    return None


def _check_repo_lint_rules(raw_p: str, p_low: str, base: str, text: str, cwd: str) -> str | None:
    cfg_path = _find_repo_lint_cfg(raw_p, cwd)
    if cfg_path is None:
        return None
    try:
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        rules = cfg.get("rules") if isinstance(cfg, dict) else None
        if not isinstance(rules, list):
            return None
        for rule in rules:
            if not isinstance(rule, dict):
                continue
            glob_pat = str(rule.get("glob") or "*").lower()
            pat = str(rule.get("pattern") or "")
            if pat and (fnmatch.fnmatch(base, glob_pat) or fnmatch.fnmatch(p_low, glob_pat)) and re.search(pat, text):
                return f"{base}: {rule.get('message') or f'matched repo lint rule {pat!r}'}"
    except Exception:
        pass
    return None


def check_write_hygiene(ti: dict, cwd: str, repo_root: Path) -> str | None:
    raw_p, text = extract_target_and_text(ti)
    if not raw_p or not text:
        return None
    p_low = norm(raw_p, cwd).lower()
    base = os.path.basename(p_low)
    ext = os.path.splitext(base)[1]
    is_test = base.startswith(("test_", "verify_")) or base.endswith("_test.py")

    if os.environ.get("AGENTIC_ALLOW_HOME_PATHS") != "1" and ext not in _HYGIENE_SKIP_EXTS and not is_test:
        if _HARDCODED_HOME_RE.search(text):
            return f"hardcoded user home path in {base}; use Path.home()/os.path.expanduser (or set AGENTIC_ALLOW_HOME_PATHS=1)."
    if ext == ".py":
        py_hit = _check_py39_compat(p_low, base, text, repo_root)
        if py_hit:
            return py_hit
    return _check_repo_lint_rules(raw_p, p_low, base, text, cwd)


def is_protected_live_data(path_str: str) -> bool:
    return bool(path_str and not _SHARED_MEMORY_SUB.search(path_str) and _LIVE_DATA_RE.search(path_str))


def check_live_personal_data(tool: str, ti: dict, cwd: str) -> str | None:
    if os.environ.get("AGENTIC_ALLOW_LIVE_DATA") == "1":
        return None
    if tool in WRITE_TOOLS:
        raw_p, _ = extract_target_and_text(ti)
        p = norm(raw_p, cwd)
        if is_protected_live_data(p):
            return f"writing to live personal data dir ({p}) is blocked; set AGENTIC_ALLOW_LIVE_DATA=1 if intended."
        return None
    if tool not in CMD_TOOLS:
        return None
    cmd = str(ti.get("CommandLine") if "CommandLine" in ti else ti.get("command") or "")
    for seg in re.split(r"(?:&&|\|\||[;|\n])+", cmd):
        if _LIVE_DATA_CMD_RE.search(seg) and _LIVE_DATA_PATH_RE.search(seg):
            # Allow mutations targeting the shared agentic-memory store explicitly.
            if _LIVE_DATA_PATH_RE.search(_SHARED_MEMORY_SUB.sub("", seg)):
                return "modifying live backup321 personal data dir via shell is blocked; set AGENTIC_ALLOW_LIVE_DATA=1 if intended."
    return None
