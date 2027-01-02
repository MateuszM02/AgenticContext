#!/usr/bin/env python3
"""Offline tests for Wave 3: extension registry, 1-line TUI picker, 3-choice confirm, and 5-agent lifecycle."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agentic.extensions import (  # noqa: E402
    EXTENSIONS,
    confirm_extension_changes,
    format_extension_line,
    format_extension_table,
    get_installed_extensions,
    install_extensions,
    load_user_settings,
    remove_extensions,
    select_extensions_interactive,
)


def test_registry_one_line_widths_and_sizes() -> None:
    assert len(EXTENSIONS) == 11
    ids = [s.id for s in EXTENSIONS]
    assert "agensi" in ids and "repos" in ids and "skills-hub" in ids
    assert "stealth-browser" in ids and "ml-repo-search" in ids and "mcp-bridge" in ids
    for i, spec in enumerate(EXTENSIONS, 1):
        line = format_extension_line(spec, i, checked=False, cursor=True)
        assert "\n" not in line, line
        assert len(line) <= 78, f"line too wide ({len(line)} > 78): {line!r}"
        assert spec.size_label in line
    tbl = format_extension_table({"repos"})
    assert "repos" in tbl and "installed" in tbl
    assert "not installed" in tbl


def test_three_choice_confirmation_and_persistence() -> None:
    with tempfile.TemporaryDirectory() as td:
        cfg = Path(td) / "settings.json"
        with patch.dict(os.environ, {"AGENTIC_SETTINGS_FILE": str(cfg)}):
            out: list[str] = []
            assert confirm_extension_changes(["repos"], ["agensi"], input_fn=lambda _: "n", emit=out.append) == "no"
            assert any("1 extension(s) will be installed" in ln and "repos" in ln for ln in out)
            assert any("1 extension(s) will be removed" in ln and "agensi" in ln for ln in out)
            assert not cfg.exists()

            assert confirm_extension_changes(["repos"], [], input_fn=lambda _: "y", emit=lambda _: None) == "yes"
            assert not cfg.exists()

            assert confirm_extension_changes(["repos"], [], input_fn=lambda _: "a", emit=lambda _: None) == "always"
            assert load_user_settings().get("skip_extension_confirm") is True

            # Subsequent call skips prompt completely unless force_ask=True.
            def boom(_: str) -> str:
                raise AssertionError("should not prompt when skip_extension_confirm=true")

            assert confirm_extension_changes(["repos"], [], input_fn=boom, emit=lambda _: None) == "yes"
            assert confirm_extension_changes(["repos"], [], force_ask=True, input_fn=lambda _: "n", emit=lambda _: None) == "no"


def test_interactive_picker_loops_back_on_no() -> None:
    with tempfile.TemporaryDirectory() as td:
        cfg = Path(td) / "settings.json"
        # First pass picks "1" (repos), answers "n" (returns to picker!), second pass enters "" (confirm repos), answers "y".
        answers = iter(["1", "n", "", "y"])
        out: list[str] = []
        with patch.dict(os.environ, {"AGENTIC_SETTINGS_FILE": str(cfg)}):
            picked = select_extensions_interactive(
                set(),
                first_install=True,
                input_fn=lambda _: next(answers),
                emit=out.append,
            )
        assert picked == {"repos"}, picked
        assert any("will download & install" in ln.lower() for ln in out)
        assert any("returning to extension selection" in ln.lower() for ln in out)


def test_five_agent_extension_install_and_remove_roundtrip() -> None:
    with tempfile.TemporaryDirectory() as td:
        home = Path(td)
        (home / ".claude").mkdir(parents=True)
        (home / ".claude.json").write_text(json.dumps({"mcpServers": {"keep": {"command": "echo"}}}), encoding="utf-8")
        (home / ".gemini" / "config").mkdir(parents=True)
        (home / ".gemini" / "config" / "mcp_config.json").write_text(json.dumps({"mcpServers": {}}), encoding="utf-8")
        (home / ".codex").mkdir(parents=True)
        (home / ".codex" / "config.toml").write_text('[mcp_servers.user_cx]\ncommand = "echo"\n', encoding="utf-8")
        (home / ".copilot").mkdir(parents=True)
        (home / ".cursor").mkdir(parents=True)

        installed = install_extensions(["repos", "agensi", "writing-prose"], home, run_network=False)
        assert installed == ["agensi", "repos", "writing-prose"], installed
        assert get_installed_extensions(home) == ["agensi", "repos", "writing-prose"]

        assert (home / ".claude" / "skills" / "find-repo" / "SKILL.md").is_file()
        assert (home / ".gemini" / "config" / "skills" / "check-repo" / "SKILL.md").is_file()
        assert (home / ".codex" / "agents" / "ai-detector.toml").is_file()
        assert (home / ".copilot" / "agents" / "text-humanizer.agent.md").is_file()
        assert "agensi" in json.loads((home / ".claude.json").read_text())["mcpServers"]
        assert "agensi" in json.loads((home / ".gemini" / "config" / "mcp_config.json").read_text())["mcpServers"]
        assert "[mcp_servers.agensi]" in (home / ".codex" / "config.toml").read_text()

        remaining = remove_extensions(["agensi", "repos", "writing-prose"], home, run_system=False)
        assert remaining == []
        assert not (home / ".claude" / "skills" / "find-repo").exists()
        assert not (home / ".codex" / "agents" / "ai-detector.toml").exists()
        cl_after = json.loads((home / ".claude.json").read_text())["mcpServers"]
        assert cl_after == {"keep": {"command": "echo"}}
        cx_after = (home / ".codex" / "config.toml").read_text()
        assert "agensi" not in cx_after and "user_cx" in cx_after


def test_ext_cli_commands() -> None:
    with tempfile.TemporaryDirectory() as td:
        home = Path(td)
        cfg = home / "settings.json"
        env = {**os.environ, "AGENTIC_SETTINGS_FILE": str(cfg)}
        r_ls = subprocess.run(
            [sys.executable, "-I", str(REPO / "scripts" / "agentic_cli.py"), "ext", "list", "--home", str(home), "--json"],
            env=env, capture_output=True, text=True, check=False,
        )
        assert r_ls.returncode == 0, r_ls.stderr
        rows = json.loads(r_ls.stdout)
        assert len(rows) == 11 and all(not r["installed"] for r in rows)

        r_in = subprocess.run(
            [sys.executable, "-I", str(REPO / "scripts" / "agentic_cli.py"), "ext", "install", "agensi", "--yes", "--no-network", "--home", str(home)],
            env=env, capture_output=True, text=True, check=False,
        )
        assert r_in.returncode == 0, r_in.stderr
        assert get_installed_extensions(home) == ["agensi"]

        r_bad = subprocess.run(
            [sys.executable, "-I", str(REPO / "scripts" / "agentic_cli.py"), "ext", "install", "does-not-exist", "--home", str(home)],
            env=env, capture_output=True, text=True, check=False,
        )
        assert r_bad.returncode == 2

        # ext info, confirm status/skip/reset, remove --yes
        r_info = subprocess.run(
            [sys.executable, "-I", str(REPO / "scripts" / "agentic_cli.py"), "ext", "info", "repos", "--home", str(home)],
            env=env, capture_output=True, text=True, check=False,
        )
        assert r_info.returncode == 0 and "repos" in r_info.stdout
        for act in ("skip", "status", "reset"):
            r_cf = subprocess.run(
                [sys.executable, "-I", str(REPO / "scripts" / "agentic_cli.py"), "ext", "confirm", act, "--home", str(home)],
                env=env, capture_output=True, text=True, check=False,
            )
            assert r_cf.returncode == 0, r_cf.stderr
        r_rm = subprocess.run(
            [sys.executable, "-I", str(REPO / "scripts" / "agentic_cli.py"), "ext", "remove", "agensi", "--yes", "--home", str(home)],
            env=env, capture_output=True, text=True, check=False,
        )
        assert r_rm.returncode == 0 and get_installed_extensions(home) == []


def test_mcp_bridge_codex_preserve_purge_and_picker_parse() -> None:
    from agentic.extensions.picker import _parse_number_selection

    with tempfile.TemporaryDirectory() as td:
        home = Path(td)
        codex_toml = home / ".codex" / "config.toml"
        codex_toml.parent.mkdir(parents=True)
        codex_toml.write_text(
            '[mcp_servers.mcpls]\ncommand = "mcpls"\n\n[mcp_servers.context7]\nurl = "https://mcp.context7.com/mcp"\n',
            encoding="utf-8",
        )
        install_extensions(["mcp-bridge"], home, run_network=False)
        assert "[mcp_servers.agentic-mcp]" in codex_toml.read_text(encoding="utf-8")
        remove_extensions(["mcp-bridge"], home, purge=False, run_system=False)
        after = codex_toml.read_text(encoding="utf-8")
        assert "[mcp_servers.agentic-mcp]" not in after
        assert "[mcp_servers.mcpls]" in after and "[mcp_servers.context7]" in after

        # purge=False must NOT uninstall optional_clis even with run_system=True
        with patch("agentic.extensions.manager._remove_optional_cli") as m_rm:
            remove_extensions(["web-browser"], home, purge=False, run_system=True)
            m_rm.assert_not_called()

    # _parse_number_selection edge cases
    assert _parse_number_selection("1,2", set()) == {EXTENSIONS[0].id, EXTENSIONS[1].id}
    assert _parse_number_selection("1,1", set()) == set()
    assert _parse_number_selection("all", set()) == {s.id for s in EXTENSIONS}
    assert _parse_number_selection("none", {"repos"}) == set()
    assert _parse_number_selection("q", {"repos"}) is None
    try:
        _parse_number_selection("not-an-ext", set())
        raise AssertionError("expected ValueError for invalid token")
    except ValueError:
        pass


def test_repos_skill_scripts_offline() -> None:
    import importlib.util

    health_p = REPO / "extensions" / "repos" / "skills" / "check-repo" / "scripts" / "health.py"
    search_p = REPO / "extensions" / "repos" / "skills" / "find-repo" / "scripts" / "search.py"
    for p in (health_p, search_p):
        r = subprocess.run([sys.executable, "-I", str(p), "--help"], capture_output=True, text=True, check=False)
        assert r.returncode == 0, (p, r.stderr)

    def _load(name: str, path: Path):
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        return mod

    health = _load("_ac_ext_health", health_p)
    search = _load("_ac_ext_search", search_p)
    assert health.repo_names(["https://github.com/o/r.git"]) == ["o/r"]
    try:
        health.repo_names(["bad"])
        raise AssertionError("expected ValueError")
    except ValueError:
        pass
    flags = health.risk_flags(
        {
            "isArchived": True,
            "isFork": False,
            "pushedAt": None,
            "mentionableUsers": {"totalCount": 1},
            "openIssues": {"totalCount": 0},
            "closedIssues": {"totalCount": 0},
            "releases": {"totalCount": 0, "nodes": []},
        },
        "GPL-3.0",
        0,
    )
    joined = " ".join(flags)
    assert "ARCHIVED" in joined and "GPL-3.0" in joined
    assert search.singular("kubernetes") == "kubernetes"
    assert search.singular("tools") == "tool"


def main() -> None:
    test_registry_one_line_widths_and_sizes()
    test_three_choice_confirmation_and_persistence()
    test_interactive_picker_loops_back_on_no()
    test_five_agent_extension_install_and_remove_roundtrip()
    test_ext_cli_commands()
    test_mcp_bridge_codex_preserve_purge_and_picker_parse()
    test_repos_skill_scripts_offline()
    print("OK: 7 Wave 3 extension tests passed")


if __name__ == "__main__":
    main()
