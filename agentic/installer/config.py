"""Rulesync generation, permission preservation, plugin staging, Claude settings, and git hooks."""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from agentic import REPO
from agentic.common import (
    MANAGED_HOOK_MARKERS,
    MANAGED_MCP_NAMES,
    RETIRED_AGENTS,
    RETIRED_SKILLS,
    STATUSLINE_MARKERS,
    deep_merge,
    mcp_servers_of,
    read_json,
    run_cmd,
    upsert_managed_block,
    write_json,
    write_lf,
)
from agentic.installer.deps import bin_path
from agentic.installer.ecosystem import ensure_mcpls_config, sync_cross_agent_mcps
from agentic.memory.paths import resolve_default_memory_dir
from agentic.plugin import build_plugin, validate_plugin
from agentic.rules_gen import hook_command, render_machine_rules
from agentic.yaml_frontmatter import strip_frontmatter


def managed_permission_denies(target: str, home: Path | None = None) -> set[str]:
    """Returns deny strings generated from .rulesync/permissions.jsonc for `claudecode` or `antigravity-cli`."""
    perm_file = REPO / ".rulesync" / "permissions.jsonc"
    if not perm_file.is_file():
        return set()
    cfg = read_json(perm_file).get("permission") or {}
    tool_map = (
        {"read": "Read", "edit": "Edit", "write": "Write", "bash": "Bash"}
        if target == "claudecode"
        else {"read": "read_file", "edit": "write_file", "write": "write_file", "bash": "command"}
    )
    homes = {h.as_posix().rstrip("/") for h in ((home, home.resolve()) if home else (Path.home(), Path.home().resolve()))}
    denies: set[str] = set()
    for cat, rules in cfg.items():
        if not isinstance(rules, dict):
            continue
        tname = tool_map.get(cat, cat)
        for pat, action in rules.items():
            if action != "deny":
                continue
            denies.add(f"{tname}({pat})")
            if target != "claudecode":
                if cat == "read":
                    if pat.startswith("~/"):
                        rel = pat[2:]
                        if rel.endswith("/**"):
                            rel = rel[:-3]
                        elif rel.endswith("/*"):
                            rel = rel[:-2]
                        for h in homes:
                            denies.add(f"{tname}({h}/{rel})")
                    elif pat.startswith("**/"):
                        denies.add(f"{tname}({pat[3:]})")
                elif cat == "bash":
                    stripped = pat.rstrip(" *")
                    if stripped:
                        denies.add(f"{tname}({stripped})")
                    tokens = pat.split()
                    esc = lambda s: re.sub(r"([.*+?^${}()|[\]\\])", r"\\\1", s)
                    parts = [f"{esc(t[:-1])}.*" if t.endswith("*") else esc(t) for t in tokens]
                    joined = r"\s+".join(parts)
                    denies.add(f"{tname}(regex:^{joined}$)")
                    # rulesync's antigravity-cli generator wraps each token individually in ^...$
                    legacy_body = " ".join(f"^{esc(t[:-1])}.*$" if t.endswith("*") else f"^{esc(t)}$" for t in tokens)
                    denies.add(f"{tname}(regex:{legacy_body})")
    return denies


def snapshot_user_permissions(data: dict, managed_deny: set[str]) -> dict:
    """Captures pre-existing user allow, ask, and non-managed deny rules before rulesync overwrites them."""
    perms = data.get("permissions")
    if not isinstance(perms, dict):
        return {}
    snap: dict = {}
    for key in ("allow", "ask", "deny"):
        vals = perms.get(key)
        if not isinstance(vals, list):
            continue
        kept = [v for v in vals if key != "deny" or v not in managed_deny]
        if kept:
            snap[key] = kept
    return snap


def restore_user_permissions(data: dict, snap: dict) -> None:
    """Restores user-owned permission entries ahead of generated defaults without duplicating items."""
    if not snap:
        return
    perms = data.setdefault("permissions", {})
    for key, prev in snap.items():
        cur = perms.get(key) if isinstance(perms.get(key), list) else []
        perms[key] = [*prev, *[x for x in cur if x not in prev]]


