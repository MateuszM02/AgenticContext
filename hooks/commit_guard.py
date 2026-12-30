#!/usr/bin/env python3
"""PreToolUse hook on `git commit`: facade delegating to _commit_version and _commit_linters."""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
from pathlib import Path

HOOKS_DIR = Path(__file__).resolve().parent
if str(HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(HOOKS_DIR))

from _commit_linters import (  # noqa: E402,F401
    _check_cross_os_staged,
    _check_extra_lint as _check_extra_lint_impl,
    _check_shell_lint as _check_shell_lint_impl,
    _check_skill_and_py39_hygiene,
    _check_staged_privacy,
    _check_workflow_injection,
    _dirty_files,
    _find_bash as _find_bash_impl,
    _lint_ps1_script,
    _lint_unix_script,
    _stage_temp_files,
)
from _commit_version import (  # noqa: E402,F401
    _check_versions,
    _discover_manifests,
    _git,
    _is_app_file,
    _parse_version,
    _read_staged_or_wt,
    _version_rule_active,
)
from _hook_io import read_stdin_json  # noqa: E402

_GIT_GLOBAL_OPTS = r"(?:\s+(?:--no-pager|--bare|-[cC]\s+(?:\"[^\"]+\"|'[^']+'|\S+)))*"
_COMMIT_RE = re.compile(rf"\bgit\b{_GIT_GLOBAL_OPTS}\s+commit\b")
_ADD_RE = re.compile(rf"\bgit\b{_GIT_GLOBAL_OPTS}\s+add\b")
_CD_RE = re.compile(r'^\s*cd\s+(?:"([^"]+)"|\'([^\']+)\'|([^\s;&|]+))\s*$')
_GIT_C_RE = re.compile(r'\bgit\b(?:\s+--no-pager|\s+-c\s+(?:"[^"]+"|\'[^\']+\'|\S+))*\s+-C\s+(?:"([^"]+)"|\'([^\']+)\'|(\S+))')


def _find_bash(*, is_win: bool | None = None) -> str | None:
    return _find_bash_impl(is_win=is_win, which_fn=shutil.which, path_cls=Path)


def _check_shell_lint(repo: Path, staged: set[str], prefer_wt: set[str] = frozenset()) -> str | None:
    return _check_shell_lint_impl(repo, staged, prefer_wt, which_fn=shutil.which)


def _check_extra_lint(repo: Path, staged: set[str], prefer_wt: set[str] = frozenset()) -> str | None:
    return _check_extra_lint_impl(repo, staged, prefer_wt, which_fn=shutil.which)


def _emit(decision: str, reason: str, is_agy: bool) -> None:
    if is_agy:
        out = {"decision": decision}
        if reason:
            out["reason"] = f"commit-guard: {reason}"
        print(json.dumps(out))
    elif decision in ("deny", "ask"):
        print(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": decision,
                "permissionDecisionReason": f"commit-guard: {reason}",
            }
        }))
    else:
        print("{}")
    sys.exit(0)


def _git_cwd(part: str, default_cwd: str) -> Path:
    m = _GIT_C_RE.search(part)
    if not m:
        return Path(default_cwd)
    target = os.path.expanduser(m.group(1) or m.group(2) or m.group(3))
    p = Path(target)
    return p if p.is_absolute() else (Path(default_cwd) / p)


def _run_commit_checks(root: Path, staged: set[str], prefer_wt: set[str]) -> tuple[str, str] | None:
    for check in (_check_versions, _check_shell_lint, _check_skill_and_py39_hygiene, _check_extra_lint):
        err = check(root, staged, prefer_wt)
        if err:
            return ("deny", err)
    priv = _check_staged_privacy(root, staged, prefer_wt)
    if priv:
        return ("ask", priv)
    cos = _check_cross_os_staged(root, staged, prefer_wt)
    if cos:
        return ("ask", f"cross-os lint: {cos} (add `# cross-os-ok` or set AGENTIC_SKIP_CROSS_OS_LINT=1)")
    return None


