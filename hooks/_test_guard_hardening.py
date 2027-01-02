"""Privacy, local-guard, and extended hook coverage tests backing hooks/test_new_hooks.py."""
from __future__ import annotations

import getpass
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time as _time
import unittest.mock
from pathlib import Path

from _test_guard_hooks import HERE, git, run_hook


def test_privacy_and_local_guards() -> None:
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
        r_novenv = subprocess.run([sys.executable, "-I", str(HERE / "worktree_setup.py")], input=json.dumps({"cwd": str(wt_child)}), capture_output=True, text=True, timeout=5, check=False)
        assert r_novenv.returncode == 0 and r_novenv.stdout.strip() == "", r_novenv.stdout
        (wt_parent / ".venv").mkdir()
        r_hint = subprocess.run([sys.executable, "-I", str(HERE / "worktree_setup.py")], input=json.dumps({"worktree_path": str(wt_child)}), capture_output=True, text=True, timeout=5, check=False)
        assert r_hint.returncode == 0 and "parent repo has `.venv`" in r_hint.stdout, r_hint.stdout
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

        # 5. memory_commit.py ignores read-only memory_* tools and non-dict args, commits mutating memory_write
        mc_spec = importlib.util.spec_from_file_location("mc_hard_mod", HERE / "memory_commit.py")
        assert mc_spec and mc_spec.loader
        mc_mod = importlib.util.module_from_spec(mc_spec)
        mc_spec.loader.exec_module(mc_mod)
        ms = tmp / "mc_store"
        ms.mkdir()
        git(ms, "init", "-q")
        git(ms, "config", "user.email", "test@example.com")
        git(ms, "config", "user.name", "Test")
        (ms / "init.md").write_text("init\n", encoding="utf-8")
        git(ms, "add", "init.md")
        git(ms, "commit", "-q", "-m", "init")
        (ms / "dirty.md").write_text("dirty\n", encoding="utf-8")
        with unittest.mock.patch.dict(os.environ, {"APPFORGE_MEMORY_DIR": str(ms)}):
            mc_mod.handle_event({"toolCall": {"name": "memory_recall", "args": {"query": "x"}}})
            mc_mod.handle_event({"toolCall": {"name": "mcp_appforge_memory_read", "args": ["bad"]}})
            st_ro = subprocess.run(["git", "-C", str(ms), "status", "--porcelain"], capture_output=True, text=True, check=True).stdout
            assert "dirty.md" in st_ro, f"read-only tool committed dirty file: {st_ro}"
            mc_mod.handle_event({"toolCall": {"name": "memory_write", "args": {"title": "Saved"}}})
            st_wr = subprocess.run(["git", "-C", str(ms), "status", "--porcelain"], capture_output=True, text=True, check=True).stdout
            assert st_wr.strip() == "", f"memory_write did not commit: {st_wr}"

        # 6. _commit_linters._check_frontmatter_hygiene rejects mismatched quotes and accepts block scalars & matched quotes
        if str(HERE) not in sys.path:
            sys.path.insert(0, str(HERE))
        import _commit_linters as cl_mod

        assert cl_mod._check_frontmatter_hygiene("s/SKILL.md", "---\nname: s\ndescription: \"Foo: bar'\n---\n") is not None
        assert cl_mod._check_frontmatter_hygiene("s/SKILL.md", "---\nname: s\ndescription: >-\n  Foo: bar\n---\n") is None
        assert cl_mod._check_frontmatter_hygiene("s/SKILL.md", "---\nname: s\ndescription: >+\n  Foo: bar\n---\n") is None
        assert cl_mod._check_frontmatter_hygiene("s/SKILL.md", "---\nname: s\ndescription: \"Foo: bar\"\n---\n") is None
