#!/usr/bin/env python3
"""Portable stdlib repository metrics & before-vs-after comparator (zero LLM)."""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path

_SKIP_DIRS = {
    ".git", "node_modules", ".venv", "__pycache__", "dist", "build",
    ".pytest_cache", ".ruff_cache", "target", "dependencies", "vendor",
}
_CODE_EXTS = {".py", ".ts", ".tsx", ".js", ".jsx", ".rs", ".go", ".sh", ".ps1"}
_PASSED_RE = re.compile(r"(\d+)\s+passed\b")
_TESTS_COUNT_RE = re.compile(r"(?i)\b(?:ran|tests:?)\s+(\d+)\s+test")
_HIGHER_IS_BETTER = {"tests_passed", "pytest_passed", "passed"}


_BRANCH_TYPES = tuple(
    t for t in (
        ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler,
        ast.With, ast.AsyncWith, ast.IfExp, ast.comprehension,
        getattr(ast, "match_case", None),
    ) if t is not None
)


def _cyclomatic(node: ast.AST) -> int:
    complexity = 1
    stack = list(ast.iter_child_nodes(node))
    while stack:
        child = stack.pop()
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if isinstance(child, _BRANCH_TYPES):
            complexity += 1
        elif isinstance(child, ast.BoolOp):
            complexity += len(child.values) - 1
        stack.extend(ast.iter_child_nodes(child))
    return complexity


def _iter_code_files(scan_root: Path, base_root: Path) -> list[Path]:
    files: list[Path] = []
    for p in sorted(scan_root.rglob("*")):
        if not p.is_file() or p.suffix.lower() not in _CODE_EXTS:
            continue
        try:
            resolved = p.resolve()
            if not resolved.is_relative_to(base_root):
                continue
        except OSError:
            continue
        rel_parts = p.relative_to(base_root).parts
        if any(part in _SKIP_DIRS for part in rel_parts):
            continue
        files.append(p)
    return files


def _git_info(root: Path) -> dict[str, object]:
    if not (root / ".git").exists():
        return {"git_commit": "", "git_branch": "", "git_dirty": None}

    def _run(*args: str) -> str:
        try:
            res = subprocess.run(
                ["git", "-C", str(root), *args],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10,
            )
            return res.stdout.strip() if res.returncode == 0 else ""
        except (OSError, subprocess.TimeoutExpired):
            return ""

    return {
        "git_commit": _run("rev-parse", "--short", "HEAD"),
        "git_branch": _run("rev-parse", "--abbrev-ref", "HEAD"),
        "git_dirty": bool(_run("status", "--porcelain")),
    }


def _find_layout_auditor() -> Path | None:
    here = Path(__file__).resolve()
    candidates = [
        here.parent.parent.parent / "repo-architect" / "scripts" / "audit_layout.py",
        Path.home() / ".gemini" / "config" / "skills" / "repo-architect" / "scripts" / "audit_layout.py",
        Path.home() / ".claude" / "skills" / "repo-architect" / "scripts" / "audit_layout.py",
    ]
    return next((p for p in candidates if p.is_file()), None)


