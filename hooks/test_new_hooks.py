#!/usr/bin/env python3
"""Regression tests for commit_guard.py, agy_guard.py, verify_stop.py, and drift_notify.py.

Run: python3 -I hooks/test_new_hooks.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _run_hook(script: str, payload: dict, env_extra: dict[str, str] | None = None, args: tuple[str, ...] = ()) -> dict:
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


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def _init_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-q")
    _git(path, "config", "user.email", "96058912+MateuszM02@users.noreply.github.com")
    _git(path, "config", "user.name", "t")
    return path


def _agy_pre(tool: str, args: dict, cwd: Path) -> dict:
    return {"hookEventName": "PreToolUse", "toolCall": {"name": tool, "args": args}, "cwd": str(cwd)}


def _claude_pre(tool: str, ti: dict, cwd: Path) -> dict:
    return {"tool_name": tool, "tool_input": ti, "cwd": str(cwd)}


def test_commit_guard() -> None:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)

        # 1. Non-commit command fast-allow
        r = _run_hook("commit_guard.py", _agy_pre("run_command", {"CommandLine": "git status"}, tmp))
        assert r["decision"] == "allow", r

        # 2. Manifest parity mismatch (package.json vs plugin.json)
        repo = _init_repo(tmp / "parity")
        (repo / "package.json").write_text(json.dumps({"name": "x", "version": "1.2.0"}), encoding="utf-8")
        (repo / "plugin.json").write_text(json.dumps({"name": "x", "version": "1.1.0"}), encoding="utf-8")
        _git(repo, "add", "package.json", "plugin.json")
        r = _run_hook("commit_guard.py", _agy_pre("run_command", {"CommandLine": "git commit -m x"}, repo))
        assert r["decision"] == "deny" and "out of sync" in r["reason"], r
        rc = _run_hook("commit_guard.py", _claude_pre("Bash", {"command": "git commit -m x"}, repo))
        assert rc["hookSpecificOutput"]["permissionDecision"] == "deny", rc

        # Align versions -> allow
        (repo / "plugin.json").write_text(json.dumps({"name": "x", "version": "1.2.0"}), encoding="utf-8")
        _git(repo, "add", "plugin.json")
        r = _run_hook("commit_guard.py", _agy_pre("run_command", {"CommandLine": "git commit -m x"}, repo))
        assert r["decision"] == "allow", r

        # 3. Opt-in version bump rule via CLAUDE.md
        vrepo = _init_repo(tmp / "vbump")
        (vrepo / "src" / "app").mkdir(parents=True)
        (vrepo / "CLAUDE.md").write_text("Every commit that touches the app bumps its version.\n", encoding="utf-8")
        (vrepo / "src" / "app" / "__init__.py").write_text('__version__ = "0.1.0"\n', encoding="utf-8")
        (vrepo / "src" / "app" / "main.py").write_text("x = 1\n", encoding="utf-8")
        _git(vrepo, "add", ".")
        _git(vrepo, "commit", "-q", "-m", "init")

        # App edit without version bump -> deny
        (vrepo / "src" / "app" / "main.py").write_text("x = 2\n", encoding="utf-8")
        _git(vrepo, "add", "src/app/main.py")
        r = _run_hook("commit_guard.py", _agy_pre("run_command", {"CommandLine": "git commit -m change"}, vrepo))
        assert r["decision"] == "deny" and "without bumping version" in r["reason"], r

        # Skip override -> allow
        r = _run_hook(
            "commit_guard.py",
            _agy_pre("run_command", {"CommandLine": "git commit -m change"}, vrepo),
            env_extra={"AGENTIC_SKIP_VERSION_GATE": "1"},
        )
        assert r["decision"] == "allow", r

        # Bump version -> allow
        (vrepo / "src" / "app" / "__init__.py").write_text('__version__ = "0.2.0"\n', encoding="utf-8")
        _git(vrepo, "add", "src/app/__init__.py")
        r = _run_hook("commit_guard.py", _agy_pre("run_command", {"CommandLine": "git commit -m change"}, vrepo))
        assert r["decision"] == "allow", r
        _git(vrepo, "commit", "-q", "-m", "bump")

        # Docs-only edit without version bump -> allow
        (vrepo / "README.md").write_text("# hi\n", encoding="utf-8")
        _git(vrepo, "add", "README.md")
        r = _run_hook("commit_guard.py", _agy_pre("run_command", {"CommandLine": "git commit -m docs"}, vrepo))
        assert r["decision"] == "allow", r

        # 4. Cross-OS shell lint: BOM, CRLF, syntax error, clean script
        srepo = _init_repo(tmp / "shlint")
        (srepo / "bad_bom.sh").write_bytes(b"\xef\xbb\xbf#!/bin/sh\necho ok\n")
        _git(srepo, "add", "bad_bom.sh")
        r = _run_hook("commit_guard.py", _agy_pre("run_command", {"CommandLine": "git commit -m bom"}, srepo))
        assert r["decision"] == "deny" and "BOM" in r["reason"], r
        _git(srepo, "rm", "--cached", "-f", "bad_bom.sh")

        (srepo / "bad_crlf.sh").write_bytes(b"#!/bin/sh\r\necho ok\r\n")
        _git(srepo, "add", "bad_crlf.sh")
        r = _run_hook("commit_guard.py", _agy_pre("run_command", {"CommandLine": "git commit -m crlf"}, srepo))
        assert r["decision"] == "deny" and "CRLF" in r["reason"], r
        _git(srepo, "rm", "--cached", "-f", "bad_crlf.sh")

        (srepo / "bad_syn.sh").write_bytes(b"#!/bin/bash\nif true; then\n  echo unclosed\n")
        _git(srepo, "add", "bad_syn.sh")
        r = _run_hook("commit_guard.py", _agy_pre("run_command", {"CommandLine": "git commit -m syn"}, srepo))
        assert r["decision"] == "deny" and "syntax error" in r["reason"], r
        _git(srepo, "rm", "--cached", "-f", "bad_syn.sh")

        (srepo / "ok.sh").write_bytes(b"#!/bin/bash\necho ok\n")
        _git(srepo, "add", "ok.sh")
        r = _run_hook("commit_guard.py", _agy_pre("run_command", {"CommandLine": "git commit -m ok"}, srepo))
        assert r["decision"] == "allow", r

        # git -C support
        (srepo / "bad_syn.sh").write_bytes(b"#!/bin/bash\nif true; then\n")
        _git(srepo, "add", "bad_syn.sh")
        r = _run_hook("commit_guard.py", _agy_pre("run_command", {"CommandLine": f"git -C {srepo} commit -m c"}, tmp))
        assert r["decision"] == "deny" and "syntax error" in r["reason"], r


def test_agy_guard() -> None:
    tmp = Path(tempfile.gettempdir())

    # Broken agy --mode default
    r = _run_hook("agy_guard.py", _agy_pre("run_command", {"CommandLine": "agy -p hi --mode default"}, tmp))
    assert r["decision"] == "deny" and "--mode default" in r["reason"], r
    rc = _run_hook("agy_guard.py", _claude_pre("Bash", {"command": "agy --mode=default"}, tmp))
    assert rc["hookSpecificOutput"]["permissionDecision"] == "deny", rc

    # agentMode default in write_file
    r = _run_hook("agy_guard.py", _agy_pre("write_file", {"Path": "/p/cfg.json", "Content": '{"agentMode": "default"}'}, tmp))
    assert r["decision"] == "deny", r
    # Allowed in test file
    r = _run_hook("agy_guard.py", _agy_pre("write_file", {"Path": "/p/tests/test_cfg.py", "Content": '{"agentMode": "default"}'}, tmp))
    assert r["decision"] == "allow", r

    # Legacy Gemini <=3 slug in agy CLI
    r = _run_hook("agy_guard.py", _agy_pre("run_command", {"CommandLine": "agy --model gemini-3-pro -p hi"}, tmp))
    assert r["decision"] == "deny" and "legacy Gemini" in r["reason"], r
    r = _run_hook("agy_guard.py", _agy_pre("run_command", {"CommandLine": "agy --model gemini-4-hydrogen-low -p hi"}, tmp))
    assert r["decision"] == "allow", r

    # Legacy slug in Antigravity provider code vs upgrade table
    r = _run_hook(
        "agy_guard.py",
        _agy_pre("write_file", {"Path": "/p/providers/antigravity.py", "Content": 'MODEL = "gemini-flash-latest"\n'}, tmp),
    )
    assert r["decision"] == "deny", r
    r = _run_hook(
        "agy_guard.py",
        _agy_pre(
            "write_file",
            {"Path": "/p/providers/antigravity.py", "Content": 'LEGACY_MAP = {"gemini-flash-latest": "gemini-4-hydrogen-low"}\n'},
            tmp,
        ),
    )
    assert r["decision"] == "allow", r
    r = _run_hook(
        "agy_guard.py",
        _agy_pre(
            "write_file",
            {"Path": "/p/providers/antigravity.py", "Content": 'OLD = "gemini-3-flash"  # legacy-slug-ok\n'},
            tmp,
        ),
    )
    assert r["decision"] == "allow", r

    # LLM eval ask gate + env override
    r = _run_hook("agy_guard.py", _agy_pre("run_command", {"CommandLine": "python evals/run_eval.py"}, tmp))
    assert r["decision"] == "ask", r
    rc = _run_hook("agy_guard.py", _claude_pre("Bash", {"command": "pytest -m llm"}, tmp))
    assert rc["hookSpecificOutput"]["permissionDecision"] == "ask", rc
    r = _run_hook(
        "agy_guard.py",
        _agy_pre("run_command", {"CommandLine": "python evals/run_eval.py"}, tmp),
        env_extra={"AGENTIC_ALLOW_LLM_EVAL": "1"},
    )
    assert r["decision"] == "allow", r


def test_verify_stop() -> None:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        sentinel = tmp / "sentinel.json"
        env = {"AGENTIC_VERIFY_SENTINEL_FILE": str(sentinel), "AGENTIC_VERIFY_ALLOW_TEMP": "1"}

        repo = _init_repo(tmp / "proj")
        (repo / "hooks").mkdir()
        (repo / "hooks" / "test_hooks.py").write_text("import sys; sys.exit(1)\n", encoding="utf-8")
        (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
        _git(repo, "add", ".")
        _git(repo, "commit", "-q", "-m", "init")

        base = {"cwd": str(repo), "terminationReason": "NO_TOOL_CALL", "fullyIdle": True}

        # Clean tree -> allow ({})
        r = _run_hook("verify_stop.py", base, env, args=("--format", "agy"))
        assert r == {}, r

        # Skip guards: fullyIdle=False, continuationActive, agentId, non-NO_TOOL_CALL
        (repo / "app.py").write_text("x = 2\n", encoding="utf-8")
        for patch in (
            {"fullyIdle": False},
            {"continuationActive": True},
            {"agentId": "sub-1"},
            {"terminationReason": "ERROR"},
        ):
            r = _run_hook("verify_stop.py", {**base, **patch}, env, args=("--format", "agy"))
            assert r == {}, (patch, r)

        # Docs-only edit -> skip
        (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
        (repo / "README.md").write_text("doc\n", encoding="utf-8")
        r = _run_hook("verify_stop.py", base, env, args=("--format", "agy"))
        assert r == {}, r

        # Dirty .py with failing test -> continue (agy) / block (claude), capped at 2 blocks in 60s
        (repo / "app.py").write_text("x = 2\n", encoding="utf-8")
        r1 = _run_hook("verify_stop.py", base, env, args=("--format", "agy"))
        assert r1.get("decision") == "continue" and "failed" in r1.get("reason", ""), r1
        r2 = _run_hook("verify_stop.py", {"cwd": str(repo)}, env, args=("--format", "claude"))
        assert r2.get("decision") == "block", r2
        r3 = _run_hook("verify_stop.py", base, env, args=("--format", "agy"))
        assert r3 == {}, f"expected sentinel cap to stop 3rd block: {r3}"

        # Passing test -> {}
        sentinel.unlink(missing_ok=True)
        (repo / "hooks" / "test_hooks.py").write_text("import sys; sys.exit(0)\n", encoding="utf-8")
        r_ok = _run_hook("verify_stop.py", base, env, args=("--format", "agy"))
        assert r_ok == {}, r_ok


def test_drift_notify() -> None:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        state = tmp / "drift-state.json"
        env = {"AGENTIC_DRIFT_STATE_FILE": str(state), "AGENTIC_DRIFT_ALLOW_TEMP": "1", "HOME": str(tmp)}

        ws = _init_repo(tmp / "main_app")
        (ws / "data.conflict1").write_text("x", encoding="utf-8")

        # Sibling repo + drifted nested dependency clone
        sib = _init_repo(tmp / "shared_lib")
        (sib / "a.py").write_text("v1\n", encoding="utf-8")
        _git(sib, "add", ".")
        _git(sib, "commit", "-q", "-m", "v1")

        dep = ws / "dependencies" / "shared_lib"
        subprocess.run(["git", "clone", "-q", str(sib), str(dep)], check=True)
        (sib / "a.py").write_text("v2\n", encoding="utf-8")
        _git(sib, "add", ".")
        _git(sib, "commit", "-q", "-m", "v2")

        # Stale lockfile
        (ws / "package.json").write_text('{"name":"a"}\n', encoding="utf-8")
        (ws / "package-lock.json").write_text("{}\n", encoding="utf-8")
        old_t = time.time() - 120
        os.utime(ws / "package-lock.json", (old_t, old_t))

        payload = {"hookEventName": "PostInvocation", "conversationId": "conv-1", "cwd": str(ws)}
        r1 = _run_hook("drift_notify.py", payload, env)
        steps = r1.get("injectSteps") or []
        assert len(steps) == 1, r1
        sm = steps[0]["systemMessage"]
        assert sm["systemMessage"] == "", sm
        md = sm["metadata"]["user_markdown"]
        assert "conflict" in md and "shared_lib" in md and "package-lock.json" in md, md

        # Deduplicated on repeat call in same conversation
        r2 = _run_hook("drift_notify.py", payload, env)
        assert r2 == {}, r2


def test_session_start_optional_tools() -> None:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        (tmp / ".local" / "bin").mkdir(parents=True)
        (tmp / ".local" / "bin" / "skillspector").write_text("#!/bin/sh\n", encoding="utf-8")
        plug_off = tmp / ".gemini" / "config" / "plugins" / "egm"
        plug_off.mkdir(parents=True)
        (plug_off / "plugin.json").write_text('{"name":"egm","disabled":true}\n', encoding="utf-8")
        plug_on = tmp / ".gemini" / "config" / "plugins" / "active"
        plug_on.mkdir(parents=True)
        (plug_on / "plugin.json").write_text('{"name":"active"}\n', encoding="utf-8")

        env = {"HOME": str(tmp), "USERPROFILE": str(tmp), "AGENTIC_AGENTS_DIR": "", "APPFORGE_MEMORY_DIR": str(tmp / "nomem")}
        r = _run_hook("session_start.py", {"workspacePath": str(tmp)}, env, args=("--format", "agy"))
        msg = r["injectSteps"][0]["systemMessage"]["systemMessage"]
        assert "skillspector" in msg and "egm" in msg and "active" not in msg, msg
        assert len(msg.splitlines()) == 1, msg

        r_off = _run_hook(
            "session_start.py",
            {"workspacePath": str(tmp)},
            {**env, "AGENTIC_DISABLE_TOOLS_HINT": "1"},
            args=("--format", "agy"),
        )
        assert r_off == {}, r_off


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
        rd = _run_hook("dispatch.py", deny_ev, args=("--target", tgt, "--event", "pre"))
        ra = _run_hook("dispatch.py", allow_ev, args=("--target", tgt, "--event", "pre"))
        assert getter(rd) == "deny", (tgt, rd)
        assert getter(ra) in ("allow", None), (tgt, ra)

    # agy_guard deny through dispatch.py
    rag = _run_hook(
        "dispatch.py",
        {"toolCall": {"name": "run_command", "args": {"CommandLine": "agy --mode default -p hi"}}, "cwd": tmp},
        args=("--target", "agy", "--event", "pre"),
    )
    assert rag.get("decision") == "deny" and "agy-guard:" in rag.get("reason", ""), rag

    # session_start target-aware Codex TOML discovery + INDEX.md fast-path
    with tempfile.TemporaryDirectory() as d:
        home = Path(d)
        cx_agents = home / ".codex" / "agents"
        cx_agents.mkdir(parents=True)
        (cx_agents / "helper.toml").write_text('name = "helper"\ndescription = "Fast Codex helper"\n', encoding="utf-8")
        store = home / "store"
        (store / "global" / "episodic").mkdir(parents=True)
        (store / "INDEX.md").write_text(
            "# AppForge memory index\n\n## Global\n\n"
            "- [pitfall] Fast index title | global:mem_abc123 | 1 | global/episodic/mem_abc123.md\n",
            encoding="utf-8",
        )
        env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home), "APPFORGE_MEMORY_DIR": str(store)}
        res = subprocess.run(
            [sys.executable, "-I", str(HERE / "session_start.py"), "--format", "claude", "--target", "codex"],
            input=json.dumps({"cwd": str(home)}).encode("utf-8"),
            capture_output=True,
            env=env,
            timeout=15,
        )
        assert res.returncode == 0, res.stderr.decode(errors="replace")
        txt = res.stdout.decode("utf-8", errors="replace")
        assert "helper: Fast Codex helper" in txt and "~/.codex/agents" in txt, txt
        assert "Fast index title" in txt, txt


def test_memory_recall_and_tracking() -> None:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        store = tmp / "store"
        ep = store / "global" / "episodic"
        proj_ep = store / "projects" / "demo-repo" / "episodic"
        ep.mkdir(parents=True)
        proj_ep.mkdir(parents=True)
        (store / "projects" / "demo-repo" / "PROJECT.json").write_text(
            json.dumps({"key": "demo-repo", "name": "demo-repo", "dir": str(tmp / "demo-repo")}),
            encoding="utf-8",
        )
        cli = str(HERE.parent / "scripts" / "memory_store.py")
        id_g = subprocess.run(
            [sys.executable, "-I", cli, "--store", str(store), "write",
             "--kind", "pitfall", "--title", "ddgs region wt-wt DNSError",
             "--body", "Passing region='wt-wt' raises DNSError against wt.wikipedia.org; omit region or use us-en."],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
        id_p = subprocess.run(
            [sys.executable, "-I", cli, "--store", str(store), "write",
             "--kind", "decision", "--scope", "project", "--project", "demo-repo",
             "--title", "Use pgvector index for demo-repo",
             "--body", "Store embeddings with ivfflat index on PostgreSQL."],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
        # Plant a secret-bearing entry directly on disk to prove JIT recall & SessionStart skip it
        fake_tok = "ghp_" + "a1B2" * 9
        (ep / "mem_secret00001.md").write_text(
            f"---\nid: mem_secret00001\ncreated: \"2026-12-20T00:00:00.000Z\"\n"
            f"last_retrieved: \"2026-12-20T00:00:00.000Z\"\nretrieval_count: 0\nstrength: 1\n"
            f"half_life_days: 365\nlayer: episodic\ntags: [pitfall]\npinned: false\n---\n\n"
            f"Leak ddgs secret\n\nToken is {fake_tok}\n",
            encoding="utf-8",
        )

        dedup_file = tmp / "dedup.json"
        hits_file = tmp / "hits.json"
        env = {
            "APPFORGE_MEMORY_DIR": str(store),
            "AGENTIC_RECALL_DEDUP_FILE": str(dedup_file),
            "AGENTIC_RECALL_HITS_FILE": str(hits_file),
            "AGENTIC_STOP_WATERMARK_FILE": str(tmp / "wm.json"),
        }

        # 1. Matching prompt injects body on AGY, Claude, Codex, Copilot, Cursor
        for tgt in ("agy", "claude", "codex", "copilot", "cursor"):
            d_file = tmp / f"dedup-{tgt}.json"
            t_env = {**env, "AGENTIC_RECALL_DEDUP_FILE": str(d_file)}
            ev = (
                {"conversationId": f"c-{tgt}", "lastUserInput": "Why does ddgs throw DNSError with wt-wt?", "cwd": str(tmp / "demo-repo")}
                if tgt == "agy"
                else {"session_id": f"c-{tgt}", "prompt": "Why does ddgs throw DNSError with wt-wt?", "cwd": str(tmp / "demo-repo")}
            )
            r = _run_hook("memory_recall.py", ev, t_env, args=("--target", tgt, "--event", "prompt"))
            blob = json.dumps(r)
            assert "us-en" in blob and fake_tok not in blob, (tgt, r)

            # Repeat same prompt in same conversation -> 0 tokens (deduped)
            r_dup = _run_hook("memory_recall.py", ev, t_env, args=("--target", tgt, "--event", "prompt"))
            assert r_dup == {}, (tgt, r_dup)

        # 2. Chitchat / generic prompt -> 0 tokens
        r_miss = _run_hook(
            "memory_recall.py",
            {"conversationId": "c-miss", "lastUserInput": "Please fix the typo and commit and push", "cwd": str(tmp / "demo-repo")},
            env,
            args=("--target", "agy", "--event", "prompt"),
        )
        assert r_miss == {}, r_miss

        # 3. PostToolUseFailure error mode matches pitfall
        r_err = _run_hook(
            "memory_recall.py",
            {"session_id": "c-err", "error": "ddgs.exceptions.DNSError: wt-wt failed", "tool_input": {"command": "python3 search.py"}, "cwd": str(tmp / "demo-repo")},
            env,
            args=("--target", "claude", "--event", "error"),
        )
        assert "us-en" in json.dumps(r_err) and "Known pitfall" in json.dumps(r_err), r_err

        # 4. AGY PreInvocation invocationNum=2 transcript error lookup
        tx = tmp / "agy_err.jsonl"
        tx.write_text(
            "\n".join([
                json.dumps({"type": "USER_INPUT", "content": "Run search script"}),
                json.dumps({"type": "TOOL_RESPONSE", "error": "DNSError on ddgs region wt-wt"}),
            ]) + "\n",
            encoding="utf-8",
        )
        env_tx = {**env, "AGENTIC_RECALL_DEDUP_FILE": str(tmp / "dedup-tx.json")}
        _run_hook("memory_recall.py", {"conversationId": "c-tx", "invocationNum": 1, "lastUserInput": "Run search script", "cwd": str(tmp / "demo-repo")}, env_tx, args=("--target", "agy", "--event", "prompt"))
        r_tx = _run_hook("memory_recall.py", {"conversationId": "c-tx", "invocationNum": 2, "lastUserInput": "Run search script", "transcriptPath": str(tx), "cwd": str(tmp / "demo-repo")}, env_tx, args=("--target", "agy", "--event", "prompt"))
        assert "us-en" in json.dumps(r_tx) and "Known pitfall" in json.dumps(r_tx), r_tx

        # 5. Debounced hit flush via session_end.py increments retrieval_count
        assert hits_file.is_file(), "pending-recall-hits.json not created"
        _run_hook("session_end.py", {"terminationReason": "done"}, env, args=("--format", "agy", "--event", "session_end"))
        g_md = (ep / f"{id_g.split(':')[1]}.md").read_text(encoding="utf-8")
        assert "retrieval_count: 1" in g_md, g_md

        # 6. session_start.py inlines project pitfall/decision snippet + ID and skips secret
        r_ss = _run_hook("session_start.py", {"workspacePath": str(tmp / "demo-repo")}, env, args=("--format", "agy"))
        ss_msg = r_ss["injectSteps"][0]["systemMessage"]["systemMessage"]
        assert "ivfflat index" in ss_msg and id_p.split(":")[-1] in ss_msg and fake_tok not in ss_msg, ss_msg

        # 7. session_end.py skips pure Q&A and 1-command lookups, prompts on edit or >=2 commands
        for fname, lines, expect_prompt in (
            ("qa.jsonl", [{"step_index": 0, "type": "USER_INPUT", "content": "x" * 120}], False),
            ("one_cmd.jsonl", [
                {"step_index": 0, "type": "USER_INPUT", "content": "Check git status"},
                {"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [{"name": "run_command", "args": {"CommandLine": "git status"}}]},
            ], False),
            ("two_cmds.jsonl", [
                {"step_index": 0, "type": "USER_INPUT", "content": "Debug test"},
                {"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [{"name": "run_command", "args": {"CommandLine": "pytest"}}]},
                {"step_index": 2, "type": "PLANNER_RESPONSE", "tool_calls": [{"name": "run_command", "args": {"CommandLine": "git diff"}}]},
            ], True),
        ):
            tx_p = tmp / fname
            tx_p.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
            rs = _run_hook(
                "session_end.py",
                {
                    "conversationId": f"stop-{fname}",
                    "terminationReason": "NO_TOOL_CALL",
                    "continuationActive": False,
                    "cwd": "/workspace/demo-repo",
                    "transcriptPath": str(tx_p),
                },
                env,
                args=("--format", "agy", "--event", "stop"),
            )
            assert (rs.get("decision") == "continue") is expect_prompt, (fname, rs)


if __name__ == "__main__":
    test_commit_guard()
    test_agy_guard()
    test_verify_stop()
    test_drift_notify()
    test_session_start_optional_tools()
    test_dispatch_and_session_start_targets()
    test_memory_recall_and_tracking()
    print("PASS: test_new_hooks (commit_guard, agy_guard, verify_stop, drift_notify, session_start_optional_tools, dispatch_5agent, memory_recall)")
