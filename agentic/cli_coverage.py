"""CLI handler for `agentic-context coverage`: ranked coverage.json analysis and isolated coverage.py runner."""
from __future__ import annotations

import argparse
import ast
import json
import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

from agentic import REPO

_COVERAGERC_TMPL = """\
[run]
source = ${AC_COV_SRC}
branch = True
parallel = True
data_file = {data_file}
omit =
    */test_*.py
    */_test_*.py
    */verify_*.py
    */node_modules/*
    */.git/*
    /tmp/*
    /private/tmp/*
"""


def _block_tag(snippet: str, fn_name: str) -> str:
    if any(k in snippet for k in ('os.name == "nt"', "msvcrt", "windll", "powershell", "_pick_windows")) or fn_name == "_pick_windows":
        return "WIN"
    if any(k in snippet for k in ("termios", "tty.setraw", "tkinter", "zenity", "kdialog")):
        return "TTY/GUI"
    return ""


def _fn_blocks(repo: Path, rel: str, missing_lines: list[int]) -> list[dict[str, object]]:
    fp = repo / rel
    if not missing_lines or not fp.is_file():
        return []
    src = fp.read_text(encoding="utf-8", errors="replace")
    lines = src.splitlines()
    try:
        tree = ast.parse(src, filename=rel)
    except SyntaxError:
        return []
    spans = sorted(
        (n.lineno, n.end_lineno or n.lineno, n.name)
        for n in ast.walk(tree)
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    )
    ml = sorted(missing_lines)
    groups: list[list[int]] = [[ml[0]]]
    for num in ml[1:]:
        if num <= groups[-1][-1] + 2:
            groups[-1].append(num)
        else:
            groups.append([num])
    out: list[dict[str, object]] = []
    for g in groups:
        if len(g) < 4:
            continue
        start, end = g[0], g[-1]
        hits = [name for s, e, name in spans if s <= start <= e]
        fn_name = hits[-1] if hits else "<module>"
        snippet = "\n".join(lines[max(0, start - 2) : min(len(lines), end)])
        out.append({
            "file": rel,
            "lines": f"{start}-{end}",
            "count": len(g),
            "function": fn_name,
            "tag": _block_tag(snippet, fn_name),
            "first": lines[start - 1].strip()[:90] if 0 < start <= len(lines) else "",
        })
    return out


def analyze_coverage_json(
    json_path: Path,
    *,
    repo: Path = REPO,
    min_miss: int = 1,
    top: int = 30,
    by_fn: bool = False,
) -> dict[str, object]:
    """Ranks files (and optionally AST function blocks) by missed statements from coverage.json."""
    data = json.loads(json_path.read_text(encoding="utf-8"))
    files_out: list[dict[str, object]] = []
    blocks: list[dict[str, object]] = []
    for rel, info in (data.get("files") or {}).items():
        summary = info.get("summary") or {}
        miss = int(summary.get("missing_lines") or 0)
        if miss < min_miss:
            continue
        files_out.append({
            "file": rel,
            "missing_lines": miss,
            "num_statements": int(summary.get("num_statements") or 0),
            "partial_branches": int(summary.get("num_partial_branches") or 0),
            "percent_covered": round(float(summary.get("percent_covered") or 0.0), 1),
        })
        if by_fn:
            blocks.extend(_fn_blocks(repo, rel, list(info.get("missing_lines") or [])))
    files_out.sort(key=lambda r: (-int(r["missing_lines"]), str(r["file"])))
    blocks.sort(key=lambda b: (-int(b["count"]), str(b["file"])))
    limit = max(0, top)
    result: dict[str, object] = {
        "totals": data.get("totals") or {},
        "files_matched": len(files_out),
        "files": files_out[:limit],
    }
    if by_fn:
        result["blocks"] = blocks[:limit]
    return result


def _locate_cov_python(cov_python: str | None) -> str | None:
    if cov_python:
        return cov_python
    cand = Path(tempfile.gettempdir()) / "ac-cov-venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if cand.is_file():
        return str(cand)
    return sys.executable


