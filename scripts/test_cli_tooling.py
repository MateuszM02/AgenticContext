#!/usr/bin/env python3
"""Tests for agentic-context coverage/log CLIs, run_tests --files/--failures-only, repo_metrics flags, and tool-first notes."""
from __future__ import annotations

import argparse
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
if str(REPO / "hooks") not in sys.path:
    sys.path.insert(0, str(REPO / "hooks"))

import session_start  # noqa: E402
from agentic import cli_coverage, cli_log  # noqa: E402
from scripts import run_tests  # noqa: E402


def _cap(fn, *args, **kwargs) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with mock.patch("sys.stdout", out), mock.patch("sys.stderr", err):
        rc = fn(*args, **kwargs)
    return rc, out.getvalue(), err.getvalue()


def test_coverage_cli() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        src = root / "sample.py"
        src.write_text("def foo(x):\n    if x:\n        a = 1\n        b = 2\n        c = 3\n        d = 4\n    return 0\n", encoding="utf-8")
        cj = root / "coverage.json"
        cj.write_text(json.dumps({
            "totals": {"covered_lines": 2, "num_statements": 7, "missing_lines": 5, "percent_covered": 28.6},
            "files": {
                "sample.py": {
                    "summary": {"missing_lines": 5, "num_statements": 7, "num_partial_branches": 1, "percent_covered": 28.6},
                    "missing_lines": [3, 4, 5, 6],
                },
                "small.py": {
                    "summary": {"missing_lines": 1, "num_statements": 5, "num_partial_branches": 0, "percent_covered": 80.0},
                    "missing_lines": [2],
                },
            },
        }), encoding="utf-8")
        ns = argparse.Namespace(json_in=str(cj), run=False, cmd=None, venv=None, report=None, json_out=None, min_miss=2, top=10, by_fn=True, json=True)
        rc, out, _ = _cap(cli_coverage.cmd_coverage, ns, repo=root)
        assert rc == 0
        parsed = json.loads(out)
        assert parsed["files_matched"] == 1 and parsed["files"][0]["file"] == "sample.py"
        assert parsed["blocks"][0]["function"] == "foo" and parsed["blocks"][0]["count"] == 4

        ns_txt = argparse.Namespace(**{**vars(ns), "json": False})
        rc_t, out_t, _ = _cap(cli_coverage.cmd_coverage, ns_txt, repo=root)
        assert rc_t == 0 and "Coverage: 28.6%" in out_t and "Largest missed blocks" in out_t

        ns_miss = argparse.Namespace(**{**vars(ns), "json_in": str(root / "nope.json")})
        assert _cap(cli_coverage.cmd_coverage, ns_miss, repo=root)[0] == 2

        with mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 1, "", "no cov")):
            rc_r, _ = cli_coverage.run_coverage_collection(root, "python -V", cov_python=sys.executable)
            assert rc_r == 2


def test_log_cli() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        txt_log = root / "task.log"
        txt_log.write_text("==> [a:one]\nhello\nFAIL boom\n<== [a:one] FAIL\nother\n", encoding="utf-8")
        rc, out, _ = _cap(cli_log.cmd_log, argparse.Namespace(log_action="search", file=str(txt_log), pattern="FAIL", ignore_case=False, context=1, limit=5, max_chars=200, json=False))
        assert rc == 0 and "L3: FAIL boom" in out and "L2: hello" in out
        rc, out, _ = _cap(cli_log.cmd_log, argparse.Namespace(log_action="section", file=str(txt_log), start="==> [a:one]", end=None, max_lines=50))
        assert rc == 0 and "FAIL boom" in out and "other" not in out
        rc, _, _ = _cap(cli_log.cmd_log, argparse.Namespace(log_action="section", file=str(txt_log), start="MISSING", end=None, max_lines=50))
        assert rc == 1

        jl = root / "transcript.jsonl"
        jl.write_text(
            json.dumps({"step_index": 1, "type": "USER", "content": "hi"}) + "\n"
            + json.dumps({"step_index": 2, "type": "PLAN", "content": "needle value"}) + "\n",
            encoding="utf-8",
        )
        rc, out, _ = _cap(cli_log.cmd_log, argparse.Namespace(log_action="search", file=str(jl), pattern="needle", ignore_case=False, context=0, limit=5, max_chars=200, json=True))
        assert rc == 0 and json.loads(out)["hits"][0]["line"] == 2
        rc, out, _ = _cap(cli_log.cmd_log, argparse.Namespace(log_action="line", file=str(jl), line_no=2, field="content", max_chars=0))
        assert rc == 0 and out.strip() == "needle value"
        assert _cap(cli_log.cmd_log, argparse.Namespace(log_action="search", file=str(root / "no.log"), pattern="x", ignore_case=False, context=0, limit=5, max_chars=200, json=False))[0] == 2