def _snapshot_codex_user_mcps(codex_toml: Path) -> str:
    """Extracts user-owned sections and keys from ~/.codex/config.toml before rulesync overwrites it."""
    if not codex_toml.is_file():
        return ""
    text = codex_toml.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    text = re.sub(r"# >>> AgenticContext MCP >>>\n.*?\n# <<< AgenticContext MCP <<<\n?", "", text, flags=re.S)
    kept: list[str] = []
    skip_section = False
    for line in text.splitlines():
        m_mcp = re.match(r"^\s*\[mcp_servers\.([A-Za-z0-9_-]+)(?:\.[^]]+)?\]\s*$", line)
        if m_mcp:
            skip_section = m_mcp.group(1) in MANAGED_MCP_NAMES
            if not skip_section:
                kept.append(line)
            continue
        if re.match(r"^\s*\[", line):
            skip_section = False
            kept.append(line)
            continue
        if not skip_section:
            kept.append(line)
    return "\n".join(kept).strip()


def _merge_codex_user_toml(codex_toml: Path, user_toml: str) -> None:
    """Restores user-owned Codex TOML sections/keys not already emitted by rulesync."""
    if not user_toml or not codex_toml.is_file():
        return
    cur_lines = codex_toml.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n").splitlines()
    cur_sections = {ln.strip() for ln in cur_lines if re.match(r"^\s*\[", ln)}
    # Check root keys only up to the first table header
    cur_root_keys = set()
    for ln in cur_lines:
        if re.match(r"^\s*\[", ln):
            break
        if "=" in ln and not ln.lstrip().startswith("#"):
            cur_root_keys.add(ln.split("=", 1)[0].strip())

    add_root: list[str] = []
    add_sections: list[str] = []
    in_section = False
    skip_cur = False
    for ln in user_toml.splitlines():
        if re.match(r"^\s*\[", ln):
            in_section = True
            skip_cur = ln.strip() in cur_sections
            if not skip_cur:
                add_sections.append(ln)
            continue
        if not in_section:
            if "=" in ln and not ln.lstrip().startswith("#"):
                k = ln.split("=", 1)[0].strip()
                if k not in cur_root_keys:
                    add_root.append(ln)
            elif ln.strip() and not ln.lstrip().startswith("#"):
                add_root.append(ln)
        elif not skip_cur:
            add_sections.append(ln)

    parts: list[str] = []
    if add_root:
        parts.append("\n".join(add_root).strip())
    cur_text = "\n".join(cur_lines).strip()
    if cur_text:
        parts.append(cur_text)
    if add_sections:
        parts.append("\n".join(add_sections).strip())
    write_lf(codex_toml, "\n\n".join(p for p in parts if p) + "\n")


def _rewrite_adapter_hooks_file(path: Path, target_name: str) -> None:
    """Rewrites hook_adapter.py commands inside Codex, Copilot, or Cursor hooks JSON to OS-accurate paths."""
    if not path.is_file():
        return
    data = read_json(path)
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        return
    changed = False
    for ev_name, entries in hooks.items():
        if not isinstance(entries, list):
            continue
        ev_low = ev_name.lower()
        ev_kind = (
            "prompt" if ("prompt" in ev_low or "submit" in ev_low)
            else "error" if "failure" in ev_low
            else "start" if "start" in ev_low
            else "stop" if "stop" in ev_low
            else "post" if "post" in ev_low
            else "pre"
        )
        fallback = (
            '{"permissionDecision":"allow"}' if target_name == "copilot" and ev_kind == "pre"
            else '{"permission":"allow"}' if target_name == "cursor" and ev_kind == "pre"
            else "{}"
        )

        def _patch_handler(h: dict) -> None:
            nonlocal changed
            cmd = str(h.get("command") or "")
            if "memory_recall.py" in cmd:
                extra = ("--target", target_name, "--event", "error" if ev_kind == "error" else "prompt")
                h["command"] = hook_command("memory_recall.py", "{}", extra_args=extra)
                changed = True
                return
            if "dispatch.py" in cmd:
                extra = ("--target", target_name, "--event", ev_kind)
                h["command"] = hook_command("dispatch.py", fallback, extra_args=extra)
                changed = True
                return
            if "hook_adapter.py" not in cmd:
                return
            m = re.search(r"--script\s+(\S+)", cmd)
            if not m:
                return
            script_name = m.group(1)
            extra = ("--target", target_name, "--script", script_name, "--event", ev_kind)
            h["command"] = hook_command("hook_adapter.py", fallback, extra_args=extra)
            changed = True

        for entry in entries:
            if not isinstance(entry, dict):
                continue
            if isinstance(entry.get("hooks"), list):
                for h in entry["hooks"]:
                    if isinstance(h, dict):
                        _patch_handler(h)
            elif "command" in entry:
                _patch_handler(entry)
    if changed:
        write_json(path, data)


