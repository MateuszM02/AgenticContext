"""Wave 1 coverage tests for hooks, adapters, linters, lifecycle, and dispatch guards."""
from __future__ import annotations

import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

from _test_guard_hooks import HERE, git, init_repo

if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
REPO = HERE.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"w1_{name}", HERE / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_hook_adapter_edges() -> None:
    ha = _load("hook_adapter")
    assert ha._parse_args_obj("not-json") == {"command": "not-json"}
    assert ha._parse_args_obj("[1,2]") == {}
    assert ha._canonical_tool_name("custom_exec_tool") == "Bash"
    assert ha._canonical_tool_name("custom_patch_tool") == "Edit"
    assert ha._canonical_tool_name("custom_create_tool") == "Write"
    assert ha._canonical_tool_name("custom_view_tool") == "Read"
    assert ha._canonical_tool_name("mystery") == "mystery"

    ti_w = ha._normalize_tool_input("Write", {"Path": "a.py", "Content": "x"}, {})
    assert ti_w["file_path"] == "a.py" and ti_w["content"] == "x"
    ti_e = ha._normalize_tool_input("Edit", {"file": "b.py", "Replacement": "y"}, {})
    assert ti_e["file_path"] == "b.py" and ti_e["new_string"] == "y"
    assert ha._infer_cursor_tool({"file_path": "a.py", "old_string": "x"}, {}) == "Edit"
    assert ha._infer_cursor_tool({"file_path": "a.py", "content": "x"}, {}) == "Write"

    assert json.loads(ha._translate_pre_output("copilot", "{bad"))["permissionDecision"] == "allow"
    assert json.loads(ha._translate_pre_output("cursor", json.dumps({"decision": "ask", "reason": "check"})))["user_message"] == "check"
    assert json.loads(ha._translate_pre_output("codex", json.dumps({"decision": "ask", "reason": "why"})))["hookSpecificOutput"]["permissionDecision"] == "ask"
    assert ha.translate_output("copilot", "start", "") == "{}"
    assert ha.translate_output("codex", "start", "hello") == "hello"
    assert ha.translate_output("cursor", "stop", "{bad") == "{}"
    assert ha.translate_output("cursor", "stop", "[1]") == "{}"
    assert json.loads(ha.translate_output("cursor", "stop", json.dumps({"decision": "block", "reason": "fix"}))) == {"followup_message": "fix"}
    assert ha.translate_output("codex", "post", "ignored") == "{}"

    assert ha._default_extra_args("session_start.py", "codex", []) == ["--format", "claude", "--target", "codex"]
    assert ha._default_extra_args("session_end.py", "codex", []) == ["--format", "claude", "--event", "stop"]
    assert ha._default_extra_args("verify_stop.py", "codex", []) == ["--format", "claude"]

    buf = io.StringIO()
    with mock.patch("sys.stdout", buf):
        assert ha._fast_inprocess_dispatch("session_start.py", "start", "copilot", {"agentId": "sub"}, {}) is True
    assert buf.getvalue().strip() == "{}"
    assert ha._fast_inprocess_dispatch("verify_stop.py", "stop", "codex", {}, {}) is False


