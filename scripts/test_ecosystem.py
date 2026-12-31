#!/usr/bin/env python3
"""Offline regression tests for 5-agent hook adapter, repo-architect auditor, web_research CLI, and roundtrips.

Run: python3 -I scripts/test_ecosystem.py
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HERE = Path(__file__).resolve().parent
for _p in (str(REPO), str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from agentic.common import find_bash  # noqa: E402
from _test_ecosystem_roundtrip import test_five_agent_install_uninstall_roundtrip, test_readme_craft_audit  # noqa: E402


def _run_py(script: Path, args: list[str], stdin_obj: dict | None = None, env_extra: dict | None = None) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    if env_extra:
        env.update(env_extra)
    data = json.dumps(stdin_obj).encode("utf-8") if stdin_obj is not None else b""
    return subprocess.run([sys.executable, "-I", str(script), *args], input=data, capture_output=True, env=env, timeout=30)


def test_hook_adapter() -> None:
    adapter = REPO / "hooks" / "hook_adapter.py"
    tmp = tempfile.gettempdir()
    r = _run_py(adapter, ["--target", "codex", "--script", "pretool.py", "--event", "pre"], {"tool_name": "shell", "tool_input": {"command": "rm -rf ~"}, "cwd": tmp})
    assert r.returncode == 0 and json.loads(r.stdout.decode())["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert _run_py(adapter, ["--target", "codex", "--script", "pretool.py", "--event", "pre"], {"tool_name": "shell", "tool_input": {"command": "git status"}, "cwd": tmp}).returncode == 0

    r = _run_py(adapter, ["--target", "copilot", "--script", "pretool.py", "--event", "pre"], {"toolName": "run_in_terminal", "toolArgs": json.dumps({"command": "rm -rf ~"}), "cwd": tmp})
    out = json.loads(r.stdout.decode())
    assert r.returncode == 0 and out["permissionDecision"] == "deny" and "guard:" in out["permissionDecisionReason"]
    r_ok = _run_py(adapter, ["--target", "copilot", "--script", "pretool.py", "--event", "pre"], {"toolName": "run_in_terminal", "toolArgs": json.dumps({"command": "git status"}), "cwd": tmp})
    assert json.loads(r_ok.stdout.decode())["permissionDecision"] == "allow"

    r = _run_py(adapter, ["--target", "cursor", "--script", "pretool.py", "--event", "pre"], {"command": "rm -rf ~", "cwd": tmp})
    out = json.loads(r.stdout.decode())
    assert r.returncode == 0 and out["permission"] == "deny" and out.get("user_message") and out.get("agent_message")
    r_ok = _run_py(adapter, ["--target", "cursor", "--script", "pretool.py", "--event", "pre"], {"command": "git status", "cwd": tmp})
    assert json.loads(r_ok.stdout.decode())["permission"] == "allow"

    r_patch = _run_py(adapter, ["--target", "codex", "--script", "pretool.py", "--event", "pre"], {"tool_name": "apply_patch", "tool_input": {"patch": "*** Update File: /p/.env.local\n+X=1"}, "cwd": tmp})
    assert json.loads(r_patch.stdout.decode())["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_audit_layout() -> None:
    auditor = REPO / ".rulesync" / "skills" / "repo-architect" / "scripts" / "audit_layout.py"
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        r1 = _run_py(auditor, [str(tmp), "--json"])
        assert r1.returncode == 1
        by_id = {c["id"]: c["status"] for c in json.loads(r1.stdout.decode())["checks"]}
        assert by_id["readme"] == "fail" and by_id["tests"] == "warn"
        (tmp / "README.md").write_text("# Demo\n\n```sh\ngit clone https://example.com/demo\n```\n", encoding="utf-8")
        (tmp / "AGENTS.md").write_text("# Rules\n\nVerify: `pytest`\n", encoding="utf-8")
        (tmp / ".gitignore").write_text(".env\n", encoding="utf-8")
        (tmp / "tests").mkdir()
        (tmp / "tests" / "test_ok.py").write_text("def test_ok(): assert True\n", encoding="utf-8")
        for fn in ("install.sh", "install.ps1", "uninstall.sh", "uninstall.ps1"):
            (tmp / fn).write_text("# ok\n", encoding="utf-8")
        r2 = _run_py(auditor, [str(tmp), "--json"])
        assert r2.returncode == 0 and all(c["status"] == "ok" for c in json.loads(r2.stdout.decode())["checks"])


def test_web_research_cli_help() -> None:
    r = _run_py(REPO / "scripts" / "web_research.py", ["--help"])
    assert r.returncode == 0 and "search" in r.stdout.decode() and "fetch" in r.stdout.decode()


def test_upgrade_loop_metrics_and_compare() -> None:
    metrics_script = REPO / ".rulesync" / "skills" / "upgrade-loop" / "scripts" / "repo_metrics.py"
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        src = tmp / "src"
        src.mkdir()
        (src / "a.py").write_text("def helper(x):\n    if x > 0:\n        for i in range(x):\n            if i % 2 == 0 and i > 1:\n                return i\n    return 0\n", encoding="utf-8")
        (src / "b.py").write_text("def helper(x):\n    return x\n" + ("# pad\n" * 12), encoding="utf-8")
        before_json, after_json = tmp / "before.json", tmp / "after.json"
        r1 = _run_py(metrics_script, [str(tmp), "--src", "src", "--max-loc", "10", "--json", "--out", str(before_json)])
        assert r1.returncode == 0, r1.stderr.decode()
        data = json.loads(r1.stdout.decode())
        assert data["py_files"] == 2 and data["oversized_count"] == 1 and data["oversized_files"][0]["path"] == "src/b.py"
        assert data["max_cc"] >= 4 and data["max_cc_fn"] == "src/a.py:helper" and data["duplicate_fn_count"] == 1
        before_json.write_text(json.dumps(dict(data, tests_passed=3, custom_tokens=2000)), encoding="utf-8")
        after_json.write_text(json.dumps(dict(data, total_loc=data["total_loc"] - 10, max_cc=2, tests_passed=5, custom_tokens=1000)), encoding="utf-8")
        rc = _run_py(metrics_script, ["--compare", str(before_json), str(after_json)])
        table = rc.stdout.decode()
        assert rc.returncode == 0 and "| `custom_tokens` | 2000 | 1000 | -1000 (-50.0%) |" in table and "| `tests_passed` | 3 | 5 | +2 (+66.7%) (better) |" in table
        assert _run_py(metrics_script, [str(tmp), "--src", "../outside_nonexistent"]).returncode == 1


def test_uninstaller_cli_and_flags() -> None:
    bash_bin = find_bash() or "bash"
    assert "AGENTIC_CONTEXT_AUTO_UNINSTALL" in _run_py(REPO / "scripts" / "agentic_cli.py", ["uninstall", "--help"]).stdout.decode()
    r2 = subprocess.run([bash_bin, str(REPO / "uninstall.sh"), "--help"], capture_output=True, text=True, timeout=10)
    assert r2.returncode == 0 and "--yes" in r2.stdout and "AGENTIC_CONTEXT_AUTO_UNINSTALL" in r2.stdout
    with tempfile.TemporaryDirectory() as d:
        r3 = subprocess.run([bash_bin, str(REPO / "uninstall.sh"), "--home", d, "--yes"], capture_output=True, text=True, timeout=15)
        assert r3.returncode == 0 and "Uninstalling AgenticContext" in r3.stdout


def test_wave_regressions_and_features() -> None:
    sys.path.insert(0, str(REPO))
    from agentic import budget, common, tools_mgr
    from agentic.installer import config as inst_config, deps as inst_deps, ecosystem as inst_eco, uninstall as inst_un
    import scripts.doctor as doctor_mod
    import scripts.update_deps as ud_mod
    import scripts.web_research as wr_mod

    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        bom_file = tmp / "bom.json"
        bom_file.write_bytes(b'\xef\xbb\xbf{"ok": true}\n')
        assert common.read_json(bom_file) == {"ok": True}

        codex_toml = tmp / "config.toml"
        codex_toml.write_text('model = "gpt-5"\n\n[user_custom]\nflag = true\n\n[mcp_servers.user_srv]\ncommand = "echo"\n', encoding="utf-8")
        snap = inst_config._snapshot_codex_user_mcps(codex_toml)
        assert 'model = "gpt-5"' in snap and "[user_custom]" in snap and "[mcp_servers.user_srv]" in snap
        inst_eco._upsert_codex_mcp_block(codex_toml, {"mcpls": {"command": r"C:\Users\me\mcpls.exe", "args": ["--config", r"C:\cfg\mcpls.toml"], "env": {"PATH": r"C:\Windows\System32"}}})
        cx_txt = codex_toml.read_text(encoding="utf-8")
        assert doctor_mod._validate_toml_text(cx_txt) is None and r"C:\\Users\\me\\mcpls.exe" in cx_txt

        home = tmp / "home"
        bin_dir, wr_venv, comp_dir = home / ".local" / "bin", home / ".local" / "share" / "agentic-context" / "web-research-venv", home / ".local" / "share" / "agentic-context" / "completions"
        for p in (bin_dir, wr_venv, comp_dir):
            p.mkdir(parents=True)
        (bin_dir / "web-research").write_text("#!/bin/sh\n", encoding="utf-8")
        (bin_dir / "agentic-context").write_text("#!/bin/sh\n", encoding="utf-8")
        (wr_venv / "marker").write_text("ok", encoding="utf-8")
        inst_un.clean_completions(home)
        inst_un.clean_bins_and_caches(home, {"bin_files": ["web-research", "agentic-context"]}, keep_tools=True)
        assert (wr_venv / "marker").is_file() and (bin_dir / "web-research").is_file() and not comp_dir.exists() and not (bin_dir / "agentic-context").exists()

        assert set(ud_mod.TOOLS.keys()) == {"rtk", "trivy", "opengrep", "mcpls", "codebase-memory-mcp"}
        assert inst_deps.linux_asset("mcpls", "v0.11.0", "x86_64") == "mcpls-x86_64-unknown-linux-gnu.tar.gz"
        assert inst_deps.linux_asset("codebase-memory-mcp", "v0.13.0", "aarch64") == "codebase-memory-mcp-linux-arm64.tar.gz"
        assert inst_deps.linux_asset("opengrep", "v1.33.1", "x86_64") == "opengrep_manylinux_x86"
        assert inst_deps.linux_asset("opengrep", "v2.0.0", "aarch64") == "opengrep_linux_aarch64"

        pdir = home / ".gemini" / "config" / "plugins" / "cbm"
        pdir.mkdir(parents=True)
        (pdir / "plugin.json").write_text('{"name":"cbm","disabled":true}\n', encoding="utf-8")
        (home / ".gemini" / "config" / "mcp_config.json").write_text('{"mcpServers":{}}\n', encoding="utf-8")
        assert tools_mgr.set_tool_state("cbm", True, home)["enabled"] is True
        assert tools_mgr.set_tool_state("cbm", False, home)["enabled"] is False
        tools_mgr.set_tool_state("mcpls", True, home, agent="agy")
        assert "mcpls" in json.loads((home / ".gemini" / "config" / "mcp_config.json").read_text())["mcpServers"]
        tools_mgr.set_tool_state("mcpls", False, home, agent="agy")
        assert "mcpls" not in json.loads((home / ".gemini" / "config" / "mcp_config.json").read_text())["mcpServers"]
        (home / ".claude.json").write_text('{"mcpServers":{}}\n', encoding="utf-8")
        tools_mgr.set_tool_state("chrome-devtools", True, home, agent="claude")
        assert "chrome-devtools" in json.loads((home / ".claude.json").read_text())["mcpServers"]
        tools_mgr.set_tool_state("chrome-devtools", False, home, agent="claude")
        assert "chrome-devtools" not in json.loads((home / ".claude.json").read_text())["mcpServers"]

        rep = budget.compute_budget(home, repo=REPO, run_bench=False)
        assert set(rep["agents"].keys()) == {"claude", "antigravity", "codex", "copilot", "cursor"} and "AgenticContext startup token budget" in budget.format_budget(rep)
        assert doctor_mod._validate_toml_text(r'command = "C:\Users\me\x.exe"') is not None and doctor_mod._validate_toml_text('[permissions.rulesync.filesystem.":workspace_roots"]\n') is None

        mock_bin, fake_rules = tmp / "mockbin", tmp / "rules"
        mock_bin.mkdir()
        (fake_rules / "python").mkdir(parents=True)
        for name, py_body in (
            ("trivy", "import sys\nif '--skip-db-update' in sys.argv: sys.exit(0)\nsys.stderr.write('FATAL DB error: failed to download vulnerability DB: 403 Forbidden\\n')\nsys.exit(1)\n"),
            ("opengrep", "import sys; sys.exit(0)\n"),
        ):
            if os.name == "nt":
                py_file = mock_bin / f"{name}.py"
                py_file.write_text(py_body, encoding="utf-8")
                with (mock_bin / f"{name}.cmd").open("w", encoding="utf-8", newline="") as fh:
                    fh.write(f'@echo off\r\n"{sys.executable}" "{py_file}" %*\r\n')
            else:
                p = mock_bin / name
                p.write_text("#!/usr/bin/env python3\n" + py_body, encoding="utf-8")
                p.chmod(0o755)
        rs = subprocess.run([sys.executable, "-I", str(REPO / "scripts" / "scan.py"), str(tmp)], env={**os.environ, "PATH": f"{mock_bin}{os.pathsep}{os.environ['PATH']}", "OPENGREP_RULES_DIR": str(fake_rules)}, capture_output=True, text=True, timeout=10)
        assert rs.returncode == 0 and "--skip-db-update" in rs.stdout

        assert wr_mod._is_disallowed_ip("127.0.0.1") and wr_mod._is_disallowed_ip("169.254.169.254") and not wr_mod._is_disallowed_ip("93.184.216.34")
        # _extract_html with fmt="text" must call trafilatura.extract exactly once
        calls = []

        class _StubTraf:
            def extract(self, _html, **_kw):
                calls.append(_kw.get("output_format"))
                return json.dumps({"title": "T", "text": "Clean body text."})

        rec = wr_mod._extract_html("<p>Clean body text.</p>", "https://example.com", "text", 1000, _StubTraf())
        assert len(calls) == 1 and rec["text"] == "Clean body text.", (calls, rec)
        # Redirect SSRF guard must block 302 to loopback without hitting network
        from urllib.error import HTTPError
        import io
        orig_build_opener = wr_mod.build_opener
        orig_check_host = wr_mod._check_public_host

        class _StubOpener:
            def open(self, req, timeout=15):
                if req.full_url.startswith("http://example.com/start"):
                    raise HTTPError(req.full_url, 302, "Found", {"Location": "http://127.0.0.1/secret"}, io.BytesIO(b""))
                raise AssertionError(f"unexpected fetch to {req.full_url}")

        try:
            wr_mod.build_opener = lambda *_a, **_k: _StubOpener()
            wr_mod._check_public_host = lambda u: "refusing private" if "127.0.0.1" in u else None
            html_out, err_out = wr_mod._fetch_html_safe("http://example.com/start", timeout=5, allow_private=False)
            assert html_out is None and err_out and "refusing private" in err_out, (html_out, err_out)
        finally:
            wr_mod.build_opener = orig_build_opener
            wr_mod._check_public_host = orig_check_host

        bash_bin = find_bash() or "bash"
        assert subprocess.run([bash_bin, "-n", str(REPO / "install.sh")]).returncode == 0
        assert subprocess.run([bash_bin, "-n", str(REPO / "uninstall.sh")]).returncode == 0
        r_ish = subprocess.run([bash_bin, str(REPO / "install.sh"), "--home", str(tmp), "--help"], capture_output=True, text=True, timeout=10)
        assert r_ish.returncode == 0 and "Usage:" in r_ish.stdout, (r_ish.returncode, r_ish.stdout, r_ish.stderr)
        for cf in ("_agentic-context", "agentic-context.bash", "agentic-context-completer.ps1"):
            txt = (REPO / "completions" / cf).read_text(encoding="utf-8")
            assert "gotcha" not in txt and "architecture" not in txt and "pitfall" in txt, cf
        if shutil.which("zsh"):
            assert subprocess.run(["zsh", "-n", str(REPO / "completions" / "_agentic-context")]).returncode == 0
        assert subprocess.run([bash_bin, "-n", str(REPO / "completions" / "agentic-context.bash")]).returncode == 0
        assert subprocess.run([sys.executable, "-B", "-I", str(REPO / "extensions" / "cross-os-ci" / "skills" / "cross-os-cli-kit" / "scripts" / "check_cli_parity.py"), str(REPO)], capture_output=True, text=True, timeout=10).returncode == 0

        cx_skill = home / ".agents" / "skills" / "demo-skill" / "SKILL.md"
        cx_skill.parent.mkdir(parents=True)
        cx_skill.write_text("---\nname: demo-skill\ndescription: Demo Codex skill.\n---\n", encoding="utf-8")
        assert budget.compute_budget(home, repo=REPO, run_bench=False)["agents"]["codex"]["skills_count"] == 1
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
    test_readme_craft_audit()
    test_wave_regressions_and_features()
    print("PASS: test_ecosystem (hook_adapter, audit_layout, upgrade_loop, web_research, uninstaller, 5-agent roundtrip, readme_craft, wave_regressions)")
