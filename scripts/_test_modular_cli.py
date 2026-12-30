"""Plugin, installer, CLI, and completions tests (M7-M10) backing scripts/test_modular.py."""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import types as _types
import unittest.mock
from pathlib import Path

from _test_modular_core import EMAIL, REPO, init_git, synth_tokens
from agentic import plugin
from agentic.installer import config as inst_config
from agentic.installer import extract_tar_binary


def test_plugin_negative_validation_and_no_mcp() -> None:
    with tempfile.TemporaryDirectory() as d:
        plug = Path(d) / "plug"
        plugin.build_plugin(plug, include_mcp=False)
        assert not (plug / "mcp_config.json").exists() and not plugin.validate_plugin(plug, run_agy_cli=False)
        mutations = [
            (plug / "plugin.json", json.dumps({"name": "Bad Name", "description": ""})),
            (plug / "plugin.json", json.dumps({"name": "ok", "description": "d", "suggestedPrompts": ["a", "b", "c", "d"]})),
            (plug / "rules" / "AGENTS.md", "---\nroot: true\n---\nBody\n"),
            (plug / "rules" / "AGENTS.md", "x" * (plugin.MAX_RULES_BYTES + 1)),
            (plug / "skills" / "check-repo" / "SKILL.md", "---\nname: check-repo\n---\nNo desc\n"),
            (plug / "agents" / "fast-explorer.md", "---\nname: fast-explorer\n---\nNo desc\n"),
            (plug / "hooks.json", json.dumps({"agentic-context": {"BadEvent": []}})),
            (plug / "hooks.json", json.dumps({"agentic-context": {"SessionStart": ["bad"]}})),
            (plug / "hooks.json", json.dumps({"agentic-context": {"PreToolUse": [{"matcher": "*"}]}})),
            (plug / "mcp_config.json", json.dumps({"mcpServers": "not-a-dict"})),
        ]
        for target, content in mutations:
            prev = target.read_text(encoding="utf-8") if target.exists() else None
            target.write_text(content, encoding="utf-8")
            assert plugin.validate_plugin(plug, run_agy_cli=False), f"expected validation errors for {target.name}"
            if prev is None:
                target.unlink()
            else:
                target.write_text(prev, encoding="utf-8")


def test_installer_helpers_and_keep_tools() -> None:
    snap = inst_config.snapshot_user_permissions(
        {"permissions": {"allow": ["Read(foo)"], "ask": ["Bash(npm*)"], "deny": ["UserTool", "Read(.env)"]}}, {"Read(.env)"},
    )
    assert snap == {"allow": ["Read(foo)"], "ask": ["Bash(npm*)"], "deny": ["UserTool"]}
    target = {"permissions": {"deny": ["Read(.env)"]}}
    inst_config.restore_user_permissions(target, snap)
    assert target["permissions"] == {"allow": ["Read(foo)"], "ask": ["Bash(npm*)"], "deny": ["UserTool", "Read(.env)"]}

    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        tgz = tmp / "tool.tar.gz"
        with tarfile.open(tgz, "w:gz") as tf:
            ti_bad = tarfile.TarInfo("../evil")
            ti_bad.size = 3
            tf.addfile(ti_bad, io.BytesIO(b"bad"))
            ti_ok = tarfile.TarInfo("sub/rtk")
            ti_ok.size = 4
            tf.addfile(ti_ok, io.BytesIO(b"good"))
        dest_bin = tmp / "rtk"
        extract_tar_binary(tgz, "rtk", dest_bin)
        assert dest_bin.read_bytes() == b"good" and not (tmp.parent / "evil").exists()

        home = tmp / "home"
        (home / ".claude").mkdir(parents=True)
        (home / ".claude" / "settings.json").write_text(json.dumps({"statusLine": {"type": "command", "command": None}}), encoding="utf-8")
        subprocess.run([sys.executable, "-I", str(REPO / "install.py"), "--home", str(home)], cwd=REPO, check=True, capture_output=True, text=True)
        assert "statusline.py" in json.loads((home / ".claude" / "settings.json").read_text(encoding="utf-8"))["statusLine"]["command"]

        bin_dir = home / ".local" / "bin"
        bin_dir.mkdir(parents=True)
        (bin_dir / "rtk").write_text("rtk-bin", encoding="utf-8")
        (bin_dir / "agent-memory").write_text("launcher", encoding="utf-8")
        subprocess.run([sys.executable, "-I", str(REPO / "uninstall.py"), "--home", str(home), "--keep-tools"], cwd=REPO, check=True, capture_output=True, text=True)
        assert (bin_dir / "rtk").is_file() and not (bin_dir / "agent-memory").exists()