def rulesync_generate(home: Path) -> None:
    """Runs rulesync generate into home while preserving user MCP servers, hooks, and permissions across 5 agents."""
    claude_mcp_file = home / ".claude.json"
    claude_settings_file = home / ".claude" / "settings.json"
    agy_mcp_file = home / ".gemini" / "config" / "mcp_config.json"
    agy_hooks_file = home / ".gemini" / "config" / "hooks.json"
    agy_cli_settings_file = home / ".gemini" / "antigravity-cli" / "settings.json"
    copilot_mcp_file = home / ".copilot" / "mcp-config.json"
    cursor_mcp_file = home / ".cursor" / "mcp.json"
    codex_hooks_file = home / ".codex" / "hooks.json"
    copilot_hooks_files = (
        home / ".copilot" / "hooks" / "copilot-hooks.json",
        home / ".copilot" / "hooks" / "copilot-ide-hooks.json",
    )
    cursor_hooks_file = home / ".cursor" / "hooks.json"

    for cfg_path in (
        claude_mcp_file,
        claude_settings_file,
        agy_mcp_file,
        agy_hooks_file,
        agy_cli_settings_file,
        copilot_mcp_file,
        cursor_mcp_file,
        codex_hooks_file,
        *copilot_hooks_files,
        cursor_hooks_file,
    ):
        if cfg_path.is_file() and not cfg_path.read_text(encoding="utf-8", errors="replace").strip():
            write_json(cfg_path, {})

    mcp_files = (claude_mcp_file, agy_mcp_file, copilot_mcp_file, cursor_mcp_file)
    prev_mcps = {p: mcp_servers_of(read_json(p), p) for p in mcp_files}
    prev_agy_hooks = {k: v for k, v in read_json(agy_hooks_file).items() if k != "rulesync"}
    claude_data = read_json(claude_settings_file)
    prev_claude_perms = snapshot_user_permissions(claude_data, managed_permission_denies("claudecode"))
    agy_cli_data = read_json(agy_cli_settings_file)
    prev_agy_perms = snapshot_user_permissions(agy_cli_data, managed_permission_denies("antigravity-cli", home=home))

    def _snapshot_user_hooks_map(path: Path) -> dict[str, list]:
        kept_map: dict[str, list] = {}
        raw_hooks = read_json(path).get("hooks")
        if not isinstance(raw_hooks, dict):
            return kept_map
        for ev, entries in raw_hooks.items():
            if not isinstance(entries, list):
                continue
            kept = []
            for e in entries:
                if not isinstance(e, dict):
                    continue
                if isinstance(e.get("hooks"), list):
                    is_managed = any(
                        any(m in h.get("command", "") for m in MANAGED_HOOK_MARKERS)
                        for h in e["hooks"]
                        if isinstance(h, dict)
                    )
                else:
                    is_managed = any(m in str(e.get("command", "")) for m in MANAGED_HOOK_MARKERS)
                if not is_managed:
                    kept.append(e)
            if kept:
                kept_map[ev] = kept
        return kept_map

    prev_claude_hooks = _snapshot_user_hooks_map(claude_settings_file)
    extra_hook_files = (
        (codex_hooks_file, "codex"),
        (copilot_hooks_files[0], "copilot"),
        (copilot_hooks_files[1], "copilot"),
        (cursor_hooks_file, "cursor"),
    )
    prev_extra_hooks = {p: _snapshot_user_hooks_map(p) for p, _ in extra_hook_files}
    codex_toml = home / ".codex" / "config.toml"
    prev_codex_user_mcps = _snapshot_codex_user_mcps(codex_toml)

    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home))
    run_cmd("node", str(bin_path("rulesync", "rulesync")), "generate", cwd=REPO, env=env)

    if (prev_claude_hooks or prev_claude_perms) and claude_settings_file.exists():
        cs = read_json(claude_settings_file)
        if prev_claude_hooks:
            raw_cur = cs.get("hooks")
            cur_hooks: dict = raw_cur if isinstance(raw_cur, dict) else {}
            for ev, entries in prev_claude_hooks.items():
                existing = cur_hooks.get(ev)
                cur_hooks[ev] = [*entries, *(existing if isinstance(existing, list) else [])]
            cs["hooks"] = cur_hooks
        restore_user_permissions(cs, prev_claude_perms)
        write_json(claude_settings_file, cs)

    if prev_agy_perms and agy_cli_settings_file.exists():
        ag = read_json(agy_cli_settings_file)
        restore_user_permissions(ag, prev_agy_perms)
        write_json(agy_cli_settings_file, ag)

    aiignore = REPO / ".rulesync" / ".aiignore"
    if aiignore.is_file():
        upsert_managed_block(home / ".gemini" / ".geminiignore", aiignore.read_text(encoding="utf-8"))

    for path, prev_servers in prev_mcps.items():
        if prev_servers and path.exists():
            data = read_json(path)
            data["mcpServers"] = {**prev_servers, **mcp_servers_of(data, path)}
            write_json(path, data)

    for hf, target_name in extra_hook_files:
        if hf.is_file():
            prev_h = prev_extra_hooks.get(hf) or {}
            if prev_h:
                hdata = read_json(hf)
                raw_h = hdata.get("hooks")
                cur_h: dict = raw_h if isinstance(raw_h, dict) else {}
                for ev, entries in prev_h.items():
                    existing = cur_h.get(ev)
                    cur_h[ev] = [*entries, *(existing if isinstance(existing, list) else [])]
                hdata["hooks"] = cur_h
                write_json(hf, hdata)
            _rewrite_adapter_hooks_file(hf, target_name)

    if agy_hooks_file.exists():
        hooks = read_json(agy_hooks_file)
        if isinstance(hooks.get("rulesync"), dict):
            agy_rewrites = (
                ("dispatch.py", '{"decision":"allow"}', ("--target", "agy", "--event", "pre")),
                ("pretool.py", '{"decision":"allow"}', ()),
                ("commit_guard.py", '{"decision":"allow"}', ()),
                ("agy_guard.py", '{"decision":"allow"}', ()),
                ("memory_commit.py", "{}", ()),
                ("memory_recall.py", "{}", ("--target", "agy", "--event", "prompt")),
                ("session_start.py", "{}", ("--format", "agy")),
                ("session_end.py", "{}", ("--format", "agy", "--event", "stop")),
                ("verify_stop.py", "{}", ("--format", "agy")),
            )

            def _rewrite_agy_cmd(h: dict, ev_name: str = "") -> None:
                cmd = h.get("command", "")
                if "dispatch.py" in cmd:
                    ev_kind = "stop" if ev_name == "Stop" else "pre"
                    fallback = "{}" if ev_kind == "stop" else '{"decision":"allow"}'
                    h["command"] = hook_command("dispatch.py", fallback, extra_args=("--target", "agy", "--event", ev_kind))
                    return
                for script_name, fallback, extra in agy_rewrites:
                    if script_name in cmd:
                        h["command"] = hook_command(script_name, fallback, extra_args=extra)
                        return

            for ev in ("PreToolUse", "PostToolUse"):
                for entry in hooks["rulesync"].get(ev, []):
                    for h in entry.get("hooks", []):
                        if isinstance(h, dict):
                            _rewrite_agy_cmd(h, ev)
            for ev in ("SessionStart", "PreInvocation", "Stop"):
                for h in hooks["rulesync"].get(ev, []):
                    if isinstance(h, dict):
                        _rewrite_agy_cmd(h, ev)
            hooks["rulesync"]["PostInvocation"] = [
                {
                    "type": "command",
                    "command": hook_command("drift_notify.py", "{}"),
                    "timeout": 5,
                }
            ]
        merged_hooks = {**prev_agy_hooks, **hooks}
        write_json(agy_hooks_file, merged_hooks)

    machine_md = render_machine_rules()
    for dest in (
        home / ".claude" / "rules" / "machine.md",
        home / ".gemini" / "config" / "rules" / "machine.md",
        home / ".copilot" / "instructions" / "machine.instructions.md",
    ):
        write_lf(dest, machine_md)
    codex_agents_md = home / ".codex" / "AGENTS.md"
    if codex_agents_md.is_file():
        codex_txt = codex_agents_md.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
        machine_body = strip_frontmatter(machine_md).strip()
        placeholder_re = re.compile(
            r"# This machine\s*\n\s*- Deployed copies are generated per OS.*?(?=\n#\s|\Z)",
            re.S,
        )
        if placeholder_re.search(codex_txt):
            updated_codex = placeholder_re.sub(lambda _: machine_body + "\n", codex_txt, count=1)
            write_lf(codex_agents_md, updated_codex)
        elif "Deployed copies are generated per OS" in codex_txt:
            updated_codex = re.sub(r"(?m)^.*Deployed copies are generated per OS.*$", machine_body, codex_txt, count=1)
            write_lf(codex_agents_md, updated_codex)

    bin_dir = home / ".local" / "bin"
    if prev_codex_user_mcps and codex_toml.is_file():
        _merge_codex_user_toml(codex_toml, prev_codex_user_mcps)
    ensure_mcpls_config(home, bin_dir)
    sync_cross_agent_mcps(home, bin_dir)
    clean_retired_customizations(home)


