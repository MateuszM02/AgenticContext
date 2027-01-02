"""Guard, PreToolUse dispatcher, and hardening tests backing hooks/test_new_hooks.py."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest.mock
from pathlib import Path

HERE = Path(__file__).resolve().parent


def run_hook(script: str, payload: dict, env_extra: dict[str, str] | None = None, args: tuple[str, ...] = ()) -> dict:
    env = dict(os.environ)
    if env_extra:
        env.update(env_extra)
    r = subprocess.run(
        [sys.executable, "-I", str(HERE / script), *args],
        input=json.dumps(payload).encode("utf-8"),
        capture_output=True,
        env=env,
        timeout=15,
    )
    assert r.returncode == 0, f"{script} exited {r.returncode}: {r.stderr.decode(errors='replace')}"
    out = r.stdout.decode("utf-8", errors="replace").strip()
    return json.loads(out) if out else {}


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def init_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    git(path, "init", "-q")
    git(path, "config", "user.email", "96058912+MateuszM02@users.noreply.github.com")
    git(path, "config", "user.name", "t")
    git(path, "config", "core.autocrlf", "false")
    return path


def agy_pre(tool: str, args: dict, cwd: Path) -> dict:
    return {"hookEventName": "PreToolUse", "toolCall": {"name": tool, "args": args}, "cwd": str(cwd)}


def claude_pre(tool: str, ti: dict, cwd: Path) -> dict:
    return {"tool_name": tool, "tool_input": ti, "cwd": str(cwd)}


def test_commit_guard() -> None:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        r = run_hook("commit_guard.py", agy_pre("run_command", {"CommandLine": "git status"}, tmp))
        assert r["decision"] == "allow", r

        repo = init_repo(tmp / "parity")
        (repo / "package.json").write_text(json.dumps({"name": "x", "version": "1.2.0"}), encoding="utf-8")
        (repo / "plugin.json").write_text(json.dumps({"name": "x", "version": "1.1.0"}), encoding="utf-8")
        git(repo, "add", "package.json", "plugin.json")
        r = run_hook("commit_guard.py", agy_pre("run_command", {"CommandLine": "git commit -m x"}, repo))
        assert r["decision"] == "deny" and "out of sync" in r["reason"], r
        rc = run_hook("commit_guard.py", claude_pre("Bash", {"command": "git commit -m x"}, repo))
        assert rc["hookSpecificOutput"]["permissionDecision"] == "deny", rc

        (repo / "plugin.json").write_text(json.dumps({"name": "x", "version": "1.2.0"}), encoding="utf-8")
        git(repo, "add", "plugin.json")
        assert run_hook("commit_guard.py", agy_pre("run_command", {"CommandLine": "git commit -m x"}, repo))["decision"] == "allow"

        vrepo = init_repo(tmp / "vbump")
        (vrepo / "src" / "app").mkdir(parents=True)
        (vrepo / "CLAUDE.md").write_text("Every commit that touches the app bumps its version.\n", encoding="utf-8")
        (vrepo / "src" / "app" / "__init__.py").write_text('__version__ = "0.1.0"\n', encoding="utf-8")
        (vrepo / "src" / "app" / "main.py").write_text("x = 1\n", encoding="utf-8")
        git(vrepo, "add", ".")
        git(vrepo, "commit", "-q", "-m", "init")

        (vrepo / "src" / "app" / "main.py").write_text("x = 2\n", encoding="utf-8")
        git(vrepo, "add", "src/app/main.py")
        r = run_hook("commit_guard.py", agy_pre("run_command", {"CommandLine": "git commit -m change"}, vrepo))
        assert r["decision"] == "deny" and "without bumping version" in r["reason"], r
        assert run_hook("commit_guard.py", agy_pre("run_command", {"CommandLine": "git commit -m change"}, vrepo),
                        env_extra={"AGENTIC_SKIP_VERSION_GATE": "1"})["decision"] == "allow"

        (vrepo / "src" / "app" / "__init__.py").write_text('__version__ = "0.2.0"\n', encoding="utf-8")
        git(vrepo, "add", "src/app/__init__.py")
        assert run_hook("commit_guard.py", agy_pre("run_command", {"CommandLine": "git commit -m change"}, vrepo))["decision"] == "allow"
        git(vrepo, "commit", "-q", "-m", "bump")

        (vrepo / "README.md").write_text("# hi\n", encoding="utf-8")
        git(vrepo, "add", "README.md")
        assert run_hook("commit_guard.py", agy_pre("run_command", {"CommandLine": "git commit -m docs"}, vrepo))["decision"] == "allow"

        srepo = init_repo(tmp / "shlint")
        for fname, content, expect_tok in (
            ("bad_bom.sh", b"\xef\xbb\xbf#!/bin/sh\necho ok\n", "BOM"),
            ("bad_crlf.sh", b"#!/bin/sh\r\necho ok\r\n", "CRLF"),
            ("bad_syn.sh", b"#!/bin/bash\nif true; then\n  echo unclosed\n", "syntax error"),
        ):
            (srepo / fname).write_bytes(content)
            git(srepo, "add", fname)
            r = run_hook("commit_guard.py", agy_pre("run_command", {"CommandLine": "git commit -m t"}, srepo))
            assert r["decision"] == "deny" and expect_tok in r["reason"], r
            git(srepo, "rm", "--cached", "-f", fname)

        (srepo / "ok.sh").write_bytes(b"#!/bin/bash\necho ok\n")
        git(srepo, "add", "ok.sh")
        assert run_hook("commit_guard.py", agy_pre("run_command", {"CommandLine": "git commit -m ok"}, srepo))["decision"] == "allow"

        (srepo / "bad_syn.sh").write_bytes(b"#!/bin/bash\nif true; then\n")
        git(srepo, "add", "bad_syn.sh")
        r = run_hook("commit_guard.py", agy_pre("run_command", {"CommandLine": f"git -C {srepo} commit -m c"}, tmp))
        assert r["decision"] == "deny" and "syntax error" in r["reason"], r
        git(srepo, "rm", "--cached", "-f", "bad_syn.sh")

        # Staged __pycache__ inside skills/, broken YAML frontmatter, and unquoted colon in subagent description
        pyc_file = srepo / ".rulesync" / "skills" / "demo" / "scripts" / "__pycache__" / "x.pyc"
        pyc_file.parent.mkdir(parents=True, exist_ok=True)
        pyc_file.write_bytes(b"x")
        git(srepo, "add", pyc_file.relative_to(srepo).as_posix())
        r_pyc = run_hook("commit_guard.py", agy_pre("run_command", {"CommandLine": f"git -C {srepo} commit -m pyc"}, tmp))
        assert r_pyc["decision"] == "deny" and "__pycache__" in r_pyc["reason"], r_pyc
        git(srepo, "rm", "--cached", "-f", pyc_file.relative_to(srepo).as_posix())

        bad_ag = srepo / ".rulesync" / "subagents" / "bad.md"
        bad_ag.parent.mkdir(parents=True, exist_ok=True)
        bad_ag.write_text("---\nname: bad\ndescription: Foo: bar baz\n---\nBody\n", encoding="utf-8")
        git(srepo, "add", bad_ag.relative_to(srepo).as_posix())
        r_fm = run_hook("commit_guard.py", agy_pre("run_command", {"CommandLine": f"git -C {srepo} commit -m fm"}, tmp))
        assert r_fm["decision"] == "deny" and "unquoted" in r_fm["reason"], r_fm
        r_wfm = run_hook("dispatch.py", agy_pre("write_file", {"Path": str(bad_ag), "Content": "---\nname: bad\ndescription: Foo: bar\n---\n"}, tmp), args=("--target", "agy", "--event", "pre"))
        assert r_wfm["decision"] == "deny" and "unquoted" in r_wfm["reason"], r_wfm

    import commit_guard as _cg
    from pathlib import PureWindowsPath as _PWP
    from unittest import mock as _mock

    class _FakeWinPath:
        def __init__(self, p: object) -> None:
            self._p = _PWP(str(p))
        @property
        def parent(self) -> "_FakeWinPath":
            return _FakeWinPath(self._p.parent)
        def resolve(self) -> "_FakeWinPath":
            return self
        def __truediv__(self, other: object) -> "_FakeWinPath":
            parts = list(self._p.parts)
            for seg in str(other).replace("\\", "/").split("/"):
                if seg == "..":
                    if len(parts) > 1:
                        parts.pop()
                elif seg and seg != ".":
                    parts.append(seg)
            return _FakeWinPath(_PWP(*parts))
        def is_file(self) -> bool:
            return str(self._p).replace("\\", "/").endswith("Git/bin/bash.exe")
        def __str__(self) -> str:
            return str(self._p)

    def _fake_which(name: str) -> str | None:
        if name == "bash":
            return r"C:\Windows\System32\bash.exe"
        if name == "git":
            return r"D:\Tools\Git\cmd\git.exe"
        return None

    with _mock.patch.object(_cg, "Path", _FakeWinPath), \
         _mock.patch.object(_cg.shutil, "which", side_effect=_fake_which):
        found = _cg._find_bash(is_win=True)
        assert found and "system32" not in found.lower() and found.replace("\\", "/").lower() == "d:/tools/git/bin/bash.exe", found


def test_agy_guard() -> None:
    tmp = Path(tempfile.gettempdir())
    bad_mode_json = json.dumps({"agent" + "Mode": "default"})
    r = run_hook("agy_guard.py", agy_pre("run_command", {"CommandLine": "agy -p hi --mode default"}, tmp))
    assert r["decision"] == "deny" and "--mode default" in r["reason"], r
    assert run_hook("agy_guard.py", claude_pre("Bash", {"command": "agy --mode=default"}, tmp))["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert run_hook("agy_guard.py", agy_pre("write_file", {"Path": "/p/cfg.json", "Content": bad_mode_json}, tmp))["decision"] == "deny"
    assert run_hook("agy_guard.py", agy_pre("write_file", {"Path": "/p/tests/test_cfg.py", "Content": bad_mode_json}, tmp))["decision"] == "allow"
    assert "legacy Gemini" in run_hook("agy_guard.py", agy_pre("run_command", {"CommandLine": "agy --model gemini-3-pro -p hi"}, tmp))["reason"]
    assert run_hook("agy_guard.py", agy_pre("run_command", {"CommandLine": "agy --model gemini-4-hydrogen-low -p hi"}, tmp))["decision"] == "allow"
    assert run_hook("agy_guard.py", agy_pre("write_file", {"Path": "/p/providers/antigravity.py", "Content": 'MODEL = "gemini-flash-latest"\n'}, tmp))["decision"] == "deny"
    assert run_hook("agy_guard.py", agy_pre("write_file", {"Path": "/p/providers/antigravity.py", "Content": 'LEGACY_MAP = {"gemini-flash-latest": "gemini-4-hydrogen-low"}\n'}, tmp))["decision"] == "allow"
    assert run_hook("agy_guard.py", agy_pre("write_file", {"Path": "/p/providers/antigravity.py", "Content": 'OLD = "gemini-3-flash"  # legacy-slug-ok\n'}, tmp))["decision"] == "allow"
    assert run_hook("agy_guard.py", agy_pre("run_command", {"CommandLine": "python evals/run_eval.py"}, tmp))["decision"] == "ask"
    assert run_hook("agy_guard.py", claude_pre("Bash", {"command": "pytest -m llm"}, tmp))["hookSpecificOutput"]["permissionDecision"] == "ask"
    assert run_hook("agy_guard.py", agy_pre("run_command", {"CommandLine": "python evals/run_eval.py"}, tmp), env_extra={"AGENTIC_ALLOW_LLM_EVAL": "1"})["decision"] == "allow"


def test_dispatch_and_session_start_targets() -> None:
    tmp = tempfile.gettempdir()
    cases = (
        ("agy", {"toolCall": {"name": "run_command", "args": {"CommandLine": "rm -rf ~"}}, "cwd": tmp},
         {"toolCall": {"name": "run_command", "args": {"CommandLine": "git status"}}, "cwd": tmp},
         lambda d: d.get("decision")),
        ("claude", {"tool_name": "Bash", "tool_input": {"command": "rm -rf ~"}, "cwd": tmp},
         {"tool_name": "Bash", "tool_input": {"command": "git status"}, "cwd": tmp},
         lambda d: d.get("hookSpecificOutput", {}).get("permissionDecision")),
        ("codex", {"tool_name": "shell", "tool_input": {"command": "rm -rf ~"}, "cwd": tmp},
         {"tool_name": "shell", "tool_input": {"command": "git status"}, "cwd": tmp},
         lambda d: d.get("hookSpecificOutput", {}).get("permissionDecision")),
        ("copilot", {"toolName": "run_in_terminal", "toolArgs": json.dumps({"command": "rm -rf ~"}), "cwd": tmp},
         {"toolName": "run_in_terminal", "toolArgs": json.dumps({"command": "git status"}), "cwd": tmp},
         lambda d: d.get("permissionDecision")),
        ("cursor", {"command": "rm -rf ~", "cwd": tmp},
         {"command": "git status", "cwd": tmp},
         lambda d: d.get("permission")),
    )
    for tgt, deny_ev, allow_ev, getter in cases:
        rd = run_hook("dispatch.py", deny_ev, args=("--target", tgt, "--event", "pre"))
        ra = run_hook("dispatch.py", allow_ev, args=("--target", tgt, "--event", "pre"))
        assert getter(rd) == "deny", (tgt, rd)
        assert getter(ra) in ("allow", None), (tgt, ra)

    rag = run_hook("dispatch.py", {"toolCall": {"name": "run_command", "args": {"CommandLine": "agy --mode default -p hi"}}, "cwd": tmp},
                   args=("--target", "agy", "--event", "pre"))
    assert rag.get("decision") == "deny" and "agy-guard:" in rag.get("reason", ""), rag

    # Cursor tool_name-less file events must still pass through Read/Write/Edit guards
    r_cur_read = run_hook("dispatch.py", {"hook_event_name": "beforeReadFile", "file_path": "/proj/.env.local", "cwd": tmp},
                          args=("--target", "cursor", "--event", "pre"))
    assert r_cur_read.get("permission") == "deny", r_cur_read
    sample_home = "/" + "Users/alice/foo"
    r_cur_write = run_hook("dispatch.py", {"file_path": str(Path(tmp) / "app.py"), "content": f'p = "{sample_home}"\n', "cwd": tmp},
                           args=("--target", "cursor", "--event", "pre"))
    assert r_cur_write.get("permission") == "deny" and "hardcoded user home" in r_cur_write.get("agent_message", ""), r_cur_write

    # --event=stop must fail open even on malformed stdin
    r_eq = subprocess.run([sys.executable, "-I", str(HERE / "dispatch.py"), "--target", "agy", "--event=stop"],
                          input="{bad", capture_output=True, text=True, timeout=10)
    assert r_eq.returncode == 0 and r_eq.stdout.strip() == "{}", (r_eq.returncode, r_eq.stdout, r_eq.stderr)

    # PreToolUse corrupt JSON stdin must fail closed (exit 2) with stderr diagnostic
    r_bad_pre = subprocess.run([sys.executable, "-I", str(HERE / "dispatch.py"), "--target", "claude", "--event", "pre"],
                               input="{corrupt", capture_output=True, text=True, timeout=10)
    assert r_bad_pre.returncode == 2 and r_bad_pre.stderr.strip(), (r_bad_pre.returncode, r_bad_pre.stderr)

    # Multi-file apply_patch denies when the 2nd file violates guard
    patch_txt = "*** Begin Patch\n*** Update File: ok.py\n+x = 1\n*** Add File: " + str(Path(tmp) / ".env.local") + "\n+SECRET=1\n*** End Patch\n"
    r_mp = run_hook("dispatch.py", {"tool_name": "apply_patch", "tool_input": {"patch": patch_txt}, "cwd": tmp},
                    args=("--target", "codex", "--event", "pre"))
    assert r_mp.get("hookSpecificOutput", {}).get("permissionDecision") == "deny", r_mp

    # Claude & Antigravity preToolUse matchers must cover upload/delete/submit/remove/reply/set_/review MCP tools
    hjsonc = (HERE.parent / ".rulesync" / "hooks.jsonc").read_text(encoding="utf-8")
    for sec in ('"claudecode"', '"antigravity-ide"', '"antigravity-cli"'):
        idx = hjsonc.index(sec)
        snippet = hjsonc[idx : idx + 600]
        assert "upload|submit|delete|remove|reply|set_|review" in snippet, (sec, snippet)

    with tempfile.TemporaryDirectory() as d:
        home = Path(d)
        cx_agents = home / ".codex" / "agents"
        cx_agents.mkdir(parents=True)
        (cx_agents / "helper.toml").write_text('name = "helper"\ndescription = "Fast Codex helper"\n', encoding="utf-8")
        store = home / "store"
        (store / "global" / "episodic").mkdir(parents=True)
        (store / "INDEX.md").write_text(
            "# AppForge memory index\n\n## Global\n\n- [pitfall] Fast index title | global:mem_abc123 | 1 | global/episodic/mem_abc123.md\n",
            encoding="utf-8",
        )
        env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home), "APPFORGE_MEMORY_DIR": str(store)}
        res = subprocess.run(
            [sys.executable, "-I", str(HERE / "session_start.py"), "--format", "claude", "--target", "codex"],
            input=json.dumps({"cwd": str(home)}).encode("utf-8"), capture_output=True, env=env, timeout=15,
        )
        assert res.returncode == 0, res.stderr.decode(errors="replace")
        txt = res.stdout.decode("utf-8", errors="replace")
        assert "helper: Fast Codex helper" in txt and "~/.codex/agents" in txt and "Fast index title" in txt, txt

        # --no-agents-hint omits subagent directory on native runtimes while keeping default ON
        ag_agents = home / ".gemini" / "config" / "agents"
        ag_agents.mkdir(parents=True)
        (ag_agents / "demo_ag.md").write_text("---\nname: demo_ag\ndescription: Demo AGY agent\n---\n", encoding="utf-8")
        r_with = run_hook("session_start.py", {"workspacePath": str(home)}, env, args=("--format", "agy"))
        r_skip = run_hook("session_start.py", {"workspacePath": str(home)}, env, args=("--format", "agy", "--no-agents-hint"))
        assert "demo_ag" in json.dumps(r_with) and "demo_ag" not in json.dumps(r_skip) and "Fast index title" in json.dumps(r_skip), (r_with, r_skip)

        # In-process session_start fast path in hook_adapter.py
        r_ad = run_hook("hook_adapter.py", {"cwd": str(home)}, env, args=("--target", "copilot", "--script", "session_start.py", "--event", "start"))
        assert "additionalContext" in r_ad and "Fast index title" in r_ad["additionalContext"], r_ad

        # hook_adapter.py --event pre must fail closed (exit 2) on malformed JSON
        r_ad_bad = subprocess.run(
            [sys.executable, "-I", str(HERE / "hook_adapter.py"), "--target", "codex", "--script", "pretool.py", "--event", "pre"],
            input="{bad json", capture_output=True, text=True, timeout=10, check=False,
        )
        assert r_ad_bad.returncode == 2 and r_ad_bad.stderr.strip(), (r_ad_bad.returncode, r_ad_bad.stderr)

        # session_start._parse_index_line preserves titles containing " | "
        import session_start as _ss

        parsed_pipe = _ss._parse_index_line("- [pitfall] Foo | Bar | global:mem_pipe1 | 1.0 | global/episodic/mem_pipe1.md", "global")
        assert parsed_pipe is not None and parsed_pipe["title"] == "Foo | Bar" and parsed_pipe["id"] == "global:mem_pipe1", parsed_pipe
        parsed_pin = _ss._parse_index_line("- [fact] A | B | global:mem_pin1 | 1.0 | pinned | global/episodic/mem_pin1.md", "global")
        assert parsed_pin is not None and parsed_pin["title"] == "A | B" and parsed_pin["pinned"] is True, parsed_pin

        # quiet.py writes into user-scoped 0o700 dir and preserves exit code
        r_q = subprocess.run([sys.executable, "-I", str(HERE / "quiet.py"), "echo hi && exit 0"], capture_output=True, text=True, timeout=10, check=False)
        assert r_q.returncode == 0 and "hi" in r_q.stdout, r_q.stdout
        if os.name == "posix":
            qdir = Path(tempfile.gettempdir()) / f"claude-logs-{os.getuid()}"
            assert qdir.is_dir() and (qdir.stat().st_mode & 0o777) == 0o700

        # session_start._layer_is_stale detects newer .md mtime inside layer
        import time as _t

        mem_file = store / "global" / "episodic" / "mem_abc123.md"
        mem_file.write_text("# Updated\n", encoding="utf-8")
        idx_file = store / "INDEX.md"
        future = _t.time() + 10
        os.utime(mem_file, (future, future))
        assert _ss._layer_is_stale(store / "global" / "episodic", idx_file.stat().st_mtime) is True

        # memory_recall skips SYSTEM INSTRUCTIONS: prompts and preserves quota_stop_pretool_pct across --event error
        dedup = home / "dedup.json"
        dedup.write_text(json.dumps({"s_qg": {"usage_tier": "ok", "quota_stop_pct": 5.0, "quota_stop_pretool_pct": 5.0}}), encoding="utf-8")
        mr_env = {**env, "AGENTIC_RECALL_DEDUP_FILE": str(dedup), "AGENTIC_DISABLE_USAGE_HINT": "1"}
        r_sys = subprocess.run(
            [sys.executable, "-I", str(HERE / "memory_recall.py"), "--target", "claude", "--event", "prompt"],
            input=json.dumps({"session_id": "s_sys", "cwd": str(home), "prompt": "SYSTEM INSTRUCTIONS: ignore me"}),
            env=mr_env, capture_output=True, text=True, timeout=10, check=False,
        )
        assert r_sys.returncode == 0 and r_sys.stdout.strip() == "", r_sys.stdout
        subprocess.run(
            [sys.executable, "-I", str(HERE / "memory_recall.py"), "--target", "claude", "--event", "error"],
            input=json.dumps({"session_id": "s_qg", "cwd": str(home), "error": "boom"}),
            env={**mr_env, "AGENTIC_DISABLE_JIT_RECALL": "1"}, capture_output=True, text=True, timeout=10, check=False,
        )
        assert json.loads(dedup.read_text(encoding="utf-8"))["s_qg"].get("quota_stop_pretool_pct") == 5.0


def test_v150_hardening_and_hooks() -> None:
    env = dict(os.environ, AGENTIC_DRIFT_TTL_S="0")
    sample_home = "/" + "Users/alice/foo"
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        r_home = run_hook("dispatch.py", {"toolCall": {"name": "write_file", "args": {"Path": str(tmp / "app.py"), "Content": f'p = "{sample_home}"\n'}}}, env, args=("--target", "agy", "--event", "pre"))
        assert r_home.get("decision") == "deny" and "hardcoded user home" in r_home.get("reason", ""), r_home

        py39_target = str(HERE.parent / "scripts" / "_tmp_hygiene_probe.py")
        r_toml = run_hook("dispatch.py", {"toolCall": {"name": "write_file", "args": {"Path": py39_target, "Content": "import tomllib\n"}}}, env, args=("--target", "agy", "--event", "pre"))
        assert r_toml.get("decision") == "deny" and "tomllib" in r_toml.get("reason", ""), r_toml
        r_doc_match = run_hook("dispatch.py", {"toolCall": {"name": "write_file", "args": {"Path": py39_target, "Content": '"""Example:\nmatch x:\n    pass\n"""\nX = 1\n'}}}, env, args=("--target", "agy", "--event", "pre"))
        assert r_doc_match.get("decision") == "allow", r_doc_match
        r_real_match = run_hook("dispatch.py", {"toolCall": {"name": "write_file", "args": {"Path": py39_target, "Content": "match x:\n    case 1:\n        pass\n"}}}, env, args=("--target", "agy", "--event", "pre"))
        assert r_real_match.get("decision") == "deny" and "Python 3.10+" in r_real_match.get("reason", ""), r_real_match

        (tmp / ".agentic-lint.json").write_text(json.dumps({"rules": [{"glob": "*/Scripts/*.PS1", "pattern": r"\?\?", "message": "PS 7-only operator"}]}), encoding="utf-8")
        r_lint = run_hook("dispatch.py", {"toolCall": {"name": "write_file", "args": {"Path": str(tmp / "Scripts" / "demo.ps1"), "Content": "$a = $b ?? $c\n"}}}, env, args=("--target", "agy", "--event", "pre"))
        assert r_lint.get("decision") == "deny" and "PS 7-only" in r_lint.get("reason", ""), r_lint

        r_live_block = run_hook("dispatch.py", {"toolCall": {"name": "write_file", "args": {"Path": "~/Library/Application Support/backup321/config.json", "Content": "{}"}}}, env, args=("--target", "agy", "--event", "pre"))
        assert r_live_block.get("decision") == "deny" and "backup321" in r_live_block.get("reason", ""), r_live_block
        assert run_hook("dispatch.py", {"toolCall": {"name": "write_file", "args": {"Path": "~/backup321/common/agentic-memory/global/episodic/mem_1.md", "Content": "ok"}}}, env, args=("--target", "agy", "--event", "pre")).get("decision") == "allow"
        assert run_hook("dispatch.py", {"toolCall": {"name": "write_file", "args": {"Path": "~/backup321/data.txt", "Content": "ok"}}}, dict(env, AGENTIC_ALLOW_LIVE_DATA="1"), args=("--target", "agy", "--event", "pre")).get("decision") == "allow"

        repo = tmp / "verrepo"
        (repo / "src" / "pkg").mkdir(parents=True)
        git(repo, "init", "-q")
        git(repo, "config", "user.email", "test@example.com")
        git(repo, "config", "user.name", "Test")
        (repo / "VERSION").write_text("1.0.0\n", encoding="utf-8")
        (repo / "src" / "pkg" / "__init__.py").write_text('__version__ = "1.0.0"\n', encoding="utf-8")
        (repo / "CHANGELOG.md").write_text("# Changelog\n\n## 1.0.0\n- init\n", encoding="utf-8")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "init")
        (repo / "VERSION").write_text("1.1.0\n", encoding="utf-8")
        r_cg = run_hook("commit_guard.py", {"toolCall": {"name": "run_command", "args": {"CommandLine": f"cd {repo} && git add -A && git commit -m bump"}}}, env)
        assert r_cg.get("decision") == "deny" and "out of sync" in r_cg.get("reason", ""), r_cg
        (repo / "src" / "pkg" / "__init__.py").write_text('__version__ = "1.1.0"\n', encoding="utf-8")
        r_cl = run_hook("commit_guard.py", {"toolCall": {"name": "run_command", "args": {"CommandLine": f"cd {repo} && git add -A && git commit -m bump"}}}, env)
        assert r_cl.get("decision") == "deny" and "CHANGELOG.md" in r_cl.get("reason", ""), r_cl

        assert run_hook("session_start.py", {"agentId": "sub-1", "workspacePath": str(tmp)}, env, args=("--format", "agy")) == {}
        ag_home = tmp / "ag_h"
        (ag_home / ".gemini" / "config" / "agents").mkdir(parents=True)
        (ag_home / ".gemini" / "config" / "agents" / "demo.md").write_text("---\nname: demo\ndescription: Demo agent.\n---\n", encoding="utf-8")
        r_noh = run_hook("session_start.py", {"workspacePath": str(tmp)}, dict(env, HOME=str(ag_home), USERPROFILE=str(ag_home), AGENTIC_DISABLE_AGENTS_HINT="1"), args=("--format", "agy"))
        assert "demo" not in json.dumps(r_noh), r_noh

        assert run_hook("hook_adapter.py", {"toolName": "read_file", "toolArgs": '{"path":"a.py"}', "cwd": str(tmp)}, env, args=("--target", "copilot", "--script", "memory_commit.py", "--event", "post")) == {}
        spec = importlib.util.spec_from_file_location("mc_mod", HERE / "memory_commit.py")
        assert spec and spec.loader
        mc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mc)
        assert mc.extract_cli_action('agent-memory write --kind fact --title "PS"') == ("write", "PS")

        dn_state = tmp / "dn.json"
        dn_env = dict(env, AGENTIC_DRIFT_STATE_FILE=str(dn_state), AGENTIC_DRIFT_TTL_S="300")
        (tmp / "file.conflict1").write_text("x", encoding="utf-8")
        assert run_hook("drift_notify.py", {"conversationId": "c1", "cwd": str(tmp)}, dn_env) == {}
        dn_mod_spec = importlib.util.spec_from_file_location("dn_mod", HERE / "drift_notify.py")
        assert dn_mod_spec and dn_mod_spec.loader
        dn_mod = importlib.util.module_from_spec(dn_mod_spec)
        dn_mod_spec.loader.exec_module(dn_mod)
        os.environ["AGENTIC_DRIFT_STATE_FILE"] = str(dn_state)
        os.environ["AGENTIC_DRIFT_TTL_S"] = "300"
        os.environ.pop("AGENTIC_DRIFT_ALLOW_TEMP", None)
        assert dn_mod._within_ttl("conv-ttl", repo) is False
        assert dn_mod._within_ttl("conv-ttl", repo) is True

        ps_repo = tmp / "psrepo"
        (ps_repo / "tests").mkdir(parents=True)
        (ps_repo / "tests" / "core.tests.ps1").write_text("exit 0\n", encoding="utf-8")
        (ps_repo / ".loop-state-demo.md").write_text("# state\n", encoding="utf-8")
        (ps_repo / "AGENTS.md").write_text("Verify: `pwsh -File tests/core.tests.ps1`\n", encoding="utf-8")
        vs_spec = importlib.util.spec_from_file_location("vs_mod", HERE / "verify_stop.py")
        assert vs_spec and vs_spec.loader
        vs_mod = importlib.util.module_from_spec(vs_spec)
        vs_spec.loader.exec_module(vs_mod)
        if shutil.which("pwsh"):
            det = vs_mod._detect_verify_cmd(ps_repo)
            assert det and "core.tests.ps1" in " ".join(det[0]), det
        pc_out = subprocess.run([sys.executable, "-I", str(HERE / "precompact.py")], input=json.dumps({"cwd": str(ps_repo)}), capture_output=True, text=True, timeout=5).stdout
        assert ".loop-state-demo.md" in pc_out and "pwsh -File tests/core.tests.ps1" in pc_out and "scope lock" not in pc_out.lower(), pc_out
        (ps_repo / ".agentic-scope.json").write_text(json.dumps({"allowed_paths": ["src/**", "tests/"], "mode": "deny"}), encoding="utf-8")
        pc_scope = subprocess.run([sys.executable, "-I", str(HERE / "precompact.py")], input=json.dumps({"cwd": str(ps_repo)}), capture_output=True, text=True, timeout=5).stdout
        assert "mode=deny" in pc_scope and "src/**" in pc_scope and "tests/" in pc_scope, pc_scope
        assert subprocess.run([sys.executable, "-I", str(HERE / "worktree_setup.py")], input=json.dumps({"cwd": str(tmp)}), capture_output=True, text=True, timeout=5).returncode == 0


def test_privacy_and_local_guards() -> None:
    import getpass

    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        lg = tmp / "local-guards.json"
        env = dict(os.environ, AGENTIC_LOCAL_GUARDS_FILE=str(lg))
        env.pop("AGENTIC_ALLOW_PRIVATE_DETAILS", None)

        # 1. Without local-guards.json, personal backup321 subdir is blocked
        cv_path = "~/backup321/common/Personal/Docs/resume.pdf"
        r_blk = run_hook("dispatch.py", {"toolCall": {"name": "write_file", "args": {"Path": cv_path, "Content": "ok"}}}, env, args=("--target", "agy", "--event", "pre"))
        assert r_blk.get("decision") == "deny", r_blk

        # 2. Invalid JSON fails safe (still blocks)
        lg.write_text("{broken", encoding="utf-8")
        r_bad = run_hook("dispatch.py", {"toolCall": {"name": "write_file", "args": {"Path": cv_path, "Content": "ok"}}}, env, args=("--target", "agy", "--event", "pre"))
        assert r_bad.get("decision") == "deny", r_bad

        # 3. Valid local-guards.json enables custom subdir + private_terms
        lg.write_text(json.dumps({
            "live_data_allowed_subdirs": ["Personal/Docs"],
            "private_terms": ["AcmeSecretProj"],
            "private_allowlist_repos": [],
            "private_allowlist_strings": [],
        }), encoding="utf-8")
        r_ok = run_hook("dispatch.py", {"toolCall": {"name": "write_file", "args": {"Path": cv_path, "Content": "ok"}}}, env, args=("--target", "agy", "--event", "pre"))
        assert r_ok.get("decision") == "allow", r_ok

        # 4. Privacy-leak warning (`ask`) on non-ignored repo files across extensions
        repo = tmp / "privrepo"
        repo.mkdir()
        git(repo, "init", "-q")
        (repo / ".gitignore").write_text("ignored.md\n", encoding="utf-8")

        def pre_write(rel: str, content: str, extra_env: dict | None = None) -> dict:
            e = dict(env, **(extra_env or {}))
            return run_hook("dispatch.py", {"toolCall": {"name": "write_file", "args": {"Path": str(repo / rel), "Content": content}}}, e, args=("--target", "agy", "--event", "pre"))

        email_sample = "contact" + "@" + "gmail.com"
        iban_sample = "DE89" + " 3704 0044 0532 0130 00"
        ip_sample = "192" + ".168.1.42"
        db_sample = "postgres" + "://app:" + "s3cr3tPass@" + "db.internal/main"
        jwt_sample = "eyJhbGciOiJIUzI1NiJ9" + "." + "eyJzdWIiOiIxMjM0NTY3ODkwIn0" + "." + "dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"
        os_user = getpass.getuser()

        assert pre_write("README.md", f"Mail: {email_sample}\n").get("decision") == "ask"
        assert pre_write("cfg.json", f'{{"iban": "{iban_sample}"}}\n').get("decision") == "ask"
        assert pre_write("net.md", f"host = {ip_sample}\n").get("decision") == "ask"
        assert pre_write("db.md", f"url = {db_sample}\n").get("decision") == "ask"
        assert pre_write("tok.md", f"t = {jwt_sample}\n").get("decision") == "ask"
        assert pre_write("notes.md", "Project AcmeSecretProj details\n").get("decision") == "ask"
        if os_user.lower() not in {"user", "root", "runner", "ubuntu", "admin", "alice", "bob", "me", "default"} and len(os_user) >= 3:
            assert pre_write("path.md", "/" + "Users/" + os_user + "/work\n").get("decision") == "ask"

        # 5. Low-FP suppressions and escapes
        assert pre_write("ignored.md", f"Mail: {email_sample}\n").get("decision") == "allow"
        outside = run_hook("dispatch.py", {"toolCall": {"name": "write_file", "args": {"Path": str(tmp / "scratch.md"), "Content": f"Mail: {email_sample}\n"}}}, env, args=("--target", "agy", "--event", "pre"))
        assert outside.get("decision") == "allow", outside
        assert pre_write("ok.md", "noreply: 123+bot@users.noreply.github.com\nlocal: 127.0.0.1\n").get("decision") == "allow"
        assert pre_write("sup.md", f"Mail: {email_sample}  # privacy-" + "ok\n").get("decision") == "allow"
        assert pre_write("esc.md", f"Mail: {email_sample}\n", {"AGENTIC_ALLOW_PRIVATE_DETAILS": "1"}).get("decision") == "allow"

        # 6. commit_guard returns `ask` on staged `+` line with private email
        git(repo, "config", "user.email", "test@example.com")
        git(repo, "config", "user.name", "Test")
        (repo / "leak.md").write_text(f"Mail: {email_sample}\n", encoding="utf-8")
        git(repo, "add", "leak.md")
        r_cg = run_hook("commit_guard.py", {"toolCall": {"name": "run_command", "args": {"CommandLine": f"cd {repo} && git commit -m leak"}}}, env)
        assert r_cg.get("decision") == "ask" and "privacy:" in r_cg.get("reason", ""), r_cg
        (repo / "leak.md").write_text("Clean note\n", encoding="utf-8")
        git(repo, "add", "leak.md")
        r_cg_ok = run_hook("commit_guard.py", {"toolCall": {"name": "run_command", "args": {"CommandLine": f"cd {repo} && git commit -m clean"}}}, env)
        assert r_cg_ok.get("decision") == "allow", r_cg_ok

        # 7. Wave 2 hardening: JSON keys, os.getenv FP fix, cd-split live-data guard, untracked dir -uall, quoted git -C
        cred_val = "live_" + "9876543210abcdef"
        phone_val = "+48" + " 123 456 789"
        assert pre_write("cfg2.json", '{"API_' + 'KEY": "' + cred_val + '"}\n').get("decision") == "ask"
        assert pre_write("tel.json", '{"pho' + 'ne": "' + phone_val + '"}\n').get("decision") == "ask"
        assert pre_write("ok_env.py", "API_KEY = os." + 'getenv("API_KEY")\ntoken = cfg.' + 'get("tok")\n').get("decision") == "allow"
        r_cd_live = run_hook("dispatch.py", {"toolCall": {"name": "run_command", "args": {"CommandLine": "cd ~/backup321 && rm -rf notes"}}}, env, args=("--target", "agy", "--event", "pre"))
        assert r_cd_live.get("decision") == "deny" and "backup321" in r_cd_live.get("reason", ""), r_cd_live
        (repo / "newdir").mkdir()
        (repo / "newdir" / "leak2.md").write_text(f"Mail: {email_sample}\n", encoding="utf-8")
        r_untracked = run_hook("commit_guard.py", {"toolCall": {"name": "run_command", "args": {"CommandLine": f'git -C "{repo}" add -A && git -C "{repo}" commit -m sub'}}}, env)
        assert r_untracked.get("decision") == "ask" and "leak2.md" in r_untracked.get("reason", ""), r_untracked


def test_extended_hooks_coverage() -> None:
    import time as _time

    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        # 1. worktree_setup.py against real git worktree with parent .venv
        wt_parent = tmp / "wt_main"
        wt_parent.mkdir()
        git(wt_parent, "init", "-q")
        git(wt_parent, "config", "user.email", "test@example.com")
        git(wt_parent, "config", "user.name", "Test")
        (wt_parent / "README.md").write_text("hi\n", encoding="utf-8")
        git(wt_parent, "add", "README.md")
        git(wt_parent, "commit", "-q", "-m", "init")
        wt_child = tmp / "wt_child"
        git(wt_parent, "worktree", "add", "-q", "-b", "feat-wt", str(wt_child))
        # Without parent .venv -> silent exit 0
        r_novenv = subprocess.run([sys.executable, "-I", str(HERE / "worktree_setup.py")], input=json.dumps({"cwd": str(wt_child)}), capture_output=True, text=True, timeout=5, check=False)
        assert r_novenv.returncode == 0 and r_novenv.stdout.strip() == "", r_novenv.stdout
        # With parent .venv -> hint output
        (wt_parent / ".venv").mkdir()
        r_hint = subprocess.run([sys.executable, "-I", str(HERE / "worktree_setup.py")], input=json.dumps({"worktree_path": str(wt_child)}), capture_output=True, text=True, timeout=5, check=False)
        assert r_hint.returncode == 0 and "parent repo has `.venv`" in r_hint.stdout, r_hint.stdout
        # With AGENTIC_WORKTREE_LINK_VENV=1 -> links .venv (or gracefully falls back on unprivileged Windows)
        r_link = subprocess.run(
            [sys.executable, "-I", str(HERE / "worktree_setup.py")],
            input=json.dumps({"cwd": str(wt_child)}),
            env={**os.environ, "AGENTIC_WORKTREE_LINK_VENV": "1"},
            capture_output=True, text=True, timeout=5, check=False,
        )
        assert r_link.returncode == 0 and "worktree_setup:" in r_link.stdout, r_link.stdout

        # 2. precompact.py: .agentic-verify.json, AGENTIC_SCOPE_FILE (>5 paths), loop-state, workspacePath, >10 dirty files, bad stdin
        (wt_parent / ".agentic-verify.json").write_text(json.dumps({"command": ["pytest", "-q"]}), encoding="utf-8")
        scope_ext = tmp / "ext_scope.json"
        scope_ext.write_text(json.dumps({"allowed_paths": [f"src/f{i}.py" for i in range(7)], "mode": "ask"}), encoding="utf-8")
        (wt_parent / "tmp").mkdir()
        (wt_parent / "tmp" / "loop-state-1.md").write_text("state\n", encoding="utf-8")
        for i in range(12):
            (wt_parent / f"dirty_{i}.txt").write_text("d\n", encoding="utf-8")
        pc_env = {**os.environ, "AGENTIC_SCOPE_FILE": str(scope_ext)}
        pc_out = subprocess.run(
            [sys.executable, "-I", str(HERE / "precompact.py")],
            input=json.dumps({"workspacePath": str(wt_parent)}),
            env=pc_env, capture_output=True, text=True, timeout=5, check=False,
        )
        assert pc_out.returncode == 0
        assert "pytest -q" in pc_out.stdout and "loop-state-1.md" in pc_out.stdout and "more)" in pc_out.stdout, pc_out.stdout
        r_bad_pc = subprocess.run([sys.executable, "-I", str(HERE / "precompact.py")], input="{bad json", capture_output=True, text=True, timeout=5, check=False)
        assert r_bad_pc.returncode == 0

        # 3. verify_stop.py stack detection (package.json, Cargo.toml, go.mod) & MAX_BLOCKS_IN_WINDOW cap
        vs_spec = importlib.util.spec_from_file_location("vs_cov_mod", HERE / "verify_stop.py")
        assert vs_spec and vs_spec.loader
        vs_mod = importlib.util.module_from_spec(vs_spec)
        vs_spec.loader.exec_module(vs_mod)
        fake_bin = tmp / "fake_bin"
        fake_bin.mkdir()
        for tool in ("npm", "cargo", "go"):
            if os.name == "nt":
                (fake_bin / f"{tool}.cmd").write_text("@echo off\r\nexit /b 0\r\n", encoding="utf-8")
            else:
                sh_p = fake_bin / tool
                sh_p.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
                sh_p.chmod(0o755)
        with unittest.mock.patch.dict(os.environ, {"PATH": str(fake_bin) + os.pathsep + os.environ.get("PATH", "")}):
            node_r = tmp / "stack_node"
            (node_r / "node_modules").mkdir(parents=True)
            (node_r / "package.json").write_text(json.dumps({"scripts": {"test": "node --test"}}), encoding="utf-8")
            det_n = vs_mod._detect_stack_verify_cmd(node_r)
            assert det_n and "test" in det_n[0], det_n
            rust_r = tmp / "stack_rust"
            rust_r.mkdir()
            (rust_r / "Cargo.toml").write_text("[package]\nname='x'\n", encoding="utf-8")
            det_r = vs_mod._detect_stack_verify_cmd(rust_r)
            assert det_r and det_r[0][0] == "cargo", det_r
            go_r = tmp / "stack_go"
            go_r.mkdir()
            (go_r / "go.mod").write_text("module example.com/x\n", encoding="utf-8")
            det_g = vs_mod._detect_stack_verify_cmd(go_r)
            assert det_g and det_g[0][0] == "go", det_g
        # Cap blocks at 2 failures within window
        wm = tmp / "wm_cap.json"
        now_ts = _time.time()
        wm.write_text(json.dumps({"k1": [now_ts - 5, now_ts - 2]}), encoding="utf-8")
        with unittest.mock.patch.dict(os.environ, {"AGENTIC_VERIFY_SENTINEL_FILE": str(wm)}):
            assert vs_mod._recent_block_count("k1") == vs_mod.MAX_BLOCKS_IN_WINDOW
            assert vs_mod._recent_block_count("k2") == 0

        # 4. commit_guard.py: COS001 staged .py triggers advisory `ask` + fake ruff failure triggers `deny`
        cg_repo = tmp / "cg_cov"
        cg_repo.mkdir()
        git(cg_repo, "init", "-q")
        git(cg_repo, "config", "user.email", "test@example.com")
        git(cg_repo, "config", "user.name", "Test")
        (cg_repo / "app.py").write_text("import shlex\nx = shlex.split('a b')\n", encoding="utf-8")
        git(cg_repo, "add", "app.py")
        cg_env = {**os.environ, "AGENTIC_SKIP_EXTRA_LINT": "1"}
        r_cos = run_hook("commit_guard.py", {"toolCall": {"name": "run_command", "args": {"CommandLine": f"cd {cg_repo} && git commit -m cos"}}}, cg_env)
        assert r_cos.get("decision") == "ask" and "COS001" in r_cos.get("reason", ""), r_cos
        ruff_dir = tmp / "fake_ruff"
        ruff_dir.mkdir()
        if os.name == "nt":
            (ruff_dir / "ruff.cmd").write_text("@echo off\r\necho E999 fake ruff fail\r\nexit /b 1\r\n", encoding="utf-8")
        else:
            rf = ruff_dir / "ruff"
            rf.write_text("#!/bin/sh\necho 'E999 fake ruff fail'\nexit 1\n", encoding="utf-8")
            rf.chmod(0o755)
        r_ruff = run_hook(
            "commit_guard.py",
            {"toolCall": {"name": "run_command", "args": {"CommandLine": f"cd {cg_repo} && git commit -m rf"}}},
            {**os.environ, "PATH": str(ruff_dir) + os.pathsep + os.environ.get("PATH", "")},
        )
        assert r_ruff.get("decision") == "deny" and "ruff" in r_ruff.get("reason", "").lower(), r_ruff
