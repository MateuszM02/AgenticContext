"""Guard, PreToolUse dispatcher, and hardening tests backing hooks/test_new_hooks.py."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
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


def test_scope_lock() -> None:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        repo = tmp / "scoperepo"
        repo.mkdir()
        git(repo, "init", "-q")
        base_env = dict(os.environ)
        base_env.pop("AGENTIC_SCOPE_FILE", None)
        base_env.pop("AGENTIC_ALLOW_OUT_OF_SCOPE", None)

        def write_agy(path: Path, extra_env: dict | None = None) -> dict:
            e = dict(base_env, **(extra_env or {}))
            return run_hook(
                "dispatch.py",
                {"toolCall": {"name": "write_file", "args": {"Path": str(path), "Content": "ok = 1\n"}}},
                e,
                args=("--target", "agy", "--event", "pre"),
            )

        def write_claude(path: Path, extra_env: dict | None = None) -> dict:
            e = dict(base_env, **(extra_env or {}))
            return run_hook(
                "dispatch.py",
                {"tool_name": "Write", "tool_input": {"file_path": str(path), "content": "ok = 1\n"}, "cwd": str(repo)},
                e,
                args=("--target", "claude", "--event", "pre"),
            )

        # 1. No .agentic-scope.json -> no-op allow
        assert write_agy(repo / "anywhere.py").get("decision") == "allow"

        # 2. Invalid JSON -> ask (never silently ignored)
        scope_file = repo / ".agentic-scope.json"
        scope_file.write_text("{broken", encoding="utf-8")
        r_bad = write_agy(repo / "src" / "a.py")
        assert r_bad.get("decision") == "ask" and "scope-lock:" in r_bad.get("reason", ""), r_bad

        # 3. Default mode ("ask"): allowed exact, **/*.py (0 and nested dirs), dir prefix docs/
        scope_file.write_text(json.dumps({
            "allowed_paths": ["src/**/*.py", "docs/", "README.md"],
        }), encoding="utf-8")
        assert write_agy(repo / "src" / "a.py").get("decision") == "allow"
        assert write_agy(repo / "src" / "sub" / "deep.py").get("decision") == "allow"
        assert write_agy(repo / "docs" / "guide.md").get("decision") == "allow"
        assert write_agy(repo / "README.md").get("decision") == "allow"

        # Out-of-scope -> ask (AGY + Claude formats)
        r_ask_agy = write_agy(repo / "docs2" / "note.md")
        assert r_ask_agy.get("decision") == "ask" and "scope-lock:" in r_ask_agy.get("reason", ""), r_ask_agy
        r_ask_cl = write_claude(repo / "other.py")
        hso = r_ask_cl.get("hookSpecificOutput") or {}
        assert hso.get("permissionDecision") == "ask" and "scope-lock:" in hso.get("permissionDecisionReason", ""), r_ask_cl

        # Self-protection of .agentic-scope.json
        r_self = write_agy(scope_file)
        assert r_self.get("decision") == "ask" and "scope-lock:" in r_self.get("reason", ""), r_self

        # Escape env var bypasses
        assert write_agy(repo / "other.py", {"AGENTIC_ALLOW_OUT_OF_SCOPE": "1"}).get("decision") == "allow"

        # 4. mode: "deny" blocks out-of-scope and self-edit
        scope_file.write_text(json.dumps({
            "allowed_paths": ["src/**/*.py"],
            "mode": "deny",
        }), encoding="utf-8")
        r_deny = write_agy(repo / "other.py")
        assert r_deny.get("decision") == "deny" and "scope-lock:" in r_deny.get("reason", ""), r_deny
        r_self_deny = write_claude(scope_file)
        assert (r_self_deny.get("hookSpecificOutput") or {}).get("permissionDecision") == "deny", r_self_deny

        # 5. AGENTIC_SCOPE_FILE override works outside a git repo and rejects relative globs outside scope_root
        ext_dir = tmp / "nongit"
        ext_dir.mkdir()
        ext_scope = ext_dir / "custom-scope.json"
        other_dir = tmp / "outside"
        other_dir.mkdir()
        abs_ok = (other_dir / "allowed_abs.py").resolve().as_posix()
        ext_scope.write_text(json.dumps({"allowed_paths": ["**/*.py", "keep.txt", abs_ok], "mode": "deny"}), encoding="utf-8")
        assert write_agy(ext_dir / "keep.txt", {"AGENTIC_SCOPE_FILE": str(ext_scope)}).get("decision") == "allow"
        assert write_agy(other_dir / "allowed_abs.py", {"AGENTIC_SCOPE_FILE": str(ext_scope)}).get("decision") == "allow"
        r_ext_deny = write_agy(other_dir / "evil.py", {"AGENTIC_SCOPE_FILE": str(ext_scope)})
        assert r_ext_deny.get("decision") == "deny" and "scope-lock:" in r_ext_deny.get("reason", ""), r_ext_deny

        # 6. String allowed_paths rejected (not iterated per char); dot-prefixed files; Windows dir prefix; ReDoS safety
        import time as _time
        import unittest.mock as _mock
        import _dispatch_guards as _dg

        scope_file.write_text(json.dumps({"allowed_paths": "src/", "mode": "deny"}), encoding="utf-8")
        r_str = write_agy(repo / "s")
        assert r_str.get("decision") == "deny" and "invalid allowed_paths" in r_str.get("reason", ""), r_str

        assert _dg._match_scope_glob(".env.sample", "**/.env*") is True
        assert _dg._match_scope_glob("sub/.env.sample", "**/.env*") is True
        assert _dg._match_scope_glob("notes.txt", "**/.env*") is False
        with _mock.patch.object(_dg.os, "name", "nt"):
            assert _dg._match_scope_glob("docs/guide.md", "Docs/") is True
            assert _dg._match_scope_glob("docs2/guide.md", "Docs/") is False
        t0 = _time.monotonic()
        assert _dg._match_scope_glob("a/" * 25 + "b", "**/" * 15 + "c") is False
        assert (_time.monotonic() - t0) < 0.2, "scope glob backtracking regression"

        # 7. Wave 1 (v1.7.5) regressions: precedence, symlinks, cwd fallback, rel AGENTIC_SCOPE_FILE, glob edges, NotebookEdit, multi-file patch
        assert _dg._match_scope_glob("src/a.py", "src/*/") is False
        assert _dg._match_scope_glob("src/sub/a.py", "src/*/") is True
        assert _dg._match_scope_glob("src/a/b.py", "src/**/") is True
        assert _dg._match_scope_glob("docs/a.md", "**/docs/") is True
        assert _dg._match_scope_glob("a.py", "./") is True
        assert _dg._match_scope_glob("src/a.py", ".//src/*.py") is True
        assert _dg._match_scope_glob("src", "src/**") is False

        # Precedence: ask (scope-lock & privacy) must NOT shadow agy_guard deny; multiple asks combine
        scope_file.write_text(json.dumps({"allowed_paths": ["src/**"], "mode": "ask"}), encoding="utf-8")
        email_s = "alice" + "@" + "gmail.com"
        bad_mode = '{"agent' + 'Mode": "def' + 'ault"}\n'
        r_prec = run_hook(
            "dispatch.py",
            {"toolCall": {"name": "write_file", "args": {"Path": str(repo / "cfg.json"), "Content": bad_mode}}},
            base_env,
            args=("--target", "agy", "--event", "pre"),
        )
        assert r_prec.get("decision") == "deny" and "agy-guard:" in r_prec.get("reason", ""), r_prec
        r_combo = run_hook(
            "dispatch.py",
            {"toolCall": {"name": "write_file", "args": {"Path": str(repo / "cfg.json"), "Content": f'{{"email": "{email_s}"}}\n'}}},
            base_env,
            args=("--target", "agy", "--event", "pre"),
        )
        assert r_combo.get("decision") == "ask" and "scope-lock:" in r_combo.get("reason", "") and "privacy:" in r_combo.get("reason", ""), r_combo

        # Symlink+.. and outside->inside symlink and ../outside.py with cwd=repo
        scope_file.write_text(json.dumps({"allowed_paths": ["src/**"], "mode": "deny"}), encoding="utf-8")
        (repo / "src").mkdir(exist_ok=True)
        (repo / "other").mkdir(exist_ok=True)
        link_in = repo / "src" / "link_to_other"
        link_in.symlink_to(repo / "other")
        assert write_agy(repo / "src" / "link_to_other" / ".." / "secret.py").get("decision") == "deny"
        ext_link = tmp / "ext_to_repo.py"
        ext_link.symlink_to(repo / "forbidden.py")
        assert write_agy(ext_link).get("decision") == "deny"
        r_out_cwd = run_hook(
            "dispatch.py",
            {"tool_name": "Write", "tool_input": {"file_path": "../outside.py", "content": "x = 1\n"}, "cwd": str(repo)},
            base_env,
            args=("--target", "claude", "--event", "pre"),
        )
        assert (r_out_cwd.get("hookSpecificOutput") or {}).get("permissionDecision") == "deny", r_out_cwd

        # Relative AGENTIC_SCOPE_FILE resolves against hook cwd, not process os.getcwd()
        r_rel_scope = run_hook(
            "dispatch.py",
            {"tool_name": "Write", "tool_input": {"file_path": "drop.txt", "content": "x\n"}, "cwd": str(ext_dir)},
            dict(base_env, AGENTIC_SCOPE_FILE="custom-scope.json"),
            args=("--target", "claude", "--event", "pre"),
        )
        assert (r_rel_scope.get("hookSpecificOutput") or {}).get("permissionDecision") == "deny", r_rel_scope

        # Unresolved symlinked absolute allowed_paths prefix matches resolved target
        sym_parent = tmp / "sym_dir"
        sym_parent.symlink_to(other_dir)
        ext_scope.write_text(json.dumps({"allowed_paths": [(sym_parent / "allowed_abs.py").as_posix()], "mode": "deny"}), encoding="utf-8")
        assert write_agy(other_dir / "allowed_abs.py", {"AGENTIC_SCOPE_FILE": str(ext_scope)}).get("decision") == "allow"

        # path / filePath keys and NotebookEdit agy_guard new_source
        assert run_hook("dispatch.py", {"tool_name": "Write", "tool_input": {"path": str(repo / "bad.py"), "content": "x\n"}, "cwd": str(repo)}, base_env, args=("--target", "claude", "--event", "pre")).get("hookSpecificOutput", {}).get("permissionDecision") == "deny"
        assert run_hook("dispatch.py", {"tool_name": "NotebookEdit", "tool_input": {"notebook_path": str(repo / "src" / "n.ipynb"), "new_source": bad_mode}, "cwd": str(repo)}, base_env, args=("--target", "claude", "--event", "pre")).get("hookSpecificOutput", {}).get("permissionDecision") == "deny"

        # Multi-file Codex apply_patch validates file #2 (not just file #1)
        patch_txt = "*** Begin Patch\n*** Update File: src/ok.py\n+x=1\n*** Update File: forbidden.py\n+y=2\n*** End Patch\n"
        r_patch = run_hook(
            "dispatch.py",
            {"tool_name": "apply_patch", "tool_input": {"patch": patch_txt}, "cwd": str(repo)},
            base_env,
            args=("--target", "codex", "--event", "pre"),
        )
        assert (r_patch.get("hookSpecificOutput") or {}).get("permissionDecision") == "deny" and "forbidden.py" in (r_patch.get("hookSpecificOutput") or {}).get("permissionDecisionReason", ""), r_patch
