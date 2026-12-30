#!/usr/bin/env python3
"""PreToolUse hook on `git commit`: version-bump/manifest-sync gate and cross-OS shell lint."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HOOKS_DIR = Path(__file__).resolve().parent
if str(HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(HOOKS_DIR))
from _hook_io import git_run as _git_run_io, read_stdin_json  # noqa: E402

_GIT_GLOBAL_OPTS = r"(?:\s+(?:--no-pager|--bare|-[cC]\s+(?:\"[^\"]+\"|'[^']+'|\S+)))*"
_COMMIT_RE = re.compile(rf"\bgit\b{_GIT_GLOBAL_OPTS}\s+commit\b")
_ADD_RE = re.compile(rf"\bgit\b{_GIT_GLOBAL_OPTS}\s+add\b")
_CD_RE = re.compile(r'^\s*cd\s+(?:"([^"]+)"|\'([^\']+)\'|([^\s;&|]+))\s*$')
_GIT_C_RE = re.compile(r'\bgit\b(?:\s+--no-pager|\s+-c\s+(?:"[^"]+"|\'[^\']+\'|\S+))*\s+-C\s+(?:"([^"]+)"|\'([^\']+)\'|(\S+))')
_RULE_RE = re.compile(
    r"(?i)every\s+commit.*bumps?\s+(?:its\s+)?(?:__)?version|bump\s+(?:its\s+|the\s+)?(?:__)?version.*every\s+commit"
)
_PYPROJECT_VER_RE = re.compile(r'(?ms)^\[project\]\s.*?\nversion\s*=\s*["\']([^"\']+)["\']')
_CARGO_VER_RE = re.compile(r'(?ms)^\[package\]\s.*?\nversion\s*=\s*["\']([^"\']+)["\']')
_INIT_VER_RE = re.compile(r'(?m)^__version__\s*=\s*["\']([^"\']+)["\']')
_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")

_PLUGIN_MANIFESTS = (
    "plugin.json",
    ".antigravity-plugin/plugin.json",
    ".claude-plugin/plugin.json",
    ".gemini-plugin/plugin.json",
)
_NON_APP_PREFIXES = (".github/", "docs/", "tests/", "evals/", "reports/", "research_notes/")
_NON_APP_NAMES = {".gitignore", ".gitattributes", ".aiignore", "license", "changelog", "changelog.md"}
_NON_APP_EXTS = {".md", ".txt", ".rst"}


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


def _git(repo: Path, *args: str, text: bool = True) -> subprocess.CompletedProcess:
    return _git_run_io(repo, *args, timeout=8, text=text)


def _git_cwd(part: str, default_cwd: str) -> Path:
    m = _GIT_C_RE.search(part)
    if not m:
        return Path(default_cwd)
    target = os.path.expanduser(m.group(1) or m.group(2) or m.group(3))
    p = Path(target)
    return p if p.is_absolute() else (Path(default_cwd) / p)


def _read_staged_or_wt(repo: Path, rel: str, staged: set[str], prefer_wt: set[str] = frozenset()) -> bytes | None:
    if rel in staged and rel not in prefer_wt:
        r = _git(repo, "show", f":{rel}", text=False)
        if r.returncode == 0:
            return r.stdout
    fp = repo / rel
    if fp.is_file():
        try:
            return fp.read_bytes()
        except OSError:
            return None
    return None


def _parse_version(rel: str, raw: bytes) -> str | None:
    txt = raw.decode("utf-8", errors="replace").strip()
    name = Path(rel).name
    if rel == "VERSION":
        line = txt.splitlines()[0].strip() if txt else ""
        return line if _SEMVER_RE.match(line) else None
    if name in ("package.json", "plugin.json"):
        try:
            val = json.loads(txt).get("version")
            return str(val).strip() if isinstance(val, str) and val.strip() else None
        except ValueError:
            return None
    if rel == "pyproject.toml":
        m = _PYPROJECT_VER_RE.search(txt)
        return m.group(1).strip() if m else None
    if rel == "Cargo.toml":
        m = _CARGO_VER_RE.search(txt)
        return m.group(1).strip() if m else None
    if name == "__init__.py":
        m = _INIT_VER_RE.search(txt)
        return m.group(1).strip() if m else None
    return None


def _discover_manifests(repo: Path, staged: set[str], prefer_wt: set[str] = frozenset()) -> dict[str, str]:
    candidates = ["VERSION", "package.json", *_PLUGIN_MANIFESTS, "pyproject.toml", "Cargo.toml"]
    src_dir = repo / "src"
    if src_dir.is_dir():
        for init_py in sorted(src_dir.glob("*/__init__.py")):
            candidates.append(init_py.relative_to(repo).as_posix())
    versions: dict[str, str] = {}
    for rel in candidates:
        if rel not in staged and not (repo / rel).is_file():
            continue
        raw = _read_staged_or_wt(repo, rel, staged, prefer_wt)
        if raw is not None:
            ver = _parse_version(rel, raw)
            if ver:
                versions[rel] = ver
    return versions


def _is_app_file(rel: str, version_files: set[str]) -> bool:
    if rel in version_files:
        return False
    low = rel.lower()
    if any(low.startswith(p) for p in _NON_APP_PREFIXES):
        return False
    name = Path(low).name
    if name in _NON_APP_NAMES or name.startswith("changelog"):
        return False
    return Path(low).suffix not in _NON_APP_EXTS


def _version_rule_active(repo: Path) -> bool:
    if os.environ.get("AGENTIC_REQUIRE_VERSION_BUMP") == "1":
        return True
    if (repo / ".agentic-version-gate").is_file():
        return True
    for doc in ("CLAUDE.md", "AGENTS.md", "GEMINI.md"):
        p = repo / doc
        if p.is_file():
            try:
                if _RULE_RE.search(p.read_text(encoding="utf-8", errors="replace")):
                    return True
            except OSError:
                pass
    return False


def _check_versions(repo: Path, staged: set[str], prefer_wt: set[str] = frozenset()) -> str | None:
    if os.environ.get("AGENTIC_SKIP_VERSION_GATE") == "1":
        return None
    versions = _discover_manifests(repo, staged, prefer_wt)
    if not versions:
        return None

    # Check parity across mirrored manifest pairs when at least one member is staged.
    groups: list[list[str]] = []
    pkg_plug = [k for k in ("package.json", *_PLUGIN_MANIFESTS) if k in versions]
    if len(pkg_plug) >= 2:
        groups.append(pkg_plug)
    init_pys = sorted(k for k in versions if k.endswith("/__init__.py"))
    ver_py = [k for k in ("VERSION", "pyproject.toml", *init_pys) if k in versions]
    if len(ver_py) >= 2:
        groups.append(ver_py)
    for grp in groups:
        if any(k in staged for k in grp):
            distinct = {versions[k] for k in grp}
            if len(distinct) > 1:
                summary = ", ".join(f"{k}={versions[k]}" for k in grp)
                return f"manifest versions out of sync ({summary}). Align them before committing."

    if "VERSION" in staged and "VERSION" in versions:
        cl_raw = _read_staged_or_wt(repo, "CHANGELOG.md", staged, prefer_wt)
        if cl_raw is not None:
            cl_txt = cl_raw.decode("utf-8", errors="replace")
            ver = versions["VERSION"]
            if not re.search(rf"(?m)^##\s+v?{re.escape(ver)}\b", cl_txt):
                return f"VERSION bumped to {ver} without a matching '## {ver}' heading in CHANGELOG.md."

    if _version_rule_active(repo):
        ver_set = set(versions.keys())
        app_staged = sorted(f for f in staged if _is_app_file(f, ver_set))
        if app_staged and not (staged & ver_set):
            targets = ", ".join(sorted(ver_set))
            sample = ", ".join(app_staged[:3])
            return (
                f"app code changed ({sample}) without bumping version ({targets}). "
                "Bump the version or set AGENTIC_SKIP_VERSION_GATE=1."
            )
    return None


def _lint_unix_script(rel: str, raw: bytes, ext: str, is_zsh_comp: bool, bash_bin: str | None, zsh_bin: str | None, sc_bin: str | None) -> str | None:
    if raw.startswith(b"\xef\xbb\xbf"):
        return f"{rel}: UTF-8 BOM found in Unix shell script."
    if b"\r\n" in raw:
        return f"{rel}: CRLF line endings found in Unix shell script."
    with tempfile.NamedTemporaryFile(suffix=ext or ".sh", delete=False) as tf:
        tf.write(raw)
        tmp_path = tf.name
    try:
        if (ext == ".zsh" or is_zsh_comp) and zsh_bin:
            chk = subprocess.run([zsh_bin, "-n", tmp_path], capture_output=True, text=True, timeout=5)
            if chk.returncode != 0:
                return f"{rel}: zsh syntax error: {' | '.join((chk.stderr or chk.stdout).strip().splitlines()[:3])}"
        elif not (ext == ".zsh" or is_zsh_comp):
            if bash_bin:
                chk = subprocess.run([bash_bin, "-n", tmp_path], capture_output=True, text=True, timeout=5)
                if chk.returncode != 0:
                    return f"{rel}: bash syntax error: {' | '.join((chk.stderr or chk.stdout).strip().splitlines()[:3])}"
            if sc_bin:
                chk = subprocess.run([sc_bin, "-S", "error", tmp_path], capture_output=True, text=True, timeout=8)
                if chk.returncode != 0:
                    return f"{rel}: shellcheck error: {' | '.join((chk.stdout or chk.stderr).strip().splitlines()[:3])}"
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
    return None


def _lint_ps1_script(rel: str, raw: bytes, pwsh_bin: str) -> str | None:
    with tempfile.NamedTemporaryFile(suffix=".ps1", delete=False) as tf:
        tf.write(raw)
        tmp_path = tf.name
    try:
        esc = tmp_path.replace("'", "''")
        ps_cmd = (
            f"$e=$null; [void][System.Management.Automation.Language.Parser]::ParseFile('{esc}',[ref]$null,[ref]$e); "
            "if ($e) { $e | ForEach-Object { $_.Message }; exit 1 }"
        )
        chk = subprocess.run([pwsh_bin, "-NoProfile", "-Command", ps_cmd], capture_output=True, text=True, timeout=8)
        if chk.returncode != 0:
            return f"{rel}: PowerShell syntax error: {' | '.join((chk.stdout or chk.stderr).strip().splitlines()[:3])}"
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
    return None


def _find_bash(*, is_win: bool | None = None) -> str | None:
    bash_bin = shutil.which("bash")
    win = (os.name == "nt") if is_win is None else is_win
    if not win:
        return bash_bin
    if bash_bin and not bash_bin.replace("\\", "/").lower().endswith(("system32/bash.exe", "sysnative/bash.exe")):
        return bash_bin
    candidates: list[Path] = []
    git_bin = shutil.which("git")
    if git_bin:
        git_dir = Path(git_bin).resolve().parent
        for rel in ("../../bin/bash.exe", "../../usr/bin/bash.exe", "../bin/bash.exe", "../usr/bin/bash.exe"):
            candidates.append(git_dir / rel)
    pf = os.environ.get("ProgramFiles") or r"C:\Program Files"
    candidates.extend([Path(pf) / "Git" / "bin" / "bash.exe", Path(pf) / "Git" / "usr" / "bin" / "bash.exe"])
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    return None


def _check_shell_lint(repo: Path, staged: set[str], prefer_wt: set[str] = frozenset()) -> str | None:
    if os.environ.get("AGENTIC_SKIP_SHELL_LINT") == "1":
        return None
    targets = sorted(f for f in staged if Path(f).suffix.lower() in (".sh", ".bash", ".zsh", ".ps1") or f.startswith("completions/"))
    if not targets:
        return None
    bash_bin, zsh_bin, sc_bin = _find_bash(), shutil.which("zsh"), shutil.which("shellcheck")
    pwsh_bin = shutil.which("pwsh") or shutil.which("powershell")
    for rel in targets:
        raw = _read_staged_or_wt(repo, rel, staged, prefer_wt)
        if raw is None:
            continue
        ext = Path(rel).suffix.lower()
        is_zsh_comp = rel.startswith("completions/") and raw.startswith(b"#compdef")
        is_unix_sh = ext in (".sh", ".bash", ".zsh") or is_zsh_comp or (
            rel.startswith("completions/") and raw.startswith(b"#!") and b"sh" in raw.splitlines()[0]
        )
        err = (
            _lint_unix_script(rel, raw, ext, is_zsh_comp, bash_bin, zsh_bin, sc_bin) if is_unix_sh
            else _lint_ps1_script(rel, raw, pwsh_bin) if ext == ".ps1" and pwsh_bin
            else None
        )
        if err:
            return err
    return None


def _stage_temp_files(repo: Path, tmp_root: Path, rels: list[str], staged: set[str], prefer_wt: set[str]) -> list[str]:
    copied: list[str] = []
    for rel in rels:
        raw = _read_staged_or_wt(repo, rel, staged, prefer_wt)
        if raw is None:
            continue
        dest = tmp_root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(raw)
        copied.append(str(dest))
    return copied


def _check_workflow_injection(repo: Path, wf_targets: list[str], staged: set[str], prefer_wt: set[str]) -> str | None:
    event_interp_re = re.compile(r"\$\{\{\s*github\.event\.")
    for rel in wf_targets:
        raw = _read_staged_or_wt(repo, rel, staged, prefer_wt)
        if raw is None:
            continue
        in_run_block = False
        run_indent = 0
        for lineno, line in enumerate(raw.decode("utf-8", errors="replace").splitlines(), 1):
            stripped = line.lstrip()
            indent = len(line) - len(stripped)
            if in_run_block and stripped and indent <= run_indent:
                in_run_block = False
            m_run = re.match(r"^(?:-\s+)?run:\s*(.*)$", stripped)
            if m_run:
                rest = m_run.group(1)
                if "# workflow-lint-ok" not in line and event_interp_re.search(rest):
                    return f"{rel}:{lineno}: raw github.event interpolation in run: (pass via env: or add # workflow-lint-ok)"
                if rest.strip() in ("|", "|-", "|+", ">", ">-", ">+"):
                    in_run_block = True
                    run_indent = indent
                continue
            if in_run_block and "# workflow-lint-ok" not in line and event_interp_re.search(line):
                return f"{rel}:{lineno}: raw github.event interpolation in run: block (pass via env: or add # workflow-lint-ok)"
    return None


def _check_extra_lint(repo: Path, staged: set[str], prefer_wt: set[str] = frozenset()) -> str | None:
    if os.environ.get("AGENTIC_SKIP_EXTRA_LINT") == "1" or os.environ.get("AGENTIC_SKIP_SHELL_LINT") == "1":
        return None
    py_targets = sorted(f for f in staged if Path(f).suffix.lower() == ".py")
    wf_targets = sorted(f for f in staged if f.startswith(".github/workflows/") and Path(f).suffix.lower() in (".yml", ".yaml"))
    if wf_targets:
        inj_err = _check_workflow_injection(repo, wf_targets, staged, prefer_wt)
        if inj_err:
            return inj_err
    ruff_bin = shutil.which("ruff") if py_targets else None
    actionlint_bin = shutil.which("actionlint") if wf_targets else None
    if not ruff_bin and not actionlint_bin:
        return None
    with tempfile.TemporaryDirectory() as td:
        tmp_root = Path(td)
        if ruff_bin and (copied_py := _stage_temp_files(repo, tmp_root, py_targets, staged, prefer_wt)):
            ruff_cfg = next((repo / n for n in ("pyproject.toml", "ruff.toml", ".ruff.toml") if (repo / n).is_file()), None)
            cfg_args = ["--config", str(ruff_cfg)] if ruff_cfg is not None else ["--select", "E9,F"]
            chk = subprocess.run([ruff_bin, "check", "--no-fix", "--no-cache", *cfg_args, *copied_py], capture_output=True, text=True, timeout=10)
            if chk.returncode != 0:
                return f"ruff check error: {' | '.join((chk.stdout or chk.stderr).strip().splitlines()[:3])}"
        if actionlint_bin and (copied_wf := _stage_temp_files(repo, tmp_root, wf_targets, staged, prefer_wt)):
            chk = subprocess.run([actionlint_bin, *copied_wf], capture_output=True, text=True, timeout=10)
            if chk.returncode != 0:
                return f"actionlint error: {' | '.join((chk.stdout or chk.stderr).strip().splitlines()[:3])}"
    return None


def _dirty_files(root: Path) -> set[str]:
    r = _git(root, "-c", "core.quotepath=false", "status", "--porcelain", "-uall")
    if r.returncode != 0:
        return set()
    dirty: set[str] = set()
    for ln in r.stdout.splitlines():
        if len(ln) < 4:
            continue
        p = ln[3:].strip()
        if " -> " in p:
            p = p.split(" -> ", 1)[1].strip()
        p = p.strip('"').replace("\\", "/")
        if p:
            dirty.add(p)
    return dirty


def _check_staged_privacy(root: Path, staged: set[str], prefer_wt: set[str]) -> str | None:
    if os.environ.get("AGENTIC_ALLOW_PRIVATE_DETAILS") == "1":
        return None
    try:
        repo_root = str(HOOKS_DIR.parent)
        if repo_root not in sys.path:
            sys.path.insert(0, repo_root)
        from _dispatch_guards import _load_local_guards, check_privacy_text  # noqa: E402
    except Exception as e:
        print(f"commit-guard privacy import error: {e!r}", file=sys.stderr)
        return None
    cfg = _load_local_guards()
    allow_repos = {r.lower() for r in (cfg.get("private_allowlist_repos") or []) if isinstance(r, str)}
    if root.name.lower() in allow_repos:
        return None
    diff_res = _git(root, "-c", "core.quotepath=false", "diff", "--cached", "-U0")
    if diff_res.returncode == 0 and diff_res.stdout:
        added_lines = [ln[1:] for ln in diff_res.stdout.splitlines() if ln.startswith("+") and not ln.startswith("+++")]
        if added_lines:
            hit = check_privacy_text("\n".join(added_lines), cfg)
            if hit:
                return f"privacy: {hit}"
    ignored_set: set[str] = set()
    if prefer_wt:
        rels_sorted = sorted(prefer_wt)
        chk_ign = subprocess.run(
            ["git", "-C", str(root), "check-ignore", "--stdin"],
            input="\n".join(rels_sorted) + "\n",
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
        if chk_ign.returncode in (0, 1):
            ignored_set = {ln.strip().replace("\\", "/") for ln in chk_ign.stdout.splitlines() if ln.strip()}
    for rel in sorted(prefer_wt):
        if rel in ignored_set:
            continue
        fp = root / rel
        if not fp.is_file():
            continue
        try:
            raw_bytes = fp.read_bytes()[:524288]
            if b"\x00" in raw_bytes:
                continue
            hit = check_privacy_text(raw_bytes.decode("utf-8", errors="replace"), cfg)
            if hit:
                return f"privacy ({rel}): {hit}"
        except OSError:
            continue
    return None


def _check_cross_os_staged(root: Path, staged: set[str], prefer_wt: set[str]) -> str | None:
    if os.environ.get("AGENTIC_SKIP_CROSS_OS_LINT") == "1":
        return None
    py_targets = [f for f in sorted(staged) if f.endswith(".py")]
    if not py_targets:
        return None
    repo_root = str(HOOKS_DIR.parent)
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)
    try:
        from agentic.cross_os_lint import lint_python_source
    except ImportError:
        return None
    hits: list[str] = []
    for rel in py_targets:
        is_test = Path(rel).name.startswith(("test_", "_test_", "verify_"))
        raw = _read_staged_or_wt(root, rel, staged, prefer_wt)
        if raw is None:
            continue
        for item in lint_python_source(raw.decode("utf-8", errors="replace"), rel):
            if is_test and item["rule"] not in ("COS006", "COS007"):
                continue
            hits.append(f"{item['file']}:{item['line']} [{item['rule']}] {item['message']}")
    return "; ".join(hits[:3]) if hits else None


def _check_skill_and_py39_hygiene(repo: Path, staged: set[str], prefer_wt: set[str]) -> str | None:
    import ast

    bad_pyc = [f for f in sorted(staged) if "/__pycache__/" in f and ("/skills/" in f or f.startswith("skills/"))]
    if bad_pyc:
        return f"staged bytecode inside skills dir: {bad_pyc[0]} (remove __pycache__ before committing)."
    for rel in sorted(staged):
        low = rel.lower()
        is_py39 = (
            low.startswith(("scripts/", "agentic/", "hooks/"))
            or ("/.rulesync/skills/" in f"/{low}" and "/scripts/" in low)
        ) and low.endswith(".py")
        is_fm = low.endswith("/skill.md") or low == "skill.md" or (low.startswith(".rulesync/subagents/") and low.endswith(".md"))
        if not (is_py39 or is_fm):
            continue
        raw = _read_staged_or_wt(repo, rel, staged, prefer_wt)
        if raw is None:
            continue
        txt = raw.decode("utf-8", errors="replace")
        if is_py39 and os.environ.get("AGENTIC_ALLOW_PY310") != "1":
            try:
                ast.parse(txt, filename=rel, feature_version=(3, 9))
            except SyntaxError as exc:
                return f"{rel}: Python 3.9 syntax error (line {exc.lineno}: {exc.msg})."
        if is_fm:
            if not (txt.startswith("---\n") or txt.startswith("---\r\n")):
                return f"{rel}: missing YAML frontmatter."
            end_i = txt.find("\n---", 3)
            if end_i == -1:
                return f"{rel}: unterminated YAML frontmatter."
            fm = txt[4:end_i]
            m_desc = re.search(r"(?m)^description:\s*(.+)$", fm)
            if not re.search(r"(?m)^name:\s*\S", fm) or not m_desc:
                return f"{rel}: YAML frontmatter requires name and description."
            val = m_desc.group(1).strip()
            if val not in (">-", "|", ">", "|-") and not (val.startswith(('"', "'")) and val.endswith(('"', "'"))) and ": " in val:
                return f"{rel}: unquoted ': ' in YAML description."
    return None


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


_IS_AGY = False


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
            if i + 1 < n and cmd[i + 1] == ch:
                i += 2
            else:
                i += 1
            continue
        buf.append(ch)
        i += 1
    seg = "".join(buf)
    if seg.strip():
        parts.append(seg)
    return parts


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