def clean_retired_customizations(home: Path) -> None:
    """Removes retired AgenticContext skills and subagents across all 5 agent dirs (rulesync uses delete=false)."""
    for root in (
        home / ".claude" / "skills",
        home / ".gemini" / "config" / "skills",
        home / ".gemini" / "antigravity-cli" / "skills",
        home / ".agents" / "skills",
        home / ".copilot" / "skills",
        home / ".cursor" / "skills",
    ):
        for name in RETIRED_SKILLS:
            shutil.rmtree(root / name, ignore_errors=True)
    for root in (
        home / ".claude" / "agents",
        home / ".gemini" / "config" / "agents",
        home / ".copilot" / "agents",
        home / ".cursor" / "agents",
    ):
        for name in RETIRED_AGENTS:
            for cand in (root / name, root / name.replace(".md", ".agent.md")):
                if cand.is_file() or cand.is_symlink():
                    cand.unlink()
    codex_agents = home / ".codex" / "agents"
    for name in RETIRED_AGENTS:
        cand = codex_agents / name.replace(".md", ".toml")
        if cand.is_file() or cand.is_symlink():
            cand.unlink()


def stage_antigravity_plugin(home: Path) -> Path:
    """Installs AgenticContext as an Antigravity plugin and strips duplicate loose IDE configs."""
    plugin_dir = home / ".gemini" / "config" / "plugins" / "agentic-context"
    build_plugin(plugin_dir)
    errs = validate_plugin(plugin_dir, run_agy_cli=False)
    if errs:
        sys.exit("invalid generated Antigravity plugin: " + "; ".join(errs))

    for p in (home / ".gemini" / "GEMINI.md", home / ".gemini" / "config" / "rules" / "machine.md"):
        if p.is_file() or p.is_symlink():
            p.unlink()

    skill_src = REPO / ".rulesync" / "skills"
    if skill_src.is_dir():
        for sd in skill_src.iterdir():
            if sd.is_dir():
                shutil.rmtree(home / ".gemini" / "config" / "skills" / sd.name, ignore_errors=True)

    agent_src = REPO / ".rulesync" / "subagents"
    if agent_src.is_dir():
        for af in agent_src.glob("*.md"):
            ap = home / ".gemini" / "config" / "agents" / af.name
            if ap.is_file() or ap.is_symlink():
                ap.unlink()

    agy_hooks_file = home / ".gemini" / "config" / "hooks.json"
    if agy_hooks_file.is_file():
        hdata = read_json(agy_hooks_file)
        hdata.pop("rulesync", None)
        if hdata:
            write_json(agy_hooks_file, hdata)
        else:
            agy_hooks_file.unlink()

    agy_mcp_file = home / ".gemini" / "config" / "mcp_config.json"
    mcp_src = REPO / ".rulesync" / "mcp.jsonc"
    if agy_mcp_file.is_file() and mcp_src.is_file():
        managed = set(mcp_servers_of(read_json(mcp_src), mcp_src).keys())
        mdata = read_json(agy_mcp_file)
        servers = mcp_servers_of(mdata, agy_mcp_file)
        for name in managed:
            servers.pop(name, None)
        if servers:
            mdata["mcpServers"] = servers
            write_json(agy_mcp_file, mdata)
        else:
            mdata.pop("mcpServers", None)
            if mdata:
                write_json(agy_mcp_file, mdata)
            else:
                agy_mcp_file.unlink()

    return plugin_dir