def test_commit_linters_and_guard_edges() -> None:
    cl = _load("_commit_linters")
    cg = _load("commit_guard")
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        assert cl._split_shell_segments if hasattr(cl, "_split_shell_segments") else True
        assert cg._split_shell_segments("echo 'a && b'; git status || echo 'c|d'") == [
            "echo 'a && b'", " git status ", " echo 'c|d'"
        ]
        assert cg._split_shell_segments('echo "a\\"b" && echo c') == ['echo "a\\"b" ', " echo c"]

        def fake_ps_fail(cmd, **_kw):
            return subprocess.CompletedProcess(cmd, 1, stdout="ParseException", stderr="")

        def fake_ps_ok(cmd, **_kw):
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        with mock.patch.object(cl.subprocess, "run", side_effect=fake_ps_fail):
            err = cl._lint_ps1_script("a.ps1", b"$a = ", "pwsh")
            assert err and "PowerShell syntax error" in err
        with mock.patch.object(cl.subprocess, "run", side_effect=fake_ps_ok):
            assert cl._lint_ps1_script("a.ps1", b"$a = 1", "pwsh") is None

        repo = init_repo(tmp / "wf")
        wf_rel = ".github/workflows/ci.yml"
        wf_p = repo / wf_rel
        wf_p.parent.mkdir(parents=True)
        wf_p.write_text("jobs:\n  t:\n    steps:\n      - run: |\n          echo ${{ github.event.issue.title }}\n", encoding="utf-8")
        assert cl._check_workflow_injection(repo, [wf_rel], set(), {wf_rel}) is not None
        wf_p.write_text("jobs:\n  t:\n    steps:\n      - run: |\n          echo ${{ github.event.issue.title }} # workflow-lint-ok\n", encoding="utf-8")
        assert cl._check_workflow_injection(repo, [wf_rel], set(), {wf_rel}) is None

        # _check_staged_privacy skips ignored untracked files, binary NUL files, and allowlisted repos
        (repo / ".gitignore").write_text("ignored.txt\n", encoding="utf-8")
        (repo / "ignored.txt").write_text("a@gmail.com\n", encoding="utf-8")
        (repo / "bin.dat").write_bytes(b"\x00\x01a@gmail.com")
        lg = tmp / "lg.json"
        lg.write_text(json.dumps({"private_allowlist_repos": ["allowed"]}), encoding="utf-8")
        with mock.patch.dict(os.environ, {"AGENTIC_LOCAL_GUARDS_FILE": str(lg)}):
            assert cl._check_staged_privacy(repo, set(), {"ignored.txt", "bin.dat"}) is None
            allowed = init_repo(tmp / "allowed")
            assert cl._check_staged_privacy(allowed, set(), {"x.txt"}) is None

        # _check_cross_os_staged skips non-COS006/007 rules in test_* files
        (repo / "test_sample.py").write_text("import shlex\nshlex.split('a b')\n", encoding="utf-8")
        assert cl._check_cross_os_staged(repo, {"test_sample.py"}, {"test_sample.py"}) is None
        (repo / "test_rm.py").write_text("import os\nos.environ.get('X')\n", encoding="utf-8")
        assert cl._check_cross_os_staged(repo, {"test_rm.py"}, {"test_rm.py"}) is None
        # _check_skill_and_py39_hygiene rejects unterminated frontmatter & mismatched quotes
        bad_fm = repo / ".rulesync" / "skills" / "demo" / "SKILL.md"
        bad_fm.parent.mkdir(parents=True)
        bad_fm.write_text("---\nname: demo\ndescription: \"Foo: bar'\n---\n", encoding="utf-8")
        rel_fm = bad_fm.relative_to(repo).as_posix()
        assert cl._check_skill_and_py39_hygiene(repo, {rel_fm}, {rel_fm}) is not None
        assert cl._check_frontmatter_hygiene(rel_fm, "no header") is not None
        assert cl._check_frontmatter_hygiene(rel_fm, "---\nname: x\n") is not None


