"""Shell, PowerShell, workflow, privacy, cross-OS, and py39/frontmatter linters backing hooks/commit_guard.py."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from _commit_version import _git, _read_staged_or_wt

HOOKS_DIR = Path(__file__).resolve().parent


def _lint_unix_script(
    rel: str,
    raw: bytes,
    ext: str,
    is_zsh_comp: bool,
    bash_bin: str | None,
    zsh_bin: str | None,
    sc_bin: str | None,
) -> str | None:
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


def _find_bash(*, is_win: bool | None = None, which_fn=None, path_cls=None) -> str | None:
    wfn = which_fn or shutil.which
    pcls = path_cls or Path
    bash_bin = wfn("bash")
    win = (os.name == "nt") if is_win is None else is_win
    if not win:
        return bash_bin
    if bash_bin and not bash_bin.replace("\\", "/").lower().endswith(("system32/bash.exe", "sysnative/bash.exe")):
        return bash_bin
    candidates: list = []
    git_bin = wfn("git")
    if git_bin:
        git_dir = pcls(git_bin).resolve().parent
        for rel in ("../../bin/bash.exe", "../../usr/bin/bash.exe", "../bin/bash.exe", "../usr/bin/bash.exe"):
            candidates.append(git_dir / rel)
    pf = os.environ.get("ProgramFiles") or r"C:\Program Files"
    candidates.extend([pcls(pf) / "Git" / "bin" / "bash.exe", pcls(pf) / "Git" / "usr" / "bin" / "bash.exe"])
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    return None


def _check_shell_lint(
    repo: Path,
    staged: set[str],
    prefer_wt: set[str] = frozenset(),
    *,
    which_fn=None,
) -> str | None:
    if os.environ.get("AGENTIC_SKIP_SHELL_LINT") == "1":
        return None
    wfn = which_fn or shutil.which
    targets = sorted(
        f for f in staged
        if Path(f).suffix.lower() in (".sh", ".bash", ".zsh", ".ps1") or f.startswith("completions/")
    )
    if not targets:
        return None
    bash_bin, zsh_bin, sc_bin = _find_bash(which_fn=wfn), wfn("zsh"), wfn("shellcheck")
    pwsh_bin = wfn("pwsh") or wfn("powershell")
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


def _check_extra_lint(
    repo: Path,
    staged: set[str],
    prefer_wt: set[str] = frozenset(),
    *,
    which_fn=None,
) -> str | None:
    if os.environ.get("AGENTIC_SKIP_EXTRA_LINT") == "1" or os.environ.get("AGENTIC_SKIP_SHELL_LINT") == "1":
        return None
    wfn = which_fn or shutil.which
    py_targets = sorted(f for f in staged if Path(f).suffix.lower() == ".py")
    wf_targets = sorted(f for f in staged if f.startswith(".github/workflows/") and Path(f).suffix.lower() in (".yml", ".yaml"))
    if wf_targets:
        inj_err = _check_workflow_injection(repo, wf_targets, staged, prefer_wt)
        if inj_err:
            return inj_err
    ruff_bin = wfn("ruff") if py_targets else None
    actionlint_bin = wfn("actionlint") if wf_targets else None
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


def _check_frontmatter_hygiene(rel: str, txt: str) -> str | None:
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
    is_block = val in (">-", "|", ">", "|-", ">+", "|+")
    is_quoted = len(val) >= 2 and val[0] in ('"', "'") and val[-1] == val[0]
    if not is_block and not is_quoted and ": " in val:
        return f"{rel}: unquoted ': ' in YAML description."
    return None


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
        if is_fm and (fm_err := _check_frontmatter_hygiene(rel, txt)):
            return fm_err
    return None