def resolve_install_memory_dir(home: Path, is_temp_home: bool = False) -> Path:
    """Resolves memory store dir for install, ignoring host env overrides when using --home."""
    env = (
        {k: v for k, v in os.environ.items() if k not in ("APPFORGE_MEMORY_DIR", "BACKUP321_COMMON_DIR")}
        if is_temp_home
        else None
    )
    return resolve_default_memory_dir(home=home, env=env)


def statusline_command() -> str:
    """Returns cross-platform Claude statusLine shell command invoking scripts/statusline.py."""
    py = sys.executable.replace("\\", "/")
    if os.name == "nt":
        win_script = str(REPO / "scripts" / "statusline.py")
        return f'if exist "{win_script}" ("{sys.executable}" -I "{win_script}")'
    return (
        f'd="${{AGENTIC_CONTEXT_DIR:-${{CLAUDE_GLOBAL_DIR:-{REPO.as_posix()}}}}}/scripts/statusline.py"; '
        f'[ ! -f "$d" ] || {shlex.quote(py)} -I "$d"'
    )


def merge_claude_settings(home: Path, memory_dir: Path | None = None) -> list[str]:
    """Merges claude/settings.json, env vars, and default statusLine into home/.claude/settings.json."""
    path = home / ".claude" / "settings.json"
    current = read_json(path)
    extra = json.loads((REPO / "claude" / "settings.json").read_text(encoding="utf-8"))
    env = extra.setdefault("env", {})
    env["AGENTIC_CONTEXT_DIR"] = REPO.as_posix()
    env["CLAUDE_GLOBAL_DIR"] = REPO.as_posix()
    env["APPFORGE_MEMORY_DIR"] = (memory_dir or (REPO / "memory-engine" / "store")).as_posix()
    cur_sl = current.get("statusLine")
    cur_cmd = cur_sl.get("command") if isinstance(cur_sl, dict) else None
    if (
        not isinstance(cur_sl, dict)
        or not isinstance(cur_cmd, str)
        or not cur_cmd.strip()
        or any(m in cur_cmd for m in STATUSLINE_MARKERS)
    ):
        extra["statusLine"] = {"type": "command", "command": statusline_command()}
    merged = deep_merge(current, extra)
    hooks = merged.get("hooks") if isinstance(merged.get("hooks"), dict) else {}
    if not isinstance(merged.get("hooks"), dict):
        merged["hooks"] = hooks
    wt_cmd = hook_command("worktree_setup.py", "{}")
    tc_cmd = hook_command("verify_stop.py", "{}", extra_args=("--format", "claude"))
    for ev_name, marker, handler in (
        ("WorktreeCreate", "worktree_setup.py", {"hooks": [{"type": "command", "command": wt_cmd, "timeout": 10}]}),
        ("TaskCompleted", "verify_stop.py", {"hooks": [{"type": "command", "command": tc_cmd, "timeout": 60}]}),
    ):
        entries = hooks.get(ev_name) if isinstance(hooks.get(ev_name), list) else []
        kept = [
            e for e in entries
            if not (
                isinstance(e, dict)
                and any(marker in str(h.get("command") or "") for h in (e.get("hooks") or []) if isinstance(h, dict))
            )
        ]
        hooks[ev_name] = [*kept, handler]
    write_json(path, merged)
    return [p for p, on in extra.get("enabledPlugins", {}).items() if on]


def install_git_precommit(home: Path) -> Path:
    """Installs global git pre-commit hook (secret + email guard) and sets core.hooksPath in home/.gitconfig."""
    hooks_dir = home / ".config" / "agentic-context" / "git-hooks"
    hooks_dir.mkdir(parents=True, exist_ok=True)
    hook_file = hooks_dir / "pre-commit"
    gitconfig = home / ".gitconfig"
    if gitconfig.is_file():
        prev = subprocess.run(
            ["git", "config", "--file", str(gitconfig), "core.hooksPath"],
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()
        if prev and Path(prev).expanduser().resolve() != hooks_dir.resolve():
            print(f"note: replacing previous core.hooksPath ({prev}) in {gitconfig} with {hooks_dir.as_posix()}")
    py = shlex.quote(sys.executable.replace("\\", "/"))
    script = shlex.quote((REPO / "hooks" / "git_precommit.py").as_posix())
    write_lf(hook_file, f"#!/bin/sh\nexec {py} -I {script} \"$@\"\n")
    hook_file.chmod(0o755)
    run_cmd("git", "config", "--file", str(gitconfig), "core.hooksPath", hooks_dir.as_posix())
    return hooks_dir
