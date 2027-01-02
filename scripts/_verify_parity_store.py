"""Store-roundtrip and cross-OS installer parity checks backing scripts/verify_parity.py."""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from agentic.common import find_bash  # noqa: E402

TOKEN = "ghp_" + "a1B2" * 9


def load_mod(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def check_build_archive_edge_cases():
    ba = load_mod("ba_mod", REPO / "scripts" / "build_archive.py")
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        t_store = tmp / "store"
        shutil.copytree(REPO / "memory-engine" / "store", t_store)
        (t_store / "global" / "episodic" / "mem_pin001122334.md").write_text(
            "---\nid: mem_pin001122334\ncreated: \"2026-12-01T00:00:00.000Z\"\ntags: [lesson]\npinned: true\n---\n\nPinned lesson\n\nBody\n",
            encoding="utf-8",
        )
        (t_store / "global" / "episodic" / "mem_crlf01122334.md").write_bytes(
            b"---\r\nid: mem_crlf01122334\r\ncreated: \"2026-12-01T00:00:00.000Z\"\r\ntags: [fact]\r\n---\r\n\r\nCRLF fact\r\n\r\nBody\r\n"
        )
        (t_store / "projects" / "noproject-1234" / "episodic").mkdir(parents=True)
        (t_store / "projects" / "noproject-1234" / "episodic" / "mem_nop001122334.md").write_text(
            "---\nid: mem_nop001122334\ncreated: \"2026-12-01T00:00:00.000Z\"\ntags: [decision]\n---\n\nNoProj decision\n\nBody\n",
            encoding="utf-8",
        )
        idx = (t_store / "INDEX.md").read_text(encoding="utf-8") + (
            "- [lesson] Pinned lesson | global:mem_pin001122334 | 0.99 | pinned | global/episodic/mem_pin001122334.md\n"
            "- [fact] CRLF fact | global:mem_crlf01122334 | 0.95 | global/episodic/mem_crlf01122334.md\n"
            "- [decision] NoProj decision | project:noproject-1234:mem_nop001122334 | 0.95 | projects/noproject-1234/episodic/mem_nop001122334.md\n"
        )
        (t_store / "INDEX.md").write_text(idx, encoding="utf-8")
        refs = tmp / "refs"
        ba.export_archive(t_store, refs)
        out_idx = (refs / "INDEX.md").read_text(encoding="utf-8")
        assert "build-archive.py" not in out_idx, "typo build-archive.py still present"
        for title in ("Pinned lesson", "CRLF fact", "NoProj decision"):
            assert title in out_idx, f"missing {title} in exported INDEX.md"


def check_memory_store_roundtrip():
    ba = load_mod("ba_mod2", REPO / "scripts" / "build_archive.py")
    cli = str(REPO / "scripts" / "memory_store.py")
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        t_store = tmp / "store"
        shutil.copytree(REPO / "memory-engine" / "store", t_store)
        env = dict(os.environ, APPFORGE_MEMORY_DIR=str(t_store))

        def run_cli(*args, expect_ok=True):
            r = subprocess.run([sys.executable, "-I", cli, *args], env=env, capture_output=True, text=True)
            if expect_ok:
                assert r.returncode == 0, f"{args} failed: {r.stderr}\n{r.stdout}"
            return r

        assert json.loads(run_cli("list", "--json").stdout), "empty list"
        st = json.loads(run_cli("stats", "--json").stdout)
        assert st["entries"] > 0
        rec = run_cli("recall", "startup context").stdout
        assert "mem_5ba64072488d" in rec, f"recall missed expected id: {rec}"
        rd = json.loads(run_cli("read", "global:mem_a1184430631e", "--json").stdout)
        assert "AgenticContext" in rd["title"] and rd["body"]

        db_file = t_store / "global" / "hippo.db"
        db_file.write_text("stale")
        w = run_cli("write", "--kind", "lesson", "--title", "Cross-runtime parity test",
                    "--body", "Written via CLI, readable by AppForge", "--tags", "parity,gemini", "--pinned").stdout.strip()
        m = re.search(r"global:mem_[0-9a-f]{12}", w)
        assert m, f"bad write output: {w}"
        new_id = m.group(0)
        hippo_id = new_id.split(":")[1]
        md_path = t_store / "global" / "episodic" / f"{hippo_id}.md"
        assert md_path.is_file() and not db_file.exists(), "md missing or stale hippo.db not invalidated"
        md_text = md_path.read_text(encoding="utf-8")
        for key in ("id:", "created:", "last_retrieved:", "retrieval_count:", "strength:", "half_life_days:",
                    "layer:", "tags:", "pinned: true", "confidence:", "dag_level:", "origin_project:"):
            assert key in md_text, f"missing frontmatter key {key}"
        assert "| pinned |" in (t_store / "INDEX.md").read_text(encoding="utf-8")

        refs2 = tmp / "refs2"
        ba.export_archive(t_store, refs2)
        assert "Cross-runtime parity test" in (refs2 / "INDEX.md").read_text(encoding="utf-8")

        run_cli("update", new_id, "--body", "Updated body preserving pinned")
        md_upd = md_path.read_text(encoding="utf-8")
        assert "Updated body preserving pinned" in md_upd and "pinned: true" in md_upd and "dag_level:" in md_upd

        before_lr = re.search(r'^last_retrieved: "?([^"\n]+)', md_upd, re.M).group(1)
        run_cli("feedback", new_id, "--helpful")
        md_fb = md_path.read_text(encoding="utf-8")
        assert "outcome_positive: 1" in md_fb
        after_lr = re.search(r'^last_retrieved: "?([^"\n]+)', md_fb, re.M).group(1)
        assert after_lr >= before_lr

        before_count = len(list((t_store / "global" / "episodic").glob("*.md")))
        sec_r = run_cli("write", "--kind", "fact", "--title", "Leaky", "--body", f"tok={TOKEN}", expect_ok=False)
        assert sec_r.returncode != 0
        assert len(list((t_store / "global" / "episodic").glob("*.md"))) == before_count

        run_cli("forget", new_id)
        assert not md_path.exists()
        assert new_id not in (t_store / "INDEX.md").read_text(encoding="utf-8")


def check_macos_install_sh_and_profile():
    sh = REPO / "install.sh"
    assert sh.is_file() and os.access(sh, os.X_OK), "install.sh missing or not executable"
    r = subprocess.run([find_bash() or "bash", "-n", str(sh)], capture_output=True, text=True)
    assert r.returncode == 0, f"bash -n install.sh failed: {r.stderr}"
    inst = load_mod("inst_mod3", REPO / "install.py")
    with tempfile.TemporaryDirectory() as d:
        home = Path(d)
        prof_name = ".zshrc" if (sys.platform == "darwin" or "zsh" in os.environ.get("SHELL", "")) else ".bashrc"
        prof = home / prof_name
        prof.write_text("# user line\nexport FOO=1\n", encoding="utf-8")
        env_vars = {"AGENTIC_CONTEXT_DIR": str(REPO), "CLAUDE_GLOBAL_DIR": str(REPO), "APPFORGE_MEMORY_DIR": str(REPO / "memory-engine" / "store")}
        inst.update_shell_profile(home, env_vars)
        inst.update_shell_profile(home, env_vars)
        txt = prof.read_text(encoding="utf-8")
        assert "# user line" in txt and "export FOO=1" in txt
        assert txt.count("# >>> AgenticContext >>>") == 1
        assert 'export AGENTIC_CONTEXT_DIR="' in txt and 'export APPFORGE_MEMORY_DIR="' in txt


def check_uninstall_roundtrip():
    inst = load_mod("inst_mod4", REPO / "install.py")
    with tempfile.TemporaryDirectory() as d:
        home = Path(d)
        (home / ".zshrc").write_text("# my zshrc\nexport USER_VAR=keep\n", encoding="utf-8")
        (home / ".bashrc").write_text("# my bashrc\n", encoding="utf-8")
        (home / ".claude.json").write_text(json.dumps({"mcpServers": {"user-mcp": {"command": "echo"}}, "userKey": 42}))
        (home / ".claude" / "settings.json").parent.mkdir(parents=True, exist_ok=True)
        (home / ".claude" / "settings.json").write_text(json.dumps({
            "env": {"USER_ENV": "1"},
            "permissions": {"deny": ["UserTool"]},
            "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "echo user"}]}]},
            "userTheme": "dark",
        }))
        (home / ".claude" / "skills" / "user-skill").mkdir(parents=True)
        (home / ".claude" / "skills" / "user-skill" / "SKILL.md").write_text("user skill\n")
        (home / ".gemini" / "config" / "skills" / "user-skill").mkdir(parents=True)
        (home / ".gemini" / "config" / "skills" / "user-skill" / "SKILL.md").write_text("user skill\n")
        (home / ".gemini" / "config" / "mcp_config.json").write_text(json.dumps({"mcpServers": {"user-agy": {"command": "echo"}}, "extra": True}))
        (home / ".gemini" / "config" / "hooks.json").write_text(json.dumps({"user-custom": {"Stop": [{"type": "command", "command": "echo bye"}]}}))

        r = subprocess.run([sys.executable, "-I", str(REPO / "install.py"), "--home", str(home)],
                           cwd=REPO, capture_output=True, text=True)
        assert r.returncode == 0, f"install --home failed: {r.stderr}"
        env_vars = {"AGENTIC_CONTEXT_DIR": str(REPO), "CLAUDE_GLOBAL_DIR": str(REPO), "APPFORGE_MEMORY_DIR": str(REPO / "memory-engine" / "store")}
        inst.update_shell_profile(home, env_vars)
        bin_dir = home / ".local" / "bin"
        bin_dir.mkdir(parents=True, exist_ok=True)
        inst.link_commands(bin_dir)
        (bin_dir / "my-tool").write_text("#!/bin/sh\necho keep\n")
        for tool in ("rtk", "trivy", "opengrep"):
            (bin_dir / tool).write_text("bin")
        cache = home / ".cache" / "agentic-context" / "opengrep-rules"
        cache.mkdir(parents=True)
        (cache / "r.yaml").write_text("rules: []\n")
        inst.record_manifest(home, {"bin_files": ["rtk", "trivy", "opengrep", "security-scan", "agent-memory"],
                                    "cache_dirs": [str(cache)], "system_packages": ["gh"]})

        u = subprocess.run([sys.executable, "-I", str(REPO / "uninstall.py"), "--home", str(home)],
                           cwd=REPO, capture_output=True, text=True)
        assert u.returncode == 0, f"uninstall.py failed: {u.stdout}\n{u.stderr}"

        for gone in (
            home / ".claude" / "CLAUDE.md", home / ".claude" / "rules" / "machine.md",
            home / ".gemini" / "GEMINI.md", home / ".gemini" / "config" / "rules" / "machine.md",
            home / ".claude" / "skills" / "memory-archive", home / ".gemini" / "config" / "skills" / "memory-archive",
            home / ".gemini" / "antigravity-cli" / "skills" / "memory-archive",
            bin_dir / "security-scan", bin_dir / "agent-memory", bin_dir / "ai-text-detect", bin_dir / "rtk", bin_dir / "trivy", bin_dir / "opengrep",
            home / ".cache" / "agentic-context", home / inst.MANIFEST_REL,
        ):
            assert not gone.exists(), f"should be removed: {gone}"

        assert (bin_dir / "my-tool").is_file()
        assert (home / ".claude" / "skills" / "user-skill" / "SKILL.md").is_file()
        assert (home / ".gemini" / "config" / "skills" / "user-skill" / "SKILL.md").is_file()
        ztxt = (home / ".zshrc").read_text()
        assert "# my zshrc" in ztxt and "USER_VAR=keep" in ztxt and "AgenticContext" not in ztxt
        cj = json.loads((home / ".claude.json").read_text())
        assert "agensi" not in cj.get("mcpServers", {}) and "user-mcp" in cj["mcpServers"] and cj["userKey"] == 42
        cs = json.loads((home / ".claude" / "settings.json").read_text())
        assert cs["env"] == {"USER_ENV": "1"} and cs["permissions"] == {"deny": ["UserTool"]}
        assert cs["userTheme"] == "dark" and len(cs["hooks"]["PreToolUse"]) == 1
        gm = json.loads((home / ".gemini" / "config" / "mcp_config.json").read_text())
        assert "agensi" not in gm.get("mcpServers", {}) and "user-agy" in gm["mcpServers"] and gm["extra"] is True
        gh = json.loads((home / ".gemini" / "config" / "hooks.json").read_text())
        assert "rulesync" not in gh and "user-custom" in gh

        inst.record_manifest(home, {"system_packages": ["gh"]})
        ush = subprocess.run([find_bash() or "bash", str(REPO / "uninstall.sh"), "--home", str(home)], cwd=REPO, capture_output=True, text=True)
        assert ush.returncode == 0, f"uninstall.sh failed: {ush.stdout}\n{ush.stderr}"
        assert not (home / inst.MANIFEST_REL).exists()


def check_installers_no_deprecated_deps():
    for name in ("install.sh", "uninstall.sh"):
        p = REPO / name
        assert p.is_file() and os.access(p, os.X_OK), f"{name} missing or not executable"
        r = subprocess.run([find_bash() or "bash", "-n", str(p)], capture_output=True, text=True)
        assert r.returncode == 0, f"bash -n {name} failed: {r.stderr}"
    ups = (REPO / "uninstall.ps1").read_text(encoding="utf-8")
    assert "uninstall.py" in ups
    ish = (REPO / "install.sh").read_text(encoding="utf-8")
    assert "node@22" not in ish and "python@3.13" not in ish and "brew_pick_supported" in ish
    ipy = (REPO / "install.py").read_text(encoding="utf-8")
    assert "record_manifest" in ipy and "deprecated" in ipy
    lock = json.loads((REPO / "package-lock.json").read_text(encoding="utf-8"))
    bad = [k for k, v in lock.get("packages", {}).items() if isinstance(v, dict) and v.get("deprecated")]
    assert not bad, f"deprecated npm packages in lockfile: {bad}"
