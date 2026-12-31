#!/usr/bin/env python3
"""Offline unit & negative tests for update_deps, installer deps/ecosystem, scan.py, and PS1 parity."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agentic.installer import deps as installer_deps  # noqa: E402
from agentic.installer import ecosystem as installer_eco  # noqa: E402
from agentic.test_helpers import make_fake_cli  # noqa: E402
from scripts import update_deps  # noqa: E402


def _load_parity_mod():
    prev_db = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        path = REPO / "extensions" / "cross-os-ci" / "skills" / "cross-os-cli-kit" / "scripts" / "check_cli_parity.py"
        spec = importlib.util.spec_from_file_location("check_cli_parity_test_mod", path)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        sys.dont_write_bytecode = prev_db


class TestUpdateDepsOffline(unittest.TestCase):
    def test_newest_npm_skips_deprecated_package(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fake_repo = Path(td)
            (fake_repo / "package.json").write_text(
                json.dumps({"dependencies": {"rulesync": "1.0.0", "typescript": "5.0.0", "typescript-language-server": "4.0.0", "pyright": "1.1.0"}}),
                encoding="utf-8",
            )

            def fake_out(*cmd: str) -> str:
                if cmd[-1] == "--json":
                    return json.dumps("9.9.9")
                if cmd[-1] == "deprecated":
                    return "unmaintained" if "rulesync@" in cmd[2] else ""
                return ""

            with (
                unittest.mock.patch.object(update_deps, "REPO", fake_repo),
                unittest.mock.patch.object(update_deps, "out", side_effect=fake_out),
                unittest.mock.patch.object(update_deps, "run") as m_run,
            ):
                update_deps.newest_npm()
            self.assertTrue(m_run.called)
            installed_args = m_run.call_args[0]
            self.assertFalse(any("rulesync@" in a for a in installed_args))
            self.assertTrue(any("typescript@9.9.9" == a for a in installed_args))

    def test_fetch_posix_backups_single_digest_mismatch_and_offline_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td)
            payload = b"fake-binary-bytes"
            good_digest = "sha256:" + hashlib.sha256(payload).hexdigest()
            asset = installer_deps.macos_asset("opengrep", "v1.0.0", "arm64")
            assert asset

            # Pre-provided digests: zero `gh api` calls
            def fake_run(*cmd: str, **kw: object) -> None:
                if "download" in cmd:
                    (folder / cmd[cmd.index("-p") + 1]).write_bytes(payload)

            with (
                unittest.mock.patch.object(update_deps, "out") as m_out,
                unittest.mock.patch.object(update_deps, "run", side_effect=fake_run),
            ):
                posix_map, uploads, _ = update_deps.fetch_posix_backups(
                    "opengrep", "v1.0.0", folder, {}, digests={asset: good_digest}
                )
            self.assertEqual(m_out.call_count, 0)
            self.assertIn(asset, posix_map)
            self.assertGreaterEqual(len(uploads), 1)

            # Digest mismatch must exit nonzero
            with (
                unittest.mock.patch.object(update_deps, "run", side_effect=fake_run),
                self.assertRaises(SystemExit),
            ):
                update_deps.fetch_posix_backups(
                    "opengrep", "v1.0.0", folder, {}, digests={asset: "sha256:" + "0" * 64}
                )

            # Offline fallback preserves existing_map entries
            existing = {"posix_backup": {asset: {"asset": f"opengrep-v1.0.0-{asset}", "sha256": "abc"}}}
            with (
                unittest.mock.patch.object(update_deps, "out", side_effect=subprocess.CalledProcessError(1, "gh")),
                unittest.mock.patch.object(update_deps, "run", side_effect=subprocess.CalledProcessError(1, "gh")),
            ):
                fallback_map, fb_uploads, _ = update_deps.fetch_posix_backups("opengrep", "v1.0.0", folder, existing)
            self.assertEqual(fb_uploads, [])
            self.assertEqual(fallback_map[asset]["sha256"], "abc")

    def test_deterministic_zip_and_verify_uploaded_archives(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "src"
            src.mkdir()
            (src / "a.txt").write_text("hello", encoding="utf-8")
            (src / ".lock-sha256").write_text("ignore", encoding="utf-8")
            z1, z2 = root / "z1.zip", root / "z2.zip"
            update_deps.deterministic_zip(src, z1)
            update_deps.deterministic_zip(src, z2)
            self.assertEqual(z1.read_bytes(), z2.read_bytes())
            with zipfile.ZipFile(z1) as zf:
                self.assertEqual(zf.namelist(), ["a.txt"])

            good = root / "rtk-v1.0.0-win.zip"
            with zipfile.ZipFile(good, "w") as zf:
                zf.writestr("nested/rtk.exe", b"MZ")
            update_deps.verify_uploaded_archives([good], {"rtk": "v1.0.0"})

            bad = root / "rtk-v1.0.0-bad.zip"
            with zipfile.ZipFile(bad, "w") as zf:
                zf.writestr("other.txt", b"x")
            with self.assertRaises(SystemExit):
                update_deps.verify_uploaded_archives([bad], {"rtk": "v1.0.0"})


class TestInstallerDepsAndEcosystem(unittest.TestCase):
    def test_macos_asset_and_ensure_node_modules(self) -> None:
        self.assertEqual(installer_deps.macos_asset("trivy", "v0.50.0", "arm64"), "trivy_0.50.0_macOS-ARM64.tar.gz")
        self.assertEqual(installer_deps.macos_asset("trivy", "v0.50.0", "x86_64"), "trivy_0.50.0_macOS-64bit.tar.gz")
        self.assertIsNone(installer_deps.macos_asset("trivy", "v0.50.0", "riscv64"))

        with tempfile.TemporaryDirectory() as td:
            fake_repo = Path(td)
            (fake_repo / "package-lock.json").write_text(
                json.dumps({"packages": {"node_modules/old": {"version": "1.0.0", "deprecated": "use new"}}}),
                encoding="utf-8",
            )
            with (
                unittest.mock.patch.object(installer_deps, "REPO", fake_repo),
                self.assertRaises(SystemExit),
            ):
                installer_deps.ensure_node_modules()

            lock_text = json.dumps({"packages": {"": {"name": "ok"}}})
            lock_file = fake_repo / "package-lock.json"
            lock_file.write_text(lock_text, encoding="utf-8")
            marker = fake_repo / "node_modules" / ".lock-sha256"
            marker.parent.mkdir(parents=True)
            marker.write_text(installer_deps.sha256(lock_file, text=True), encoding="utf-8")
            with (
                unittest.mock.patch.object(installer_deps, "REPO", fake_repo),
                unittest.mock.patch.object(installer_deps, "run_cmd") as m_cmd,
            ):
                installer_deps.ensure_node_modules()
            m_cmd.assert_not_called()

    def test_ecosystem_user_managed_quoted_codex_and_offline_plugins(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            bin_dir = home / ".local" / "bin"
            bin_dir.mkdir(parents=True)
            cfg = home / ".config" / "mcpls" / "mcpls.toml"
            cfg.parent.mkdir(parents=True)
            custom = "# user-managed\n[workspace]\nkeep = true\n"
            cfg.write_text(custom, encoding="utf-8")
            installer_eco.ensure_mcpls_config(home, bin_dir)
            self.assertEqual(cfg.read_text(encoding="utf-8"), custom)

            toml = home / ".codex" / "config.toml"
            toml.parent.mkdir(parents=True)
            toml.write_text(
                'model = "gpt"\n[mcp_servers."mcpls"]\ncommand = "mcpls"\n[mcp_servers.user_keep]\ncommand = "keep"\n',
                encoding="utf-8",
            )
            self.assertTrue(installer_eco.strip_codex_mcp_block(toml, managed_names=("mcpls",)))
            after = toml.read_text(encoding="utf-8")
            self.assertNotIn("mcpls", after)
            self.assertIn("user_keep", after)

            (home / ".gemini" / "config").mkdir(parents=True)
            created = installer_eco.ensure_antigravity_disabled_plugins(home, bin_dir, run_network=False)
            self.assertIn("cbm", created)
            self.assertNotIn("egm", created)


class TestScanAndPs1Parity(unittest.TestCase):
    def test_scan_py_flags_and_exit_codes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bin_dir = root / "bin"
            rules = root / "rules"
            (rules / "python").mkdir(parents=True)
            target = root / "proj"
            target.mkdir()
            (target / "a.py").write_text("x = 1\n", encoding="utf-8")
            log_file = root / "og.log"

            make_fake_cli(bin_dir, "trivy", "import sys; sys.exit(0)\n")
            make_fake_cli(
                bin_dir,
                "opengrep",
                f"import sys, pathlib; pathlib.Path({str(log_file)!r}).write_text(' '.join(sys.argv)); sys.exit(1 if '--severity=WARNING' in sys.argv else 0)\n",
            )
            env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}", "OPENGREP_RULES_DIR": str(rules)}
            r_clean = subprocess.run([sys.executable, "-I", str(REPO / "scripts" / "scan.py"), str(target)], env=env, capture_output=True, text=True)
            self.assertEqual(r_clean.returncode, 0, r_clean.stdout + r_clean.stderr)
            r_all = subprocess.run([sys.executable, "-I", str(REPO / "scripts" / "scan.py"), str(target), "--all"], env=env, capture_output=True, text=True)
            self.assertEqual(r_all.returncode, 1, r_all.stdout + r_all.stderr)
            self.assertIn("--severity=WARNING", log_file.read_text(encoding="utf-8"))

            # Missing rules dir -> exit 2
            env_no_rules = {**env, "OPENGREP_RULES_DIR": str(root / "missing")}
            r_norules = subprocess.run([sys.executable, "-I", str(REPO / "scripts" / "scan.py"), str(target)], env=env_no_rules, capture_output=True, text=True)
            self.assertEqual(r_norules.returncode, 2)

            # Missing binaries -> exit 2
            env_empty = {**os.environ, "PATH": str(root / "empty-bin"), "OPENGREP_RULES_DIR": str(rules)}
            r_nobin = subprocess.run([sys.executable, "-I", str(REPO / "scripts" / "scan.py"), str(target)], env=env_empty, capture_output=True, text=True)
            self.assertEqual(r_nobin.returncode, 2)

    def test_check_powershell_scripts(self) -> None:
        parity = _load_parity_mod()
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "bad.ps1").write_text(
                "[CmdletBinding()]\n"
                "param(\n"
                "  [string]$Dir = $PSScriptRoot\n"
                ")\n"
                "$x = $a ?? $b\n"
                "'hi' | Out-File -FilePath out.txt -Encoding UTF8\n",
                encoding="utf-8",
            )
            (root / "good.ps1").write_text(
                "[CmdletBinding()]\n"
                "param(\n"
                "  [string]$Dir = ''\n"
                ")\n"
                "$Dir = if ($Dir) { $Dir } else { $PSScriptRoot }\n"
                "$raw = Get-Content out.txt -Raw -Encoding UTF8\n"
                "[IO.File]::WriteAllText('out.txt', $raw, [Text.UTF8Encoding]::new($false))\n",
                encoding="utf-8",
            )
            issues = parity.check_powershell_scripts(root)
            joined = "\n".join(issues)
            self.assertIn("bad.ps1:3", joined)
            self.assertIn("bad.ps1:5", joined)
            self.assertIn("bad.ps1:6", joined)
            self.assertNotIn("good.ps1", joined)


if __name__ == "__main__":
    unittest.main(verbosity=2)
