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


def _is_attr(node: ast.AST, obj: str, attr: str) -> bool:
    return isinstance(node, ast.Attribute) and node.attr == attr and isinstance(node.value, ast.Name) and node.value.id == obj


def _is_str_const(node: ast.AST, value: str) -> bool:
    return isinstance(node, ast.Constant) and node.value == value


def _cmp_pair(test: ast.AST) -> tuple[ast.expr, type[ast.cmpop], ast.expr] | None:
    if isinstance(test, ast.Compare) and len(test.ops) == 1 and len(test.comparators) == 1:
        return test.left, type(test.ops[0]), test.comparators[0]
    return None


def _is_posix_only_guard(test: ast.AST) -> bool:
    pair = _cmp_pair(test)
    if not pair:
        return False
    left, op, right = pair
    if op is ast.NotEq:
        return (
            (_is_attr(left, "os", "name") and _is_str_const(right, "nt"))
            or (_is_str_const(left, "nt") and _is_attr(right, "os", "name"))
            or (_is_attr(left, "sys", "platform") and _is_str_const(right, "win32"))
            or (_is_str_const(left, "win32") and _is_attr(right, "sys", "platform"))
        )
    if op is ast.Eq:
        return (
            (_is_attr(left, "os", "name") and _is_str_const(right, "posix"))
            or (_is_str_const(left, "posix") and _is_attr(right, "os", "name"))
        )
    return False


def _is_win_only_guard(test: ast.AST) -> bool:
    pair = _cmp_pair(test)
    if not pair:
        return False
    left, op, right = pair
    if op is ast.Eq:
        return (
            (_is_attr(left, "os", "name") and _is_str_const(right, "nt"))
            or (_is_str_const(left, "nt") and _is_attr(right, "os", "name"))
            or (_is_attr(left, "sys", "platform") and _is_str_const(right, "win32"))
            or (_is_str_const(left, "win32") and _is_attr(right, "sys", "platform"))
        )
    return False


def _is_which_zsh_call(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Call)
        and _is_attr(node.func, "shutil", "which")
        and bool(node.args)
        and _is_str_const(node.args[0], "zsh")
    )


def _has_which_zsh_guard(test: ast.AST) -> bool:
    if _is_which_zsh_call(test):
        return True
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And):
        return any(_has_which_zsh_guard(v) for v in test.values)
    return False


def _has_negated_which_zsh_guard(test: ast.AST) -> bool:
    return isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not) and _is_which_zsh_call(test.operand)


