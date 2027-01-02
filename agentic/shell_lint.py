"""Zero-LLM shell, PowerShell AST/PS5.1, and 3-shell completion linter (COS009-COS013)."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from agentic.common import find_bash

_SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "dist", "build", ".pytest_cache", ".ruff_cache"}
_SHELL_EXTS = {".sh", ".bash", ".zsh", ".ps1"}
_UNIX_EXTS = {".sh", ".bash", ".zsh"}
_LINE_RE = re.compile(r"\bline\s+(\d+)\b", re.IGNORECASE)
_COMPLETE_F_RE = re.compile(r"^\s*complete\s+(?:-[^\s]+\s+)*-F\s+([A-Za-z0-9_.-]+)\s+(.+?)\s*$")
_PS_CMD_NAME_RE = re.compile(r"-CommandName\s+(?:@\s*\(\s*)?['\"]([^'\"]+)['\"]", re.IGNORECASE)
_BOM_WRITE_RE = re.compile(r"\b(?:Out-File|Set-Content)\b.*-Encoding\s+UTF8\b", re.IGNORECASE)
_PS7_PATTERNS = (
    (re.compile(r"\?\?=?"), "PS 7-only null-coalescing operator (??/??=)"),
    (re.compile(r"-AsHashtable\b", re.IGNORECASE), "PS 7-only -AsHashtable parameter"),
    (re.compile(r"-Encoding\s+utf8NoBOM\b", re.IGNORECASE), "PS 7-only -Encoding utf8NoBOM"),
    (re.compile(r"&&"), "PS 7-only pipeline chain operator (&&)"),
)
_PS_AST_SCRIPT = (
    "$ErrorActionPreference = 'Stop'; "
    "$paths = @($env:AC_PS_PATHS | ConvertFrom-Json); "
    "$out = @(); "
    "foreach ($p in $paths) { "
    "  $tokens = $null; $errs = $null; "
    "  [void][System.Management.Automation.Language.Parser]::ParseFile($p, [ref]$tokens, [ref]$errs); "
    "  foreach ($e in $errs) { "
    "    $out += [pscustomobject]@{ file = [string]$p; line = [int]$e.Extent.StartLineNumber; message = [string]$e.Message } "
    "  } "
    "}; "
    "if ($out.Count -eq 0) { '[]' } else { $out | ConvertTo-Json -Compress -Depth 3 }"
)
_PS_COMP_SCRIPT = (
    "$ErrorActionPreference = 'Stop'; "
    ". $env:AC_PS_COMP_FILE; "
    "$cmd = $env:AC_PS_COMP_CMD; "
    "$input = $cmd + ' '; "
    "$res = TabExpansion2 -inputScript $input -cursorColumn $input.Length; "
    "$count = if ($res -and $res.CompletionMatches) { $res.CompletionMatches.Count } else { 0 }; "
    "if ($count -eq 0) { Write-Output ('EMPTY:' + $cmd); exit 1 }"
)
_BASH_COMP_SCRIPT = (
    'source "$1" || exit 10; '
    'COMPREPLY=(__ac_stale__); '
    'COMP_WORDS=("$3" ""); '
    'COMP_CWORD=1; '
    '"$2" || exit 11; '
    'for w in "${COMPREPLY[@]}"; do '
    '  if [ "$w" = "__ac_stale__" ]; then echo "stale COMPREPLY leak for $3"; exit 12; fi; '
    'done; '
    'if [ "${#COMPREPLY[@]}" -eq 0 ]; then echo "empty COMPREPLY for $3"; exit 13; fi'
)


def _issue(rel_path: str, line: int, rule: str, message: str) -> dict[str, object]:
    return {"file": rel_path, "line": line, "rule": rule, "message": message}


def _rel_posix(target: Path, base: Path) -> str:
    try:
        return target.relative_to(base).as_posix()
    except ValueError:
        return target.as_posix()


def _looks_like_explicit_shell(path: Path) -> bool:
    if path.suffix.lower() in _SHELL_EXTS or "completions" in path.parts:
        return True
    try:
        head = path.read_bytes()[:64]
    except OSError:
        return False
    return head.startswith(b"#compdef") or (head.startswith(b"#!") and b"sh" in head.splitlines()[0])


def _collect_targets(paths: list[Path]) -> list[Path]:
    found: list[Path] = []
    seen: set[Path] = set()
    for raw in paths:
        target = raw.resolve()
        if target.is_file():
            if target not in seen and _looks_like_explicit_shell(target):
                seen.add(target)
                found.append(target)
        elif target.is_dir():
            for fp in sorted(target.rglob("*")):
                if not fp.is_file():
                    continue
                rel_parts = fp.relative_to(target).parts
                if any(part in _SKIP_DIRS for part in rel_parts):
                    continue
                if fp.suffix.lower() in _SHELL_EXTS or "completions" in rel_parts:
                    resolved = fp.resolve()
                    if resolved not in seen:
                        seen.add(resolved)
                        found.append(resolved)
    return found


def _is_unix_shell(path: Path, raw: bytes) -> bool:
    if path.suffix.lower() in _UNIX_EXTS or raw.startswith(b"#compdef"):
        return True
    first = raw.splitlines()[0] if raw else b""
    return raw.startswith(b"#!") and b"sh" in first


def _is_zsh_comp(path: Path, raw: bytes) -> bool:
    return path.suffix.lower() == ".zsh" or raw.startswith(b"#compdef")


def _strip_ps_strings_and_comments(line: str) -> str:
    if line.lstrip().startswith("#"):
        return ""
    out: list[str] = []
    quote = ""
    i = 0
    while i < len(line):
        ch = line[i]
        if quote:
            if quote == "'" and ch == "'" and i + 1 < len(line) and line[i + 1] == "'":
                i += 2
                continue
            if quote == '"' and ch == "`" and i + 1 < len(line):
                i += 2
                continue
            if ch == quote:
                quote = ""
            i += 1
            continue
        if ch == "#":
            break
        if ch in ("'", '"'):
            quote = ch
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _check_ps_static(path: Path, rel: str, txt: str) -> list[dict[str, object]]:
    del path
    issues: list[dict[str, object]] = []
    has_cb = bool(re.search(r"\[CmdletBinding\(", txt, re.IGNORECASE))
    in_param = False
    depth = 0
    for lineno, raw in enumerate(txt.splitlines(), 1):
        code = _strip_ps_strings_and_comments(raw)
        if not code:
            continue
        if has_cb:
            if not in_param and re.match(r"^\s*param\s*\(", code, re.IGNORECASE):
                in_param = True
                depth = code.count("(") - code.count(")")
                if "$PSScriptRoot" in code:
                    issues.append(_issue(rel, lineno, "COS011", "$PSScriptRoot inside param() is empty in PS 5.1 with [CmdletBinding()]"))
                if depth <= 0:
                    in_param = False
            elif in_param:
                if "$PSScriptRoot" in code:
                    issues.append(_issue(rel, lineno, "COS011", "$PSScriptRoot inside param() is empty in PS 5.1 with [CmdletBinding()]"))
                depth += code.count("(") - code.count(")")
                if depth <= 0:
                    in_param = False
        for pat, msg in _PS7_PATTERNS:
            if pat.search(code):
                issues.append(_issue(rel, lineno, "COS011", msg))
        if _BOM_WRITE_RE.search(code):
            issues.append(_issue(rel, lineno, "COS011", "Out-File/Set-Content -Encoding UTF8 writes BOM in PS 5.1; use UTF8Encoding($false)"))
    return issues


def _ps_shells() -> list[str]:
    shells: list[str] = []
    if os.name == "nt" and shutil.which("powershell.exe"):
        shells.append("powershell.exe")
    if shutil.which("pwsh"):
        shells.append("pwsh")
    return shells


def _check_ps_ast_batch(ps_files: list[Path], base: Path) -> list[dict[str, object]]:
    shells = _ps_shells()
    if not ps_files or not shells:
        return []
    findings: list[dict[str, object]] = []
    env = {**os.environ, "AC_PS_PATHS": json.dumps([str(p) for p in ps_files])}
    for shell in shells:
        proc = subprocess.run([shell, "-NoProfile", "-Command", _PS_AST_SCRIPT], env=env, capture_output=True, text=True, check=False)
        out = proc.stdout.strip()
        if not out:
            if proc.returncode != 0:
                msg = (proc.stderr.strip().splitlines() or [f"{shell} AST check failed"])[0]
                findings.append(_issue(_rel_posix(ps_files[0], base), 1, "COS011", f"{shell}: {msg}"))
            continue
        try:
            parsed = json.loads(out)
        except json.JSONDecodeError:
            msg = (proc.stderr.strip() or out).splitlines()[0]
            findings.append(_issue(_rel_posix(ps_files[0], base), 1, "COS011", f"{shell}: {msg}"))
            continue
        items = [parsed] if isinstance(parsed, dict) else (parsed if isinstance(parsed, list) else [])
        for it in items:
            if isinstance(it, dict):
                rel = _rel_posix(Path(str(it.get("file", ps_files[0]))), base)
                findings.append(_issue(rel, int(it.get("line") or 1), "COS011", f"{shell} AST: {it.get('message', '')}"))
    return findings


def _check_syntax_cmd(cmd: list[str], rel: str, rule: str, label: str) -> dict[str, object] | None:
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode == 0:
        return None
    err = (proc.stderr.strip() or proc.stdout.strip() or f"{label} syntax error").splitlines()[0]
    m = _LINE_RE.search(err)
    return _issue(rel, int(m.group(1)) if m else 1, rule, f"{label}: {err}")


def _check_bash_completion(path: Path, rel: str, txt: str, bash_exe: str) -> list[dict[str, object]]:
    issues: list[dict[str, object]] = []
    for lineno, raw in enumerate(txt.splitlines(), 1):
        m = _COMPLETE_F_RE.match(raw)
        if not m:
            continue
        fn_name = m.group(1)
        for cmd_name in m.group(2).split():
            if cmd_name.startswith("-"):
                continue
            proc = subprocess.run([bash_exe, "-c", _BASH_COMP_SCRIPT, "ac-comp", str(path), fn_name, cmd_name], capture_output=True, text=True, check=False)
            if proc.returncode != 0:
                msg = (proc.stderr.strip() or proc.stdout.strip() or f"bash completion failed for {cmd_name}").splitlines()[0]
                issues.append(_issue(rel, lineno, "COS013", f"bash completion ({cmd_name}): {msg}"))
    return issues


def _check_ps_completion(path: Path, rel: str, txt: str) -> list[dict[str, object]]:
    shells = _ps_shells()
    if not shells:
        return []
    m = _PS_CMD_NAME_RE.search(txt)
    cmd_name = m.group(1) if m else "agentic-context"
    issues: list[dict[str, object]] = []
    env = {**os.environ, "AC_PS_COMP_FILE": str(path), "AC_PS_COMP_CMD": cmd_name}
    for shell in shells:
        proc = subprocess.run([shell, "-NoProfile", "-Command", _PS_COMP_SCRIPT], env=env, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            msg = (proc.stderr.strip() or proc.stdout.strip() or f"TabExpansion2 failed for {cmd_name}").splitlines()[0]
            issues.append(_issue(rel, 1, "COS013", f"{shell} completion ({cmd_name}): {msg}"))
    return issues


def _check_single_shell(
    path: Path,
    rel: str,
    raw: bytes,
    txt: str,
    *,
    bash_exe: str | None,
    has_zsh: bool,
) -> list[dict[str, object]]:
    out: list[dict[str, object]] = []
    suf = path.suffix.lower()
    if _is_unix_shell(path, raw):
        if raw.startswith(b"\xef\xbb\xbf"):
            out.append(_issue(rel, 1, "COS009", "UTF-8 BOM in Unix shell/completion file"))
        if b"\r\n" in raw:
            out.append(_issue(rel, 1, "COS009", "CRLF line endings in Unix shell/completion file"))
    if suf in (".sh", ".bash") and bash_exe:
        hit = _check_syntax_cmd([bash_exe, "-n", str(path)], rel, "COS010", "bash -n")
        if hit:
            out.append(hit)
    if _is_zsh_comp(path, raw):
        if has_zsh:
            hit = _check_syntax_cmd(["zsh", "-n", str(path)], rel, "COS010", "zsh -n")
            if hit:
                out.append(hit)
        if "words[CURRENT]" in txt and ":-" not in txt and '""' not in txt:
            out.append(_issue(rel, 1, "COS012", "zsh completion uses words[CURRENT] without empty-word fallback"))
    if suf == ".ps1":
        out.extend(_check_ps_static(path, rel, txt))
    return out


def _check_single_completion(
    path: Path,
    rel: str,
    raw: bytes,
    txt: str,
    *,
    bash_exe: str | None,
    has_zsh: bool,
    check_shells: bool,
) -> list[dict[str, object]]:
    suf = path.suffix.lower()
    if suf == ".bash" and bash_exe and "complete -F" in txt:
        return _check_bash_completion(path, rel, txt, bash_exe)
    if suf == ".ps1" and (path.name.lower().endswith("-completer.ps1") or "Register-ArgumentCompleter" in txt):
        return _check_ps_completion(path, rel, txt)
    if _is_zsh_comp(path, raw) and has_zsh and not check_shells:
        hit = _check_syntax_cmd(["zsh", "-n", str(path)], rel, "COS013", "zsh -n")
        return [hit] if hit else []
    return []


def lint_shell_paths(
    paths: list[Path],
    root: Path | None = None,
    *,
    check_shells: bool = True,
    check_completions: bool = False,
) -> list[dict[str, object]]:
    """Checks shell/.ps1 syntax, AST, BOM/CRLF, PS 5.1 static rules, and 3-shell completions."""
    base = (root or Path.cwd()).resolve()
    targets = _collect_targets(paths)
    findings: list[dict[str, object]] = []
    ps_files: list[Path] = []
    bash_exe = find_bash()
    has_zsh = os.name != "nt" and bool(shutil.which("zsh"))

    for path in targets:
        rel = _rel_posix(path, base)
        raw = path.read_bytes()
        txt = raw.decode("utf-8", errors="replace")
        if check_shells:
            findings.extend(_check_single_shell(path, rel, raw, txt, bash_exe=bash_exe, has_zsh=has_zsh))
            if path.suffix.lower() == ".ps1":
                ps_files.append(path)
        if check_completions:
            findings.extend(
                _check_single_completion(path, rel, raw, txt, bash_exe=bash_exe, has_zsh=has_zsh, check_shells=check_shells)
            )

    if check_shells and ps_files:
        findings.extend(_check_ps_ast_batch(ps_files, base))
    return findings