def test_cli_regressions() -> None:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        sl = str(REPO / "scripts" / "statusline.py")
        for payload, exp in (
            ('{"model":{"display_name":"Sonnet $1"},"context_window":{"remaining_percentage":NaN},"rate_limits":{"five_hour":{"used_percentage":10}}}', "Sonnet 1 | 5h 10%"),
            ('{"model":{"display_name":"Sonnet"},"context_window":{"used_percentage":40}}', "Sonnet | free 44%"),
            ('{"model":{"display_name":123},"context_window":{"remaining_percentage":Infinity}}', ""),
        ):
            r = subprocess.run([sys.executable, "-I", sl], input=payload, capture_output=True, text=True)
            assert r.returncode == 0 and r.stdout.strip() == exp, (payload, r.stdout)

        home = tmp / "doc_home"
        subprocess.run([sys.executable, "-I", str(REPO / "install.py"), "--home", str(home), "--antigravity-plugin"], cwd=REPO, check=True, capture_output=True, text=True)
        (home / "backup321" / "common" / "agentic-memory" / "global" / "episodic").mkdir(parents=True)
        (home / "backup321" / "common" / "agentic-memory" / "INDEX.md.conflict1").write_text("c\n", encoding="utf-8")
        clean_env = {k: v for k, v in os.environ.items() if k not in ("APPFORGE_MEMORY_DIR", "BACKUP321_COMMON_DIR")}
        clean_env["BACKUP321_HOME"] = str(tmp / "no_bhome")
        r_doc = subprocess.run([sys.executable, "-I", str(REPO / "scripts" / "doctor.py"), "--home", str(home), "--json"], cwd=REPO, env=clean_env, capture_output=True, text=True)
        assert r_doc.returncode == 0
        mem_c = next(c for c in json.loads(r_doc.stdout)["checks"] if c["name"] == "memory_store")
        assert mem_c["status"] == "warn" and "conflict" in mem_c["detail"], mem_c

        repo = init_git(tmp / "redact_repo")
        (repo / "leak.txt").write_text(f"tok={synth_tokens()['GitHub token']}\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "leak.txt"], check=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "old leak"], check=True)
        (repo / "leak.txt").write_text("tok=REDACTED\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "leak.txt"], check=True)
        assert subprocess.run([sys.executable, "-I", str(REPO / "hooks" / "git_precommit.py")], cwd=repo).returncode == 0
        subprocess.run(["git", "-C", str(repo), "rm", "-q", "-f", "leak.txt"], check=True)
        assert subprocess.run([sys.executable, "-I", str(REPO / "hooks" / "git_precommit.py")], cwd=repo).returncode == 0

        gm, out_prefs = tmp / "global.md", tmp / "prefs.md"
        gm.write_text("Direct answers.\nCompact code.\nOfficial docs.\nToken usage only.\n\n## Model routing\n- Haiku-Custom / Flash-Custom: simple edits.\n", encoding="utf-8")
        subprocess.run([sys.executable, "-I", str(REPO / "scripts" / "sync_chat_prefs.py"), "--write", "--global-md", str(gm), "--out", str(out_prefs)], check=True, capture_output=True)
        assert "Haiku-Custom or Flash-Custom" in out_prefs.read_text(encoding="utf-8")
        gm.write_text("Direct answers.\nCompact code.\nOfficial docs.\nToken usage only.\n", encoding="utf-8")
        r_missing = subprocess.run([sys.executable, "-I", str(REPO / "scripts" / "sync_chat_prefs.py"), "--check", "--global-md", str(gm), "--out", str(out_prefs)], capture_output=True, text=True)
        assert r_missing.returncode == 1 and "Traceback" not in r_missing.stderr


def _check_cli_help_and_completions(cli_script: Path, cli_meta) -> None:
    for script, expected_toks in (
        (cli_script, ("Usage: agentic-context", "update", "version", "status", "doctor", "budget", "usage", "harden-repo", "tools", "memory", "scan", "sync-prefs", "build-plugin", "completion")),
        (REPO / "scripts" / "memory_store.py", ("Usage: agent-memory", "recall", "write", "sync")),
        (REPO / "scripts" / "doctor.py", ("Usage: agentic-doctor", "--fix", "--json")),
        (REPO / "scripts" / "scan.py", ("Usage: security-scan", "--all", "Exit codes:")),
    ):
        r_help = subprocess.run([sys.executable, "-I", str(script), "--help"], cwd=REPO, capture_output=True, text=True)
        assert r_help.returncode == 0, (script, r_help.stderr)
        for tok in expected_toks:
            assert tok in r_help.stdout, (script, tok, r_help.stdout)
    for sh in cli_meta.COMPLETION_FILES:
        r_c = subprocess.run([sys.executable, "-I", str(cli_script), "completion", sh], cwd=REPO, capture_output=True, text=True)
        assert r_c.returncode == 0 and "agentic-context" in r_c.stdout and "agent-memory" in r_c.stdout
    bash_bin = shutil.which("bash")
    if os.name == "nt" and bash_bin and bash_bin.replace("\\", "/").lower().endswith("system32/bash.exe"):
        git_bash = Path(os.environ.get("ProgramFiles") or r"C:\Program Files") / "Git" / "bin" / "bash.exe"
        bash_bin = str(git_bash) if git_bash.is_file() else None
    for tool, args in (
        (bash_bin, [bash_bin or "bash", "-n", str(REPO / "completions" / "agentic-context.bash")]),
        (shutil.which("zsh"), ["zsh", "-n", str(REPO / "completions" / "_agentic-context")]),
        (shutil.which("pwsh"), ["pwsh", "-NoProfile", "-Command", f". '{REPO / 'completions' / 'agentic-context-completer.ps1'}'"]),
    ):
        if tool:
            assert subprocess.run(args, capture_output=True, text=True).returncode == 0, tool


def _check_cmd_update_flow(agentic_cli, tmp: Path, home: Path) -> None:
    origin, mine, theirs = tmp / "origin.git", tmp / "mine", tmp / "theirs"
    subprocess.run(["git", "init", "--bare", "-b", "main", str(origin)], check=True, capture_output=True)
    for target in (mine, theirs):
        subprocess.run(["git", "clone", "-q", str(origin), str(target)], check=True)
        subprocess.run(["git", "-C", str(target), "config", "user.email", EMAIL], check=True)
        subprocess.run(["git", "-C", str(target), "config", "user.name", "t"], check=True)
    (theirs / "VERSION").write_text("1.0.0\n", encoding="utf-8")
    (theirs / "CHANGELOG.md").write_text("## 1.0.0\n- Base\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(theirs), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(theirs), "commit", "-qm", "v1"], check=True)
    subprocess.run(["git", "-C", str(theirs), "push", "-q", "origin", "HEAD:main"], check=True)
    subprocess.run(["git", "-C", str(mine), "pull", "-q", "origin", "main"], check=True)
    subprocess.run(["git", "-C", str(mine), "branch", "-q", "--set-upstream-to=origin/main"], check=True)
    (theirs / "VERSION").write_text("9.9.0\n", encoding="utf-8")
    (theirs / "CHANGELOG.md").write_text("## 9.9.0\n- Unified CLI shipped\n\n## 1.0.0\n- Base\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(theirs), "commit", "-qam", "bump 9.9.0"], check=True)
    subprocess.run(["git", "-C", str(theirs), "push", "-q", "origin", "HEAD:main"], check=True)

    (mine / "dirty.txt").write_text("dirty\n", encoding="utf-8")
    msgs: list[str] = []
    upd_args = _types.SimpleNamespace(dry_run=False, force=False, antigravity_plugin=False, with_git_hook=False)
    assert agentic_cli.cmd_update(upd_args, repo=mine, home=home, emit=msgs.append) == 1
    assert any("uncommitted changes" in m for m in msgs), msgs
    (mine / "dirty.txt").unlink()
    msgs.clear()
    dry_args = _types.SimpleNamespace(dry_run=True, force=False, antigravity_plugin=False, with_git_hook=False)
    assert agentic_cli.cmd_update(dry_args, repo=mine, home=home, emit=msgs.append) == 0
    assert any("bump 9.9.0" in m for m in msgs) and (mine / "VERSION").read_text(encoding="utf-8").strip() == "1.0.0"
    msgs.clear()
    inst_calls: list[Path] = []
    with unittest.mock.patch.object(agentic_cli, "_run_install_py", side_effect=lambda r, flags: inst_calls.append(r) or 0):
        assert agentic_cli.cmd_update(upd_args, repo=mine, home=home, emit=msgs.append) == 0
    assert inst_calls == [mine] and any("Unified CLI shipped" in m for m in msgs) and (mine / "VERSION").read_text(encoding="utf-8").strip() == "9.9.0"


def test_agentic_cli_and_completions() -> None:
    from agentic.installer import cli_meta, env as inst_env
    from agentic.installer.uninstall import clean_env

    cli_script = REPO / "scripts" / "agentic_cli.py"
    sys.path.insert(0, str(REPO / "scripts"))
    import agentic_cli  # type: ignore  # noqa: E402

    _check_cli_help_and_completions(cli_script, cli_meta)
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        home = tmp / "home"
        home.mkdir()
        (home / ".zshrc").write_text("# user line\n", encoding="utf-8")
        (home / ".bashrc").write_text("# user line\n", encoding="utf-8")
        comp_dir = cli_meta.install_completions(home, REPO)
        assert (comp_dir / "_agentic-context").is_file() and (comp_dir / "agentic-context.bash").is_file()
        inst_env.update_shell_profile(home, {"AGENTIC_CONTEXT_DIR": str(REPO), "CLAUDE_GLOBAL_DIR": str(REPO), "APPFORGE_MEMORY_DIR": str(tmp / "mem")})
        prof = home / (".zshrc" if (sys.platform == "darwin" or "zsh" in os.environ.get("SHELL", "")) else ".bashrc")
        assert "agentic-context/completions" in prof.read_text(encoding="utf-8")
        bin_dir = home / ".local" / "bin"
        bin_dir.mkdir(parents=True, exist_ok=True)
        inst_env.link_commands(bin_dir)
        assert (bin_dir / f"agentic-context{'.cmd' if os.name == 'nt' else ''}").is_file()
        clean_env(home, {})
        cli_meta.clean_completions(home)
        assert not (home / ".local" / "share" / "agentic-context").exists() and (home / ".zshrc").read_text(encoding="utf-8").strip() == "# user line"

        doc_home = tmp / "fix_home"
        subprocess.run([sys.executable, "-I", str(REPO / "install.py"), "--home", str(doc_home), "--antigravity-plugin"], cwd=REPO, check=True, capture_output=True, text=True)
        assert (doc_home / ".local" / "share" / "agentic-context" / "completions" / "_agentic-context").is_file()
        mem_dir = doc_home / "backup321" / "common" / "agentic-memory"
        (mem_dir / "global" / "episodic").mkdir(parents=True)
        (mem_dir / "INDEX.md.conflict1").write_text("stale conflict\n", encoding="utf-8")
        clean_env_map = {k: v for k, v in os.environ.items() if k not in ("APPFORGE_MEMORY_DIR", "BACKUP321_COMMON_DIR")}
        clean_env_map["BACKUP321_HOME"] = str(tmp / "no_bhome")
        r_fix = subprocess.run([sys.executable, "-I", str(REPO / "scripts" / "doctor.py"), "--home", str(doc_home), "--fix", "--json"], cwd=REPO, env=clean_env_map, capture_output=True, text=True)
        assert r_fix.returncode == 0, r_fix.stderr
        fixed_rep = json.loads(r_fix.stdout)
        assert any("memory conflict" in f for f in fixed_rep.get("fixed", [])), fixed_rep
        assert next(c for c in fixed_rep["checks"] if c["name"] == "memory_store")["status"] == "ok"

        buf = io.StringIO()
        with unittest.mock.patch("sys.stdout", buf):
            assert agentic_cli.cmd_status(_types.SimpleNamespace(json=True), repo=REPO, home=doc_home) == 0
        st_data = json.loads(buf.getvalue())
        assert st_data["version"] == cli_meta.read_version(REPO) and st_data["targets"]["antigravity_plugin"] is True
        from agentic.tools_mgr import set_tool_state

        try:
            set_tool_state("mcpls", True, home=doc_home, agent="antigravity")
            raise AssertionError("expected ValueError for invalid agent name")
        except ValueError as exc:
            assert "unknown agent" in str(exc)
        _check_cmd_update_flow(agentic_cli, tmp, home)