def _run_layout_audit(root: Path) -> dict[str, object]:
    auditor = _find_layout_auditor()
    if auditor is None:
        return {"layout_warns": ["audit_layout_missing"], "layout_fails": []}
    try:
        res = subprocess.run(
            [sys.executable, str(auditor), str(root), "--json"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
        )
        data = json.loads(res.stdout)
        checks = data.get("checks", [])
        return {
            "layout_warns": [c["id"] for c in checks if c.get("status") == "warn"],
            "layout_fails": [c["id"] for c in checks if c.get("status") == "fail"],
        }
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {"layout_warns": ["audit_layout_error"], "layout_fails": []}


def _run_test_cmd(root: Path, cmd: str) -> dict[str, object]:
    import shlex

    t0 = time.perf_counter()
    use_shell = any(op in cmd for op in ("&&", "||", "|", ";", ">", "<", "$(", "`"))
    try:
        res = subprocess.run(
            cmd if use_shell else shlex.split(cmd, posix=(os.name != "nt")),
            shell=use_shell,
            cwd=str(root),
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600,
        )
    except subprocess.TimeoutExpired:
        return {"test_exit": 124, "test_sec": round(time.perf_counter() - t0, 2), "tests_passed": 0}
    out = f"{res.stdout}\n{res.stderr}"
    m_pass = _PASSED_RE.search(out)
    if m_pass:
        passed = int(m_pass.group(1))
    else:
        m_total = _TESTS_COUNT_RE.search(out)
        passed = int(m_total.group(1)) if (m_total and res.returncode == 0) else 0
    return {
        "test_exit": res.returncode,
        "test_sec": round(time.perf_counter() - t0, 2),
        "tests_passed": passed,
    }


def collect_metrics(
    root: Path,
    *,
    src_subdir: str | None = None,
    max_loc: int = 500,
    top: int = 5,
    min_cc: int = 0,
    test_cmd: str | None = None,
    with_layout_audit: bool = False,
) -> dict[str, object]:
    root = root.resolve()
    if not root.is_dir():
        raise ValueError(f"repository directory does not exist: {root}")
    scan_root = (root / src_subdir).resolve() if src_subdir else root
    if not scan_root.is_dir():
        raise ValueError(f"source directory does not exist: {scan_root}")
    if not scan_root.is_relative_to(root):
        raise ValueError(f"source directory must be inside repository root: {scan_root}")
    files = _iter_code_files(scan_root, root)

    total_loc = 0
    py_files = 0
    py_total_loc = 0
    largest_file = ""
    largest_loc = 0
    oversized: list[dict[str, object]] = []
    funcs: list[tuple[int, int, str, str, int, int]] = []
    defs_by_name: dict[str, list[str]] = defaultdict(list)

    for path in files:
        rel = path.relative_to(root).as_posix()
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        loc = len(text.splitlines())
        total_loc += loc
        if loc > largest_loc:
            largest_loc = loc
            largest_file = rel
        if loc > max_loc:
            oversized.append({"path": rel, "loc": loc})
        if path.suffix.lower() != ".py":
            continue
        py_files += 1
        py_total_loc += loc
        try:
            tree = ast.parse(text, rel)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                end = node.end_lineno or node.lineno
                funcs.append((_cyclomatic(node), end - node.lineno + 1, rel, node.name, node.lineno, end))
                if not node.name.startswith("__") and node.name != "main":
                    defs_by_name[node.name].append(rel)

    funcs.sort(reverse=True)
    max_cc, max_cc_fn = (funcs[0][0], f"{funcs[0][2]}:{funcs[0][3]}") if funcs else (0, "")
    top_complex = [
        {"fn": f"{rel}:{name}", "lines": f"{s}-{e}", "cc": cc, "loc": span}
        for cc, span, rel, name, s, e in [f for f in funcs if f[0] >= min_cc][: max(0, top)]
    ]
    duplicate_fns = {
        name: sorted(set(paths))
        for name, paths in sorted(defs_by_name.items())
        if len(set(paths)) > 1
    }

    metrics: dict[str, object] = {
        **_git_info(root),
        "code_files": len(files),
        "total_loc": total_loc,
        "py_files": py_files,
        "py_total_loc": py_total_loc,
        "largest_file_loc": largest_loc,
        "largest_file_name": largest_file,
        "oversized_count": len(oversized),
        "oversized_files": sorted(oversized, key=lambda x: int(x["loc"]), reverse=True),
        "max_cc": max_cc,
        "max_cc_fn": max_cc_fn,
        "top_complex": top_complex,
        "duplicate_fn_count": len(duplicate_fns),
        "duplicate_fn_names": duplicate_fns,
    }
    if with_layout_audit:
        metrics.update(_run_layout_audit(root))
    if test_cmd:
        metrics.update(_run_test_cmd(root, test_cmd))
    return metrics


def _format_num(val: object) -> str:
    if isinstance(val, float):
        return f"{val:.2f}"
    return str(val)


def compare_snapshots(before: dict, after: dict) -> str:
    keys = list(dict.fromkeys([*before.keys(), *after.keys()]))
    rows = ["| Metric | Before | After | Delta |", "| --- | ---: | ---: | ---: |"]
    for key in keys:
        b = before.get(key)
        a = after.get(key)
        if isinstance(b, (dict, list)) or isinstance(a, (dict, list)):
            if isinstance(b, list) and isinstance(a, list) and (key.endswith("_warns") or key.endswith("_fails")):
                rows.append(f"| `{key}` | {len(b)} | {len(a)} | {len(a) - len(b):+d} |")
            continue
        if isinstance(b, bool) or isinstance(a, bool):
            rows.append(f"| `{key}` | {b} | {a} | {'same' if b == a else 'changed'} |")
            continue
        if isinstance(b, (int, float)) and isinstance(a, (int, float)):
            diff = a - b
            pct = f" ({(diff / b) * 100.0:+.1f}%)" if b not in (0, 0.0) else ""
            if isinstance(b, float) or isinstance(a, float):
                delta = f"{diff:+.2f}{pct}"
            else:
                delta = f"{diff:+d}{pct}"
            if diff != 0 and key in _HIGHER_IS_BETTER and diff > 0:
                delta += " (better)"
            rows.append(f"| `{key}` | {_format_num(b)} | {_format_num(a)} | {delta} |")
        else:
            delta = "same" if b == a else "changed"
            rows.append(f"| `{key}` | {b} | {a} | {delta} |")
    return "\n".join(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Portable zero-LLM repo metrics & before/after comparator.")
    parser.add_argument("repo", nargs="?", help="Repository path to inspect")
    parser.add_argument("--src", dest="src_subdir", help="Optional source subdirectory (e.g. src)")
    parser.add_argument("--max-loc", type=int, default=500, help="Oversized file LOC threshold (default: 500)")
    parser.add_argument("--top", type=int, default=5, help="Max entries in top_complex (default: 5)")
    parser.add_argument("--min-cc", type=int, default=0, help="Minimum cyclomatic complexity for top_complex (default: 0)")
    parser.add_argument("--test-cmd", help="Optional offline test command to time and parse")
    parser.add_argument("--with-layout-audit", action="store_true", help="Also run repo-architect audit_layout.py")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    parser.add_argument("--out", help="Write JSON snapshot to this file")
    parser.add_argument("--compare", nargs=2, metavar=("BEFORE_JSON", "AFTER_JSON"), help="Compare two JSON snapshots as Markdown")
    args = parser.parse_args(argv)

    if args.compare:
        before = json.loads(Path(args.compare[0]).read_text(encoding="utf-8"))
        after = json.loads(Path(args.compare[1]).read_text(encoding="utf-8"))
        print(compare_snapshots(before, after))
        return 0

    if not args.repo:
        parser.error("repo path is required unless --compare is used")

    try:
        metrics = collect_metrics(
            Path(args.repo),
            src_subdir=args.src_subdir,
            max_loc=args.max_loc,
            top=args.top,
            min_cc=args.min_cc,
            test_cmd=args.test_cmd,
            with_layout_audit=args.with_layout_audit,
        )
    except ValueError as exc:
        print(f"repo_metrics: error: {exc}", file=sys.stderr)
        return 1
    payload = json.dumps(metrics, indent=2)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(payload + "\n", encoding="utf-8")
    if args.json or not args.out:
        print(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
