#!/usr/bin/env python3
"""Atomic live-hook validator and swapper: AST + py_compile + isolated import before os.replace."""
from __future__ import annotations

import argparse
import ast
import os
import py_compile
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agentic.guard.paths import is_protected_path  # noqa: E402


def safe_replace_hook(
    target: Path,
    candidate_src: bytes,
    *,
    syntax_only: bool = False,
) -> tuple[bool, str]:
    """Validates `candidate_src` in a sibling temp file and atomically replaces `target` on pass."""
    resolved = target.resolve()
    if is_protected_path(resolved.as_posix(), str(target)):
        return False, f"refusing protected path without AGENTIC_ALLOW_SELF_EDIT=1: {target}"
    try:
        text = candidate_src.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        return False, f"invalid UTF-8 source: {exc}"
    try:
        ast.parse(text, filename=str(target), feature_version=(3, 9))
    except SyntaxError as exc:
        return False, f"Python 3.9 syntax error (line {exc.lineno}: {exc.msg})"

    resolved.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{resolved.name}.", suffix=".tmp.py", dir=str(resolved.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(candidate_src)
        try:
            with tempfile.TemporaryDirectory(prefix="ac-pyc-") as pyc_dir:
                py_compile.compile(str(tmp_path), cfile=str(Path(pyc_dir) / "out.pyc"), doraise=True)
        except py_compile.PyCompileError as exc:
            return False, f"py_compile failed: {exc}"
        if not syntax_only:
            probe = (
                "import importlib.util, sys; "
                f"s=importlib.util.spec_from_file_location('_probe', {str(tmp_path)!r}); "
                "m=importlib.util.module_from_spec(s); s.loader.exec_module(m)"
            )
            try:
                res = subprocess.run([sys.executable, "-I", "-B", "-c", probe], capture_output=True, text=True, timeout=15)
            except subprocess.TimeoutExpired:
                return False, "isolated import probe timed out after 15s"
            if res.returncode != 0:
                return False, f"isolated import failed: {(res.stderr or res.stdout).strip()[-300:]}"
        os.replace(str(tmp_path), str(resolved))
        return True, f"atomically updated {resolved}"
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("target", type=Path, help="live hook .py file to replace")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--from", dest="src_file", type=Path, help="staged candidate .py file")
    src.add_argument("--stdin", action="store_true", help="read candidate source from stdin")
    ap.add_argument("--syntax-only", action="store_true", help="skip isolated import probe")
    args = ap.parse_args(argv)
    data = sys.stdin.buffer.read() if args.stdin else args.src_file.read_bytes()
    ok, msg = safe_replace_hook(args.target, data, syntax_only=args.syntax_only)
    print(msg, file=(sys.stdout if ok else sys.stderr))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