def test_drift_notify_and_session_end() -> None:
    dn = _load("drift_notify")
    se = _load("session_end")
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        state = tmp / "dn.json"
        env = {"AGENTIC_DRIFT_STATE_FILE": str(state), "AGENTIC_DRIFT_TTL_S": "300", "AGENTIC_DRIFT_ALLOW_TEMP": "1"}
        with mock.patch.dict(os.environ, env):
            assert dn._max_mtime(tmp / "missing") == 0.0
            root = tmp / "ws"
            (root / ".rulesync").mkdir(parents=True)
            (root / "hooks").mkdir()
            (root / "hooks" / "h.py").write_text("x = 1\n", encoding="utf-8")
            (root / "a.conflict1").write_text("1", encoding="utf-8")
            (root / "b.conflict2").write_text("2", encoding="utf-8")
            (root / "c.conflict3").write_text("3", encoding="utf-8")
            (root / "d.conflict4").write_text("4", encoding="utf-8")
            fake_home = tmp / "home"
            manifest = fake_home / ".local" / "state" / "agentic-context" / "install-manifest.json"
            manifest.parent.mkdir(parents=True)
            manifest.write_text("{}", encoding="utf-8")
            old = time.time() - 60
            os.utime(manifest, (old, old))
            with mock.patch.dict(os.environ, {"HOME": str(fake_home), "USERPROFILE": str(fake_home)}):
                findings = dn.collect_findings(root)
            assert any("sync conflict" in f and "(+1 more)" in f for f in findings)
            assert any("install.py" in f for f in findings)

            buf = io.StringIO()
            with mock.patch("sys.stdin", mock.MagicMock(buffer=io.BytesIO(json.dumps({"cwd": str(root), "conversationId": "c1"}).encode()))), \
                 mock.patch("sys.stdout", buf), \
                 mock.patch.dict(os.environ, {"HOME": str(fake_home), "USERPROFILE": str(fake_home)}):
                dn.main()
            out = json.loads(buf.getvalue())
            assert "injectSteps" in out
            # Repeat call deduplicated
            buf2 = io.StringIO()
            with mock.patch("sys.stdin", mock.MagicMock(buffer=io.BytesIO(json.dumps({"cwd": str(root), "conversationId": "c1"}).encode()))), \
                 mock.patch("sys.stdout", buf2), \
                 mock.patch.dict(os.environ, {"HOME": str(fake_home), "USERPROFILE": str(fake_home)}):
                dn.main()
            assert json.loads(buf2.getvalue()) == {}

        # session_end: tail chunk reading, merge-busy skip, dirty commit, evaluate
        tr = tmp / "tr.jsonl"
        lines = [json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "x" * 200}]}}) for _ in range(15)]
        lines.insert(4, json.dumps({"type": "user", "message": {"content": [{"type": "text", "text": "do work"}]}}))
        lines.append(json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Write", "input": {"file_path": "a.py"}}]}}))
        tr.write_text("\n".join(lines) + "\n{bad json\n", encoding="utf-8")
        tail = se._read_tail_lines(tr, chunk_bytes=256, max_total_bytes=4096, is_agy=False)
        assert any(e.get("type") == "user" for e in tail)
        assert se._extract_user_text({"message": {"content": [{"type": "text", "text": "hi"}]}}) == "hi"
        assert se._chunk_has_turn_boundary(b"no newline here", drop_first_line=True, is_agy=False) is False

        store = init_repo(tmp / "mem_store")
        (store / "entry.md").write_text("note\n", encoding="utf-8")
        git(store, "add", "entry.md")
        git(store, "commit", "-q", "-m", "init")
        (store / "dirty.md").write_text("new\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {"APPFORGE_MEMORY_DIR": str(store)}):
            with mock.patch.object(se, "sync_store"), mock.patch.object(se, "flush_recall_hits"):
                se.sync_and_commit_store()
        assert subprocess.run(["git", "-C", str(store), "status", "--porcelain"], capture_output=True, text=True, check=True).stdout.strip() == ""
        (store / ".git" / "MERGE_HEAD").write_text("deadbeef\n", encoding="utf-8")
        (store / "busy.md").write_text("skip\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {"APPFORGE_MEMORY_DIR": str(store)}):
            with mock.patch.object(se, "sync_store"), mock.patch.object(se, "flush_recall_hits"):
                se.sync_and_commit_store()
        assert "busy.md" in subprocess.run(["git", "-C", str(store), "status", "--porcelain"], capture_output=True, text=True, check=True).stdout


def test_memory_recall_and_dispatch_guards() -> None:
    mr = _load("memory_recall")
    dg = _load("_dispatch_guards")
    dp = _load("dispatch")
    sg = _load("_scope_guard")
    ss = _load("session_start")
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        # memory_recall transcript & error extraction
        tr = tmp / "agy.jsonl"
        tr.write_text(
            "\n".join([
                json.dumps({"type": "USER_INPUT", "text": "go"}),
                "{bad json",
                json.dumps({"type": "TOOL_RESPONSE", "error": "ModuleNotFoundError: foo"}),
            ]) + "\n",
            encoding="utf-8",
        )
        assert "ModuleNotFoundError" in mr._extract_latest_transcript_error(str(tr))
        assert mr._extract_latest_transcript_error(str(tmp / "missing.jsonl")) == ""
        err_txt = mr._extract_error_text({"stderr": "boom", "tool_response": {"output": "trace"}, "toolArgs": json.dumps({"command": "pytest"})})
        assert "boom" in err_txt and "trace" in err_txt and "pytest" in err_txt
        dedup_p = tmp / "dedup.json"
        dedup_p.write_text("{corrupt", encoding="utf-8")
        with mock.patch.dict(os.environ, {"AGENTIC_RECALL_DEDUP_FILE": str(dedup_p)}):
            _, data = mr._load_dedup()
            assert data == {}
            mr._save_dedup(dedup_p, {f"c{i}": {} for i in range(155)}, "last", {"ids": []})
            assert len(json.loads(dedup_p.read_text(encoding="utf-8"))) == mr._MAX_CONVS

        # _dispatch_guards: frontmatter mismatched quotes fix, IBAN/PESEL/IP/user lint, repo lint
        assert dg._check_skill_frontmatter("/x/skill.md", "skill.md", "---\nname: x\ndescription: \"Foo: bar'\n---\n") is not None
        assert dg._check_skill_frontmatter("/x/skill.md", "skill.md", "---\nname: x\ndescription: >+\n  Foo: bar\n---\n") is None
        assert dg._valid_iban("DE89 3704 0044 0532 0130 00") is True
        assert dg._valid_iban("DE00 0000 0000") is False
        assert dg._valid_pesel("00000000000") is False
        assert dg._valid_private_ip("192.168.1.5") is True and dg._valid_private_ip("127.0.0.1") is False

        # dispatch: _check_quota_guard_pretool ask & notify dedup + evaluate_stop formatting
        dedup2 = tmp / "d2.json"
        env2 = {"AGENTIC_RECALL_DEDUP_FILE": str(dedup2), "AGENTIC_USAGE_CACHE_FILE": str(tmp / "uc.json")}
        fake_ask = {"triggered": True, "mode": "ask", "message": "low", "min_tripped_pct": 5.0}
        fake_notify = {"triggered": True, "mode": "notify", "message": "low", "min_tripped_pct": 5.0}
        with mock.patch.dict(os.environ, env2), mock.patch("agentic.usage.evaluate_quota_guard", return_value=fake_ask):
            q_ask, q_ctx = dp._check_quota_guard_pretool("claude", {"session_id": "s1"}, "Write", str(tmp))
            assert q_ask and "low" in q_ask and q_ctx == ""
        with mock.patch.dict(os.environ, env2), mock.patch("agentic.usage.evaluate_quota_guard", return_value=fake_notify):
            _, ctx1 = dp._check_quota_guard_pretool("claude", {"session_id": "s2"}, "Write", str(tmp))
            _, ctx2 = dp._check_quota_guard_pretool("claude", {"session_id": "s2"}, "Write", str(tmp))
            assert ctx1 == "low" and ctx2 == ""
        assert json.loads(dp._format_stop_decision("cursor", {"decision": "block", "reason": "r"})) == {"followup_message": "r"}

        # _scope_guard & session_start edges
        real_dir = tmp / "real"
        real_dir.mkdir()
        link = tmp / "lnk"
        try:
            link.symlink_to(real_dir)
            assert sg._resolve_stepwise(link / ".." / "other") == tmp.resolve() / "other"
        except (OSError, NotImplementedError):
            pass
        assert sg._resolve_abs_pattern(f"{tmp.as_posix()}/*.py").endswith("/*.py")
        assert ss._parse_index_line("not an entry", "global") is None
        assert ss._parse_index_line("- [fact] no pipes", "global") is None
        assert ss._parse_index_line("- [fact] t | id | badfloat | a.md", "global") is None
        ho = tmp / "HANDOFF.md"
        ho.write_text("API_KEY=" + "ghp_" + "a1B2" * 9 + "\n", encoding="utf-8")
        assert "omitted" in ss.read_handoff(str(tmp))
