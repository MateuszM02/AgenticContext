#!/usr/bin/env python3
"""Offline regression tests for 5-agent hook adapter, repo-architect auditor, web_research CLI, and 5-agent install/uninstall roundtrip.

Run: python3 -I scripts/test_ecosystem.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def _run_py(script: Path, args: list[str], stdin_obj: dict | None = None, env_extra: dict | None = None) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    if env_extra:
        env.update(env_extra)
    data = json.dumps(stdin_obj).encode("utf-8") if stdin_obj is not None else b""
    return subprocess.run(
        [sys.executable, "-I", str(script), *args],
        input=data,
        capture_output=True,
        env=env,
        timeout=30,
    )


def test_hook_adapter() -> None:
    adapter = REPO / "hooks" / "hook_adapter.py"
    tmp = tempfile.gettempdir()

    # Codex deny + allow
    r = _run_py(
        adapter,
        ["--target", "codex", "--script", "pretool.py", "--event", "pre"],
        {"tool_name": "shell", "tool_input": {"command": "rm -rf ~"}, "cwd": tmp},
    )
    assert r.returncode == 0, r.stderr.decode()
    out = json.loads(r.stdout.decode())
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny", out

    r_ok = _run_py(
        adapter,
        ["--target", "codex", "--script", "pretool.py", "--event", "pre"],
        {"tool_name": "shell", "tool_input": {"command": "git status"}, "cwd": tmp},
    )
    assert r_ok.returncode == 0, r_ok.stderr.decode()

    # Copilot JSON-string toolArgs deny + allow
    r = _run_py(
        adapter,
        ["--target", "copilot", "--script", "pretool.py", "--event", "pre"],
        {"toolName": "run_in_terminal", "toolArgs": json.dumps({"command": "rm -rf ~"}), "cwd": tmp},
    )
    assert r.returncode == 0, r.stderr.decode()
    out = json.loads(r.stdout.decode())
    assert out["permissionDecision"] == "deny" and "guard:" in out["permissionDecisionReason"], out

    r_ok = _run_py(
        adapter,
        ["--target", "copilot", "--script", "pretool.py", "--event", "pre"],
        {"toolName": "run_in_terminal", "toolArgs": json.dumps({"command": "git status"}), "cwd": tmp},
    )
    assert json.loads(r_ok.stdout.decode())["permissionDecision"] == "allow"

    # Cursor beforeShellExecution top-level command deny + allow
    r = _run_py(
        adapter,
        ["--target", "cursor", "--script", "pretool.py", "--event", "pre"],
        {"command": "rm -rf ~", "cwd": tmp},
    )
    assert r.returncode == 0, r.stderr.decode()
    out = json.loads(r.stdout.decode())
    assert out["permission"] == "deny" and out.get("user_message") and out.get("agent_message"), out

    r_ok = _run_py(
        adapter,
        ["--target", "cursor", "--script", "pretool.py", "--event", "pre"],
        {"command": "git status", "cwd": tmp},
    )
    assert json.loads(r_ok.stdout.decode())["permission"] == "allow"

    # Codex apply_patch secret file check
    r_patch = _run_py(
        adapter,
        ["--target", "codex", "--script", "pretool.py", "--event", "pre"],
        {"tool_name": "apply_patch", "tool_input": {"patch": "*** Update File: /p/.env.local\n+X=1"}, "cwd": tmp},
    )
    assert json.loads(r_patch.stdout.decode())["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_audit_layout() -> None:
    auditor = REPO / ".rulesync" / "skills" / "repo-architect" / "scripts" / "audit_layout.py"
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        # Empty repo fails README check
        r1 = _run_py(auditor, [str(tmp), "--json"])
        assert r1.returncode == 1
        data1 = json.loads(r1.stdout.decode())
        by_id = {c["id"]: c["status"] for c in data1["checks"]}
        assert by_id["readme"] == "fail" and by_id["tests"] == "warn"

        # Well-structured repo passes all checks
        (tmp / "README.md").write_text("# Demo\n\n```sh\ngit clone https://example.com/demo\n```\n", encoding="utf-8")
        (tmp / "AGENTS.md").write_text("# Rules\n\nVerify: `pytest`\n", encoding="utf-8")
        (tmp / ".gitignore").write_text(".env\n", encoding="utf-8")
        (tmp / "tests").mkdir()
        (tmp / "tests" / "test_ok.py").write_text("def test_ok(): assert True\n", encoding="utf-8")
        for fn in ("install.sh", "install.ps1", "uninstall.sh", "uninstall.ps1"):
            (tmp / fn).write_text("# ok\n", encoding="utf-8")
        r2 = _run_py(auditor, [str(tmp), "--json"])
        assert r2.returncode == 0, r2.stdout.decode()
        data2 = json.loads(r2.stdout.decode())
        assert all(c["status"] == "ok" for c in data2["checks"]), data2["checks"]


def test_web_research_cli_help() -> None:
    wr = REPO / "scripts" / "web_research.py"
    r = _run_py(wr, ["--help"])
    assert r.returncode == 0 and "search" in r.stdout.decode() and "fetch" in r.stdout.decode()


def test_upgrade_loop_metrics_and_compare() -> None:
    metrics_script = REPO / ".rulesync" / "skills" / "upgrade-loop" / "scripts" / "repo_metrics.py"
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        src = tmp / "src"
        src.mkdir()
        (src / "a.py").write_text(
            "def helper(x):\n    if x > 0:\n        for i in range(x):\n            if i % 2 == 0 and i > 1:\n                return i\n    return 0\n",
            encoding="utf-8",
        )
        (src / "b.py").write_text(
            "def helper(x):\n    return x\n" + ("# pad\n" * 12),
            encoding="utf-8",
        )
        before_json = tmp / "before.json"
        after_json = tmp / "after.json"
        r1 = _run_py(metrics_script, [str(tmp), "--src", "src", "--max-loc", "10", "--json", "--out", str(before_json)])
        assert r1.returncode == 0, r1.stderr.decode()
        data = json.loads(r1.stdout.decode())
        assert data["py_files"] == 2
        assert data["oversized_count"] == 1 and data["oversized_files"][0]["path"] == "src/b.py"
        assert data["max_cc"] >= 4 and data["max_cc_fn"] == "src/a.py:helper"
        assert data["duplicate_fn_count"] == 1 and "helper" in data["duplicate_fn_names"]

        # Simulate optimization snapshot and test --compare
        after_data = dict(data, total_loc=data["total_loc"] - 10, max_cc=2, tests_passed=5, custom_tokens=1000)
        before_data = dict(data, tests_passed=3, custom_tokens=2000)
        before_json.write_text(json.dumps(before_data), encoding="utf-8")
        after_json.write_text(json.dumps(after_data), encoding="utf-8")
        rc = _run_py(metrics_script, ["--compare", str(before_json), str(after_json)])
        assert rc.returncode == 0, rc.stderr.decode()
        table = rc.stdout.decode()
        assert "| `custom_tokens` | 2000 | 1000 | -1000 (-50.0%) |" in table
        assert "| `tests_passed` | 3 | 5 | +2 (+66.7%) (better) |" in table

        # Invalid/outside --src fails cleanly with non-zero exit
        bad = _run_py(metrics_script, [str(tmp), "--src", "../outside_nonexistent"])
        assert bad.returncode == 1


def test_five_agent_install_uninstall_roundtrip() -> None:
    with tempfile.TemporaryDirectory() as d:
        home = Path(d)
        # Seed user-owned MCPs & hooks across all 5 agents
        (home / ".claude.json").write_text(json.dumps({"mcpServers": {"user-claude": {"command": "echo"}}}), encoding="utf-8")
        (home / ".gemini" / "config").mkdir(parents=True)
        (home / ".gemini" / "config" / "mcp_config.json").write_text(
            json.dumps({"mcpServers": {"user-agy": {"command": "echo"}}}), encoding="utf-8"
        )
        (home / ".copilot" / "hooks").mkdir(parents=True)
        (home / ".copilot" / "mcp-config.json").write_text(
            json.dumps({"mcpServers": {"user-copilot": {"command": "echo"}}}), encoding="utf-8"
        )
        (home / ".copilot" / "hooks" / "copilot-hooks.json").write_text(
            json.dumps({"version": 1, "hooks": {"preToolUse": [{"type": "command", "command": "echo user-cop"}]}}),
            encoding="utf-8",
        )
        (home / ".cursor").mkdir(parents=True)
        (home / ".cursor" / "mcp.json").write_text(
            json.dumps({"mcpServers": {"user-cursor": {"command": "echo"}}}), encoding="utf-8"
        )
        (home / ".cursor" / "hooks.json").write_text(
            json.dumps({"version": 1, "hooks": {"preToolUse": [{"command": "echo user-cur"}]}}),
            encoding="utf-8",
        )
        (home / ".codex").mkdir(parents=True)
        (home / ".codex" / "config.toml").write_text('[mcp_servers.user_codex]\ncommand = "echo"\n', encoding="utf-8")
        (home / ".codex" / "hooks.json").write_text(
            json.dumps({"hooks": {"PreToolUse": [{"matcher": ".*", "hooks": [{"type": "command", "command": "echo user-cx"}]}]}}),
            encoding="utf-8",
        )

        # Seed stale retired skill/agents to verify rulesync delete=false cleanup
        for stale_dir in (
            home / ".claude" / "skills" / "security-triage",
            home / ".agents" / "skills" / "security-triage",
            home / ".copilot" / "skills" / "security-triage",
            home / ".cursor" / "skills" / "security-triage",
            home / ".gemini" / "config" / "skills" / "security-triage",
        ):
            stale_dir.mkdir(parents=True, exist_ok=True)
            (stale_dir / "SKILL.md").write_text("stale\n", encoding="utf-8")
        for stale_file in (
            home / ".claude" / "agents" / "cross-os-installer-auditor.md",
            home / ".claude" / "agents" / "powershell-compat-auditor.md",
            home / ".codex" / "agents" / "powershell-compat-auditor.toml",
            home / ".copilot" / "agents" / "cross-os-installer-auditor.agent.md",
            home / ".cursor" / "agents" / "powershell-compat-auditor.md",
            home / ".gemini" / "config" / "agents" / "cross-os-installer-auditor.md",
        ):
            stale_file.parent.mkdir(parents=True, exist_ok=True)
            stale_file.write_text("stale\n", encoding="utf-8")

        # Install --home
        ri = subprocess.run([sys.executable, "-I", str(REPO / "install.py"), "--home", str(home)], cwd=REPO, capture_output=True, text=True)
        assert ri.returncode == 0, f"install failed:\n{ri.stdout}\n{ri.stderr}"

        for gone in (
            home / ".claude" / "skills" / "security-triage",
            home / ".agents" / "skills" / "security-triage",
            home / ".copilot" / "skills" / "security-triage",
            home / ".cursor" / "skills" / "security-triage",
            home / ".gemini" / "config" / "skills" / "security-triage",
            home / ".claude" / "agents" / "cross-os-installer-auditor.md",
            home / ".claude" / "agents" / "powershell-compat-auditor.md",
            home / ".codex" / "agents" / "powershell-compat-auditor.toml",
            home / ".copilot" / "agents" / "cross-os-installer-auditor.agent.md",
            home / ".cursor" / "agents" / "powershell-compat-auditor.md",
            home / ".gemini" / "config" / "agents" / "cross-os-installer-auditor.md",
        ):
            assert not gone.exists(), f"retired customization was not cleaned: {gone}"

        # Verify MCP separation per agent
        agy_m = json.loads((home / ".gemini" / "config" / "mcp_config.json").read_text())["mcpServers"]
        assert "mcpls" in agy_m and "user-agy" in agy_m
        assert "context7" not in agy_m and "chrome-devtools" not in agy_m, agy_m

        cl_m = json.loads((home / ".claude.json").read_text())["mcpServers"]
        assert "context7" in cl_m and "user-claude" in cl_m
        assert "mcpls" not in cl_m and "chrome-devtools" not in cl_m, cl_m

        cp_m = json.loads((home / ".copilot" / "mcp-config.json").read_text())["mcpServers"]
        cu_m = json.loads((home / ".cursor" / "mcp.json").read_text())["mcpServers"]
        for m, ukey in ((cp_m, "user-copilot"), (cu_m, "user-cursor")):
            assert {"mcpls", "context7", ukey} <= set(m.keys()), m
            assert "chrome-devtools" not in m, m

        cx_toml = (home / ".codex" / "config.toml").read_text()
        assert "[mcp_servers.mcpls]" in cx_toml and "[mcp_servers.context7]" in cx_toml and "[mcp_servers.user_codex]" in cx_toml
        assert "[mcp_servers.chrome-devtools]" not in cx_toml, cx_toml
        assert (home / ".config" / "mcpls" / "mcpls.toml").is_file()

        # Verify 5-agent hooks + adapter wiring + subagents + skills
        assert "hook_adapter.py" in (home / ".codex" / "hooks.json").read_text()
        assert "hook_adapter.py" in (home / ".copilot" / "hooks" / "copilot-hooks.json").read_text()
        assert "hook_adapter.py" in (home / ".cursor" / "hooks.json").read_text()
        for p in (
            home / ".claude" / "agents" / "web-researcher.md",
            home / ".gemini" / "config" / "agents" / "repo-optimizer.md",
            home / ".codex" / "agents" / "web-researcher.toml",
            home / ".copilot" / "agents" / "repo-optimizer.agent.md",
            home / ".cursor" / "agents" / "web-researcher.md",
            home / ".agents" / "skills" / "repo-architect" / "SKILL.md",
            home / ".copilot" / "skills" / "repo-architect" / "SKILL.md",
            home / ".cursor" / "skills" / "repo-architect" / "SKILL.md",
            home / ".agents" / "skills" / "upgrade-loop" / "SKILL.md",
            home / ".copilot" / "skills" / "upgrade-loop" / "SKILL.md",
            home / ".cursor" / "skills" / "upgrade-loop" / "SKILL.md",
            home / ".agents" / "skills" / "testing-workflow" / "SKILL.md",
            home / ".copilot" / "skills" / "testing-workflow" / "SKILL.md",
            home / ".cursor" / "skills" / "testing-workflow" / "SKILL.md",
            home / ".agents" / "skills" / "testing-workflow" / "references" / "edge-case-matrix.md",
            home / ".copilot" / "skills" / "testing-workflow" / "references" / "mocking-and-anti-patterns.md",
            home / ".agents" / "skills" / "frontend-design" / "SKILL.md",
            home / ".copilot" / "skills" / "frontend-design" / "SKILL.md",
            home / ".cursor" / "skills" / "frontend-design" / "SKILL.md",
            home / ".agents" / "skills" / "frontend-design" / "references" / "craft-and-anti-slop.md",
            home / ".cursor" / "skills" / "frontend-design" / "references" / "hardening-and-a11y.md",
            home / ".agents" / "skills" / "cross-os-cli-kit" / "references" / "installers-and-completions.md",
            home / ".claude" / "agents" / "cross-os-auditor.md",
            home / ".gemini" / "config" / "agents" / "cross-os-auditor.md",
            home / ".codex" / "agents" / "cross-os-auditor.toml",
            home / ".copilot" / "agents" / "cross-os-auditor.agent.md",
            home / ".cursor" / "agents" / "cross-os-auditor.md",
        ):
            assert p.is_file(), f"missing generated file: {p}"

        # Verify Stop hooks use unified dispatch.py --event stop across all 5 agents
        for hpath in (
            home / ".gemini" / "config" / "hooks.json",
            home / ".claude" / "settings.json",
            home / ".codex" / "hooks.json",
            home / ".copilot" / "hooks" / "copilot-hooks.json",
            home / ".cursor" / "hooks.json",
        ):
            htxt = hpath.read_text()
            assert "dispatch.py" in htxt and "--event stop" in htxt, f"missing dispatch stop in {hpath}"
            assert "verify_stop.py" not in htxt or hpath.name == "settings.json", f"legacy Stop verify_stop.py in {hpath}"

        # Verify JIT memory_recall.py hooks are installed across all 5 agents
        assert "memory_recall.py" in (home / ".gemini" / "config" / "hooks.json").read_text()
        assert "memory_recall.py" in (home / ".claude" / "settings.json").read_text()
        assert "memory_recall.py" in (home / ".codex" / "hooks.json").read_text()
        assert "memory_recall.py" in (home / ".copilot" / "hooks" / "copilot-hooks.json").read_text()
        assert "memory_recall.py" in (home / ".cursor" / "hooks.json").read_text()

        # Uninstall --home preserves user entries and removes managed entries
        ru = subprocess.run([sys.executable, "-I", str(REPO / "uninstall.py"), "--home", str(home)], cwd=REPO, capture_output=True, text=True)
        assert ru.returncode == 0, f"uninstall failed:\n{ru.stdout}\n{ru.stderr}"

        assert json.loads((home / ".gemini" / "config" / "mcp_config.json").read_text())["mcpServers"] == {"user-agy": {"command": "echo"}}
        assert json.loads((home / ".claude.json").read_text())["mcpServers"] == {"user-claude": {"command": "echo"}}
        assert json.loads((home / ".copilot" / "mcp-config.json").read_text())["mcpServers"] == {"user-copilot": {"command": "echo"}}
        assert json.loads((home / ".cursor" / "mcp.json").read_text())["mcpServers"] == {"user-cursor": {"command": "echo"}}
        cx_after = (home / ".codex" / "config.toml").read_text()
        assert "AgenticContext MCP" not in cx_after and "user_codex" in cx_after
        assert "echo user-cop" in (home / ".copilot" / "hooks" / "copilot-hooks.json").read_text()
        assert "hook_adapter.py" not in (home / ".copilot" / "hooks" / "copilot-hooks.json").read_text()
        assert "memory_recall.py" not in (home / ".copilot" / "hooks" / "copilot-hooks.json").read_text()
        assert "echo user-cur" in (home / ".cursor" / "hooks.json").read_text()
        assert "hook_adapter.py" not in (home / ".cursor" / "hooks.json").read_text()
        assert "memory_recall.py" not in (home / ".cursor" / "hooks.json").read_text()
        assert "echo user-cx" in (home / ".codex" / "hooks.json").read_text()
        assert "hook_adapter.py" not in (home / ".codex" / "hooks.json").read_text()
        assert "memory_recall.py" not in (home / ".codex" / "hooks.json").read_text()
        assert not (home / ".config" / "mcpls" / "mcpls.toml").exists()
        assert not (home / ".agents" / "skills" / "repo-architect").exists()
        assert not (home / ".agents" / "skills" / "upgrade-loop").exists()
        assert not (home / ".agents" / "skills" / "testing-workflow").exists()
        assert not (home / ".agents" / "skills" / "frontend-design").exists()
        assert not (home / ".copilot" / "skills" / "testing-workflow").exists()
        assert not (home / ".copilot" / "skills" / "frontend-design").exists()
        assert not (home / ".cursor" / "skills" / "testing-workflow").exists()
        assert not (home / ".cursor" / "skills" / "frontend-design").exists()


def test_uninstaller_cli_and_flags() -> None:
    cli = REPO / "scripts" / "agentic_cli.py"
    r1 = _run_py(cli, ["uninstall", "--help"])
    assert r1.returncode == 0 and "AGENTIC_CONTEXT_AUTO_UNINSTALL" in r1.stdout.decode(), r1.stdout.decode()

    r2 = subprocess.run(["bash", str(REPO / "uninstall.sh"), "--help"], capture_output=True, text=True, timeout=10)
    assert r2.returncode == 0 and "--yes" in r2.stdout and "AGENTIC_CONTEXT_AUTO_UNINSTALL" in r2.stdout, r2.stdout

    with tempfile.TemporaryDirectory() as d:
        r3 = subprocess.run(
            ["bash", str(REPO / "uninstall.sh"), "--home", d, "--yes"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert r3.returncode == 0 and "Uninstalling AgenticContext" in r3.stdout, f"{r3.stdout}\n{r3.stderr}"


def test_wave_regressions_and_features() -> None:
    sys.path.insert(0, str(REPO))
    from agentic import budget, common, tools_mgr
    from agentic.installer import config as inst_config
    from agentic.installer import deps as inst_deps
    from agentic.installer import ecosystem as inst_eco
    from agentic.installer import uninstall as inst_un
    import scripts.doctor as doctor_mod

    # 1. UTF-8 BOM read_json support
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        bom_file = tmp / "bom.json"
        bom_file.write_bytes(b'\xef\xbb\xbf{"ok": true}\n')
        assert common.read_json(bom_file) == {"ok": True}

        # 2. Codex TOML Windows backslash escaping + non-MCP section preservation
        codex_toml = tmp / "config.toml"
        codex_toml.write_text('model = "gpt-5"\n\n[user_custom]\nflag = true\n\n[mcp_servers.user_srv]\ncommand = "echo"\n', encoding="utf-8")
        snap = inst_config._snapshot_codex_user_mcps(codex_toml)
        assert 'model = "gpt-5"' in snap and "[user_custom]" in snap and "[mcp_servers.user_srv]" in snap, snap
        inst_eco._upsert_codex_mcp_block(codex_toml, {"mcpls": {"command": r"C:\Users\me\mcpls.exe", "args": ["--config", r"C:\cfg\mcpls.toml"], "env": {"PATH": r"C:\Windows\System32"}}})
        cx_txt = codex_toml.read_text(encoding="utf-8")
        assert doctor_mod._validate_toml_text(cx_txt) is None, cx_txt
        assert r"C:\\Users\\me\\mcpls.exe" in cx_txt

        # 3. uninstall --keep-tools keeps web-research-venv and launcher
        home = tmp / "home"
        bin_dir = home / ".local" / "bin"
        wr_venv = home / ".local" / "share" / "agentic-context" / "web-research-venv"
        comp_dir = home / ".local" / "share" / "agentic-context" / "completions"
        bin_dir.mkdir(parents=True)
        wr_venv.mkdir(parents=True)
        comp_dir.mkdir(parents=True)
        (bin_dir / "web-research").write_text("#!/bin/sh\n", encoding="utf-8")
        (bin_dir / "agentic-context").write_text("#!/bin/sh\n", encoding="utf-8")
        (wr_venv / "marker").write_text("ok", encoding="utf-8")
        inst_un.clean_completions(home)
        inst_un.clean_bins_and_caches(home, {"bin_files": ["web-research", "agentic-context"]}, keep_tools=True)
        assert (wr_venv / "marker").is_file() and (bin_dir / "web-research").is_file()
        assert not comp_dir.exists() and not (bin_dir / "agentic-context").exists()

        # 4. update_deps.py tracks all 5 tools from deps.json
        import scripts.update_deps as ud_mod
        assert set(ud_mod.TOOLS.keys()) == {"rtk", "trivy", "opengrep", "mcpls", "codebase-memory-mcp"}

        # 5. deps.py linux_asset() coverage
        assert inst_deps.linux_asset("mcpls", "v0.11.0", "x86_64") == "mcpls-x86_64-unknown-linux-gnu.tar.gz"
        assert inst_deps.linux_asset("codebase-memory-mcp", "v0.13.0", "aarch64") == "codebase-memory-mcp-linux-arm64.tar.gz"
        assert inst_deps.linux_asset("opengrep", "v1.33.1", "x86_64") == "opengrep_manylinux_x86"
        assert inst_deps.linux_asset("opengrep", "v2.0.0", "aarch64") == "opengrep_linux_aarch64"

        # 6. tools_mgr list/enable/disable roundtrip on temp home
        pdir = home / ".gemini" / "config" / "plugins" / "cbm"
        pdir.mkdir(parents=True)
        (pdir / "plugin.json").write_text('{"name":"cbm","disabled":true}\n', encoding="utf-8")
        (home / ".gemini" / "config" / "mcp_config.json").write_text('{"mcpServers":{}}\n', encoding="utf-8")
        res_en = tools_mgr.set_tool_state("cbm", True, home)
        assert res_en["enabled"] is True and json.loads((pdir / "plugin.json").read_text())["disabled"] is False
        res_dis = tools_mgr.set_tool_state("cbm", False, home)
        assert res_dis["enabled"] is False and json.loads((pdir / "plugin.json").read_text())["disabled"] is True
        tools_mgr.set_tool_state("mcpls", True, home, agent="agy")
        assert "mcpls" in json.loads((home / ".gemini" / "config" / "mcp_config.json").read_text())["mcpServers"]
        tools_mgr.set_tool_state("mcpls", False, home, agent="agy")
        assert "mcpls" not in json.loads((home / ".gemini" / "config" / "mcp_config.json").read_text())["mcpServers"]
        (home / ".claude.json").write_text('{"mcpServers":{}}\n', encoding="utf-8")
        tools_mgr.set_tool_state("chrome-devtools", True, home, agent="claude")
        assert "chrome-devtools" in json.loads((home / ".claude.json").read_text())["mcpServers"]
        tools_mgr.set_tool_state("chrome-devtools", False, home, agent="claude")
        assert "chrome-devtools" not in json.loads((home / ".claude.json").read_text())["mcpServers"]

        # 7. budget report structure
        rep = budget.compute_budget(home, repo=REPO, run_bench=False)
        assert set(rep["agents"].keys()) == {"claude", "antigravity", "codex", "copilot", "cursor"}
        assert "AgenticContext startup token budget" in budget.format_budget(rep)

        # 8. doctor TOML check catches unescaped Windows backslash
        assert doctor_mod._validate_toml_text(r'command = "C:\Users\me\x.exe"') is not None
        assert doctor_mod._validate_toml_text('[permissions.rulesync.filesystem.":workspace_roots"]\n') is None

        # 9. scan.py offline Trivy fallback via mock trivy + opengrep
        mock_bin = tmp / "mockbin"
        mock_bin.mkdir()
        trivy_m = mock_bin / "trivy"
        trivy_m.write_text(
            "#!/usr/bin/env python3\nimport sys\n"
            "if '--skip-db-update' in sys.argv: sys.exit(0)\n"
            "sys.stderr.write('FATAL DB error: failed to download vulnerability DB: 403 Forbidden\\n')\n"
            "sys.exit(1)\n",
            encoding="utf-8",
        )
        trivy_m.chmod(0o755)
        og_m = mock_bin / "opengrep"
        og_m.write_text("#!/usr/bin/env python3\nimport sys; sys.exit(0)\n", encoding="utf-8")
        og_m.chmod(0o755)
        fake_rules = tmp / "rules"
        (fake_rules / "python").mkdir(parents=True)
        rs = subprocess.run(
            [sys.executable, "-I", str(REPO / "scripts" / "scan.py"), str(tmp)],
            env={**os.environ, "PATH": f"{mock_bin}{os.pathsep}{os.environ['PATH']}", "OPENGREP_RULES_DIR": str(fake_rules)},
            capture_output=True, text=True, timeout=10,
        )
        assert rs.returncode == 0 and "--skip-db-update" in rs.stdout, f"{rs.stdout}\n{rs.stderr}"

        # 10. web_research SSRF guard rejects loopback
        import scripts.web_research as wr_mod
        assert wr_mod._is_disallowed_ip("127.0.0.1") is True
        assert wr_mod._is_disallowed_ip("169.254.169.254") is True
        assert wr_mod._is_disallowed_ip("93.184.216.34") is False

        # 11. Completions have valid syntax and no stale memory kinds
        for cf in ("_agentic-context", "agentic-context.bash", "agentic-context-completer.ps1"):
            txt = (REPO / "completions" / cf).read_text(encoding="utf-8")
            assert "gotcha" not in txt and "architecture" not in txt and "pitfall" in txt, cf
        assert subprocess.run(["zsh", "-n", str(REPO / "completions" / "_agentic-context")]).returncode == 0
        assert subprocess.run(["bash", "-n", str(REPO / "completions" / "agentic-context.bash")]).returncode == 0

        # 12. cross-os-cli-kit parity checker passes on AgenticContext
        chk = subprocess.run(
            [sys.executable, "-I", str(REPO / ".rulesync" / "skills" / "cross-os-cli-kit" / "scripts" / "check_cli_parity.py"), str(REPO)],
            capture_output=True, text=True, timeout=10,
        )
        assert chk.returncode == 0, f"{chk.stdout}\n{chk.stderr}"

        # 13. budget.py scans Codex ~/.agents/skills and reports new CLIs in tools_mgr
        cx_skill = home / ".agents" / "skills" / "demo-skill" / "SKILL.md"
        cx_skill.parent.mkdir(parents=True)
        cx_skill.write_text("---\nname: demo-skill\ndescription: Demo Codex skill.\n---\n", encoding="utf-8")
        rep2 = budget.compute_budget(home, repo=REPO, run_bench=False)
        assert rep2["agents"]["codex"]["skills_count"] == 1, rep2["agents"]["codex"]
        tool_names = {t["name"] for t in tools_mgr.list_tools(home)}
        for cli_name in ("ruff", "sqlite-utils", "sg", "mcp2cli", "actionlint", "hurl", "agent-browser"):
            assert cli_name in tool_names, f"missing CLI {cli_name} in tools_mgr"


if __name__ == "__main__":
    test_hook_adapter()
    test_audit_layout()
    test_upgrade_loop_metrics_and_compare()
    test_web_research_cli_help()
    test_uninstaller_cli_and_flags()
    test_five_agent_install_uninstall_roundtrip()
    test_wave_regressions_and_features()
    print("PASS: test_ecosystem (hook_adapter, audit_layout, upgrade_loop, web_research, uninstaller, 5-agent roundtrip, wave_regressions)")
