#!/usr/bin/env python3
"""Unit tests for LICENSE.md, agentic.installer.env_picker, and `agentic-context env`."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agentic.cli_commands import cmd_env  # noqa: E402
from agentic.common import ENV_KEYS, MANIFEST_REL, read_json, write_json  # noqa: E402
from agentic.installer.env_picker import (  # noqa: E402
    MANAGED_ENV_SPECS,
    _pick_linux,
    _pick_macos,
    _pick_windows,
    apply_env_vars,
    default_env_map,
    discover_local_env,
    prompt_env_var,
    resolve_install_env_vars,
)


class TestLicenseAndReadme(unittest.TestCase):
    def test_apache_license_and_readme_link(self) -> None:
        lic = (REPO / "LICENSE.md").read_text(encoding="utf-8")
        self.assertIn("Apache License", lic)
        self.assertIn("Version 2.0, January 2004", lic)
        self.assertIn("Copyright 2026 MateuszM02", lic)
        self.assertIn("4. Redistribution.", lic)
        self.assertIn("6. Trademarks.", lic)
        self.assertNotIn("{{", lic)
        pkg = json.loads((REPO / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(pkg.get("license"), "Apache-2.0")
        readme = (REPO / "README.md").read_text(encoding="utf-8")
        self.assertIn("[Apache License, Version 2.0](LICENSE.md)", readme)
        self.assertIn("agentic-context env", readme)


class TestEnvPickerResolution(unittest.TestCase):
    def test_first_install_prompts_all_four_with_defaults_and_explorer(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            home = root / "home"
            home.mkdir()
            fake_repo = root / "repo"
            fake_repo.mkdir()
            (fake_repo / "install.py").write_text("", encoding="utf-8")
            custom_mem = root / "custom-memory"
            custom_mem.mkdir()
            custom_guards = root / "cfg" / "my-guards.json"

            # 1) Default AGENTIC_CONTEXT_DIR, 1) Default CLAUDE_GLOBAL_DIR,
            # 2) Explorer for APPFORGE_MEMORY_DIR, 2) Explorer for AGENTIC_LOCAL_GUARDS_FILE
            answers = iter(["1", "1", "2", "2"])
            logs: list[str] = []
            picked_calls: list[tuple[str, str]] = []

            def fake_picker(title: str, kind: str = "dir", initial: Path | None = None) -> tuple[str | None, str | None]:
                picked_calls.append((title, kind))
                if kind == "file":
                    return str(custom_guards), None
                return str(custom_mem), None

            with unittest.mock.patch.dict(os.environ, {}, clear=False):
                for k in ENV_KEYS:
                    os.environ.pop(k, None)
                resolved = resolve_install_env_vars(
                    home,
                    fake_repo,
                    interactive=True,
                    input_fn=lambda _p: next(answers),
                    print_fn=logs.append,
                    picker_fn=fake_picker,
                )

            joined = "\n".join(logs)
            for k in ENV_KEYS:
                self.assertIn(f"Configure {k}", joined)
            self.assertIn(f"1) Default ({fake_repo.resolve()})", joined)
            self.assertEqual(resolved["AGENTIC_CONTEXT_DIR"], str(fake_repo.resolve()))
            self.assertEqual(resolved["CLAUDE_GLOBAL_DIR"], str(fake_repo.resolve()))
            self.assertEqual(resolved["APPFORGE_MEMORY_DIR"], str(custom_mem.resolve()))
            self.assertEqual(resolved["AGENTIC_LOCAL_GUARDS_FILE"], str(custom_guards.resolve()))
            self.assertEqual([kind for _, kind in picked_calls], ["dir", "file"])

    def test_claude_global_defaults_to_chosen_agentic_dir(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            home = root / "home"
            home.mkdir()
            alt_repo = root / "alt-repo"
            alt_repo.mkdir()
            (alt_repo / "install.py").write_text("", encoding="utf-8")

            answers = iter(["2", "1", "1", "1"])
            with unittest.mock.patch.dict(os.environ, {}, clear=False):
                for k in ENV_KEYS:
                    os.environ.pop(k, None)
                resolved = resolve_install_env_vars(
                    home,
                    root / "orig-repo",
                    interactive=True,
                    input_fn=lambda _p: next(answers),
                    print_fn=lambda _m: None,
                    picker_fn=lambda _t, kind="dir", initial=None: (str(alt_repo), None),
                )
            self.assertEqual(resolved["AGENTIC_CONTEXT_DIR"], str(alt_repo.resolve()))
            self.assertEqual(resolved["CLAUDE_GLOBAL_DIR"], str(alt_repo.resolve()))

    def test_rerun_and_single_new_missing_var(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            home = root / "home"
            home.mkdir()
            fake_repo = root / "repo"
            fake_repo.mkdir()

            prompt_calls: list[str] = []
            with unittest.mock.patch.dict(os.environ, {}, clear=False):
                for k in ENV_KEYS:
                    os.environ.pop(k, None)
                existing = default_env_map(home, fake_repo)
                write_json(home / MANIFEST_REL, {"env_vars": existing})
                # All 4 already configured -> 0 prompts
                got_all = resolve_install_env_vars(
                    home,
                    fake_repo,
                    interactive=True,
                    input_fn=lambda p: (prompt_calls.append(p), "1")[1],
                    print_fn=lambda _m: None,
                )
                self.assertEqual(prompt_calls, [])
                self.assertEqual(got_all, existing)

                # Remove only AGENTIC_LOCAL_GUARDS_FILE -> prompt ONLY for that 1 var
                partial = {k: v for k, v in existing.items() if k != "AGENTIC_LOCAL_GUARDS_FILE"}
                write_json(home / MANIFEST_REL, {"env_vars": partial})
                logs: list[str] = []
                got_partial = resolve_install_env_vars(
                    home,
                    fake_repo,
                    interactive=True,
                    input_fn=lambda p: (prompt_calls.append(p), "1")[1],
                    print_fn=logs.append,
                )
                self.assertEqual(len(prompt_calls), 1)
                self.assertIn("AGENTIC_LOCAL_GUARDS_FILE", "\n".join(logs))
                self.assertNotIn("Configure AGENTIC_CONTEXT_DIR", "\n".join(logs))
                self.assertEqual(got_partial["AGENTIC_LOCAL_GUARDS_FILE"], existing["AGENTIC_LOCAL_GUARDS_FILE"])

                # --reconfigure-env re-prompts all 4
                write_json(home / MANIFEST_REL, {"env_vars": existing})
                reconf_prompts: list[str] = []
                resolve_install_env_vars(
                    home,
                    fake_repo,
                    interactive=True,
                    reconfigure=True,
                    input_fn=lambda p: (reconf_prompts.append(p), "1")[1],
                    print_fn=lambda _m: None,
                )
                self.assertEqual(len(reconf_prompts), 4)

                # --defaults skips prompts even when missing
                write_json(home / MANIFEST_REL, {})
                def_prompts: list[str] = []
                got_def = resolve_install_env_vars(
                    home,
                    fake_repo,
                    interactive=True,
                    use_defaults=True,
                    input_fn=lambda p: (def_prompts.append(p), "2")[1],
                    print_fn=lambda _m: None,
                )
                self.assertEqual(def_prompts, [])
                self.assertEqual(got_def, existing)

    def test_explorer_cancel_falls_back_to_manual_path(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            manual = Path(td) / "manual-mem"
            answers = iter(["2", "3", str(manual)])
            logs: list[str] = []
            picked = prompt_env_var(
                MANAGED_ENV_SPECS[2],
                str(Path(td) / "default-mem"),
                input_fn=lambda _p: next(answers),
                print_fn=logs.append,
                picker_fn=lambda _t, kind="dir", initial=None: (None, "cancelled"),
            )
            self.assertEqual(picked, str(manual.resolve()))
            self.assertIn("3) Type path manually", "\n".join(logs))


class TestExplorerBackends(unittest.TestCase):
    def test_macos_osascript_dir_and_cancel(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ok_res = subprocess.CompletedProcess([], 0, stdout=f"{td}/\n", stderr="")
            cancel_res = subprocess.CompletedProcess([], 1, stdout="", stderr="User canceled. (-128)")
            with (
                unittest.mock.patch("agentic.installer.env_picker.shutil.which", return_value="/usr/bin/osascript"),
                unittest.mock.patch("agentic.installer.env_picker.subprocess.run", side_effect=[ok_res, cancel_res]) as m_run,
            ):
                p, err = _pick_macos("Pick dir", "dir", Path(td), "g.json")
                self.assertEqual((p, err), (td, None))
                self.assertEqual(m_run.call_args_list[0][0][0][0], "osascript")
                self.assertIn("--", m_run.call_args_list[0][0][0])
                p2, err2 = _pick_macos("Pick file", "file", Path(td), "g.json")
                self.assertEqual((p2, err2), (None, "cancelled"))

    def test_windows_powershell_sta_file_and_dir(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ok_res = subprocess.CompletedProcess([], 0, stdout=f"{td}\n", stderr="")
            with (
                unittest.mock.patch("agentic.installer.env_picker.shutil.which", return_value="powershell.exe"),
                unittest.mock.patch("agentic.installer.env_picker.subprocess.run", return_value=ok_res) as m_run,
            ):
                p, err = _pick_windows("Pick dir", "dir", Path(td), "guards.json")
                self.assertEqual((p, err), (td, None))
                cmd = m_run.call_args[0][0]
                self.assertIn("-STA", cmd)
                self.assertEqual(m_run.call_args.kwargs["env"]["_AC_PICK_TITLE"], "Pick dir")
                p2, err2 = _pick_windows("Pick file", "file", Path(td), "guards.json")
                self.assertEqual((p2, err2), (td, None))
                self.assertIn("SaveFileDialog", m_run.call_args[0][0][-1])

    def test_linux_zenity_kdialog_and_headless(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ok_res = subprocess.CompletedProcess([], 0, stdout=f"{td}\n", stderr="")
            with unittest.mock.patch.dict(os.environ, {"DISPLAY": ":0"}, clear=False):
                with (
                    unittest.mock.patch("agentic.installer.env_picker.shutil.which", side_effect=lambda x: "/usr/bin/zenity" if x == "zenity" else None),
                    unittest.mock.patch("agentic.installer.env_picker.subprocess.run", return_value=ok_res) as m_run,
                ):
                    self.assertEqual(_pick_linux("Pick", "dir", Path(td), "a.json"), (td, None))
                    self.assertEqual(m_run.call_args[0][0][0], "zenity")
                with (
                    unittest.mock.patch("agentic.installer.env_picker.shutil.which", side_effect=lambda x: "/usr/bin/kdialog" if x == "kdialog" else None),
                    unittest.mock.patch("agentic.installer.env_picker.subprocess.run", return_value=ok_res) as m_run,
                ):
                    self.assertEqual(_pick_linux("Pick", "file", Path(td), "a.json"), (td, None))
                    self.assertEqual(m_run.call_args[0][0][0], "kdialog")
            clean = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
            with unittest.mock.patch.dict(os.environ, clean, clear=True):
                p, err = _pick_linux("Pick", "dir", Path(td), "a.json")
                self.assertIsNone(p)
                self.assertIn("no GUI file explorer", err or "")


class TestEnvCli(unittest.TestCase):
    def test_apply_and_cli_list_set_edit_reset_and_negatives(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            home = root / "home"
            home.mkdir()
            (home / ".claude").mkdir()
            write_json(home / ".claude" / "settings.json", {"env": {}})
            fake_repo = root / "repo"
            fake_repo.mkdir()
            custom_mem = root / "mem-custom"
            custom_guards = root / "guards-custom.json"

            # Apply initial values into temp home
            init_vals = default_env_map(home, fake_repo, is_temp_home=True)
            apply_env_vars(home, init_vals, is_temp_home=True, repo=fake_repo, seed_memory=False)
            disc = discover_local_env(home, fake_repo, include_process_env=False)
            self.assertEqual(disc, init_vals)

            # list --json via CLI subprocess
            cli = [sys.executable, "-I", str(REPO / "scripts" / "agentic_cli.py")]
            r_list = subprocess.run([*cli, "env", "list", "--home", str(home), "--json"], capture_output=True, text=True, check=False)
            self.assertEqual(r_list.returncode, 0, r_list.stderr)
            rows = json.loads(r_list.stdout)
            self.assertEqual([r["key"] for r in rows], list(ENV_KEYS))
            self.assertTrue(all(r["configured"] for r in rows))

            # set VALUE
            r_set = subprocess.run(
                [*cli, "env", "set", "APPFORGE_MEMORY_DIR", str(custom_mem), "--home", str(home)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(r_set.returncode, 0, r_set.stderr)
            self.assertEqual(read_json(home / MANIFEST_REL)["env_vars"]["APPFORGE_MEMORY_DIR"], str(custom_mem.resolve()))

            # set --browse via cmd_env with mocked explorer
            args_browse = argparse.Namespace(
                action="set", var="AGENTIC_LOCAL_GUARDS_FILE", value=None, browse=True, use_default=False, home=home, json=False,
            )
            rc_b = cmd_env(args_browse, repo=fake_repo, print_fn=lambda _m: None, picker_fn=lambda _t, kind="dir", initial=None: (str(custom_guards), None))
            self.assertEqual(rc_b, 0)
            self.assertEqual(read_json(home / MANIFEST_REL)["env_vars"]["AGENTIC_LOCAL_GUARDS_FILE"], str(custom_guards.resolve()))

            # edit single var choosing explorer
            browsed_mem = root / "mem-browsed"
            args_edit = argparse.Namespace(
                action="edit", var="APPFORGE_MEMORY_DIR", value=None, browse=False, use_default=False, home=home, json=False,
            )
            rc_e = cmd_env(
                args_edit,
                repo=fake_repo,
                input_fn=lambda _p: "2",
                print_fn=lambda _m: None,
                picker_fn=lambda _t, kind="dir", initial=None: (str(browsed_mem), None),
            )
            self.assertEqual(rc_e, 0)
            self.assertEqual(read_json(home / MANIFEST_REL)["env_vars"]["APPFORGE_MEMORY_DIR"], str(browsed_mem.resolve()))

            # reset single var
            args_rst = argparse.Namespace(
                action="reset", var="APPFORGE_MEMORY_DIR", value=None, browse=False, use_default=False, home=home, json=False,
            )
            self.assertEqual(cmd_env(args_rst, repo=fake_repo, print_fn=lambda _m: None), 0)
            self.assertEqual(read_json(home / MANIFEST_REL)["env_vars"]["APPFORGE_MEMORY_DIR"], init_vals["APPFORGE_MEMORY_DIR"])

            # negative cases: unknown var, missing value
            r_bad_var = subprocess.run([*cli, "env", "set", "NO_SUCH_VAR", str(root), "--home", str(home)], capture_output=True, text=True, check=False)
            self.assertNotEqual(r_bad_var.returncode, 0)
            r_no_val = subprocess.run([*cli, "env", "set", "APPFORGE_MEMORY_DIR", "--home", str(home)], capture_output=True, text=True, check=False)
            self.assertNotEqual(r_no_val.returncode, 0)

    def test_single_var_preserves_siblings_and_profile_escape_roundtrip(self) -> None:
        from agentic.installer.env import update_shell_profile
        from agentic.installer.env_picker import _read_profile_env

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            home = root / "home"
            home.mkdir()
            (home / ".claude").mkdir()
            write_json(home / ".claude" / "settings.json", {"env": {}})
            fake_repo = root / "repo"
            fake_repo.mkdir()
            profile_name = ".zshrc" if (sys.platform == "darwin" or "zsh" in os.environ.get("SHELL", "")) else ".bashrc"
            profile = home / profile_name
            profile.write_text("# user header line\nexport MY_KEEP=1\n", encoding="utf-8")

            init_vals = default_env_map(home, fake_repo, is_temp_home=True)
            apply_env_vars(home, init_vals, is_temp_home=True, repo=fake_repo, seed_memory=False)
            new_mem = str((root / "mem-new").resolve())
            args_set = argparse.Namespace(
                action="set", var="APPFORGE_MEMORY_DIR", value=new_mem, browse=False, use_default=False, home=home, json=False,
            )
            self.assertEqual(cmd_env(args_set, repo=fake_repo, print_fn=lambda _m: None), 0)
            expected = {**init_vals, "APPFORGE_MEMORY_DIR": new_mem}
            expected_claude = {k: Path(v).as_posix() for k, v in expected.items()}
            self.assertEqual(read_json(home / MANIFEST_REL)["env_vars"], expected)
            self.assertEqual(read_json(home / ".claude" / "settings.json")["env"], expected_claude)
            if os.name != "nt":
                self.assertIn("# user header line", profile.read_text(encoding="utf-8"))
                self.assertIn("export MY_KEEP=1", profile.read_text(encoding="utf-8"))
                self.assertEqual(_read_profile_env(home), expected)

            # Reset restores only APPFORGE_MEMORY_DIR while keeping sibling vars intact
            args_rst = argparse.Namespace(
                action="reset", var="APPFORGE_MEMORY_DIR", value=None, browse=False, use_default=False, home=home, json=False,
            )
            self.assertEqual(cmd_env(args_rst, repo=fake_repo, print_fn=lambda _m: None), 0)
            init_claude = {k: Path(v).as_posix() for k, v in init_vals.items()}
            self.assertEqual(read_json(home / MANIFEST_REL)["env_vars"], init_vals)
            self.assertEqual(read_json(home / ".claude" / "settings.json")["env"], init_claude)
            if os.name != "nt":
                self.assertEqual(_read_profile_env(home), init_vals)

            # Special-char roundtrip & control-char injection rejection
            tricky = r'/tmp/my dir/$HOME_LITERAL/"quoted"\back`tick`'
            update_shell_profile(home, {"APPFORGE_MEMORY_DIR": tricky, "AGENTIC_CONTEXT_DIR": "/opt/ac"})
            parsed = _read_profile_env(home)
            self.assertEqual(parsed["APPFORGE_MEMORY_DIR"], tricky)
            self.assertEqual(parsed["AGENTIC_CONTEXT_DIR"], "/opt/ac")
            for bad in ("/a\nb", "/a\rb", "/a\x00b"):
                with self.assertRaises(ValueError):
                    update_shell_profile(home, {"APPFORGE_MEMORY_DIR": bad})


if __name__ == "__main__":
    unittest.main(verbosity=2)
