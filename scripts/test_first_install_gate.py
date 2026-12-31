#!/usr/bin/env python3
"""Offline tests for Wave 2: 3-OS first-install dependency gate, update notify, and installer scripts."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agentic.common import MANIFEST_REL, find_bash  # noqa: E402
from agentic.installer.deps import (  # noqa: E402
    CORE_PINNED_TOOLS,
    confirm_first_install_deps,
    format_missing_deps_table,
    is_first_install,
    notify_new_core_deps,
    plan_missing_core_deps,
)


def test_is_first_install_states() -> None:
    with tempfile.TemporaryDirectory() as td:
        home = Path(td)
        assert is_first_install(home) is True

        manifest = home / MANIFEST_REL
        manifest.parent.mkdir(parents=True, exist_ok=True)
        # Partial manifest containing only system_packages must still count as first install.
        manifest.write_text(json.dumps({"system_packages": ["git"]}), encoding="utf-8")
        assert is_first_install(home) is True

        manifest.write_text("{corrupt", encoding="utf-8")
        assert is_first_install(home) is True

        manifest.write_text(json.dumps({"version": "2.0.0"}), encoding="utf-8")
        assert is_first_install(home) is False


def test_plan_missing_core_deps_and_table() -> None:
    with tempfile.TemporaryDirectory() as td:
        home = Path(td) / "home"
        bin_dir = home / ".local" / "bin"
        rules_dir = home / ".cache" / "agentic-context" / "opengrep-rules"
        repo = Path(td) / "repo"
        bin_dir.mkdir(parents=True)
        repo.mkdir(parents=True)
        (repo / "package-lock.json").write_text('{"name":"x"}\n', encoding="utf-8")

        from unittest.mock import patch

        with patch("agentic.installer.deps._tool_is_current", return_value=False):
            missing = plan_missing_core_deps(home, bin_dir, repo=repo, rules_dir=rules_dir)
        names = {m["name"] for m in missing}
        assert "node_modules" in names
        assert "opengrep-rules" in names
        for tool in CORE_PINNED_TOOLS:
            assert tool in names, f"missing expected core tool {tool}"
        assert "codebase-memory-mcp" not in names
        table = format_missing_deps_table(missing)
        assert "Missing Core dependencies to install:" in table
        assert "Total estimated download: ~" in table


def test_confirm_gate_and_update_notify() -> None:
    sample = [{"name": "rtk", "label": "rtk v1.2.0", "est_mb": 6, "source": "rtk-ai/rtk"}]
    out: list[str] = []
    assert confirm_first_install_deps([], interactive=True, auto_approve=False, emit=out.append) is True
    assert not out

    out.clear()
    ok_no = confirm_first_install_deps(
        sample, interactive=True, auto_approve=False, input_fn=lambda _: "n", emit=out.append,
    )
    assert ok_no is False
    assert any("aborted" in line.lower() for line in out)

    out.clear()
    ok_empty = confirm_first_install_deps(
        sample, interactive=True, auto_approve=False, input_fn=lambda _: "", emit=out.append,
    )
    assert ok_empty is False

    out.clear()
    ok_yes = confirm_first_install_deps(
        sample, interactive=True, auto_approve=False, input_fn=lambda _: "yes", emit=out.append,
    )
    assert ok_yes is True

    out.clear()
    ok_auto = confirm_first_install_deps(
        sample, interactive=True, auto_approve=True, input_fn=lambda _: (_ for _ in ()).throw(AssertionError("should not prompt")), emit=out.append,
    )
    assert ok_auto is True

    out.clear()
    notify_new_core_deps(sample, emit=out.append)
    assert len(out) == 1 and "without prompting" in out[0] and "rtk (~6 MB)" in out[0]


def test_installer_scripts_contract() -> None:
    bash = find_bash()
    if bash:
        r = subprocess.run([bash, "-n", str(REPO / "install.sh")], capture_output=True, text=True, check=False)
        assert r.returncode == 0, r.stderr
    sh_txt = (REPO / "install.sh").read_text(encoding="utf-8")
    assert "install_linux_gh_rootless" in sh_txt
    assert "install_linux_node_rootless" in sh_txt
    assert "--deps-approved" in sh_txt
    assert "Proceed with installation? [y/N]" in sh_txt
    assert "Installation aborted." in sh_txt

    ps_path = REPO / "install.ps1"
    ps_raw = ps_path.read_bytes()
    assert not ps_raw.startswith(b"\xef\xbb\xbf"), "install.ps1 must stay BOM-free UTF-8"
    ps_txt = ps_raw.decode("utf-8")
    assert "Anthropic.ClaudeCode" not in ps_txt, "Windows installer must not mandate Claude Code"
    assert "--deps-approved" in ps_txt
    assert "Proceed with installation? [y/N]" in ps_txt
    assert "Installation aborted." in ps_txt

    py_txt = (REPO / "install.py").read_text(encoding="utf-8")
    assert "--deps-approved" in py_txt


def main() -> None:
    test_is_first_install_states()
    test_plan_missing_core_deps_and_table()
    test_confirm_gate_and_update_notify()
    test_installer_scripts_contract()
    print("OK: 4 Wave 2 first-install dependency gate tests passed")


if __name__ == "__main__":
    main()
