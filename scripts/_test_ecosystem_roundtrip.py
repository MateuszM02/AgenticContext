"""5-agent install/uninstall roundtrip and readme-craft audit tests backing scripts/test_ecosystem.py."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def _run_py(script: Path, args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-B", "-I", str(script), *args], capture_output=True, timeout=30)


def _seed_fake_home(home: Path) -> None:
    (home / ".claude.json").write_text(json.dumps({"mcpServers": {"user-claude": {"command": "echo"}}}), encoding="utf-8")
    (home / ".gemini" / "config").mkdir(parents=True)
    (home / ".gemini" / "config" / "mcp_config.json").write_text(json.dumps({"mcpServers": {"user-agy": {"command": "echo"}}}), encoding="utf-8")
    (home / ".copilot" / "hooks").mkdir(parents=True)
    (home / ".copilot" / "mcp-config.json").write_text(json.dumps({"mcpServers": {"user-copilot": {"command": "echo"}}}), encoding="utf-8")
    (home / ".copilot" / "hooks" / "copilot-hooks.json").write_text(json.dumps({"version": 1, "hooks": {"preToolUse": [{"type": "command", "command": "echo user-cop"}]}}), encoding="utf-8")
    (home / ".cursor").mkdir(parents=True)
    (home / ".cursor" / "mcp.json").write_text(json.dumps({"mcpServers": {"user-cursor": {"command": "echo"}}}), encoding="utf-8")
    (home / ".cursor" / "hooks.json").write_text(json.dumps({"version": 1, "hooks": {"preToolUse": [{"command": "echo user-cur"}]}}), encoding="utf-8")
    (home / ".codex").mkdir(parents=True)
    (home / ".codex" / "config.toml").write_text(
        '[mcp_servers.user_codex]\ncommand = "echo"\n\n'
        '[mcp_servers."agensi"] # managed\nurl = "https://example.invalid"\n\n'
        '[[user.items]]\nname = "keep-me"\n\n'
        '[profiles.dev] # keep\nmodel = "gpt-5"\n',
        encoding="utf-8",
    )
    (home / ".codex" / "hooks.json").write_text(json.dumps({"hooks": {"PreToolUse": [{"matcher": ".*", "hooks": [{"type": "command", "command": "echo user-cx"}]}]}}), encoding="utf-8")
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


def _assert_installed_outputs(home: Path) -> None:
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

    agy_m = json.loads((home / ".gemini" / "config" / "mcp_config.json").read_text())["mcpServers"]
    assert "mcpls" in agy_m and "user-agy" in agy_m and "context7" not in agy_m and "chrome-devtools" not in agy_m, agy_m
    cl_m = json.loads((home / ".claude.json").read_text())["mcpServers"]
    assert "context7" in cl_m and "user-claude" in cl_m and "mcpls" not in cl_m and "chrome-devtools" not in cl_m, cl_m
    for mp, ukey in ((home / ".copilot" / "mcp-config.json", "user-copilot"), (home / ".cursor" / "mcp.json", "user-cursor")):
        m = json.loads(mp.read_text())["mcpServers"]
        assert {"mcpls", "context7", ukey} <= set(m.keys()) and "chrome-devtools" not in m, m
    cx_toml = (home / ".codex" / "config.toml").read_text()
    assert "[mcp_servers.mcpls]" in cx_toml and "[mcp_servers.context7]" in cx_toml and "[mcp_servers.user_codex]" in cx_toml and "[mcp_servers.chrome-devtools]" not in cx_toml
    assert (home / ".config" / "mcpls" / "mcpls.toml").is_file()

    assert "hook_adapter.py" in (home / ".codex" / "hooks.json").read_text()
    assert "hook_adapter.py" in (home / ".copilot" / "hooks" / "copilot-hooks.json").read_text()
    assert "hook_adapter.py" in (home / ".cursor" / "hooks.json").read_text()
    expected_files = (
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
        home / ".claude" / "skills" / "readme-craft" / "SKILL.md",
        home / ".gemini" / "config" / "skills" / "readme-craft" / "SKILL.md",
        home / ".agents" / "skills" / "readme-craft" / "SKILL.md",
        home / ".copilot" / "skills" / "readme-craft" / "SKILL.md",
        home / ".cursor" / "skills" / "readme-craft" / "SKILL.md",
        home / ".claude" / "skills" / "feature-workflow" / "SKILL.md",
        home / ".gemini" / "config" / "skills" / "feature-workflow" / "SKILL.md",
        home / ".agents" / "skills" / "feature-workflow" / "SKILL.md",
        home / ".copilot" / "skills" / "feature-workflow" / "SKILL.md",
        home / ".cursor" / "skills" / "feature-workflow" / "SKILL.md",
        home / ".agents" / "skills" / "feature-workflow" / "references" / "spec-and-validation.md",
        home / ".copilot" / "skills" / "feature-workflow" / "references" / "debug-protocol.md",
        home / ".claude" / "skills" / "ci-cd-workflows" / "SKILL.md",
        home / ".gemini" / "config" / "skills" / "ci-cd-workflows" / "SKILL.md",
        home / ".agents" / "skills" / "ci-cd-workflows" / "SKILL.md",
        home / ".copilot" / "skills" / "ci-cd-workflows" / "SKILL.md",
        home / ".cursor" / "skills" / "ci-cd-workflows" / "SKILL.md",
        home / ".agents" / "skills" / "ci-cd-workflows" / "references" / "github-actions-3os.md",
        home / ".claude" / "agents" / "cross-os-auditor.md",
        home / ".gemini" / "config" / "agents" / "cross-os-auditor.md",
        home / ".codex" / "agents" / "cross-os-auditor.toml",
        home / ".copilot" / "agents" / "cross-os-auditor.agent.md",
        home / ".cursor" / "agents" / "cross-os-auditor.md",
        home / ".claude" / "agents" / "root-cause-debugger.md",
        home / ".gemini" / "config" / "agents" / "root-cause-debugger.md",
        home / ".codex" / "agents" / "root-cause-debugger.toml",
        home / ".copilot" / "agents" / "root-cause-debugger.agent.md",
        home / ".cursor" / "agents" / "root-cause-debugger.md",
        home / ".claude" / "agents" / "plan-critic.md",
        home / ".gemini" / "config" / "agents" / "plan-critic.md",
        home / ".codex" / "agents" / "plan-critic.toml",
        home / ".copilot" / "agents" / "plan-critic.agent.md",
        home / ".cursor" / "agents" / "plan-critic.md",
    )
    for p in expected_files:
        assert p.is_file(), f"missing generated file: {p}"
    all_skills = sorted(d.name for d in (REPO / ".rulesync" / "skills").iterdir() if d.is_dir())
    all_agents = sorted(f.stem for f in (REPO / ".rulesync" / "subagents").glob("*.md"))
    for sk in all_skills:
        for base in (
            home / ".claude" / "skills",
            home / ".gemini" / "config" / "skills",
            home / ".agents" / "skills",
            home / ".copilot" / "skills",
            home / ".cursor" / "skills",
        ):
            assert (base / sk / "SKILL.md").is_file(), f"missing skill {sk} in {base}"
    for ag in all_agents:
        for target_file in (
            home / ".claude" / "agents" / f"{ag}.md",
            home / ".gemini" / "config" / "agents" / f"{ag}.md",
            home / ".codex" / "agents" / f"{ag}.toml",
            home / ".copilot" / "agents" / f"{ag}.agent.md",
            home / ".cursor" / "agents" / f"{ag}.md",
        ):
            assert target_file.is_file(), f"missing agent {ag} at {target_file}"
    for hpath in (
        home / ".gemini" / "config" / "hooks.json",
        home / ".claude" / "settings.json",
        home / ".codex" / "hooks.json",
        home / ".copilot" / "hooks" / "copilot-hooks.json",
        home / ".cursor" / "hooks.json",
    ):
        htxt = hpath.read_text()
        assert "dispatch.py" in htxt and "--event stop" in htxt and "memory_recall.py" in htxt, f"hook check failed in {hpath}"
        assert "verify_stop.py" not in htxt or hpath.name == "settings.json", f"legacy Stop verify_stop.py in {hpath}"


def _assert_uninstalled_state(home: Path) -> None:
    assert json.loads((home / ".gemini" / "config" / "mcp_config.json").read_text())["mcpServers"] == {"user-agy": {"command": "echo"}}
    assert json.loads((home / ".claude.json").read_text())["mcpServers"] == {"user-claude": {"command": "echo"}}
    assert json.loads((home / ".copilot" / "mcp-config.json").read_text())["mcpServers"] == {"user-copilot": {"command": "echo"}}
    assert json.loads((home / ".cursor" / "mcp.json").read_text())["mcpServers"] == {"user-cursor": {"command": "echo"}}
    cx_after = (home / ".codex" / "config.toml").read_text()
    assert (
        "AgenticContext MCP" not in cx_after
        and "[mcp_servers.agensi]" not in cx_after
        and '[mcp_servers."agensi"]' not in cx_after
        and "user_codex" in cx_after
        and "[[user.items]]" in cx_after
        and "[profiles.dev]" in cx_after
    ), cx_after
    for hp, marker in (
        (home / ".copilot" / "hooks" / "copilot-hooks.json", "echo user-cop"),
        (home / ".cursor" / "hooks.json", "echo user-cur"),
        (home / ".codex" / "hooks.json", "echo user-cx"),
    ):
        txt = hp.read_text()
        assert marker in txt and "hook_adapter.py" not in txt and "memory_recall.py" not in txt, hp
    assert not (home / ".config" / "mcpls" / "mcpls.toml").exists()
    for gone_skill in ("repo-architect", "upgrade-loop", "testing-workflow", "frontend-design", "readme-craft", "feature-workflow"):
        assert not (home / ".agents" / "skills" / gone_skill).exists()
    assert not (home / ".copilot" / "skills" / "readme-craft").exists()
    assert not (home / ".cursor" / "skills" / "readme-craft").exists()
    assert not (home / ".copilot" / "skills" / "feature-workflow").exists()
    assert not (home / ".cursor" / "skills" / "feature-workflow").exists()
    assert not (home / ".claude" / "agents" / "root-cause-debugger.md").exists()
    assert not (home / ".codex" / "agents" / "root-cause-debugger.toml").exists()
    assert not (home / ".copilot" / "agents" / "root-cause-debugger.agent.md").exists()


def test_five_agent_install_uninstall_roundtrip() -> None:
    with tempfile.TemporaryDirectory() as d:
        home = Path(d)
        _seed_fake_home(home)
        ri = subprocess.run([sys.executable, "-I", str(REPO / "install.py"), "--home", str(home)], cwd=REPO, capture_output=True, text=True)
        assert ri.returncode == 0, f"install failed:\n{ri.stdout}\n{ri.stderr}"
        _assert_installed_outputs(home)
        ru = subprocess.run([sys.executable, "-I", str(REPO / "uninstall.py"), "--home", str(home)], cwd=REPO, capture_output=True, text=True)
        assert ru.returncode == 0, f"uninstall failed:\n{ru.stdout}\n{ru.stderr}"
        _assert_uninstalled_state(home)


def test_readme_craft_audit() -> None:
    auditor = REPO / ".rulesync" / "skills" / "readme-craft" / "scripts" / "audit_readme.py"
    sample_home = "/" + "Users/realperson/proj"
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        (tmp / "ok.svg").write_text('<svg viewBox="0 0 10 10"><title>Demo</title></svg>', encoding="utf-8")
        (tmp / "bad.svg").write_text('<svg><script>alert(1)</script></svg>', encoding="utf-8")
        (tmp / "doc.md").write_text("ok\n", encoding="utf-8")

        good = tmp / "GOOD.md"
        good.write_text("# Demo\n\nShort summary.\n\n```sh\npip install demo\n```\n\n## Usage\n\nSee [doc](doc.md) and ![Demo](ok.svg) and [Usage](#usage).\n", encoding="utf-8")
        r_good = _run_py(auditor, [str(good), "--require-quickstart", "--json"])
        assert r_good.returncode == 0, r_good.stdout.decode()
        assert json.loads(r_good.stdout.decode())["status"] == "ok"

        bad = tmp / "BAD.md"
        bad.write_text(
            f"# ✨ Demo\n\nA seamless, robust, comprehensive tool.\n\n"
            f"[missing](nope.md) [bad-anchor](#nope) ![](bad.svg) Path: {sample_home}\n",
            encoding="utf-8",
        )
        r_bad = _run_py(auditor, [str(bad), "--require-quickstart", "--json"])
        assert r_bad.returncode == 1
        data = json.loads(r_bad.stdout.decode())
        errs = "\n".join(data["errors"])
        for needle in ("broken relative link", "broken anchor link", "missing alt text", "missing viewBox", "<script>", "missing <title>", "POSIX home path"):
            assert needle in errs, (needle, errs)
        assert any("buzzwords" in w for w in data["warnings"]), data["warnings"]

        r_repo = _run_py(auditor, [str(REPO / "README.md"), "--require-quickstart", "--json"])
        assert r_repo.returncode == 0, r_repo.stdout.decode()

        (tmp / "dtd.svg").write_text('<!DOCTYPE svg [<!ENTITY xxe "bad">]><svg viewBox="0 0 1 1"><title>t</title></svg>', encoding="utf-8")
        dtd_md = tmp / "DTD.md"
        dtd_md.write_text("# DTD\n\n![d](dtd.svg)\n", encoding="utf-8")
        r_dtd = _run_py(auditor, [str(dtd_md), "--json"])
        assert r_dtd.returncode == 1 and "DTD/ENTITY" in r_dtd.stdout.decode(), r_dtd.stdout.decode()