def test_run_tests_and_repo_metrics_flags() -> None:
    r_plan = subprocess.run(
        [sys.executable, "-I", str(REPO / "scripts" / "run_tests.py"), "--plan", "--files", "README.md"],
        capture_output=True, text=True, check=False,
    )
    assert r_plan.returncode == 0 and json.loads(r_plan.stdout)["buckets"] == ["docs"]
    buf = io.StringIO()
    with mock.patch("sys.stdout", buf):
        assert run_tests._run([sys.executable, "-c", "print('noisy')"], "ok-chk", failures_only=True) is True
        assert run_tests._run([sys.executable, "-c", "import sys; print('err-detail'); sys.exit(1)"], "bad-chk", failures_only=True) is False
    text = buf.getvalue()
    assert "[PASS] ok-chk" in text and "noisy" not in text and "err-detail" in text

    rm_path = REPO / ".rulesync" / "skills" / "upgrade-loop" / "scripts" / "repo_metrics.py"
    spec = importlib.util.spec_from_file_location("_ac_rm_cli_tool", rm_path)
    assert spec and spec.loader
    rm = importlib.util.module_from_spec(spec)
    sys.modules["_ac_rm_cli_tool"] = rm
    spec.loader.exec_module(rm)
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "a.py"
        p.write_text("def low():\n    return 1\ndef high(x):\n    if x:\n        if x > 1:\n            return 2\n    return 0\n", encoding="utf-8")
        res = rm.collect_metrics(Path(td), top=1, min_cc=2)
        assert len(res["top_complex"]) == 1 and res["top_complex"][0]["fn"] == "a.py:high"


def test_session_start_note_and_completions() -> None:
    with tempfile.TemporaryDirectory() as td:
        home = Path(td)
        (home / ".local" / "bin").mkdir(parents=True)
        (home / ".local" / "bin" / "rg").write_text("#!/bin/sh\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {"HOME": str(home), "USERPROFILE": str(home), "AGENTIC_DISABLE_TOOLS_HINT": "0"}):
            blk = session_start.optional_tools_block(False)
        assert "prefer available tools/CLIs" in blk and "`rg`" in blk and len(blk.splitlines()) == 1
        with mock.patch.dict(os.environ, {"HOME": str(home), "USERPROFILE": str(home), "AGENTIC_DISABLE_TOOLS_HINT": "1"}):
            assert session_start.optional_tools_block(False) == ""

    for rel in ("completions/agentic-context.bash", "completions/_agentic-context", "completions/agentic-context-completer.ps1"):
        txt = (REPO / rel).read_text(encoding="utf-8")
        for tok in ("coverage", "log", "--by-fn", "section"):
            assert tok in txt, (rel, tok)


def main() -> int:
    for fn in (test_coverage_cli, test_log_cli, test_run_tests_and_repo_metrics_flags, test_session_start_note_and_completions):
        fn()
        print(f"ok {fn.__name__}")
    print("\nCLI tooling tests passed (4 suites).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
