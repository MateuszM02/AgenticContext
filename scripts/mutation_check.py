#!/usr/bin/env python3
"""Minimal single-mutation sanity checker: verifies a test fails when a target line is flipped."""
from __future__ import annotations

import argparse
import os
import shlex
import subprocess
import sys
from pathlib import Path


def _split_cmd(raw: str) -> list[str]:
    if os.name != "nt":
        return shlex.split(raw, posix=True)
    return [
        tok[1:-1] if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in ('"', "'") else tok
        for tok in shlex.split(raw, posix=False)
    ]


def run_mutation(target: Path, line_no: int, old: str, new: str, test_cmd: str, cwd: Path | None = None) -> str:
    """Applies one line replacement, runs test_cmd, restores original bytes, returns KILLED or SURVIVED."""
    orig_bytes = target.read_bytes()
    text = orig_bytes.decode("utf-8")
    lines = text.splitlines(keepends=True)
    if not (1 <= line_no <= len(lines)):
        raise ValueError(f"line {line_no} out of range (1..{len(lines)}) for {target}")
    if old not in lines[line_no - 1]:
        raise ValueError(f"target snippet {old!r} not found on line {line_no} of {target}")
    mutated = "".join(
        ln.replace(old, new, 1) if idx == line_no - 1 else ln
        for idx, ln in enumerate(lines)
    )
    try:
        target.write_bytes(mutated.encode("utf-8"))
        rc = subprocess.run(_split_cmd(test_cmd), cwd=str(cwd or target.parent), capture_output=True, text=True, timeout=60).returncode
        return "KILLED" if rc != 0 else "SURVIVED"
    finally:
        target.write_bytes(orig_bytes)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--target", type=Path, required=True)
    ap.add_argument("--line", type=int, required=True)
    ap.add_argument("--replace", required=True, metavar="OLD=NEW")
    ap.add_argument("--test-cmd", required=True)
    ap.add_argument("--cwd", type=Path)
    args = ap.parse_args(argv)
    if "=" not in args.replace:
        ap.error("--replace must be in OLD=NEW format")
    old, new = args.replace.split("=", 1)
    verdict = run_mutation(args.target, args.line, old, new, args.test_cmd, cwd=args.cwd)
    print(f"{verdict}: {args.target}:{args.line} ({old!r} -> {new!r})")
    return 0 if verdict == "KILLED" else 1


if __name__ == "__main__":
    sys.exit(main())