def _is_zero_int_const(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and type(node.value) is int and node.value == 0


def _is_os_obj(node: ast.AST) -> bool:
    return (isinstance(node, ast.Name) and node.id == "os") or (isinstance(node, ast.Attribute) and node.attr == "os")


def _check_cos001_004(
    node: ast.Call,
    rel_path: str,
    lineno: int,
    *,
    posix_guarded: bool,
    zsh_guarded: bool,
) -> dict[str, object] | None:
    fn = node.func
    if not posix_guarded and _is_attr(fn, "shlex", "split"):
        if not any(kw.arg == "posix" for kw in node.keywords):
            return _issue(rel_path, lineno, "COS001", "shlex.split() without posix= strips Windows backslashes")
    if isinstance(fn, ast.Attribute) and fn.attr in _SUBPROC_FUNCS and isinstance(fn.value, ast.Name) and fn.value.id == "subprocess":
        if node.args and isinstance(node.args[0], (ast.List, ast.Tuple)) and node.args[0].elts:
            first = node.args[0].elts[0]
            if isinstance(first, ast.Constant) and first.value in ("bash", "zsh"):
                if str(first.value) == "zsh" and zsh_guarded:
                    return None
                msg = (
                    "bare 'bash' hits WSL System32\\bash.exe on Windows; use find_bash()"
                    if first.value == "bash"
                    else "bare 'zsh' fails on Ubuntu runners without zsh; guard with shutil.which('zsh')"
                )
                return _issue(rel_path, lineno, "COS002", msg)
    if isinstance(fn, ast.Name) and fn.id == "str" and len(node.args) == 1:
        arg = node.args[0]
        if isinstance(arg, ast.Call) and isinstance(arg.func, ast.Attribute) and arg.func.attr == "relative_to":
            return _issue(rel_path, lineno, "COS004", "str(x.relative_to(...)) emits backslashes on Windows; use .as_posix()")
    return None


def _is_patch_target_os_name(node: ast.Call) -> bool:
    fn = node.func
    is_patch_call = (isinstance(fn, ast.Name) and fn.id == "patch") or (isinstance(fn, ast.Attribute) and fn.attr == "patch")
    if is_patch_call and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
        tgt = node.args[0].value
        return tgt == "os.name" or tgt.endswith(".os.name")
    return False


def _check_cos006_007(node: ast.Call, rel_path: str, lineno: int) -> dict[str, object] | None:
    fn = node.func
    if _is_patch_target_os_name(node):
        return _issue(rel_path, lineno, "COS006", "patching os.name mutates global os and breaks pathlib.Path; pass is_win= explicitly")
    is_patch_obj = (
        isinstance(fn, ast.Attribute)
        and fn.attr == "object"
        and ((isinstance(fn.value, ast.Name) and fn.value.id == "patch") or (isinstance(fn.value, ast.Attribute) and fn.value.attr == "patch"))
    )
    if is_patch_obj and len(node.args) >= 2 and _is_os_obj(node.args[0]) and _is_str_const(node.args[1], "name"):
        return _issue(rel_path, lineno, "COS006", "patch.object(os, 'name', ...) mutates global os and breaks pathlib.Path; pass is_win= explicitly")
    if isinstance(fn, ast.Attribute) and fn.attr == "chmod":
        if _is_attr(fn, "os", "chmod") and len(node.args) >= 2 and _is_zero_int_const(node.args[1]):
            return _issue(rel_path, lineno, "COS007", "os.chmod(..., 0o000) is a no-op on Windows; mock OSError/PermissionError instead")
        if not _is_attr(fn, "os", "chmod") and len(node.args) == 1 and _is_zero_int_const(node.args[0]):
            return _issue(rel_path, lineno, "COS007", ".chmod(0o000) is a no-op on Windows; mock OSError/PermissionError instead")
    return None


def _check_call(
    node: ast.Call,
    rel_path: str,
    lines: list[str],
    *,
    posix_guarded: bool = False,
    zsh_guarded: bool = False,
) -> dict[str, object] | None:
    lineno = getattr(node, "lineno", 1)
    if _suppressed(lines, lineno):
        return None
    return _check_cos001_004(node, rel_path, lineno, posix_guarded=posix_guarded, zsh_guarded=zsh_guarded) or _check_cos006_007(node, rel_path, lineno)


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


def _walk_calls(
    node: ast.AST,
    rel_path: str,
    lines: list[str],
    out: list[dict[str, object]],
    *,
    posix_guarded: bool = False,
    zsh_guarded: bool = False,
) -> None:
    if isinstance(node, ast.Call):
        hit = _check_call(node, rel_path, lines, posix_guarded=posix_guarded, zsh_guarded=zsh_guarded)
        if hit:
            out.append(hit)
    if isinstance(node, ast.If):
        _walk_calls(node.test, rel_path, lines, out, posix_guarded=posix_guarded, zsh_guarded=zsh_guarded)
        body_guarded = posix_guarded or _is_posix_only_guard(node.test)
        else_guarded = posix_guarded or _is_win_only_guard(node.test)
        body_zsh = zsh_guarded or _has_which_zsh_guard(node.test)
        else_zsh = zsh_guarded or _has_negated_which_zsh_guard(node.test)
        for stmt in node.body:
            _walk_calls(stmt, rel_path, lines, out, posix_guarded=body_guarded, zsh_guarded=body_zsh)
        for stmt in node.orelse:
            _walk_calls(stmt, rel_path, lines, out, posix_guarded=else_guarded, zsh_guarded=else_zsh)
        return
    for child in ast.iter_child_nodes(node):
        _walk_calls(child, rel_path, lines, out, posix_guarded=posix_guarded, zsh_guarded=zsh_guarded)


def lint_python_source(src: str, rel_path: str = "<mem>") -> list[dict[str, object]]:
    """Checks Python source text for COS001-COS008 cross-OS and Py3.9 syntax defects."""
    lines = src.splitlines()
    try:
        tree = ast.parse(src, filename=rel_path, feature_version=(3, 9))
    except SyntaxError as exc:
        lineno = exc.lineno or 1
        if _suppressed(lines, lineno):
            return []
        return [_issue(rel_path, lineno, "COS008", f"Python 3.9 syntax incompatible: {exc.msg}")]
    findings: list[dict[str, object]] = []
    _walk_module_scope_home(tree.body, rel_path, lines, findings)
    _walk_calls(tree, rel_path, lines, findings)
    findings.sort(key=lambda item: (int(item["line"]), str(item["rule"])))  # type: ignore[arg-type]
    return findings


def _gitattributes_covers_shell_lf(txt: str) -> bool:
    for raw in txt.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        pat, attrs = parts[0].lower(), [a.lower() for a in parts[1:]]
        if "eol=lf" not in attrs:
            continue
        if pat in ("*", "*.*") or pat.endswith(_UNIX_SHELL_EXTS):
            return True
    return False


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
    if not _gitattributes_covers_shell_lf(txt):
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
