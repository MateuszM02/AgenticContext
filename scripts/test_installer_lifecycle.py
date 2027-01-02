#!/usr/bin/env python3
"""Wave 5 offline tests for deps, ecosystem, install, uninstall, extensions, sidecar, picker, and env_picker."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

import install as install_mod
from agentic.extensions import manager as ext_mgr, picker as ext_picker, sidecar as ext_sidecar
from agentic.installer import deps, ecosystem, env_picker, uninstall


def _make_tar_gz(member_name: str, data: bytes) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        info = tarfile.TarInfo(member_name)
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _expect_exit(fn, *args, **kwargs) -> None:
    try:
        fn(*args, **kwargs)
    except SystemExit:
        return
    raise AssertionError(f"expected SystemExit from {fn.__name__}")


def test_deps_lifecycle() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        home, bin_dir, fake_repo, rules_dir = root / "h", root / "bin", root / "repo", root / "rules"
        bin_dir.mkdir(parents=True)
        (fake_repo / "node_modules").mkdir(parents=True)
        (fake_repo / "package-lock.json").write_text('{"packages":{}}\n', encoding="utf-8")
        (bin_dir / "rtk").write_text("#!/bin/sh\n", encoding="utf-8")
        with mock.patch.object(deps, "out_cmd", return_value="rtk 9.9.9"):
            assert deps._tool_is_current("rtk", "v9.9.9", bin_dir) is True
        with mock.patch.object(deps, "out_cmd", side_effect=OSError("bad")):
            assert deps._tool_is_current("rtk", "v9.9.9", bin_dir) is False
        with mock.patch.object(deps, "_tool_is_current", return_value=False):
            missing = deps.plan_missing_core_deps(home, bin_dir, repo=fake_repo, rules_dir=rules_dir)
        assert any(m["name"] == "node_modules" for m in missing)
        assert "Total estimated download" in deps.format_missing_deps_table(missing)
        assert deps.confirm_first_install_deps([], interactive=True, auto_approve=False) is True
        assert deps.confirm_first_install_deps(missing, interactive=False, auto_approve=False, emit=lambda _: None) is True
        assert deps.confirm_first_install_deps(missing, interactive=True, auto_approve=False, input_fn=lambda _: "yes", emit=lambda _: None) is True
        assert deps.confirm_first_install_deps(missing, interactive=True, auto_approve=False, input_fn=lambda _: "n", emit=lambda _: None) is False
        def _eof(_: str) -> str:
            raise EOFError()
        assert deps.confirm_first_install_deps(missing, interactive=True, auto_approve=False, input_fn=_eof, emit=lambda _: None) is False
        msgs: list[str] = []
        deps.notify_new_core_deps(missing[:1], emit=msgs.append)
        assert msgs and "without prompting" in msgs[0]

        payload = b"hello-asset"
        digest = hashlib.sha256(payload).hexdigest()
        def _write_asset(_r, _t, _a, dest: Path) -> Path:
            dest.write_bytes(payload)
            return dest
        with mock.patch.object(deps, "load_deps", return_value={"release": "deps-v1"}):
            with mock.patch.object(deps, "run_cmd", side_effect=FileNotFoundError("no gh")):
                with mock.patch.object(deps, "_https_download_release_asset", side_effect=_write_asset):
                    assert deps.fetch_backup("a.bin", digest, root).read_bytes() == payload
                    _expect_exit(deps.fetch_backup, "a.bin", "0" * 64, root)

        # ensure_node_modules: deprecated refusal, marker hit, backup zip fallback
        lock_file = fake_repo / "package-lock.json"
        lock_file.write_text('{"packages":{"node_modules/old":{"version":"1.0","deprecated":"old"}}}\n', encoding="utf-8")
        with mock.patch.object(deps, "REPO", fake_repo):
            _expect_exit(deps.ensure_node_modules)
            lock_file.write_text('{"packages":{}}\n', encoding="utf-8")
            lsha = deps.sha256(lock_file, text=True)
            marker = fake_repo / "node_modules" / ".lock-sha256"
            marker.write_text(lsha, encoding="utf-8")
            with mock.patch.object(deps, "run_cmd") as m_run:
                deps.ensure_node_modules()
                m_run.assert_not_called()
            marker.unlink()
            zpath = root / "nm.zip"
            with zipfile.ZipFile(zpath, "w") as zf:
                zf.writestr("node_modules/pkg/index.js", "module.exports={};")
            fake_deps = {"node_modules": {"lock_sha256": lsha, "asset": "nm.zip", "sha256": "x"}}
            with mock.patch.object(deps, "run_cmd", side_effect=subprocess.CalledProcessError(1, "npm")):
                with mock.patch.object(deps, "load_deps", return_value=fake_deps):
                    with mock.patch.object(deps, "fetch_backup", return_value=zpath):
                        deps.ensure_node_modules()
            assert (fake_repo / "node_modules" / "pkg" / "index.js").is_file()

        assert deps.macos_asset("rtk", "v1.0.0", "arm64") == "rtk-oss-aarch64-apple-darwin.tar.gz"
        assert deps.macos_asset("rtk", "v1.0.0", "x86_64") == "rtk-oss-x86_64-apple-darwin.tar.gz"
        assert deps.macos_asset("rtk", "v1.0.0", "sparc") is None
        assert deps.linux_asset("opengrep", "v2.0.0", "x86_64") == "opengrep_linux_x86"
        assert deps.linux_asset("opengrep", "v1.5.0", "arm64") == "opengrep_manylinux_aarch64"
        assert deps.linux_asset("rtk", "v1.0.0", "mips") is None

        tar_bytes = _make_tar_gz("pkg/mytool", b"#!/bin/sh\necho ok\n")
        tar_sha = hashlib.sha256(tar_bytes).hexdigest()
        tool_meta = {"tag": "v1.0.0", "repo": "o/r", "posix_backup": {"rtk-oss-aarch64-apple-darwin.tar.gz": {"asset": "bk.tgz", "sha256": tar_sha}}}
        def _dl_tar(_r, _t, _a, dest: Path) -> Path:
            dest.write_bytes(tar_bytes)
            return dest
        with mock.patch.object(sys, "platform", "darwin"), mock.patch.object(deps, "macos_asset", return_value="rtk-oss-aarch64-apple-darwin.tar.gz"):
            with mock.patch("shutil.which", return_value=None):
                with mock.patch.object(deps, "_https_download_release_asset", side_effect=_dl_tar):
                    assert deps._install_tool_posix("mytool", tool_meta, bin_dir) == "mytool"
                with mock.patch.object(deps, "_https_download_release_asset", side_effect=OSError("offline")):
                    with mock.patch.object(deps, "fetch_backup", side_effect=lambda _a, _d, d: _dl_tar(None, None, None, Path(d) / "bk.tgz")):
                        assert deps._install_tool_posix("mytool", tool_meta, bin_dir) == "mytool"
                bad_meta = {"tag": "v1.0.0", "repo": "o/r", "posix_backup": {"rtk-oss-aarch64-apple-darwin.tar.gz": {"asset": "bk.tgz", "sha256": "f" * 64}}}
                with mock.patch.object(deps, "_https_download_release_asset", side_effect=_dl_tar):
                    _expect_exit(deps._install_tool_posix, "mytool", bad_meta, bin_dir)

        # ensure_rules commit hit & gh fail -> backup
        rz = root / "rules.zip"
        with zipfile.ZipFile(rz, "w") as zf:
            zf.writestr("repo-abc/python/r.yaml", "rules: []\n")
        rmeta = {"opengrep_rules": {"repo": "o/rules", "commit": "abc123", "dirs": ["python"], "backup": "r.zip", "sha256": "s"}}
        with mock.patch.object(deps, "load_deps", return_value=rmeta):
            with mock.patch.object(deps, "run_cmd", side_effect=subprocess.CalledProcessError(1, "gh")):
                with mock.patch.object(deps, "fetch_backup", return_value=rz):
                    deps.ensure_rules(rules_dir)
            assert (rules_dir / ".commit").read_text(encoding="utf-8") == "abc123"
            with mock.patch.object(deps, "run_cmd") as m_run:
                deps.ensure_rules(rules_dir)
                m_run.assert_not_called()


def test_ecosystem_and_install() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        home, bin_dir = root / "h", root / "bin"
        bin_dir.mkdir(parents=True)
        assert ecosystem._bin_exe(bin_dir, "mcpls").endswith("mcpls" if os.name != "nt" else "mcpls.exe")
        cfg = ecosystem.ensure_mcpls_config(home, bin_dir)
        assert "pyright-langserver" in cfg.read_text(encoding="utf-8")
        cfg.write_text("# user-managed\ncustom = 1\n", encoding="utf-8")
        ecosystem.ensure_mcpls_config(home, bin_dir)
        assert "custom = 1" in cfg.read_text(encoding="utf-8")

        vpy = ecosystem._venv_python(home / ".local" / "share" / "agentic-context" / "web-research-venv")
        vpy.parent.mkdir(parents=True)
        vpy.write_text("#!/bin/sh\n", encoding="utf-8")
        with mock.patch.object(subprocess, "run", return_value=mock.Mock(returncode=0)):
            assert ecosystem.ensure_web_research(home, bin_dir) in ("web-research", "web-research.cmd")
        vpy.unlink()
        with mock.patch("shutil.which", return_value="/usr/bin/uv"):
            with mock.patch.object(subprocess, "run", side_effect=OSError("offline")):
                assert ecosystem.ensure_web_research(home, bin_dir) is None

        def _fake_cli_run(cmd, **_kw):
            if "ruff" in cmd:
                return mock.Mock(returncode=0)
            if "hurl" in cmd:
                raise subprocess.TimeoutExpired(cmd, 60)
            return mock.Mock(returncode=1)
        with mock.patch("shutil.which", side_effect=lambda n: f"/bin/{n}" if n in ("npm", "uv", "brew") else None):
            with mock.patch.object(subprocess, "run", side_effect=_fake_cli_run):
                assert "ruff" in ecosystem.ensure_optional_clis()

        with mock.patch.object(ecosystem, "_fast_anything_mcp_spec", return_value={"command": "node", "args": ["cli.js"]}):
            with mock.patch("shutil.which", return_value="/bin/git"):
                with mock.patch.object(subprocess, "run", return_value=mock.Mock(returncode=1)):
                    created = ecosystem.ensure_antigravity_disabled_plugins(home, bin_dir, run_network=True)
        assert "cbm" in created and "fast-anything" in created and "egm" not in created

        (home / ".codex").mkdir(parents=True)
        (home / ".claude.json").write_text("{}\n", encoding="utf-8")
        (home / ".gemini" / "config").mkdir(parents=True, exist_ok=True)
        ecosystem.sync_cross_agent_mcps(home, bin_dir)
        ct = home / ".codex" / "config.toml"
        assert "[mcp_servers.mcpls]" in ct.read_text(encoding="utf-8")
        assert ecosystem.strip_codex_mcp_block(ct) is True

        # install.py helpers
        stale = home / ".gemini" / "config" / "plugins" / "agentic-context"
        stale.mkdir(parents=True)
        assert install_mod._configure_antigravity_plugin_state(home, False) is None
        assert not stale.exists()
        with mock.patch("shutil.which", return_value="/bin/claude"), mock.patch.object(install_mod, "out", return_value="existing-p"):
            with mock.patch.object(install_mod, "run") as m_run:
                assert install_mod._install_claude_plugins(["existing-p", "new-p"]) == ["new-p"]
                m_run.assert_called_once()
        with mock.patch.object(install_mod, "read_json", return_value={"version": "2.0.0", "commit": "aaa"}), \
                mock.patch.object(install_mod, "read_version", return_value="2.0.0"), \
                mock.patch.object(install_mod, "read_git_head_info", return_value={"commit": "bbb", "branch": "main"}), \
                mock.patch.object(install_mod, "record_manifest") as m_rec, \
                mock.patch.object(install_mod, "parse_release_notes", return_value=[]), \
                mock.patch.object(install_mod, "out", return_value="feat: x (bbb)"):
            install_mod._record_and_print_release_notes(home, {}, [], [], [], None, None, None, quiet_notes=False)
            m_rec.assert_called_once()

        ns = argparse.Namespace(home=None, deps_approved=False, defaults=False, all_extensions=False, extensions="repos", select_extensions=False)
        with mock.patch.object(install_mod, "plan_missing_core_deps", return_value=[{"name": "rtk", "label": "rtk", "est_mb": 6}]):
            with mock.patch.object(install_mod, "confirm_first_install_deps", return_value=False):
                _expect_exit(install_mod._check_core_deps_gate, home, ns, True, True)
            with mock.patch.object(install_mod, "notify_new_core_deps") as m_not:
                install_mod._check_core_deps_gate(home, ns, False, True)
                m_not.assert_called_once()
        ns_home = argparse.Namespace(home=home, defaults=True, all_extensions=False, extensions="repos", select_extensions=False)
        with mock.patch.object(install_mod, "get_installed_extensions", return_value=[]), \
                mock.patch.object(install_mod, "install_extensions") as m_inst, \
                mock.patch.object(install_mod, "confirm_extension_changes", return_value="yes"):
            install_mod._apply_extension_flags(ns_home, home, True, False)
            m_inst.assert_called_once()
        ns_sync = argparse.Namespace(home=home, defaults=True, all_extensions=False, extensions="", select_extensions=False)
        with mock.patch.object(install_mod, "get_installed_extensions", return_value=["repos"]), \
                mock.patch.object(install_mod, "sync_installed_extensions") as m_sync:
            install_mod._apply_extension_flags(ns_sync, home, False, False)
            m_sync.assert_called_once()


def test_uninstall_lifecycle() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        home, fake_repo = root / "h", root / "repo"
        (fake_repo / "scripts" / "__pycache__").mkdir(parents=True)
        with mock.patch.object(uninstall, "REPO", fake_repo):
            uninstall.clean_repo_pycache()
        assert not (fake_repo / "scripts" / "__pycache__").exists()

        with mock.patch("shutil.which", return_value="/bin/claude"):
            with mock.patch.object(subprocess, "run", side_effect=[mock.Mock(returncode=0, stdout="p1\n"), mock.Mock(returncode=0)]) as m_run:
                uninstall.clean_claude_plugins({"claude_plugins": ["p1", "p2"]})
                assert m_run.call_count == 2
        with mock.patch("shutil.which", return_value="/bin/tool"):
            with mock.patch.object(subprocess, "run") as m_run:
                uninstall.clean_optional_clis({"optional_clis": ["ruff", "actionlint", "agent-browser"]}, keep_tools=True)
                m_run.assert_not_called()
                uninstall.clean_optional_clis({"optional_clis": ["ruff", "actionlint", "agent-browser"]}, keep_tools=False)
                assert m_run.call_count == 3

        prof = home / ".zshrc"
        prof.parent.mkdir(parents=True)
        prof.write_text("# >>> AgenticContext >>>\nexport A=1\n# <<< AgenticContext <<<\nkeep\n", encoding="utf-8")
        if os.name != "nt":
            uninstall.clean_env(home, {"shell_profile": str(prof)})
            assert "AgenticContext" not in prof.read_text(encoding="utf-8") and "keep" in prof.read_text(encoding="utf-8")

        hk = home / ".codex" / "hooks.json"
        hk.parent.mkdir(parents=True)
        hk.write_text(json.dumps({"hooks": {"PreToolUse": [{"command": "python pretool.py"}, {"command": "echo user"}]}}), encoding="utf-8")
        uninstall.clean_hooks_file(hk)
        assert len(json.loads(hk.read_text(encoding="utf-8"))["hooks"]["PreToolUse"]) == 1

        ghdir = home / ".config" / "agentic-context" / "git-hooks"
        ghdir.mkdir(parents=True)
        (home / ".gitconfig").write_text(f"[core]\n\thooksPath = {ghdir}\n", encoding="utf-8")
        uninstall.clean_git_hook(home)
        assert not ghdir.exists()

        manifest = home / ".local" / "state" / "agentic-context" / "install-manifest.json"
        manifest.parent.mkdir(parents=True)
        manifest.write_text("{corrupt", encoding="utf-8")
        uninstall.run_uninstall(home, custom_home=True, keep_node_modules=True, keep_tools=False, keep_manifest=False)
        assert not manifest.exists()


def test_extensions_and_sidecar() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        home, fake_repo = root / "h", root / "repo"
        home.mkdir(parents=True)
        (home / ".claude.json").write_text("{}\n", encoding="utf-8")
        (home / ".codex").mkdir(parents=True)
        (home / ".cache" / "agentic-context").mkdir(parents=True)
        (home / ".cache" / "agentic-context" / "github.db").write_bytes(b"db")
        with mock.patch.object(ext_mgr, "deploy_extension_customizations", return_value=True), \
                mock.patch.object(ext_mgr, "ensure_tool"), \
                mock.patch.object(ext_mgr, "_install_optional_cli", return_value=True), \
                mock.patch.object(ext_mgr, "ensure_web_research"), \
                mock.patch.object(ext_mgr, "ensure_antigravity_disabled_plugins"), \
                mock.patch("agentic.extensions.sidecar.install_sidecar") as m_sc:
            installed = ext_mgr.install_extensions(["repos", "writing-prose"], home, run_network=True, repo=fake_repo, emit=lambda _: None)
            m_sc.assert_not_called()
        assert "repos" in installed and "writing-prose" in installed
        assert ext_mgr.sync_installed_extensions(home, run_network=False) == installed
        with mock.patch.object(ext_mgr, "_remove_optional_cli"):
            rem = ext_mgr.remove_extensions(["repos", "writing-prose"], home, purge=True, run_system=True)
        assert rem == [] and not (home / ".cache" / "agentic-context" / "github.db").exists()

        # sidecar build steps & atomic rollback
        dest = root / "sc"
        up = dest / "upstream"
        up.mkdir(parents=True)
        (dest / "package.json").write_text("{}", encoding="utf-8")
        (dest / "cli.mjs").write_text("", encoding="utf-8")
        (up / "postinstall.js").write_text("", encoding="utf-8")
        with mock.patch("shutil.which", return_value=None):
            try:
                ext_sidecar._run_sidecar_build_steps("ml-repo-search", dest, up, "small")
                raise AssertionError("expected RuntimeError")
            except RuntimeError as exc:
                assert "npm is required" in str(exc)
        with mock.patch("shutil.which", side_effect=lambda n: "/bin/npm" if n == "npm" else None):
            try:
                ext_sidecar._run_sidecar_build_steps("ml-repo-search", dest, up, "small")
                raise AssertionError("expected RuntimeError")
            except RuntimeError as exc:
                assert "node is required" in str(exc)
        with mock.patch("shutil.which", side_effect=lambda n: f"/bin/{n}"):
            with mock.patch.object(subprocess, "run", side_effect=[mock.Mock(returncode=0), mock.Mock(returncode=1, stderr="boom", stdout="")]):
                try:
                    ext_sidecar._run_sidecar_build_steps("ml-repo-search", dest, up, "small")
                    raise AssertionError("expected RuntimeError")
                except RuntimeError as exc:
                    assert "setup-models failed" in str(exc)
        raw = _make_tar_gz("top/file.txt", b"ok")
        meta = {"tarball_url": "https://example.invalid/t.tgz", "repo": "o/r", "sha256": hashlib.sha256(raw).hexdigest()}
        resp = mock.MagicMock()
        resp.__enter__.return_value.read.return_value = b"x" * (ext_sidecar.MAX_SIDECAR_TARBALL_BYTES + 1)
        with mock.patch.object(ext_sidecar, "urlopen", return_value=resp):
            try:
                ext_sidecar._extract_upstream_atomic("x", meta, up, "1234567", lambda _: None)
                raise AssertionError("expected ValueError")
            except ValueError as exc:
                assert "exceeds" in str(exc)


def test_pickers() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        sp = ext_picker.settings_path(home)
        sp.parent.mkdir(parents=True)
        sp.write_text("{corrupt", encoding="utf-8")
        assert ext_picker.load_user_settings(home) == {}
        ext_picker.save_user_settings({"k": 1}, home=home)
        assert list(sp.parent.glob("settings.json.corrupt.*"))
        assert ext_picker.load_user_settings(home) == {"k": 1}

        answers = iter(["bad", "a"])
        assert ext_picker.confirm_extension_changes(["repos"], ["writing-prose"], home=home, input_fn=lambda _: next(answers), emit=lambda _: None) == "always"
        assert ext_picker.confirm_extension_changes(["repos"], [], home=home, input_fn=lambda _: "n", emit=lambda _: None) == "yes"
        assert ext_picker._parse_number_selection("all", set()) == {s.id for s in ext_picker.EXTENSIONS}
        assert ext_picker._parse_number_selection("none", {"repos"}) == set()
        assert ext_picker._parse_number_selection("q", set()) is None
        keys = iter(["down", "space", "a", "enter"])
        with mock.patch.object(ext_picker, "_read_key", side_effect=lambda: next(keys)), mock.patch("sys.stdout", new_callable=io.StringIO):
            picked = ext_picker._run_raw_tui("hdr", set())
        assert picked is not None and len(picked) == len(ext_picker.EXTENSIONS)

        seq = iter(["1", "n", "", "y"])
        with mock.patch.object(ext_picker, "load_user_settings", return_value={}):
            res = ext_picker.select_extensions_interactive(set(), first_install=True, home=home, input_fn=lambda _: next(seq), emit=lambda _: None)
        assert res is not None and len(res) == 1

        # env_picker
        assert env_picker._existing_start_dir(home / "no" / "such" / "file.json", "file") == home
        with mock.patch("shutil.which", return_value="/usr/bin/osascript"):
            with mock.patch.object(subprocess, "run", return_value=mock.Mock(returncode=0, stdout=f"{home}/\n", stderr="")):
                assert env_picker._pick_macos("t", "dir", home, "f")[0] == str(home)
            with mock.patch.object(subprocess, "run", return_value=mock.Mock(returncode=1, stdout="", stderr="User canceled (-128)")):
                assert env_picker._pick_macos("t", "file", home, "f")[1] == "cancelled"
        with mock.patch.dict(os.environ, {"DISPLAY": "", "WAYLAND_DISPLAY": ""}):
            assert "no GUI" in (env_picker._pick_linux("t", "dir", home, "f")[1] or "")
        spec = env_picker.MANAGED_ENV_SPECS[0]
        pseq = iter(["9", "2", "3", "", "3", str(home)])
        chosen = env_picker.prompt_env_var(
            spec, str(home / "def"), current_val=str(home / "cur"),
            input_fn=lambda _: next(pseq), print_fn=lambda _: None,
            picker_fn=lambda *_a, **_kw: (None, "cancelled"),
        )
        assert chosen == str(home.resolve())
        applied = env_picker.apply_env_vars(home, {"AGENTIC_CONTEXT_DIR": str(home)}, is_temp_home=True, seed_memory=False)
        assert applied["env_vars"]["AGENTIC_CONTEXT_DIR"] == str(home)


def main() -> int:
    tests = (test_deps_lifecycle, test_ecosystem_and_install, test_uninstall_lifecycle, test_extensions_and_sidecar, test_pickers)
    for fn in tests:
        fn()
        print(f"ok {fn.__name__}")
    print(f"\nInstaller lifecycle wave 5 tests passed ({len(tests)} suites).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
