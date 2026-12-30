"""Frozen mechanical verification suite for AgenticContext Improvements 1-6.

Run: python3 -I scripts/verify_improvements.py
"""
from __future__ import annotations

import datetime
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
EMAIL = "96058912+MateuszM02@users.noreply.github.com"
TOKEN = "ghp_" + "a1B2" * 9

results = []


def check(name, fn):
    try:
        fn()
        results.append((name, True, ""))
        print(f"PASS {name}")
    except Exception as e:
        results.append((name, False, str(e)))
        print(f"FAIL {name}: {e}")


def load_mod(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def init_git(d: Path, email: str = EMAIL) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    for a in (["init", "-q"], ["config", "user.email", email], ["config", "user.name", "t"],
              ["commit", "-q", "--allow-empty", "-m", "init"]):
        subprocess.run(["git", "-C", str(d), *a], check=True)
    return d


def run_pretool_agy(name: str, args: dict, cwd: Path, env: dict | None = None) -> dict:
    payload = json.dumps({"hookEventName": "PreToolUse", "toolCall": {"name": name, "args": args}, "cwd": str(cwd)}).encode()
    r = subprocess.run([sys.executable, "-I", str(REPO / "hooks" / "pretool.py")], input=payload,
                       env=env, capture_output=True)
    assert r.returncode == 0, f"pretool exit {r.returncode}: {r.stderr.decode(errors='replace')}"
    return json.loads(r.stdout.decode("utf-8"))


# ---- I1: RTK output compression bridge for Antigravity ----

def check_i1_rtk_antigravity_bridge():
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        bin_dir = tmp / "bin"
        bin_dir.mkdir()
        fake_rtk = bin_dir / "rtk"
        fake_rtk.write_text(
            "#!/bin/sh\n"
            "if [ \"$1\" = \"rewrite\" ]; then\n"
            "  cmd=\"$2\"\n"
            "  case \"$cmd\" in\n"
            "    \"git status\") printf '%s\\n' 'rtk git status'; exit 0 ;;\n"
            "    \"echo hi\") exit 1 ;;\n"
            "    \"failing_cmd\") exit 2 ;;\n"
            "  esac\n"
            "fi\n"
            "exit 1\n",
            encoding="utf-8",
        )
        fake_rtk.chmod(0o755)
        env_with_rtk = dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")

        if os.name == "nt":
            # Antigravity rtk/quiet rewrites are intentionally disabled on Windows (POSIX quoting).
            assert run_pretool_agy("run_command", {"CommandLine": "git status"}, tmp, env=env_with_rtk) == {"decision": "allow"}
            assert run_pretool_agy("run_command", {"CommandLine": "npm test"}, tmp, env=env_with_rtk) == {"decision": "allow"}
            assert run_pretool_agy("run_command", {"CommandLine": "rm -rf ~"}, tmp, env=env_with_rtk).get("decision") == "deny"
            return

        # git status -> rtk git status
        out = run_pretool_agy("run_command", {"CommandLine": "git status"}, tmp, env=env_with_rtk)
        assert out.get("decision") == "allow", out
        assert out.get("overwrite", {}).get("CommandLine") == "rtk git status", f"expected rtk rewrite, got {out}"

        # # raw skips rtk rewrite
        out_raw = run_pretool_agy("run_command", {"CommandLine": "git status # raw"}, tmp, env=env_with_rtk)
        assert out_raw == {"decision": "allow"}, f"# raw should skip overwrite, got {out_raw}"

        # already rtk -> no double rewrite
        out_rtk = run_pretool_agy("run_command", {"CommandLine": "rtk git status"}, tmp, env=env_with_rtk)
        assert out_rtk == {"decision": "allow"}, f"already rtk should skip overwrite, got {out_rtk}"

        # npm test -> quiet.py (not rtk), zero overlap
        out_npm = run_pretool_agy("run_command", {"CommandLine": "npm test"}, tmp, env=env_with_rtk)
        assert out_npm.get("decision") == "allow"
        rw_npm = out_npm.get("overwrite", {}).get("CommandLine", "")
        assert "quiet.py" in rw_npm and not rw_npm.startswith("rtk "), f"npm test should go to quiet.py: {out_npm}"

        # non-zero exit from rtk -> fail open
        out_echo = run_pretool_agy("run_command", {"CommandLine": "echo hi"}, tmp, env=env_with_rtk)
        assert out_echo == {"decision": "allow"}, f"echo hi should fail-open, got {out_echo}"

        # rm -rf ~ -> safety guard still denies before rtk
        out_deny = run_pretool_agy("run_command", {"CommandLine": "rm -rf ~"}, tmp, env=env_with_rtk)
        assert out_deny.get("decision") == "deny", f"rm -rf ~ should still deny: {out_deny}"

        # PATH lacking rtk -> clean allow without crashing
        env_no_rtk = {k: v for k, v in os.environ.items() if k != "PATH"}
        env_no_rtk["PATH"] = str(tmp / "empty_bin")
        out_plain = run_pretool_agy("run_command", {"CommandLine": "git status"}, tmp, env=env_no_rtk)
        assert out_plain == {"decision": "allow"}, f"without rtk should allow cleanly: {out_plain}"


# ---- I2: PreCompact + SessionStart checkpoint/recovery hooks ----

def check_i2_precompact_and_session_start():
    precompact = REPO / "hooks" / "precompact.py"
    session_start = REPO / "hooks" / "session_start.py"
    assert precompact.is_file(), "missing hooks/precompact.py"
    assert session_start.is_file(), "missing hooks/session_start.py"

    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        ws = init_git(tmp / "ws")
        (ws / "PLAN.md").write_text("# Plan\nVerify with pytest\n", encoding="utf-8")
        (ws / "src").mkdir()
        (ws / "src" / "app.py").write_text("print('dirty')\n", encoding="utf-8")

        ev_pc = json.dumps({"cwd": str(ws)})
        r_pc = subprocess.run([sys.executable, "-I", str(precompact)], input=ev_pc, capture_output=True, text=True)
        assert r_pc.returncode == 0, f"precompact failed: {r_pc.stderr}"
        out_pc = r_pc.stdout
        assert "PLAN.md" in out_pc and "src/app.py" in out_pc, f"precompact missing plan/dirty files: {out_pc!r}"
        assert any(w in out_pc.lower() for w in ("verify", "decision", "plan")), f"missing guidance: {out_pc!r}"

        # Empty store for isolated handoff test
        empty_store = tmp / "empty_store"
        empty_store.mkdir()
        env_empty = dict(os.environ, APPFORGE_MEMORY_DIR=str(empty_store))

        # Handoff present
        (ws / ".agentic-handoff.md").write_text("Resume Auth migration; verify via npm test.\n", encoding="utf-8")
        ev_ss_agy = json.dumps({"workspacePath": str(ws)})
        r_agy = subprocess.run([sys.executable, "-I", str(session_start), "--format", "agy"],
                               input=ev_ss_agy, env=env_empty, capture_output=True, text=True)
        assert r_agy.returncode == 0, f"session_start agy failed: {r_agy.stderr}"
        parsed_agy = json.loads(r_agy.stdout)
        injected = parsed_agy["injectSteps"][0]["systemMessage"]["systemMessage"]
        assert "Resume Auth migration" in injected, f"missing handoff in agy output: {injected!r}"

        ev_ss_cl = json.dumps({"cwd": str(ws)})
        r_cl = subprocess.run([sys.executable, "-I", str(session_start), "--format", "claude"],
                              input=ev_ss_cl, env=env_empty, capture_output=True, text=True)
        assert r_cl.returncode == 0, f"session_start claude failed: {r_cl.stderr}"
        assert "Resume Auth migration" in r_cl.stdout, f"missing handoff in claude output: {r_cl.stdout!r}"

        # Secret inside .agentic-handoff.md must never leak
        (ws / ".agentic-handoff.md").write_text(f"Leaked token={TOKEN}\n", encoding="utf-8")
        r_sec = subprocess.run([sys.executable, "-I", str(session_start), "--format", "agy"],
                               input=ev_ss_agy, env=env_empty, capture_output=True, text=True)
        assert r_sec.returncode == 0 and TOKEN not in r_sec.stdout, f"secret leaked: {r_sec.stdout!r}"

        # Empty workspace + empty store + empty HOME (no installed agents) -> {}
        empty_ws = tmp / "empty_ws"
        empty_ws.mkdir()
        empty_home = tmp / "empty_home"
        empty_home.mkdir()
        env_empty_home = dict(env_empty, HOME=str(empty_home), USERPROFILE=str(empty_home))
        r_emp = subprocess.run([sys.executable, "-I", str(session_start), "--format", "agy"],
                               input=json.dumps({"workspacePath": str(empty_ws)}),
                               env=env_empty_home, capture_output=True, text=True)
        assert r_emp.returncode == 0 and json.loads(r_emp.stdout) == {}, f"expected {{}}, got {r_emp.stdout!r}"

        # Dynamic agent discovery (loose + plugin dirs, secret filtering, <= 15 lines with memory)
        ag_home = tmp / "ag_home"
        (ag_home / ".gemini" / "config" / "agents").mkdir(parents=True)
        (ag_home / ".gemini" / "config" / "plugins" / "demo" / "agents").mkdir(parents=True)
        (ag_home / ".claude" / "agents").mkdir(parents=True)
        for p, body in (
            (ag_home / ".gemini" / "config" / "agents" / "ai-detector.md",
             "---\nname: ai-detector\ndescription: Detects AI prose. Call to check drafts.\n---\nBody\n"),
            (ag_home / ".gemini" / "config" / "agents" / "leaky.md",
             f"---\nname: leaky\ndescription: bad {TOKEN}\n---\nBody\n"),
            (ag_home / ".gemini" / "config" / "plugins" / "demo" / "agents" / "text-humanizer.md",
             "---\nname: text-humanizer\ndescription: Rewrites AI prose. Call to humanize.\n---\nBody\n"),
            (ag_home / ".claude" / "agents" / "ai-detector.md",
             "---\nname: ai-detector\ndescription: Claude detector. Call to check drafts.\n---\nBody\n"),
        ):
            p.write_text(body, encoding="utf-8")
        env_ag = dict(env_empty, HOME=str(ag_home), USERPROFILE=str(ag_home))
        r_da = subprocess.run([sys.executable, "-I", str(session_start), "--format", "agy"],
                              input=json.dumps({"workspacePath": str(empty_ws)}),
                              env=env_ag, capture_output=True, text=True)
        assert r_da.returncode == 0, r_da.stderr
        da_msg = json.loads(r_da.stdout)["injectSteps"][0]["systemMessage"]["systemMessage"]
        assert "ai-detector" in da_msg and "text-humanizer" in da_msg, da_msg
        assert "leaky" not in da_msg and TOKEN not in da_msg, da_msg
        assert len(da_msg.splitlines()) <= 15, f"too long ({len(da_msg.splitlines())} lines):\n{da_msg}"
        r_dc = subprocess.run([sys.executable, "-I", str(session_start), "--format", "claude"],
                              input=json.dumps({"cwd": str(empty_ws)}),
                              env=env_ag, capture_output=True, text=True)
        assert r_dc.returncode == 0 and "Claude detector" in r_dc.stdout, r_dc.stdout

        # >8 agents truncation + multiline name collapse + combined memory+agents <= 15 lines
        many_home = tmp / "many_home"
        many_dir = many_home / ".gemini" / "config" / "agents"
        many_dir.mkdir(parents=True)
        for idx in range(10):
            (many_dir / f"a{idx}.md").write_text(
                f"---\nname: agent-{idx}\ndescription: Desc {idx}. Call when needed.\n---\nBody\n", encoding="utf-8"
            )
        (many_dir / "multi.md").write_text(
            "---\nname: \"multi\\nline\"\ndescription: Multi desc. Call when needed.\n---\nBody\n", encoding="utf-8"
        )
        mem_store = tmp / "mem_store"
        (mem_store / "global" / "episodic").mkdir(parents=True)
        cli = str(REPO / "scripts" / "memory_store.py")
        subprocess.run([sys.executable, "-I", cli, "--store", str(mem_store), "write",
                        "--kind", "lesson", "--title", "Compact line budget", "--body", "Check <= 15"], check=True)
        env_many = dict(os.environ, HOME=str(many_home), USERPROFILE=str(many_home), APPFORGE_MEMORY_DIR=str(mem_store))
        r_many = subprocess.run([sys.executable, "-I", str(session_start), "--format", "agy"],
                                input=json.dumps({"workspacePath": str(empty_ws)}),
                                env=env_many, capture_output=True, text=True)
        assert r_many.returncode == 0, r_many.stderr
        many_msg = json.loads(r_many.stdout)["injectSteps"][0]["systemMessage"]["systemMessage"]
        assert "more installed agents)" in many_msg, many_msg
        assert "multi\nline" not in many_msg, many_msg
        assert len(many_msg.splitlines()) <= 15, f"combined too long ({len(many_msg.splitlines())} lines):\n{many_msg}"


# ---- I3: agent-memory BM25, decay, near-duplicate merge, consolidate/archive ----

def check_i3_memory_bm25_decay_dedupe_consolidate():
    cli = str(REPO / "scripts" / "memory_store.py")
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        store = tmp / "store"
        (store / "global" / "episodic").mkdir(parents=True)

        def run_cli(*args):
            r = subprocess.run([sys.executable, "-I", cli, "--store", str(store), *args],
                               capture_output=True, text=True)
            assert r.returncode == 0, f"{args} failed: {r.stderr}\n{r.stdout}"
            return r

        now = datetime.datetime.now(datetime.timezone.utc)
        old_ts = (now - datetime.timedelta(days=730)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        new_ts = now.strftime("%Y-%m-%dT%H:%M:%S.000Z")

        def plant(hid, title, body, ts, pinned=False, tags="lesson"):
            (store / "global" / "episodic" / f"{hid}.md").write_text(
                f"---\n"
                f"id: {hid}\n"
                f"created: \"{ts}\"\n"
                f"last_retrieved: \"{ts}\"\n"
                f"retrieval_count: 0\n"
                f"strength: 1\n"
                f"half_life_days: 365\n"
                f"layer: episodic\n"
                f"tags: [{tags}]\n"
                f"emotional_valence: neutral\n"
                f"outcome_positive: 0\n"
                f"outcome_negative: 0\n"
                f"pinned: {'true' if pinned else 'false'}\n"
                f"confidence: verified\n"
                f"---\n\n{title}\n\n{body}\n",
                encoding="utf-8",
            )

        # 1. Time decay (pinned vs unpinned)
        plant("mem_old000000001", "Old quorum note", "Distributed quorum protocol details.", old_ts, pinned=False)
        plant("mem_new000000002", "Fresh quorum note", "Distributed quorum protocol details.", new_ts, pinned=False)
        plant("mem_pin000000003", "Pinned old item", "Pinned ancient wisdom stays strong.", old_ts, pinned=True)

        listed = {it["id"].split(":")[-1]: it for it in json.loads(run_cli("list", "--json").stdout)}
        assert listed["mem_old000000001"]["strength"] < 0.35, f"old unpinned did not decay: {listed['mem_old000000001']}"
        assert listed["mem_new000000002"]["strength"] >= 0.95, f"fresh item wrong strength: {listed['mem_new000000002']}"
        assert listed["mem_pin000000003"]["strength"] == 1.0, f"pinned decayed: {listed['mem_pin000000003']}"

        # 2. BM25 ranking
        filler = " ".join(["background"] * 80)
        plant("mem_bm25_short01", "Quorum consensus", "Quorum elections require strict quorum validation.", new_ts)
        plant("mem_bm25_long002", "Verbose architecture log", f"Mention quorum once here. {filler}", new_ts)
        plant("mem_bm25_decayed", "Quorum legacy note", "Quorum consensus in old cluster.", old_ts)

        recalled = [it["id"].split(":")[-1] for it in json.loads(run_cli("recall", "quorum", "--json").stdout)]
        assert recalled[0] == "mem_bm25_short01", f"BM25 should rank dense short doc first: {recalled}"
        assert recalled.index("mem_bm25_short01") < recalled.index("mem_bm25_long002"), recalled
        assert recalled.index("mem_new000000002") < recalled.index("mem_old000000001"), recalled

        # 3. Near-duplicate merge on write
        id1 = run_cli("write", "--kind", "pattern", "--title", "Use Vitest for unit tests",
                      "--body", "Run vitest run in CI for fast deterministic checks.").stdout.strip()
        before_files = len(list((store / "global" / "episodic").glob("mem_*.md")))
        id2 = run_cli("write", "--kind", "pattern", "--title", "Use Vitest for unit tests!",
                      "--body", "Run vitest run in CI for fast deterministic checks").stdout.strip()
        after_files = len(list((store / "global" / "episodic").glob("mem_*.md")))
        assert id2 == id1, f"near-duplicate write should return first ID {id1}, got {id2}"
        assert after_files == before_files, "near-duplicate write created a new file"
        twin_md = (store / "global" / "episodic" / f"{id1.split(':')[1]}.md").read_text(encoding="utf-8")
        assert "outcome_positive: 1" in twin_md, f"twin outcome_positive not incremented:\n{twin_md}"

        # 4. Consolidate + archive eviction
        plant("mem_dup_a0000001", "Consolidate Vitest workflow", "Always run vitest run in CI before push.", new_ts)
        plant("mem_dup_b0000002", "Consolidate Vitest workflow", "Always run vitest run in CI before push!", old_ts)
        for k in range(5):
            plant(f"mem_extra00000{k}", f"Extra topic {k}", f"Distinct content block {k}", old_ts)

        cons = json.loads(run_cli("consolidate", "--max-entries", "3", "--json").stdout)
        assert cons.get("merged"), f"consolidate should report merged duplicates: {cons}"
        remaining = json.loads(run_cli("list", "--json").stdout)
        assert len(remaining) <= 3, f"expected <= 3 active entries after consolidate, got {len(remaining)}"
        assert any(it["id"].split(":")[-1] == "mem_pin000000003" for it in remaining), "pinned entry evicted"
        arch_files = list((store / "archive").glob("*.md"))
        assert arch_files, "expected archive/<yyyy-mm>.md created on eviction"
        arch_txt = arch_files[0].read_text(encoding="utf-8")
        assert "## " in arch_txt, f"missing markdown heading in archive: {arch_txt[:200]}"


# ---- I4A: Automatic agent-memory CLI UX without MCP server bloat ----

def check_i4a_automatic_memory_ux():
    session_start = REPO / "hooks" / "session_start.py"
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        store = tmp / "store"
        (store / "global" / "episodic").mkdir(parents=True)
        (store / "projects" / "myproj-1234" / "episodic").mkdir(parents=True)
        ws = tmp / "MyProj"
        ws.mkdir()
        (store / "projects" / "myproj-1234" / "PROJECT.json").write_text(
            json.dumps({"key": "myproj-1234", "name": "MyProj", "dir": str(ws), "remote": None}), encoding="utf-8"
        )
        cli = str(REPO / "scripts" / "memory_store.py")
        subprocess.run([sys.executable, "-I", cli, "--store", str(store), "write",
                        "--kind", "lesson", "--title", "Global Polish rule", "--body", "Reply concisely"], check=True)
        subprocess.run([sys.executable, "-I", cli, "--store", str(store), "write",
                        "--kind", "decision", "--scope", "project", "--project", "myproj-1234",
                        "--title", "Project Postgres choice", "--body", "Use pgvector"], check=True)

        env = dict(os.environ, APPFORGE_MEMORY_DIR=str(store))
        r_agy = subprocess.run([sys.executable, "-I", str(session_start), "--format", "agy"],
                               input=json.dumps({"workspacePath": str(ws)}),
                               env=env, capture_output=True, text=True)
        assert r_agy.returncode == 0
        msg = json.loads(r_agy.stdout)["injectSteps"][0]["systemMessage"]["systemMessage"]
        assert len(msg.splitlines()) <= 15, f"session_start memory block too long ({len(msg.splitlines())} lines):\n{msg}"
        assert "agent-memory recall" in msg, f"missing CLI recall hint:\n{msg}"
        assert "Project Postgres choice" in msg, f"missing matching project title:\n{msg}"
        assert "Global Polish rule" in msg, f"missing global title:\n{msg}"

        r_cl = subprocess.run([sys.executable, "-I", str(session_start), "--format", "claude"],
                              input=json.dumps({"cwd": str(ws)}),
                              env=env, capture_output=True, text=True)
        assert r_cl.returncode == 0 and "Project Postgres choice" in r_cl.stdout

        # memory-archive SKILL.md documents agent-memory commands
        skill = (REPO / ".rulesync" / "skills" / "memory-archive" / "SKILL.md").read_text(encoding="utf-8")
        for cmd in ("agent-memory recall", "agent-memory write", "agent-memory sync", "agent-memory consolidate"):
            assert cmd in skill, f"memory-archive SKILL.md missing {cmd!r}"

        # PostToolUse memory_commit.py matches CLI writes on Bash & run_command and skips unrelated commands
        git_store_repo = init_git(tmp / "mem_repo")
        sdir = git_store_repo / "memory-engine" / "store"
        sdir.mkdir(parents=True)
        (sdir / "m1.md").write_text("one\n")
        env2 = dict(os.environ, APPFORGE_MEMORY_DIR=str(sdir))

        ev_bash = json.dumps({"tool_name": "Bash",
                              "tool_input": {"command": 'agent-memory write --kind lesson --title "CLI hook test" --body "ok"'}})
        subprocess.run([sys.executable, "-I", str(REPO / "hooks" / "memory_commit.py")], input=ev_bash, env=env2, text=True, check=True)
        log1 = subprocess.run(["git", "-C", str(git_store_repo), "log", "-1", "--name-only", "--format=%s"],
                              capture_output=True, text=True).stdout
        assert "CLI hook test" in log1 and "memory-engine/store/m1.md" in log1, f"Bash CLI commit failed: {log1!r}"

        (sdir / "m2.md").write_text("two\n")
        ev_agy = json.dumps({"hookEventName": "PostToolUse",
                             "toolCall": {"name": "run_command",
                                          "args": {"CommandLine": 'agent-memory write --kind lesson --title "AGY CLI test" --body "ok"'}}})
        r_mc_agy = subprocess.run([sys.executable, "-I", str(REPO / "hooks" / "memory_commit.py")],
                                  input=ev_agy, env=env2, capture_output=True, text=True, check=True)
        assert json.loads(r_mc_agy.stdout) == {}
        log2 = subprocess.run(["git", "-C", str(git_store_repo), "log", "-1", "--name-only", "--format=%s"],
                              capture_output=True, text=True).stdout
        assert "AGY CLI test" in log2 and "memory-engine/store/m2.md" in log2, f"AGY CLI commit failed: {log2!r}"

        (sdir / "m3.md").write_text("three\n")
        ev_noop = json.dumps({"tool_name": "Bash", "tool_input": {"command": "echo hello"}})
        subprocess.run([sys.executable, "-I", str(REPO / "hooks" / "memory_commit.py")], input=ev_noop, env=env2, text=True, check=True)
        st_noop = subprocess.run(["git", "-C", str(git_store_repo), "status", "--porcelain", "memory-engine/store/m3.md"],
                                 capture_output=True, text=True).stdout
        assert "m3.md" in st_noop, "unrelated command should not trigger git commit"


# ---- I5: OS-specific machine.md rules ----

def check_i5_os_specific_machine_rules():
    inst = load_mod("inst_i5", REPO / "install.py")
    mac_md = inst.render_machine_rules(platform_name="darwin", which_fn=lambda c: f"/opt/homebrew/bin/{c}" if c in ("rg", "gh", "node", "python3", "rtk") else None)
    assert "Windows 11" not in mac_md and "Git Bash" not in mac_md and "msys64" not in mac_md and "Windows launcher" not in mac_md, mac_md
    assert "macOS" in mac_md and "`rg`" in mac_md, mac_md

    win_md = inst.render_machine_rules(platform_name="win32", which_fn=lambda c: f"C:/bin/{c}" if c in ("gh", "node", "python") else None)
    assert "Windows" in win_md and "Git Bash" in win_md and "PYTHONIOENCODING=utf-8" in win_md, win_md

    with tempfile.TemporaryDirectory() as d:
        home = Path(d)
        r = subprocess.run([sys.executable, "-I", str(REPO / "install.py"), "--home", str(home)],
                           cwd=REPO, capture_output=True, text=True)
        assert r.returncode == 0, f"install --home failed: {r.stderr}"
        m_cl = (home / ".claude" / "rules" / "machine.md").read_text(encoding="utf-8")
        m_ag = (home / ".gemini" / "config" / "rules" / "machine.md").read_text(encoding="utf-8")
        assert m_cl == m_ag, "Claude and Antigravity machine.md differ"
        if sys.platform == "darwin":
            assert "macOS" in m_cl and "Windows 11" not in m_cl, f"unexpected installed machine.md:\n{m_cl}"
        elif sys.platform.startswith("win"):
            assert "Windows" in m_cl, f"unexpected installed machine.md:\n{m_cl}"
        else:
            assert "Linux" in m_cl, f"unexpected installed machine.md:\n{m_cl}"


# ---- I6: backup321 common-folder sync, conflict reconciliation, SessionEnd/Stop ----

def check_i6_backup321_sync_and_session_end():
    ms = load_mod("ms_i6", REPO / "scripts" / "memory_store.py")
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)

        # 1. Store path resolution precedence
        assert ms.resolve_default_memory_dir(
            home=tmp, env={"APPFORGE_MEMORY_DIR": str(tmp / "explicit"), "BACKUP321_COMMON_DIR": str(tmp / "c")}
        ) == (tmp / "explicit").resolve()

        assert ms.resolve_default_memory_dir(
            home=tmp, env={"BACKUP321_COMMON_DIR": str(tmp / "common_override")}
        ) == (tmp / "common_override" / "agentic-memory").resolve()

        bhome = tmp / "b321home"
        bhome.mkdir()
        custom_root = tmp / "my321"
        (custom_root / "common").mkdir(parents=True)
        (bhome / "config.json").write_text(json.dumps({"localRoot": str(custom_root)}), encoding="utf-8")
        assert ms.resolve_default_memory_dir(
            home=tmp, env={"BACKUP321_HOME": str(bhome)}
        ) == (custom_root / "common" / "agentic-memory").resolve()

        def_home = tmp / "defhome"
        (def_home / "backup321" / "common").mkdir(parents=True)
        assert ms.resolve_default_memory_dir(home=def_home, env={"BACKUP321_HOME": str(tmp / "missing_bhome")}) == (
            def_home / "backup321" / "common" / "agentic-memory"
        ).resolve()

        absent_home = tmp / "absent"
        absent_home.mkdir()
        assert ms.resolve_default_memory_dir(home=absent_home, env={"BACKUP321_HOME": str(tmp / "missing_bhome")}) == (
            REPO / "memory-engine" / "store"
        ).resolve()

        # 2. install.py --home detects <home>/backup321/common
        inst_home = tmp / "inst_b321"
        (inst_home / "backup321" / "common").mkdir(parents=True)
        clean_env = {k: v for k, v in os.environ.items() if k not in ("APPFORGE_MEMORY_DIR", "BACKUP321_COMMON_DIR", "BACKUP321_HOME")}
        clean_env["BACKUP321_HOME"] = str(tmp / "no_bhome")
        r_inst = subprocess.run([sys.executable, "-I", str(REPO / "install.py"), "--home", str(inst_home)],
                                cwd=REPO, env=clean_env, capture_output=True, text=True)
        assert r_inst.returncode == 0, f"install with backup321 failed: {r_inst.stderr}"
        cs = json.loads((inst_home / ".claude" / "settings.json").read_text(encoding="utf-8"))
        expected_dir = (inst_home / "backup321" / "common" / "agentic-memory").resolve().as_posix()
        assert cs["env"]["APPFORGE_MEMORY_DIR"] == expected_dir, f"expected {expected_dir}, got {cs['env']['APPFORGE_MEMORY_DIR']}"

        # Verify lifecycle hooks wired & cleanly uninstalled
        for ev in ("PreToolUse", "PostToolUse", "PreCompact", "SessionStart", "Stop", "SessionEnd"):
            assert cs.get("hooks", {}).get(ev), f"missing Claude hook {ev}: {cs.get('hooks')}"
        gh = json.loads((inst_home / ".gemini" / "config" / "hooks.json").read_text(encoding="utf-8"))
        for ev in ("SessionStart", "Stop"):
            entries = gh.get("rulesync", {}).get(ev)
            assert isinstance(entries, list) and entries and isinstance(entries[0], dict) and "command" in entries[0], (
                f"Antigravity {ev} must be flat handler array: {entries}"
            )
        r_un = subprocess.run([sys.executable, "-I", str(REPO / "uninstall.py"), "--home", str(inst_home)],
                              cwd=REPO, capture_output=True, text=True)
        assert r_un.returncode == 0, f"uninstall failed: {r_un.stderr}"
        assert not (inst_home / ".claude" / "settings.json").exists(), "claude settings not cleaned"
        assert not (inst_home / ".gemini" / "config" / "hooks.json").exists(), "agy hooks not cleaned"

        # 3. backup321 *.conflict* reconciliation
        sync_store = tmp / "sync_store"
        ep = sync_store / "global" / "episodic"
        ep.mkdir(parents=True)
        (sync_store / "INDEX.md").write_text("stale index\n", encoding="utf-8")
        (sync_store / "INDEX.md.conflict1").write_text("old index\n", encoding="utf-8")
        (sync_store / "global" / "hippo.db").write_text("stale db", encoding="utf-8")
        (sync_store / "global" / "hippo.db.conflict1").write_text("old db", encoding="utf-8")
        (sync_store / "global" / "stats.json").write_text(json.dumps({
            "total_remembered": 5, "total_recalled": 2, "total_forgotten": 1, "consolidation_runs": [],
        }), encoding="utf-8")
        (sync_store / "global" / "stats.json.conflict1").write_text(json.dumps({
            "total_remembered": 3, "total_recalled": 7, "total_forgotten": 4, "consolidation_runs": ["2026-12-01"],
        }), encoding="utf-8")

        def write_mem(path: Path, hid: str, title: str, body: str, pinned: bool = False):
            path.write_text(
                f"---\nid: {hid}\ncreated: \"2026-12-01T00:00:00.000Z\"\nlast_retrieved: \"2026-12-05T00:00:00.000Z\"\n"
                f"retrieval_count: 1\nstrength: 1\nhalf_life_days: 365\nlayer: episodic\ntags: [lesson]\n"
                f"emotional_valence: neutral\noutcome_positive: 0\noutcome_negative: 0\npinned: {'true' if pinned else 'false'}\n---\n\n"
                f"{title}\n\n{body}\n",
                encoding="utf-8",
            )

        # Duplicate conflict: base unpinned, conflict1 pinned -> merged keeps pinned: true
        write_mem(ep / "mem_aaa111222333.md", "mem_aaa111222333", "Duplicate Sync Rule",
                  "Always validate schema before deployment in CI.", pinned=False)
        write_mem(ep / "mem_aaa111222333.md.conflict1", "mem_aaa111222333", "Duplicate Sync Rule",
                  "Always validate schema before deployment in CI!", pinned=True)

        # Distinct conflict: different content -> preserve BOTH!
        write_mem(ep / "mem_bbb111222333.md", "mem_bbb111222333", "Machine A Decision",
                  "Machine A chose SQLite WAL mode for local cache telemetry.")
        write_mem(ep / "mem_bbb111222333.md.conflict1", "mem_bbb111222333", "Machine B Pitfall",
                  "Machine B discovered Chromium sandbox flag fails under root.")

        # Orphan conflict: base missing -> promote
        write_mem(ep / "mem_ccc111222333.md.conflict1", "mem_ccc111222333", "Orphan Promoted Entry",
                  "Recovered cleanly from offline external drive sync.")

        cli = str(REPO / "scripts" / "memory_store.py")
        r_sync = subprocess.run([sys.executable, "-I", cli, "--store", str(sync_store), "sync", "--json"],
                                capture_output=True, text=True)
        assert r_sync.returncode == 0, f"sync failed: {r_sync.stderr}\n{r_sync.stdout}"
        assert not list(sync_store.rglob("*.conflict*")), f"leftover conflict files: {list(sync_store.rglob('*.conflict*'))}"

        stats = json.loads((sync_store / "global" / "stats.json").read_text(encoding="utf-8"))
        assert stats["total_remembered"] == 5 and stats["total_recalled"] == 7 and stats["total_forgotten"] == 4, stats
        assert stats["consolidation_runs"] == ["2026-12-01"], stats

        aaa = (ep / "mem_aaa111222333.md").read_text(encoding="utf-8")
        assert "pinned: true" in aaa, f"merged duplicate lost pinned=true:\n{aaa}"
        assert (ep / "mem_ccc111222333.md").is_file(), "orphan conflict was not promoted"
        assert not (sync_store / "global" / "hippo.db").exists(), "stale hippo.db was not invalidated"

        all_titles = {it["title"] for it in json.loads(
            subprocess.run([sys.executable, "-I", cli, "--store", str(sync_store), "list", "--json"],
                           capture_output=True, text=True, check=True).stdout
        )}
        for expected_title in ("Duplicate Sync Rule", "Machine A Decision", "Machine B Pitfall", "Orphan Promoted Entry"):
            assert expected_title in all_titles, f"missing {expected_title} in {all_titles}"
        idx_txt = (sync_store / "INDEX.md").read_text(encoding="utf-8")
        assert "Machine B Pitfall" in idx_txt and "Orphan Promoted Entry" in idx_txt

        # 4. hooks/session_end.py reconciles conflict non-blockingly for Claude & Antigravity
        (sync_store / "INDEX.md.conflict1").write_text("conflict\n", encoding="utf-8")
        (sync_store / "INDEX.md").unlink()
        env_se = dict(
            os.environ,
            APPFORGE_MEMORY_DIR=str(sync_store),
            AGENTIC_STOP_WATERMARK_FILE=str(tmp / "stop-watermarks.json"),
        )
        r_se_agy = subprocess.run([sys.executable, "-I", str(REPO / "hooks" / "session_end.py"), "--format", "agy"],
                                  input=json.dumps({"terminationReason": "done"}),
                                  env=env_se, capture_output=True, text=True)
        assert r_se_agy.returncode == 0 and json.loads(r_se_agy.stdout) == {}, f"session_end agy: {r_se_agy.stdout!r} {r_se_agy.stderr!r}"
        assert not (sync_store / "INDEX.md.conflict1").exists() and (sync_store / "INDEX.md").is_file()

        (sync_store / "INDEX.md.conflict2").write_text("conflict2\n", encoding="utf-8")
        r_se_cl = subprocess.run([sys.executable, "-I", str(REPO / "hooks" / "session_end.py"), "--format", "claude", "--event", "session_end"],
                                 input="{}", env=env_se, capture_output=True, text=True)
        assert r_se_cl.returncode == 0 and not (sync_store / "INDEX.md.conflict2").exists()
        assert not r_se_cl.stdout.strip()

        # 5. End-of-turn memory reflection on Stop (guarded against loops, errors, headless tempdir, and already-saved turns)
        agy_tx = tmp / "agy_transcript.jsonl"
        agy_tx.write_text(
            "\n".join([
                json.dumps({"step_index": 0, "type": "USER_INPUT", "content": "Fix the bug"}),
                json.dumps({"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [{"name": "edit_file", "args": {"Path": "/repo/app.py"}}]}),
            ]) + "\n",
            encoding="utf-8",
        )
        base_agy = {
            "conversationId": "conv-stop-test-1",
            "terminationReason": "NO_TOOL_CALL",
            "continuationActive": False,
            "lastUserInput": "Fix the bug",
            "cwd": "/workspace/demo-repo",
            "transcriptPath": str(agy_tx),
        }
        r1 = subprocess.run([sys.executable, "-I", str(REPO / "hooks" / "session_end.py"), "--format", "agy", "--event", "stop"],
                            input=json.dumps(base_agy), env=env_se, capture_output=True, text=True, check=True)
        out1 = json.loads(r1.stdout)
        assert out1.get("decision") == "continue" and "memory" in out1.get("reason", "").lower(), out1

        # Second Stop on same turn (even without continuationActive) is blocked by per-turn watermark, and continuationActive=True skips too
        for second_payload in (base_agy, {**base_agy, "continuationActive": True}):
            r2 = subprocess.run([sys.executable, "-I", str(REPO / "hooks" / "session_end.py"), "--format", "agy", "--event", "stop"],
                                input=json.dumps(second_payload), env=env_se, capture_output=True, text=True, check=True)
            assert json.loads(r2.stdout) == {}, r2.stdout

        # Already wrote memory this turn -> skips prompt
        agy_mem_tx = tmp / "agy_mem.jsonl"
        agy_mem_tx.write_text(
            "\n".join([
                json.dumps({"step_index": 0, "type": "USER_INPUT", "content": "Fix the bug"}),
                json.dumps({"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [{"name": "run_command", "args": {"CommandLine": "agent-memory write --kind lesson --title X --body Y"}}]}),
            ]) + "\n",
            encoding="utf-8",
        )
        r3 = subprocess.run([sys.executable, "-I", str(REPO / "hooks" / "session_end.py"), "--format", "agy", "--event", "stop"],
                            input=json.dumps({**base_agy, "conversationId": "conv-stop-test-2", "transcriptPath": str(agy_mem_tx)}),
                            env=env_se, capture_output=True, text=True, check=True)
        assert json.loads(r3.stdout) == {}, r3.stdout

        # Headless tempdir / SYSTEM INSTRUCTIONS / error termination / background tasks running (fullyIdle=False) -> skips prompt
        for skip_ev in (
            {**base_agy, "conversationId": "conv-stop-test-3", "cwd": str(tmp)},
            {**base_agy, "conversationId": "conv-stop-test-4", "lastUserInput": "SYSTEM INSTRUCTIONS:\nExtract JSON"},
            {**base_agy, "conversationId": "conv-stop-test-5", "terminationReason": "ERROR"},
            {**base_agy, "conversationId": "conv-stop-test-6", "fullyIdle": False},
        ):
            rx = subprocess.run([sys.executable, "-I", str(REPO / "hooks" / "session_end.py"), "--format", "agy", "--event", "stop"],
                                input=json.dumps(skip_ev), env=env_se, capture_output=True, text=True, check=True)
            assert json.loads(rx.stdout) == {}, f"expected skip for {skip_ev}: {rx.stdout}"

        # Claude Stop uses {"decision": "block", "reason": ...} once and stops on stop_hook_active=True
        cl_tx = tmp / "claude_transcript.jsonl"
        cl_tx.write_text(
            "\n".join([
                json.dumps({"type": "user", "message": {"role": "user", "content": "Fix test"}}),
                json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "tool_use", "name": "Edit", "input": {"file_path": "/repo/x.py"}}]}}),
            ]) + "\n",
            encoding="utf-8",
        )
        cl_ev = {"session_id": "cl-stop-1", "cwd": "/workspace/demo-repo", "transcript_path": str(cl_tx), "stop_hook_active": False}
        rc1 = subprocess.run([sys.executable, "-I", str(REPO / "hooks" / "session_end.py"), "--format", "claude", "--event", "stop"],
                             input=json.dumps(cl_ev), env=env_se, capture_output=True, text=True, check=True)
        out_c1 = json.loads(rc1.stdout)
        assert out_c1.get("decision") == "block" and "memory" in out_c1.get("reason", "").lower(), out_c1
        rc2 = subprocess.run([sys.executable, "-I", str(REPO / "hooks" / "session_end.py"), "--format", "claude", "--event", "stop"],
                             input=json.dumps({**cl_ev, "stop_hook_active": True}), env=env_se, capture_output=True, text=True, check=True)
        assert not rc2.stdout.strip(), rc2.stdout


TESTS = [
    ("I1 rtk_antigravity_bridge", check_i1_rtk_antigravity_bridge),
    ("I2 precompact_and_session_start", check_i2_precompact_and_session_start),
    ("I3 memory_bm25_decay_dedupe_consolidate", check_i3_memory_bm25_decay_dedupe_consolidate),
    ("I4a automatic_memory_ux", check_i4a_automatic_memory_ux),
    ("I5 os_specific_machine_rules", check_i5_os_specific_machine_rules),
    ("I6 backup321_sync_and_session_end", check_i6_backup321_sync_and_session_end),
]

for name, fn in TESTS:
    check(name, fn)

passed = sum(1 for _, ok, _ in results if ok)
print(f"\n{passed}/{len(results)} passed")
sys.exit(0 if passed == len(results) else 1)
