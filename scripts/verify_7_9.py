"""Frozen mechanical verification suite for AgenticContext Improvements 7-9.

Run: python3 -I scripts/verify_7_9.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
results = []


def check(name, fn):
    try:
        fn()
        results.append((name, True, ""))
        print(f"PASS {name}")
    except Exception as e:
        results.append((name, False, str(e)))
        print(f"FAIL {name}: {e}")


def load_mod(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---- I7: Cross-agent permissions and ignore via rulesync ----

def check_i7_permissions_and_ignore():
    with tempfile.TemporaryDirectory() as d:
        home = Path(d)
        (home / ".claude").mkdir(parents=True)
        (home / ".claude" / "settings.json").write_text(
            json.dumps({"permissions": {"deny": ["UserTool"]}, "userTheme": "dark"}),
            encoding="utf-8",
        )
        (home / ".gemini" / "antigravity-cli").mkdir(parents=True)
        (home / ".gemini" / "antigravity-cli" / "settings.json").write_text(
            json.dumps({"permissions": {"deny": ["user_tool"]}, "customFlag": True}),
            encoding="utf-8",
        )

        r = subprocess.run([sys.executable, "-I", str(REPO / "install.py"), "--home", str(home)],
                           cwd=REPO, capture_output=True, text=True)
        assert r.returncode == 0, f"install --home failed:\n{r.stdout}\n{r.stderr}"

        cs = json.loads((home / ".claude" / "settings.json").read_text(encoding="utf-8"))
        c_deny = set(cs.get("permissions", {}).get("deny", []))
        for req in ("Read(.env)", "Read(.env.local)", "Read(~/.ssh/**)", "Bash(git reset --hard*)", "ScheduleWakeup", "UserTool"):
            assert req in c_deny, f"missing Claude deny {req!r} in {c_deny}"
        assert "Read(.env.*)" not in c_deny, f"broad Read(.env.*) would block .env.example: {c_deny}"
        assert cs.get("userTheme") == "dark"

        ag_cli = json.loads((home / ".gemini" / "antigravity-cli" / "settings.json").read_text(encoding="utf-8"))
        a_deny = set(ag_cli.get("permissions", {}).get("deny", []))
        assert "read_file(.env)" in a_deny and "user_tool" in a_deny, f"missing expected Antigravity CLI denies in {a_deny}"
        assert any(x.startswith("read_file(") and ".ssh" in x for x in a_deny), f"missing .ssh deny in {a_deny}"
        assert any(x.startswith("command(") and "reset" in x and "--hard" in x for x in a_deny), f"missing reset --hard deny in {a_deny}"
        assert ag_cli.get("customFlag") is True

        gem_ignore = home / ".gemini" / ".geminiignore"
        assert gem_ignore.is_file(), "missing ~/.gemini/.geminiignore"
        ign_txt = gem_ignore.read_text(encoding="utf-8")
        for pat in (".env", ".env.local", "github-recovery-codes.txt", ".aws/credentials"):
            assert pat in ign_txt, f"missing {pat!r} in .geminiignore"

        # Clean uninstall preserves UserTool/user_tool/customFlag/userTheme and removes managed entries
        u = subprocess.run([sys.executable, "-I", str(REPO / "uninstall.py"), "--home", str(home)],
                           cwd=REPO, capture_output=True, text=True)
        assert u.returncode == 0, f"uninstall failed:\n{u.stdout}\n{u.stderr}"

        cs_after = json.loads((home / ".claude" / "settings.json").read_text(encoding="utf-8"))
        assert cs_after.get("permissions", {}).get("deny") == ["UserTool"], cs_after
        assert cs_after.get("userTheme") == "dark"

        ag_after = json.loads((home / ".gemini" / "antigravity-cli" / "settings.json").read_text(encoding="utf-8"))
        assert ag_after.get("permissions", {}).get("deny") == ["user_tool"], ag_after
        assert ag_after.get("customFlag") is True
        assert not gem_ignore.exists(), ".geminiignore not removed on uninstall"


# ---- I8: Shared cross-agent subagents in .rulesync/subagents/ ----

def check_i8_shared_subagents():
    with tempfile.TemporaryDirectory() as d:
        home = Path(d)
        cl_agents = home / ".claude" / "agents"
        ag_agents = home / ".gemini" / "config" / "agents"
        cl_agents.mkdir(parents=True)
        ag_agents.mkdir(parents=True)
        (cl_agents / "user-agent.md").write_text("---\nname: user-agent\ndescription: keep\n---\nKeep me.\n", encoding="utf-8")
        (ag_agents / "user-agent.md").write_text("---\nname: user-agent\ndescription: keep\n---\nKeep me.\n", encoding="utf-8")

        r = subprocess.run([sys.executable, "-I", str(REPO / "install.py"), "--home", str(home)],
                           cwd=REPO, capture_output=True, text=True)
        assert r.returncode == 0, f"install --home failed: {r.stderr}"

        names = ("adversarial-verifier.md", "security-auditor.md", "fast-explorer.md", "plan-critic.md", "root-cause-debugger.md")
        for n in names:
            assert (cl_agents / n).is_file(), f"missing Claude agent {n}"
            assert (ag_agents / n).is_file(), f"missing Antigravity agent {n}"

        cl_fast = (cl_agents / "fast-explorer.md").read_text(encoding="utf-8")
        ag_fast = (ag_agents / "fast-explorer.md").read_text(encoding="utf-8")
        assert "haiku" in cl_fast.lower(), f"Claude fast-explorer missing haiku:\n{cl_fast}"
        assert "flash" in ag_fast.lower(), f"Antigravity fast-explorer missing flash:\n{ag_fast}"

        for ro_name in ("adversarial-verifier.md", "security-auditor.md"):
            cl_ro = (cl_agents / ro_name).read_text(encoding="utf-8")
            ag_ro = (ag_agents / ro_name).read_text(encoding="utf-8")
            assert "disallowedTools" in cl_ro, f"Claude {ro_name} missing disallowedTools:\n{cl_ro}"
            assert "write_file" not in ag_ro and "edit_file" not in ag_ro, f"Antigravity {ro_name} should be read-only:\n{ag_ro}"

        u = subprocess.run([sys.executable, "-I", str(REPO / "uninstall.py"), "--home", str(home)],
                           cwd=REPO, capture_output=True, text=True)
        assert u.returncode == 0, f"uninstall failed: {u.stderr}"
        for n in names:
            assert not (cl_agents / n).exists(), f"Claude agent {n} not removed"
            assert not (ag_agents / n).exists(), f"Antigravity agent {n} not removed"
        assert (cl_agents / "user-agent.md").is_file(), "user Claude agent deleted"
        assert (ag_agents / "user-agent.md").is_file(), "user Antigravity agent deleted"


# ---- I9: Antigravity plugin packaging & validation ----

def check_i9_antigravity_plugin():
    bp_path = REPO / "scripts" / "build_plugin.py"
    assert bp_path.is_file(), "missing scripts/build_plugin.py"
    bp = load_mod("bp_i9", bp_path)

    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        plug = tmp / "agentic-context"
        r = subprocess.run([sys.executable, "-I", str(bp_path), "--out", str(plug), "--validate"],
                           cwd=REPO, capture_output=True, text=True)
        assert r.returncode == 0, f"build_plugin failed:\n{r.stdout}\n{r.stderr}"

        manifest = json.loads((plug / "plugin.json").read_text(encoding="utf-8"))
        allowed = {"name", "displayName", "description", "version", "author", "homepage", "repository", "logo", "suggestedPrompts", "disabled"}
        assert set(manifest.keys()) <= allowed, f"unknown plugin.json fields: {set(manifest.keys()) - allowed}"
        assert manifest.get("name") == "agentic-context"
        assert isinstance(manifest.get("suggestedPrompts"), list) and len(manifest["suggestedPrompts"]) == 3

        # Negative validation test: unknown top-level field rejected
        bad_plug = tmp / "bad-plug"
        shutil.copytree(plug, bad_plug)
        bad_manifest = dict(manifest, unknownExtra=True)
        (bad_plug / "plugin.json").write_text(json.dumps(bad_manifest), encoding="utf-8")
        errs = bp.validate_plugin(bad_plug, run_agy_cli=False)
        assert errs, "validate_plugin should reject unknown top-level field"

        agents_md = plug / "rules" / "AGENTS.md"
        assert agents_md.is_file(), "missing plugin rules/AGENTS.md"
        rules_bytes = agents_md.read_bytes()
        assert not rules_bytes.startswith(b"---"), "plugin rules/AGENTS.md must not contain YAML frontmatter"
        assert len(rules_bytes) <= 24_576, f"plugin rules/AGENTS.md exceeds 24KB: {len(rules_bytes)}"
        rules_txt = rules_bytes.decode("utf-8")
        assert "AgenticContext" in rules_txt or "APPFORGE_MEMORY_DIR" in rules_txt
        assert "Windows 11" not in rules_txt if sys.platform == "darwin" else True

        for sk in ("feature-workflow", "testing-workflow", "memory-archive"):
            assert (plug / "skills" / sk / "SKILL.md").is_file(), f"missing plugin skill {sk}"
        for ag in ("adversarial-verifier.md", "security-auditor.md", "fast-explorer.md", "plan-critic.md", "root-cause-debugger.md"):
            assert (plug / "agents" / ag).is_file(), f"missing plugin agent {ag}"
        assert (plug / "mcp_config.json").is_file()
        assert "agensi" not in json.loads((plug / "mcp_config.json").read_text(encoding="utf-8")).get("mcpServers", {})

        hooks_data = json.loads((plug / "hooks.json").read_text(encoding="utf-8"))
        hook_block = hooks_data.get("agentic-context") or hooks_data.get("rulesync") or hooks_data
        pre_list = hook_block.get("PreToolUse", [])
        assert pre_list and pre_list[0].get("hooks"), f"missing PreToolUse hook in plugin hooks.json: {hooks_data}"
        cmd = pre_list[0]["hooks"][0]["command"]
        for payload_cmd, exp in (("rm -rf ~", "deny"), ("git status # raw", "allow")):
            ev = json.dumps({"hookEventName": "PreToolUse", "toolCall": {"name": "run_command", "args": {"CommandLine": payload_cmd}}, "cwd": str(tmp)})
            hr = subprocess.run(cmd if os.name == "nt" else ["sh", "-c", cmd], shell=(os.name == "nt"), input=ev, capture_output=True, text=True)
            assert hr.returncode == 0, f"plugin hook failed: {hr.stderr}"
            assert json.loads(hr.stdout).get("decision") == exp, f"{payload_cmd}: {hr.stdout}"

        # install.py --home --antigravity-plugin stages bundle and avoids loose duplicates
        home = tmp / "plug_home"
        ri = subprocess.run([sys.executable, "-I", str(REPO / "install.py"), "--home", str(home), "--antigravity-plugin"],
                            cwd=REPO, capture_output=True, text=True)
        assert ri.returncode == 0, f"install --antigravity-plugin failed:\n{ri.stdout}\n{ri.stderr}"
        inst_plug = home / ".gemini" / "config" / "plugins" / "agentic-context"
        assert (inst_plug / "plugin.json").is_file() and not bp.validate_plugin(inst_plug, run_agy_cli=False)
        assert not (home / ".gemini" / "config" / "rules" / "machine.md").exists(), "loose machine.md should not coexist in plugin mode"
        assert not (home / ".gemini" / "config" / "skills" / "memory-archive").exists(), "loose skill should not coexist in plugin mode"
        assert not (home / ".gemini" / "config" / "agents" / "adversarial-verifier.md").exists(), "loose agent should not coexist in plugin mode"

        ru = subprocess.run([sys.executable, "-I", str(REPO / "uninstall.py"), "--home", str(home)],
                            cwd=REPO, capture_output=True, text=True)
        assert ru.returncode == 0, f"uninstall failed: {ru.stderr}"
        assert not inst_plug.exists(), "installed Antigravity plugin not removed on uninstall"


TESTS = [
    ("I7 permissions_and_ignore", check_i7_permissions_and_ignore),
    ("I8 shared_subagents", check_i8_shared_subagents),
    ("I9 antigravity_plugin", check_i9_antigravity_plugin),
]

for name, fn in TESTS:
    check(name, fn)

passed = sum(1 for _, ok, _ in results if ok)
print(f"\n{passed}/{len(results)} passed")
sys.exit(0 if passed == len(results) else 1)
