"""Opt-in `.agentic-scope.json` scope-lock guard and target-path helpers for PreToolUse hooks."""
from __future__ import annotations

import fnmatch
import json
import os
from pathlib import Path

from agentic.guard import norm


def extract_target_and_text(ti: dict) -> tuple[str, str]:
    """Extracts target file path and written text chunks from a normalized PreToolUse payload."""
    raw_p = str(
        ti.get("file_path")
        or ti.get("notebook_path")
        or ti.get("path")
        or ti.get("filePath")
        or ti.get("Path")
        or ti.get("AbsolutePath")
        or ti.get("TargetFile")
        or ""
    )
    chunks: list[str] = [
        ti[k] for k in ("content", "new_string", "new_source", "Content", "CodeContent", "Replacement", "ReplacementContent")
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


def _resolve_stepwise(p: Path) -> Path:
    parts = p.parts
    if not parts:
        return p
    cur = Path(parts[0])
    for part in parts[1:]:
        if not part or part == ".":
            continue
        if part == "..":
            try:
                cur = cur.resolve().parent
            except OSError:
                cur = cur.parent
            continue
        cur = cur / part
        try:
            if cur.is_symlink():
                cur = cur.resolve()
        except OSError:
            pass
    try:
        return cur.resolve()
    except OSError:
        return cur


def _resolve_target_path(raw_p: str, cwd: str) -> Path:
    p = Path(os.path.expandvars(os.path.expanduser(raw_p)))
    if not p.is_absolute() and cwd:
        p = Path(os.path.expandvars(os.path.expanduser(cwd))) / p
    try:
        return _resolve_stepwise(p)
    except OSError:
        return Path(norm(raw_p, cwd))


def _find_git_root(target_path: Path) -> Path | None:
    try:
        resolved = target_path.resolve()
    except OSError:
        resolved = target_path
    cur = resolved if resolved.is_dir() else resolved.parent
    while True:
        if (cur / ".git").exists():
            return cur
        if cur.parent == cur:
            return None
        cur = cur.parent


def _strip_dot_slash(path_s: str) -> str:
    norm_s = path_s.replace("\\", "/")
    stripped = False
    while norm_s.startswith("./"):
        norm_s = norm_s[2:]
        stripped = True
    if stripped:
        norm_s = norm_s.lstrip("/")
    return norm_s


def _dp_match_segments(r_segs: list[str], p_segs: list[str], require_child: bool) -> bool:
    dp = [False] * (len(r_segs) + 1)
    dp[0] = True
    for idx, ps in enumerate(p_segs):
        if ps == "**" and require_child and idx == len(p_segs) - 1:
            nxt = [False] * (len(r_segs) + 1)
            for j in range(1, len(r_segs) + 1):
                nxt[j] = dp[j - 1] or nxt[j - 1]
            dp = nxt
        elif ps == "**":
            for j in range(1, len(r_segs) + 1):
                dp[j] = dp[j] or dp[j - 1]
        else:
            nxt = [False] * (len(r_segs) + 1)
            for j in range(1, len(r_segs) + 1):
                nxt[j] = dp[j - 1] and fnmatch.fnmatchcase(r_segs[j - 1], ps)
            dp = nxt
    return dp[len(r_segs)]


def _match_scope_glob(rel: str, pat: str, *, is_win: bool | None = None) -> bool:
    rel_raw, pat_raw = rel.replace("\\", "/"), pat.replace("\\", "/")
    if pat_raw in (".", "./"):
        pat_raw = "**"
    rel_n, pat_n = _strip_dot_slash(rel_raw), _strip_dot_slash(pat_raw)
    win = (os.name == "nt") if is_win is None else is_win
    if win:
        rel_n, pat_n = rel_n.lower(), pat_n.lower()
    if not pat_n:
        return False
    has_meta = any(c in pat_n for c in "*?[")
    if pat_n.endswith("/") and not has_meta:
        return rel_n.startswith(pat_n)
    if pat_n.endswith("/"):
        pat_n += "**"
    if pat_n.startswith("/") != rel_n.startswith("/"):
        return False
    p_segs: list[str] = []
    for s in pat_n.split("/"):
        if not s or (s == "**" and p_segs and p_segs[-1] == "**"):
            continue
        p_segs.append(s)
    if not p_segs:
        return False
    r_segs = [s for s in rel_n.split("/") if s]
    return _dp_match_segments(r_segs, p_segs, len(p_segs) > 1 and p_segs[-1] == "**")


def _resolve_abs_pattern(pat_n: str) -> str:
    parts = pat_n.split("/")
    static_end = next((i for i, part in enumerate(parts) if any(c in part for c in "*?[")), len(parts))
    if static_end == 0:
        return pat_n
    prefix = "/".join(parts[:static_end]) or "/"
    tail = parts[static_end:]
    try:
        resolved = Path(prefix).resolve().as_posix().rstrip("/")
    except OSError:
        return pat_n
    return f"{resolved}/{'/'.join(tail)}" if tail else (resolved + ("/" if pat_n.endswith("/") else ""))


def _resolve_scope_and_root(target_res: Path, cwd: str) -> tuple[Path, Path] | None:
    env_scope = os.environ.get("AGENTIC_SCOPE_FILE", "").strip()
    if env_scope:
        scope_path = _resolve_target_path(env_scope, cwd)
        if not scope_path.is_file():
            return None
        return scope_path, (_find_git_root(scope_path) or scope_path.parent)
    git_root = _find_git_root(target_res)
    if git_root is None and cwd:
        git_root = _find_git_root(_resolve_target_path(cwd, ""))
    if git_root is None:
        return None
    scope_path = git_root / ".agentic-scope.json"
    return (scope_path, git_root) if scope_path.is_file() else None


def _load_scope_cfg(scope_path: Path) -> dict | None:
    try:
        cfg = json.loads(scope_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return cfg if isinstance(cfg, dict) else None


def _is_path_allowed(target_res: Path, scope_root: Path, allowed: list[str]) -> tuple[bool, str]:
    try:
        rel, in_root = target_res.relative_to(scope_root.resolve()).as_posix(), True
    except (OSError, ValueError):
        rel, in_root = target_res.as_posix(), False
    target_posix = target_res.as_posix()
    for pat in allowed:
        pat_n = pat.replace("\\", "/")
        is_abs = pat_n.startswith("/") or (len(pat_n) >= 3 and pat_n[1:3] == ":/")
        cand = _resolve_abs_pattern(pat_n) if is_abs else pat_n
        if (is_abs or in_root) and _match_scope_glob(target_posix if is_abs else rel, cand):
            return True, rel
    return False, rel


def _is_same_resolved(a: Path, b: Path) -> bool:
    try:
        return a == b.resolve()
    except OSError:
        return False


def check_scope_lock(ti: dict, cwd: str) -> tuple[str, str] | None:
    """Opt-in scope lock guard: warns (`ask`) or blocks (`deny`) edits outside `.agentic-scope.json`."""
    if os.environ.get("AGENTIC_ALLOW_OUT_OF_SCOPE") == "1":
        return None
    raw_p, _ = extract_target_and_text(ti)
    if not raw_p:
        return None
    target_res = _resolve_target_path(raw_p, cwd)
    resolved = _resolve_scope_and_root(target_res, cwd)
    if resolved is None:
        return None
    scope_path, scope_root = resolved
    cfg = _load_scope_cfg(scope_path)
    if cfg is None:
        return ("ask", f"invalid scope lock JSON in {scope_path.name}; fix or set AGENTIC_ALLOW_OUT_OF_SCOPE=1.")
    mode = "deny" if str(cfg.get("mode") or "ask").lower() == "deny" else "ask"
    if _is_same_resolved(target_res, scope_path):
        return (mode, f"editing active scope lock {scope_path.name} requires confirmation (or set AGENTIC_ALLOW_OUT_OF_SCOPE=1).")
    raw_allowed = cfg.get("allowed_paths")
    if raw_allowed is not None and not isinstance(raw_allowed, list):
        return (mode, f"invalid allowed_paths in {scope_path.name}; expected list.")
    allowed = [p for p in (raw_allowed or []) if isinstance(p, str) and p.strip()]
    if not allowed:
        return None
    ok, rel = _is_path_allowed(target_res, scope_root, allowed)
    if ok:
        return None
    return (mode, f"{rel} is outside {scope_path.name} allowed_paths (update scope or set AGENTIC_ALLOW_OUT_OF_SCOPE=1).")
