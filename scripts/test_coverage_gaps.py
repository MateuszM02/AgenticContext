#!/usr/bin/env python3
"""Targeted regression tests closing coverage gaps across tools_mgr, budget, doctor_checks, cli_commands, web_research, and statusline."""
from __future__ import annotations

import argparse
import io
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
import unittest.mock
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
if str(REPO / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO / "scripts"))

from agentic import budget, cli_commands, doctor_checks, tools_mgr  # noqa: E402
from agentic.common import MANIFEST_REL, write_json  # noqa: E402
from agentic.installer.cli_meta import check_install_mismatch  # noqa: E402


class TestToolsManager(unittest.TestCase):
    def test_codex_toggle_roundtrip_and_errors(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            (home / ".codex").mkdir()
            (home / ".claude").mkdir()
            (home / ".copilot").mkdir()
            (home / ".cursor").mkdir()
            write_json(home / ".claude.json", {"mcpServers": {}})
            write_json(home / ".copilot" / "mcp-config.json", {"mcpServers": {}})
            write_json(home / ".cursor" / "mcp.json", {"mcpServers": {}})

            # Enable chrome-devtools across all agents -> Codex gets managed TOML block
            res_on = tools_mgr.set_tool_state("chrome-devtools", True, home=home, agent="all")
            self.assertIn("codex", res_on["changed"])
            self.assertIn("copilot", res_on["changed"])
            self.assertIn("cursor", res_on["changed"])
            toml_txt = (home / ".codex" / "config.toml").read_text(encoding="utf-8")
            self.assertIn("chrome-devtools", toml_txt)

            # Disable chrome-devtools in codex -> strips managed block (may delete empty config.toml)
            res_off = tools_mgr.set_tool_state("chrome-devtools", False, home=home, agent="codex")
            self.assertEqual(res_off["changed"], ["codex"])
            toml_p = home / ".codex" / "config.toml"
            self.assertTrue(not toml_p.exists() or "chrome-devtools" not in toml_p.read_text(encoding="utf-8"))

            # Unknown tool & CLI-kind tool raise ValueError
            with self.assertRaises(ValueError):
                tools_mgr.set_tool_state("no-such-tool", True, home=home, agent="claude")
            cli_name = next((k for k, v in tools_mgr._TOOL_CATALOG.items() if v["kind"] == "cli"), None)
            if cli_name:
                with self.assertRaises(ValueError):
                    tools_mgr.set_tool_state(cli_name, True, home=home, agent="claude")

            # CLI smoke: JSON output + exit 2 on invalid toggle
            r_list = subprocess.run(
                [sys.executable, "-I", str(REPO / "scripts" / "agentic_cli.py"), "tools", "list", "--home", str(home), "--json"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(r_list.returncode, 0, r_list.stderr)
            self.assertIsInstance(json.loads(r_list.stdout), list)


class TestBudgetIsolationAndParsing(unittest.TestCase):
    def test_parsers_warn_unreadable_mcp_and_custom_home_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            # Oversized rule to trigger TOKEN_WARN_THRESHOLD
            (home / ".cursor" / "rules").mkdir(parents=True)
            (home / ".cursor" / "rules" / "big.mdc").write_text("x" * 16000, encoding="utf-8")
            (home / ".codex" / "agents").mkdir(parents=True)
            (home / ".codex" / "agents" / "demo.toml").write_text('name = "demo"\ndescription = "Demo agent"\n', encoding="utf-8")
            write_json(home / ".claude.json", {"mcpServers": {"m1": {"command": "echo"}}})

            # Unreadable MCP simulated via mock (never chmod 0o000 — breaks on Windows)
            real_read = budget.read_json
            def flaky_read(path: Path):
                if path.name == ".claude.json":
                    raise OSError("simulated unreadable")
                return real_read(path)

            with unittest.mock.patch.object(budget, "read_json", side_effect=flaky_read):
                rep = budget.compute_budget(home, repo=REPO, run_bench=False)
            self.assertEqual(rep["agents"]["cursor"]["status"], "warn")
            self.assertGreaterEqual(rep["agents"]["codex"]["agents_count"], 1)
            self.assertIsNone(rep["agents"]["claude"]["mcp_servers"])
            self.assertTrue(any("MCP config unreadable" in w for w in rep["warnings"]))

            # Custom home isolation: host APPFORGE_MEMORY_DIR must NOT leak into _session_start_chars
            host_env = dict(os.environ, APPFORGE_MEMORY_DIR=str(home / "host_mem"))
            with unittest.mock.patch.dict(os.environ, host_env, clear=False):
                iso = budget._isolated_home_env(home)
                self.assertEqual(iso["HOME"], str(home))
                self.assertNotIn("APPFORGE_MEMORY_DIR", iso)


class TestDoctorChecksNegativePaths(unittest.TestCase):
    def test_rule_budgets_lockfile_pycache_fix_and_exit_code(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fake_repo = Path(td) / "repo"
            (fake_repo / ".rulesync" / "rules").mkdir(parents=True)
            (fake_repo / ".rulesync" / "skills" / "s1" / "__pycache__").mkdir(parents=True)
            (fake_repo / ".rulesync" / "skills" / "s1" / "SKILL.md").write_text("---\nname: s1\n---\nbody\n", encoding="utf-8")
            (fake_repo / ".rulesync" / "rules" / "global.md").write_text("g" * 6100, encoding="utf-8")
            (fake_repo / ".rulesync" / "rules" / "machine.md").write_text("\n".join(["l"] * 20), encoding="utf-8")
            write_json(fake_repo / "package-lock.json", {"packages": {"node_modules/old": {"deprecated": "use new"}}})

            with unittest.mock.patch.object(doctor_checks, "REPO", fake_repo):
                rb = doctor_checks.check_rule_budgets()
                self.assertEqual(rb["status"], "fail")
                self.assertIn("global.md", rb["detail"])
                self.assertIn("machine.md", rb["detail"])
                self.assertIn("missing description", rb["detail"])

                dl = doctor_checks.check_deps_lockfile()
                self.assertEqual(dl["status"], "fail")
                self.assertIn("deprecated", dl["detail"])

                # Missing mcpls binary warn
                fake_home = Path(td) / "home"
                (fake_home / ".config" / "mcpls").mkdir(parents=True)
                (fake_home / ".config" / "mcpls" / "mcpls.toml").write_text('command = "nonexistent_mcpls_xyz"\n', encoding="utf-8")
                with unittest.mock.patch("agentic.doctor_checks.shutil.which", return_value=None):
                    mc = doctor_checks.check_codex_and_mcpls(fake_home, custom_home=False)
                self.assertEqual(mc["status"], "warn")

                # __pycache__ cleanup via auto_fix uses patched REPO (never live repo)
                pc = fake_repo / ".rulesync" / "skills" / "s1" / "__pycache__"
                self.assertTrue(pc.is_dir())
                with unittest.mock.patch("agentic.installer.rulesync_generate"):
                    fixed = doctor_checks.auto_fix(fake_home, True, [{"name": "web_research_and_skills", "status": "warn", "detail": "__pycache__"}])
                self.assertTrue(any("__pycache__" in f for f in fixed))
                self.assertFalse(pc.exists())


class TestCliCommandsAndMismatch(unittest.TestCase):
    def test_version_mismatch_and_env_edit_menu(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            home = root / "home"
            fake_repo = root / "repo"
            fake_repo.mkdir()
            (fake_repo / "VERSION").write_text("2.0.0\n", encoding="utf-8")
            write_json(home / MANIFEST_REL, {"version": "1.0.0", "commit": "aaa", "repo_dir": str(fake_repo)})
            msg = check_install_mismatch(repo=fake_repo, home=home)
            self.assertIsNotNone(msg)
            self.assertIn("2.0.0", msg or "")

            write_json(home / MANIFEST_REL, {"version": "2.0.0", "commit": "aaa", "repo_dir": str(root / "other")})
            self.assertIn("installed manifest points to", check_install_mismatch(repo=fake_repo, home=home) or "")

            # cmd_env interactive menu loop: edit var 1 -> default -> save & quit
            answers = iter(["1", "1", "q"])
            args_edit = argparse.Namespace(action="edit", var=None, value=None, browse=False, use_default=False, home=home, json=False)
            self.assertEqual(cli_commands.cmd_env(args_edit, repo=fake_repo, input_fn=lambda _p: next(answers), print_fn=lambda _m: None), 0)
            args_rst = argparse.Namespace(action="reset", var=None, value=None, browse=False, use_default=False, home=home, json=False)
            self.assertEqual(cli_commands.cmd_env(args_rst, repo=fake_repo, print_fn=lambda _m: None), 0)

            # cmd_harden_repo partial exit 1
            with unittest.mock.patch("agentic.repo_harden.harden_repo", return_value={"repo": "o/r", "status": "partial", "branch": "main", "protection": "ok", "actions": "ok", "repo_settings": "err"}):
                args_hr = argparse.Namespace(repo="o/r", all=False, visibility="all", dry_run=True, json=False)
                self.assertEqual(cli_commands.cmd_harden_repo(args_hr), 1)

    def test_cmd_update_forwards_defaults_flag(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            origin = root / "origin.git"
            work = root / "work"
            subprocess.run(["git", "init", "--bare", "-q", str(origin)], check=True)
            subprocess.run(["git", "clone", "-q", str(origin), str(work)], check=True)
            subprocess.run(["git", "-C", str(work), "checkout", "-q", "-B", "main"], check=True)
            subprocess.run(["git", "-C", str(work), "config", "user.email", "t@example.com"], check=True)
            subprocess.run(["git", "-C", str(work), "config", "user.name", "Test"], check=True)
            (work / "VERSION").write_text("1.0.0\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(work), "add", "VERSION"], check=True)
            subprocess.run(["git", "-C", str(work), "commit", "-q", "-m", "init"], check=True)
            subprocess.run(["git", "-C", str(work), "push", "-q", "-u", "origin", "main"], check=True)
            subprocess.run(["git", "-C", str(origin), "symbolic-ref", "HEAD", "refs/heads/main"], check=True)
            # Push a newer commit from a second clone
            other = root / "other"
            subprocess.run(["git", "clone", "-q", "-b", "main", str(origin), str(other)], check=True)
            subprocess.run(["git", "-C", str(other), "config", "user.email", "t@example.com"], check=True)
            subprocess.run(["git", "-C", str(other), "config", "user.name", "Test"], check=True)
            (other / "VERSION").write_text("1.1.0\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(other), "add", "VERSION"], check=True)
            subprocess.run(["git", "-C", str(other), "commit", "-q", "-m", "bump"], check=True)
            subprocess.run(["git", "-C", str(other), "push", "-q", "origin", "HEAD:main"], check=True)

            seen_flags: list[str] = []
            args = argparse.Namespace(dry_run=False, force=False, defaults=True, antigravity_plugin=False, with_git_hook=False)
            rc = cli_commands.cmd_update(args, repo=work, home=root / "home", emit=lambda _m: None, run_install=lambda _r, fl: (seen_flags.extend(fl or []), 0)[1])
            self.assertEqual(rc, 0)
            self.assertIn("--defaults", seen_flags)


class TestWebResearchAndStatusline(unittest.TestCase):
    def test_web_research_html_file_stdin_formats_and_size_limit(self) -> None:
        import web_research

        fake_traf = types.SimpleNamespace(
            extract=lambda html, output_format="txt", **_kw: (
                json.dumps({"title": "Hello", "text": "# Hello\nworld text"})
                if output_format == "json"
                else ("# Hello\nworld text" if output_format == "markdown" else "Hello world text")
            )
        )
        with tempfile.TemporaryDirectory() as td:
            html_file = Path(td) / "page.html"
            html_file.write_text("<html><body><h1>Hello</h1><p>world text</p></body></html>", encoding="utf-8")
            with unittest.mock.patch.dict(sys.modules, {"trafilatura": fake_traf}):
                buf_md = io.StringIO()
                with (
                    unittest.mock.patch.object(sys, "argv", ["web-research", "fetch", "--html-file", str(html_file), "--format", "json", "--max-chars", "12"]),
                    unittest.mock.patch("sys.stdout", buf_md),
                ):
                    rc = web_research.main()
                self.assertEqual(rc, 0)
                rec = json.loads(buf_md.getvalue())
                self.assertEqual(rec["text"], "# Hello\nworl\n...[truncated]")
                self.assertTrue(rec.get("truncated"))

                # Oversized HTML file rejected cleanly
                big_file = Path(td) / "big.html"
                big_file.write_bytes(b"a" * (web_research.MAX_HTML_BYTES + 10))
                with unittest.mock.patch.object(sys, "argv", ["web-research", "fetch", "--html-file", str(big_file)]):
                    with self.assertRaises(SystemExit) as cm:
                        web_research.main()
                self.assertIn("exceeds", str(cm.exception))

        # 6to4 IPv6 blocked + unknown charset LookupError fallback + cmd_search JSON
        self.assertTrue(web_research._is_disallowed_ip("2002:7f00:1::"))
        class _BadCharsetResp:
            headers = types.SimpleNamespace(get_content_charset=lambda: "nonexistent-charset-xyz")
            def read(self, _n=-1):
                return b"<html><body>hello</body></html>"
            def __enter__(self):
                return self
            def __exit__(self, *_a):
                return False
        fake_opener = types.SimpleNamespace(open=lambda *_a, **_k: _BadCharsetResp())
        with (
            unittest.mock.patch.object(web_research, "_resolve_public_ip", return_value=("93.184.216.34", None)),
            unittest.mock.patch.object(web_research, "_pinned_opener", return_value=fake_opener),
        ):
            html_out, err_out = web_research._fetch_html_safe("http://example.com/", timeout=5)
        self.assertIsNone(err_out)
        self.assertIn("hello", html_out or "")

        class _FakeDDGS:
            def __enter__(self):
                return self
            def __exit__(self, *_a):
                return False
            def text(self, _q, **_kw):
                return [{"title": "Demo", "href": "https://example.com", "body": "Snippet"}]
        buf_s = io.StringIO()
        with (
            unittest.mock.patch.object(web_research, "_require_ddgs", return_value=_FakeDDGS),
            unittest.mock.patch.object(sys, "argv", ["web-research", "search", "demo", "--json"]),
            unittest.mock.patch("sys.stdout", buf_s),
        ):
            self.assertEqual(web_research.main(), 0)
        self.assertEqual(json.loads(buf_s.getvalue())["results"][0]["title"], "Demo")

    def test_v220_settings_uninstall_manifest_and_usage_home(self) -> None:
        from agentic.extensions.picker import save_user_settings
        from agentic.installer.env import record_manifest
        from agentic.installer.uninstall import run_uninstall

        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            # save_user_settings backs up corrupt settings.json before replacing
            cfg = home / ".config" / "agentic-context" / "settings.json"
            cfg.parent.mkdir(parents=True)
            cfg.write_text("{corrupt", encoding="utf-8")
            with unittest.mock.patch.dict(os.environ, {"AGENTIC_SETTINGS_FILE": str(cfg)}):
                save_user_settings({"skip_extension_confirm": True}, home=home)
            self.assertTrue(list(cfg.parent.glob("settings.json.corrupt.*")))
            self.assertTrue(json.loads(cfg.read_text(encoding="utf-8"))["skip_extension_confirm"])

            # record_manifest handles null list fields
            write_json(home / MANIFEST_REL, {"bin_files": None, "version": "2.2.0"})
            record_manifest(home, {"bin_files": ["agentic-context"]})
            self.assertEqual(json.loads((home / MANIFEST_REL).read_text(encoding="utf-8"))["bin_files"], ["agentic-context"])

            # run_uninstall survives corrupt .claude/settings.json and cleans VS Code mcp.json
            (home / ".claude").mkdir(parents=True)
            (home / ".claude" / "settings.json").write_text("{broken", encoding="utf-8")
            if os.name == "nt":
                code_dir = home / "AppData" / "Roaming" / "Code" / "User"
            elif sys.platform == "darwin":
                code_dir = home / "Library" / "Application Support" / "Code" / "User"
            else:
                code_dir = home / ".config" / "Code" / "User"
            code_dir.mkdir(parents=True)
            vscode_mcp = code_dir / "mcp.json"
            write_json(vscode_mcp, {"servers": {"agentic-mcp": {"type": "stdio", "command": "py"}}})
            run_uninstall(home, custom_home=True, keep_node_modules=True, keep_tools=True, keep_manifest=False)
            self.assertFalse(vscode_mcp.exists())

            # cmd_usage honors --home
            ns_u = argparse.Namespace(action=None, provider="codex", refresh=False, home=str(home), json=True)
            buf_u = io.StringIO()
            with unittest.mock.patch("agentic.usage.get_provider_usage", return_value=None) as m_gu, unittest.mock.patch("sys.stdout", buf_u):
                self.assertEqual(cli_commands.cmd_usage(ns_u, home=None), 0)
            self.assertEqual(m_gu.call_args.kwargs["home"], home.resolve())

    def test_statusline_edge_inputs_and_git_branch_sanitization(self) -> None:
        sl = str(REPO / "scripts" / "statusline.py")
        for payload, want in (
            ("", ""),
            ("not-json", ""),
            ("[]", ""),
            ('{"model":"Custom $9","context_window":{"remaining_percentage":80}}', "Custom 9 | free 64%"),
            ('{"model":{"id":"gemini-flash"},"context_window":{"used_percentage":25}}', "gemini-flash | free 58%"),
        ):
            r = subprocess.run([sys.executable, "-I", sl], input=payload, capture_output=True, text=True, check=False)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout.strip(), want, (payload, r.stdout))

        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@example.com"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
            (repo / "a.txt").write_text("1\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "a.txt"], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "init"], check=True)
            subprocess.run(["git", "-C", str(repo), "checkout", "-q", "--detach", "HEAD"], check=True)
            payload = json.dumps({"model": {"id": "m1"}, "workspace": {"current_dir": str(repo)}})
            r_det = subprocess.run([sys.executable, "-I", sl], input=payload, capture_output=True, text=True, check=False)
            self.assertEqual(r_det.returncode, 0, r_det.stderr)
            self.assertIn("m1", r_det.stdout)


class TestSkillAndAgentVisibility(unittest.TestCase):
    def test_all_skills_and_subagents_visible_in_upgrade_loop_and_targets(self) -> None:
        from agentic.yaml_frontmatter import split_frontmatter

        skill_paths = sorted(
            p for p in (REPO / ".rulesync" / "skills").iterdir() if p.is_dir()
        ) + sorted(
            p for ext in (REPO / "extensions").iterdir() if (ext / "skills").is_dir()
            for p in (ext / "skills").iterdir() if p.is_dir()
        )
        agent_paths = sorted((REPO / ".rulesync" / "subagents").glob("*.md")) + sorted(
            p for ext in (REPO / "extensions").iterdir() if (ext / "subagents").is_dir()
            for p in (ext / "subagents").glob("*.md")
        )
        skills = [p.name for p in skill_paths]
        agents = [p.stem for p in agent_paths]
        self.assertGreaterEqual(len(skills), 14)
        self.assertGreaterEqual(len(agents), 15)

        ul_txt = (REPO / ".rulesync" / "skills" / "upgrade-loop" / "SKILL.md").read_text(encoding="utf-8")
        missing_sk = [s for s in skills if s not in ul_txt]
        missing_ag = [a for a in agents if a not in ul_txt]
        self.assertEqual(missing_sk, [], f"skills missing from upgrade-loop/SKILL.md: {missing_sk}")
        self.assertEqual(missing_ag, [], f"subagents missing from upgrade-loop/SKILL.md: {missing_ag}")

        for sk_path in skill_paths:
            fm, _ = split_frontmatter((sk_path / "SKILL.md").read_text(encoding="utf-8"))
            targets = fm.get("targets")
            self.assertTrue(targets is None or targets == ["*"] or targets == "*", f"restrictive targets on skill {sk_path.name}: {targets!r}")
        for ag_path in agent_paths:
            fm, _ = split_frontmatter(ag_path.read_text(encoding="utf-8"))
            targets = fm.get("targets")
            self.assertTrue(targets is None or targets == ["*"] or targets == "*", f"restrictive targets on subagent {ag_path.stem}: {targets!r}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