def run_coverage_collection(
    repo: Path,
    test_cmd: str,
    *,
    cov_python: str | None = None,
    out_report: Path | None = None,
    out_json: Path | None = None,
) -> tuple[int, Path]:
    """Runs `test_cmd` under coverage.py using an isolated temp rcfile and writes coverage.json."""
    py_exe = _locate_cov_python(cov_python)
    if not py_exe:
        print("Error: Python executable not found for coverage", file=sys.stderr)
        return 2, Path()
    chk = subprocess.run([py_exe, "-c", "import coverage"], capture_output=True, text=True, check=False)
    if chk.returncode != 0:
        print(f"Error: coverage.py is not installed in {py_exe}; pass --venv <python> or install coverage", file=sys.stderr)
        return 2, Path()

    with tempfile.TemporaryDirectory(prefix="ac-cov-cli-") as td:
        tdir = Path(td)
        rcfile = tdir / "coveragerc"
        data_file = tdir / ".coverage"
        rcfile.write_text(_COVERAGERC_TMPL.format(data_file=data_file.as_posix()), encoding="utf-8")
        env = {**os.environ, "COVERAGE_PROCESS_START": str(rcfile), "AC_COV_SRC": str(repo.resolve())}
        parts = shlex.split(test_cmd, posix=(os.name != "nt"))
        rc = subprocess.run(parts, cwd=str(repo), env=env, check=False).returncode
        subprocess.run([py_exe, "-m", "coverage", "combine", f"--rcfile={rcfile}"], cwd=str(repo), env=env, check=False)
        json_dest = out_json or (Path(tempfile.gettempdir()) / "ac-cov-latest.json")
        json_dest.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [py_exe, "-m", "coverage", "json", f"--rcfile={rcfile}", "-o", str(json_dest)],
            cwd=str(repo), env=env, check=False,
        )
        if out_report:
            out_report.parent.mkdir(parents=True, exist_ok=True)
            rep = subprocess.run(
                [py_exe, "-m", "coverage", "report", f"--rcfile={rcfile}", "--show-missing"],
                cwd=str(repo), env=env, capture_output=True, text=True, check=False,
            )
            out_report.write_text(rep.stdout, encoding="utf-8")
        return rc, json_dest


def _format_report(report: dict[str, object]) -> str:
    totals = report.get("totals") or {}
    pct = float(totals.get("percent_covered") or 0.0)
    covered = int(totals.get("covered_lines") or 0)
    stmts = int(totals.get("num_statements") or 0)
    miss = int(totals.get("missing_lines") or 0)
    lines = [f"Coverage: {pct:.1f}% ({covered}/{stmts} stmts, {miss} missed)"]
    for row in report.get("files") or []:
        lines.append(
            f"  {row['missing_lines']:4d} miss ({row['percent_covered']:5.1f}% of {row['num_statements']:4d}, "
            f"{row['partial_branches']:3d} pb)  {row['file']}"
        )
    blocks = report.get("blocks")
    if isinstance(blocks, list) and blocks:
        lines.append("\nLargest missed blocks:")
        for b in blocks:
            tag = f"[{b['tag']}]" if b["tag"] else "[   ]"
            lines.append(f"  {b['count']:3d} {tag} {b['file']}:{b['lines']:<9s} {b['function']} | {b['first']}")
    return "\n".join(lines)


def cmd_coverage(args: argparse.Namespace, repo: Path = REPO) -> int:
    """Implements `agentic-context coverage`."""
    json_path: Path | None = Path(args.json_in).expanduser() if args.json_in else None
    run_rc = 0
    if args.run:
        test_cmd = args.cmd or f"{sys.executable} -I scripts/run_tests.py --tier all --all --failures-only"
        run_rc, json_path = run_coverage_collection(
            repo,
            test_cmd,
            cov_python=args.venv,
            out_report=Path(args.report).expanduser() if args.report else None,
            out_json=Path(args.json_out).expanduser() if args.json_out else None,
        )
        if run_rc == 2 and not json_path.is_file():
            return 2
    if json_path is None:
        print("Error: pass --json-in <coverage.json> or --run", file=sys.stderr)
        return 2
    if not json_path.is_file():
        print(f"Error: coverage JSON not found: {json_path}", file=sys.stderr)
        return 2
    report = analyze_coverage_json(
        json_path, repo=repo, min_miss=args.min_miss, top=args.top, by_fn=bool(args.by_fn),
    )
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(_format_report(report))
    return 0 if run_rc == 0 else 1