def _split_shell_segments(cmd: str) -> list[str]:
    """Splits a shell command on unquoted &&, ||, ;, |, and newlines."""
    parts: list[str] = []
    buf: list[str] = []
    quote = ""
    i = 0
    n = len(cmd)
    while i < n:
        ch = cmd[i]
        if quote:
            buf.append(ch)
            if ch == "\\" and quote == '"' and i + 1 < n:
                i += 1
                buf.append(cmd[i])
            elif ch == quote:
                quote = ""
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            buf.append(ch)
            i += 1
            buf.append(cmd[i])
            i += 1
            continue
        if ch in ("'", '"'):
            quote = ch
            buf.append(ch)
            i += 1
            continue
        if ch in (";", "\n"):
            seg = "".join(buf)
            if seg.strip():
                parts.append(seg)
            buf = []
            i += 1
            continue
        if ch in ("&", "|"):
            seg = "".join(buf)
            if seg.strip():
                parts.append(seg)
            buf = []
            i += 2 if (i + 1 < n and cmd[i + 1] == ch) else 1
            continue
        buf.append(ch)
        i += 1
    seg = "".join(buf)
    if seg.strip():
        parts.append(seg)
    return parts


_IS_AGY = False


def check_payload(tool: str, ti: dict, cwd: str) -> tuple[str, str] | None:
    """Checks a normalized PreToolUse tool payload; returns ('deny'|'ask', reason) or None."""
    if tool not in ("run_command", "Bash", "PowerShell"):
        return None
    cmd = str(ti.get("CommandLine") if "CommandLine" in ti else ti.get("command") or "")
    if not _COMMIT_RE.search(cmd):
        return None
    cur_cwd = cwd
    pending_add_roots: set[str] = set()
    for part in _split_shell_segments(cmd):
        m_cd = _CD_RE.match(part)
        if m_cd:
            target = os.path.expanduser(m_cd.group(1) or m_cd.group(2) or m_cd.group(3))
            p = Path(target)
            cur_cwd = str(p if p.is_absolute() else (Path(cur_cwd) / p))
            continue
        if _ADD_RE.search(part):
            repo_add = _git_cwd(part, cur_cwd)
            if repo_add.is_dir():
                top_add = _git(repo_add, "rev-parse", "--show-toplevel")
                if top_add.returncode == 0:
                    pending_add_roots.add(os.path.normcase(os.path.realpath(top_add.stdout.strip())))
            if not _COMMIT_RE.search(part):
                continue
        if not _COMMIT_RE.search(part):
            continue
        repo = _git_cwd(part, cur_cwd)
        if not repo.is_dir():
            continue
        top = _git(repo, "rev-parse", "--show-toplevel")
        if top.returncode != 0:
            continue
        root = Path(top.stdout.strip())
        root_key = os.path.normcase(os.path.realpath(str(root)))
        st = _git(root, "-c", "core.quotepath=false", "diff", "--cached", "--name-only", "--diff-filter=ACMR")
        if st.returncode != 0:
            continue
        staged = {ln.strip().replace("\\", "/") for ln in st.stdout.splitlines() if ln.strip()}
        prefer_wt: set[str] = set()
        if root_key in pending_add_roots:
            prefer_wt = _dirty_files(root)
            staged |= prefer_wt
        if not staged:
            continue
        res = _run_commit_checks(root, staged, prefer_wt)
        if res:
            return res
    return None


def main() -> None:
    global _IS_AGY
    d = read_stdin_json()
    is_agy = "toolCall" in d
    _IS_AGY = is_agy
    if is_agy:
        tc = d.get("toolCall") or {}
        tool, ti = tc.get("name", ""), tc.get("args") or {}
        cwd = ti.get("Cwd") or d.get("cwd") or "."
    else:
        tool, ti, cwd = d.get("tool_name", ""), d.get("tool_input") or {}, d.get("cwd") or "."

    hit = check_payload(tool, ti, cwd)
    if hit:
        _emit(hit[0], hit[1], is_agy)
    _emit("allow", "", is_agy)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        # Non-security lint hook fails open so unexpected errors never wedge commits.
        print('{"decision":"allow"}' if _IS_AGY else "{}")
        sys.exit(0)
