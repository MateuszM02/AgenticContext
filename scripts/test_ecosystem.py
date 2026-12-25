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

        # Install --home
        ri = subprocess.run([sys.executable, "-I", str(REPO / "install.py"), "--home", str(home)], cwd=REPO, capture_output=True, text=True)
        assert ri.returncode == 0, f"install failed:\n{ri.stdout}\n{ri.stderr}"

        # Verify MCP separation per agent
        agy_m = json.loads((home / ".gemini" / "config" / "mcp_config.json").read_text())["mcpServers"]
        assert "mcpls" in agy_m and "user-agy" in agy_m
        assert "context7" not in agy_m and "chrome-devtools" not in agy_m, agy_m

        cl_m = json.loads((home / ".claude.json").read_text())["mcpServers"]
        assert "context7" in cl_m and "chrome-devtools" in cl_m and "user-claude" in cl_m
        assert "mcpls" not in cl_m, cl_m

        cp_m = json.loads((home / ".copilot" / "mcp-config.json").read_text())["mcpServers"]
        cu_m = json.loads((home / ".cursor" / "mcp.json").read_text())["mcpServers"]
        for m, ukey in ((cp_m, "user-copilot"), (cu_m, "user-cursor")):
            assert {"mcpls", "context7", "chrome-devtools", ukey} <= set(m.keys()), m

        cx_toml = (home / ".codex" / "config.toml").read_text()
        assert "[mcp_servers.mcpls]" in cx_toml and "[mcp_servers.context7]" in cx_toml and "[mcp_servers.user_codex]" in cx_toml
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
        ):
            assert p.is_file(), f"missing generated file: {p}"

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
        assert "echo user-cur" in (home / ".cursor" / "hooks.json").read_text()
        assert "hook_adapter.py" not in (home / ".cursor" / "hooks.json").read_text()
        assert "echo user-cx" in (home / ".codex" / "hooks.json").read_text()
        assert "hook_adapter.py" not in (home / ".codex" / "hooks.json").read_text()
        assert not (home / ".config" / "mcpls" / "mcpls.toml").exists()
        assert not (home / ".agents" / "skills" / "repo-architect").exists()
        assert not (home / ".agents" / "skills" / "upgrade-loop").exists()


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


if __name__ == "__main__":
    test_hook_adapter()
    test_audit_layout()
    test_upgrade_loop_metrics_and_compare()
    test_web_research_cli_help()
    test_uninstaller_cli_and_flags()
    test_five_agent_install_uninstall_roundtrip()
    print("PASS: test_ecosystem (hook_adapter, audit_layout, upgrade_loop, web_research, uninstaller, 5-agent roundtrip)")
