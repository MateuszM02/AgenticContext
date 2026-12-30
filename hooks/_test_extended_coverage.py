"""Extended offline coverage for commit_guard, precompact, drift_notify, hook_adapter, session_end, and memory_commit."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest.mock
from pathlib import Path

from _test_guard_hooks import HERE, git, init_repo, run_hook


def _load_hook(name: str):
    spec = importlib.util.spec_from_file_location(f"ext_{name}", HERE / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_extended_coverage_wave3() -> None:
    cg = _load_hook("commit_guard")
    pc = _load_hook("precompact")
    dn = _load_hook("drift_notify")
    ha = _load_hook("hook_adapter")
    mc = _load_hook("memory_commit")
    se = _load_hook("session_end")

    # 1. commit_guard: quote-aware split ignores && inside -m "..."
    segs = cg._split_shell_segments('git commit -m "fix a && b; c || d" && echo ok')
    assert len(segs) == 2 and 'fix a && b; c || d' in segs[0] and segs[1].strip() == "echo ok", segs

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        # 2. commit_guard: raw github.event interpolation in staged workflow denied without actionlint;
        #    staged test file with patch("os.name", "nt") triggers COS006 ask.
        repo = init_repo(tmp / "cg_repo")
        wf = repo / ".github" / "workflows" / "bad.yml"
        wf.parent.mkdir(parents=True)
        wf.write_text(
            "name: Bad\non: issues\njobs:\n  j:\n    runs-on: ubuntu-latest\n    steps:\n"
            "      - run: |\n"
            "          echo ${{ github.event.issue.title }}\n",
            encoding="utf-8",
        )
        git(repo, "add", ".github/workflows/bad.yml")
        with unittest.mock.patch.object(cg.shutil, "which", return_value=None):
            err_wf = cg._check_extra_lint(repo, {".github/workflows/bad.yml"})
        assert err_wf and "github.event" in err_wf, err_wf

        tfile = repo / "test_bad_mock.py"
        tfile.write_text('from unittest.mock import patch\npatch("os.name", "nt")\n', encoding="utf-8")
        git(repo, "add", "test_bad_mock.py")
        cos_hit = cg._check_cross_os_staged(repo, {"test_bad_mock.py"}, set())
        assert cos_hit and "COS006" in cos_hit, cos_hit

        # 3. precompact: "latest" must NOT match "test"; Antigravity workspacePaths resolves cwd
        proj = tmp / "pc_proj"
        proj.mkdir()
        (proj / "AGENTS.md").write_text("Verify with `curl latest release` please.\n", encoding="utf-8")
        assert pc.detect_verify_hint(str(proj)) == "", pc.detect_verify_hint(str(proj))
        (proj / "AGENTS.md").write_text("Verify with `pytest -q` please.\n", encoding="utf-8")
        assert pc.detect_verify_hint(str(proj)) == "pytest -q"
        r_pc = subprocess.run(
            [sys.executable, "-I", str(HERE / "precompact.py")],
            input=json.dumps({"workspacePaths": [str(proj)]}),
            capture_output=True,
            text=True,
            check=True,
        )
        assert "Verify command: `pytest -q`" in r_pc.stdout, r_pc.stdout

        # 4. drift_notify: _within_ttl hit vs expired + AGENTIC_DISABLE_DRIFT_NOTIFY=1
        dn_state = tmp / "dn-state.json"
        env_dn = {"AGENTIC_DRIFT_STATE_FILE": str(dn_state), "AGENTIC_DRIFT_TTL_S": "300"}
        with unittest.mock.patch.dict(os.environ, env_dn, clear=False):
            os.environ.pop("AGENTIC_DRIFT_ALLOW_TEMP", None)
            assert dn._within_ttl("conv-x", proj) is False
            assert dn._within_ttl("conv-x", proj) is True
            os.environ["AGENTIC_DRIFT_TTL_S"] = "1"
            saved = json.loads(dn_state.read_text(encoding="utf-8"))
            for k in list(saved["checked"]):
                saved["checked"][k] = time.time() - 10
            dn_state.write_text(json.dumps(saved), encoding="utf-8")
            assert dn._within_ttl("conv-x", proj) is False
        assert run_hook(
            "drift_notify.py",
            {"hookEventName": "PostInvocation", "conversationId": "c1", "cwd": str(proj)},
            {**env_dn, "AGENTIC_DISABLE_DRIFT_NOTIFY": "1", "AGENTIC_DRIFT_ALLOW_TEMP": "1"},
        ) == {}

        # 5. hook_adapter: Cursor beforereadfile/edits inference, multi-file patch, nonzero exit propagation
        args_r: dict = {}
        assert ha._infer_cursor_tool({"hook_event_name": "beforeReadFile", "file_path": "/a.py"}, args_r) == "Read"
        args_e: dict = {}
        assert ha._infer_cursor_tool({"hook_event_name": "beforeReadFile", "file_path": "/a.py", "edits": [{"new": "x"}]}, args_e) == "Edit"
        ti_patch = {"patch": "*** Update File: a.py\n*** Add File: b.py\n+x\n"}
        ha._extract_patch_file(ti_patch)
        assert ti_patch["file_path"] == "a.py" and ti_patch["_patch_files"] == ["a.py", "b.py"], ti_patch
        import io

        fake_stdin = io.TextIOWrapper(io.BytesIO(b"{}"), encoding="utf-8")
        fake_res = subprocess.CompletedProcess(["py"], 7, stdout=b"", stderr=b"boom\n")
        with (
            unittest.mock.patch.object(ha, "_fast_inprocess_dispatch", return_value=False),
            unittest.mock.patch.object(ha.subprocess, "run", return_value=fake_res),
            unittest.mock.patch.object(sys, "stdin", fake_stdin),
            unittest.mock.patch.object(sys, "argv", ["hook_adapter.py", "--target", "cursor", "--script", "pretool.py", "--event", "pre"]),
        ):
            try:
                ha.main()
                raise AssertionError("expected SystemExit(7)")
            except SystemExit as exc:
                assert exc.code == 7, exc.code

        # 6. memory_commit & session_end skip commit during merge/rebase; memory_commit skips Agy error
        mem = init_repo(tmp / "mem_store")
        (mem / "note.md").write_text("v1\n", encoding="utf-8")
        git(mem, "add", ".")
        git(mem, "commit", "-q", "-m", "init")
        (mem / "note.md").write_text("v2\n", encoding="utf-8")
        git_dir = Path(subprocess.check_output(["git", "-C", str(mem), "rev-parse", "--absolute-git-dir"], text=True).strip())
        for sentinel in ("MERGE_HEAD", "rebase-merge"):
            marker = git_dir / sentinel
            if sentinel == "MERGE_HEAD":
                marker.write_text("0" * 40 + "\n", encoding="utf-8")
            else:
                marker.mkdir()
            with unittest.mock.patch.dict(os.environ, {"APPFORGE_MEMORY_DIR": str(mem)}, clear=False):
                mc.handle_event({"toolCall": {"name": "memory_write", "args": {"title": "skip"}}})
                se.sync_and_commit_store()
            if marker.is_dir():
                marker.rmdir()
            else:
                marker.unlink()
        assert subprocess.check_output(["git", "-C", str(mem), "rev-list", "--count", "HEAD"], text=True).strip() == "1"
        with unittest.mock.patch.dict(os.environ, {"APPFORGE_MEMORY_DIR": str(mem)}, clear=False):
            mc.handle_event({"toolCall": {"name": "memory_write", "args": {"title": "err"}}, "error": "failed"})
        assert subprocess.check_output(["git", "-C", str(mem), "rev-list", "--count", "HEAD"], text=True).strip() == "1"
