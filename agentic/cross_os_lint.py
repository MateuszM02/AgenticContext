"""Zero-LLM cross-OS Python AST linter (Windows/Linux/macOS pitfalls)."""
from __future__ import annotations

import ast
from pathlib import Path

_SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "dist", "build", ".pytest_cache", ".ruff_cache"}
_SUBPROC_FUNCS = {"run", "Popen", "check_output", "check_call"}
_UNIX_SHELL_EXTS = (".sh", ".bash", ".zsh")
_SUPPRESS_TAGS = ("# cross-os-ok", "# noqa: cross-os")


def _suppressed(lines: list[str], lineno: int) -> bool:
    if 1 <= lineno <= len(lines):
        line = lines[lineno - 1]
        return any(tag in line for tag in _SUPPRESS_TAGS)
    return False


def _issue(rel_path: str, line: int, rule: str, message: str) -> dict[str, object]:
    return {"file": rel_path, "line": line, "rule": rule, "message": message}


def _check_call(node: ast.Call, rel_path: str, lines: list[str]) -> dict[str, object] | None:
    fn = node.func
    lineno = getattr(node, "lineno", 1)
    if _suppressed(lines, lineno):
        return None
    # COS001: shlex.split(...) without posix= kwarg
    if isinstance(fn, ast.Attribute) and fn.attr == "split" and isinstance(fn.value, ast.Name) and fn.value.id == "shlex":
        if not any(kw.arg == "posix" for kw in node.keywords):
            return _issue(rel_path, lineno, "COS001", "shlex.split() without posix= strips Windows backslashes")
    # COS002: subprocess.*(["bash"|"zsh", ...])
    if isinstance(fn, ast.Attribute) and fn.attr in _SUBPROC_FUNCS and isinstance(fn.value, ast.Name) and fn.value.id == "subprocess":
        if node.args and isinstance(node.args[0], (ast.List, ast.Tuple)) and node.args[0].elts:
            first = node.args[0].elts[0]
            if isinstance(first, ast.Constant) and first.value in ("bash", "zsh"):
                sh = str(first.value)
                msg = (
                    "bare 'bash' hits WSL System32\\bash.exe on Windows; use find_bash()"
                    if sh == "bash"
                    else "bare 'zsh' fails on Ubuntu runners without zsh; guard with shutil.which('zsh')"
                )
                return _issue(rel_path, lineno, "COS002", msg)
    # COS004: str(x.relative_to(...)) without .as_posix()
    if isinstance(fn, ast.Name) and fn.id == "str" and len(node.args) == 1:
        arg = node.args[0]
        if isinstance(arg, ast.Call) and isinstance(arg.func, ast.Attribute) and arg.func.attr == "relative_to":
            return _issue(rel_path, lineno, "COS004", "str(x.relative_to(...)) emits backslashes on Windows; use .as_posix()")
    return None


def _is_path_home_call(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
        return False
    return node.func.attr == "home" and isinstance(node.func.value, ast.Name) and node.func.value.id == "Path"


def _walk_module_scope_home(stmts: list[ast.stmt], rel_path: str, lines: list[str], out: list[dict[str, object]]) -> None:
    for stmt in stmts:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Try)):
            continue
        if isinstance(stmt, (ast.If, ast.For, ast.While, ast.With)):
            continue
        for sub in ast.walk(stmt):
            if _is_path_home_call(sub):
                ln = getattr(sub, "lineno", getattr(stmt, "lineno", 1))
                if not _suppressed(lines, ln):
                    out.append(_issue(rel_path, ln, "COS003", "top-level Path.home() crashes on Windows if USERPROFILE is unset"))


def lint_python_source(src: str, rel_path: str = "<mem>") -> list[dict[str, object]]:
    """Checks Python source text for COS001-COS004 cross-OS defects."""
    try:
        tree = ast.parse(src, filename=rel_path)
    except SyntaxError:
        return []
    lines = src.splitlines()
    findings: list[dict[str, object]] = []
    _walk_module_scope_home(tree.body, rel_path, lines, findings)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            hit = _check_call(node, rel_path, lines)
            if hit:
                findings.append(hit)
    findings.sort(key=lambda item: (int(item["line"]), str(item["rule"])))  # type: ignore[arg-type]
    return findings


def lint_repo_gitattributes(root: Path) -> list[dict[str, object]]:
    """COS005: flags repos with Unix shell scripts lacking `eol=lf` in .gitattributes."""
    has_sh = False
    for p in root.rglob("*"):
        if any(part in _SKIP_DIRS for part in p.relative_to(root).parts):
            continue
        if p.is_file() and p.suffix.lower() in _UNIX_SHELL_EXTS:
            has_sh = True
            break
    if not has_sh:
        return []
    ga = root / ".gitattributes"
    if not ga.is_file():
        return [_issue(".gitattributes", 1, "COS005", "repo has Unix shell scripts but no .gitattributes with eol=lf")]
    txt = ga.read_text(encoding="utf-8", errors="replace")
    if "eol=lf" not in txt:
        return [_issue(".gitattributes", 1, "COS005", ".gitattributes missing eol=lf rules for Unix shell scripts")]
    return []


def lint_paths(paths: list[Path], root: Path | None = None) -> list[dict[str, object]]:
    """Lints Python files/directories and checks .gitattributes on scanned directories."""
    base = (root or Path.cwd()).resolve()
    findings: list[dict[str, object]] = []
    checked_roots: set[Path] = set()
    for raw in paths:
        target = raw.resolve()
        if target.is_file() and target.suffix.lower() == ".py":
            rel = _rel_posix(target, base)
            findings.extend(lint_python_source(target.read_text(encoding="utf-8", errors="replace"), rel))
        elif target.is_dir():
            if target not in checked_roots:
                checked_roots.add(target)
                findings.extend(lint_repo_gitattributes(target))
            for fp in sorted(target.rglob("*.py")):
                if any(part in _SKIP_DIRS for part in fp.relative_to(target).parts):
                    continue
                rel = _rel_posix(fp, base)
                findings.extend(lint_python_source(fp.read_text(encoding="utf-8", errors="replace"), rel))
    return findings


def _rel_posix(target: Path, base: Path) -> str:
    try:
        return target.relative_to(base).as_posix()
    except ValueError:
        return target.as_posix()
