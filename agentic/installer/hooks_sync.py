"""Permission preservation, Codex TOML merging, hook rewriting, machine rules, and retired cleanup."""
from __future__ import annotations

import re
import shutil
from pathlib import Path

from agentic import REPO
from agentic.common import (
    MANAGED_HOOK_MARKERS,
    MANAGED_MCP_NAMES,
    RETIRED_AGENTS,
    RETIRED_SKILLS,
    read_json,
    write_json,
    write_lf,
)
from agentic.rules_gen import hook_command, render_machine_rules
from agentic.yaml_frontmatter import strip_frontmatter

_AGY_HOOK_REWRITES = (
    ("pretool.py", '{"decision":"allow"}', ()),
    ("commit_guard.py", '{"decision":"allow"}', ()),
    ("agy_guard.py", '{"decision":"allow"}', ()),
    ("memory_commit.py", "{}", ()),
    ("memory_recall.py", "{}", ("--target", "agy", "--event", "prompt")),
    ("session_start.py", "{}", ("--format", "agy", "--no-agents-hint")),
    ("session_end.py", "{}", ("--format", "agy", "--event", "stop")),
    ("verify_stop.py", "{}", ("--format", "agy")),
)


def _escape_re_token(s: str) -> str:
    return re.sub(r"([.*+?^${}()|[\]\\])", r"\\\1", s)


def _agy_read_denies(tname: str, pat: str, homes: set[str]) -> set[str]:
    out: set[str] = set()
    if pat.startswith("~/"):
        rel = pat[2:]
        if rel.endswith("/**"):
            rel = rel[:-3]
        elif rel.endswith("/*"):
            rel = rel[:-2]
        for h in homes:
            out.add(f"{tname}({h}/{rel})")
    elif pat.startswith("**/"):
        out.add(f"{tname}({pat[3:]})")
    return out


def _agy_bash_denies(tname: str, pat: str) -> set[str]:
    out: set[str] = set()
    stripped = pat.rstrip(" *")
    if stripped:
        out.add(f"{tname}({stripped})")
    tokens = pat.split()
    parts = [f"{_escape_re_token(t[:-1])}.*" if t.endswith("*") else _escape_re_token(t) for t in tokens]
    joined = r"\s+".join(parts)
    out.add(f"{tname}(regex:^{joined}$)")
    legacy_body = " ".join(
        f"^{_escape_re_token(t[:-1])}.*$" if t.endswith("*") else f"^{_escape_re_token(t)}$"
        for t in tokens
    )
    out.add(f"{tname}(regex:{legacy_body})")
    return out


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
    base_homes = (home, home.resolve()) if home else (Path.home(), Path.home().resolve())
    homes = {h.as_posix().rstrip("/") for h in base_homes}
    denies: set[str] = set()
    for cat, rules in cfg.items():
        if not isinstance(rules, dict):
            continue
        tname = tool_map.get(cat, cat)
        for pat, action in rules.items():
            if action != "deny":
                continue
            denies.add(f"{tname}({pat})")
            if target == "claudecode":
                continue
            if cat == "read":
                denies.update(_agy_read_denies(tname, pat, homes))
            elif cat == "bash":
                denies.update(_agy_bash_denies(tname, pat))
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


def _extract_root_keys(lines: list[str]) -> set[str]:
    keys: set[str] = set()
    for ln in lines:
        if re.match(r"^\s*\[", ln):
            break
        if "=" in ln and not ln.lstrip().startswith("#"):
            keys.add(ln.split("=", 1)[0].strip())
    return keys


def _split_user_toml_additions(user_toml: str, cur_root_keys: set[str], cur_sections: set[str]) -> tuple[list[str], list[str]]:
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
            stripped = ln.lstrip()
            if "=" in ln and not stripped.startswith("#"):
                if ln.split("=", 1)[0].strip() not in cur_root_keys:
                    add_root.append(ln)
            elif ln.strip() and not stripped.startswith("#"):
                add_root.append(ln)
        elif not skip_cur:
            add_sections.append(ln)
    return add_root, add_sections


def _merge_codex_user_toml(codex_toml: Path, user_toml: str) -> None:
    """Restores user-owned Codex TOML sections/keys not already emitted by rulesync."""
    if not user_toml or not codex_toml.is_file():
        return
    cur_lines = codex_toml.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n").splitlines()
    cur_sections = {ln.strip() for ln in cur_lines if re.match(r"^\s*\[", ln)}
    add_root, add_sections = _split_user_toml_additions(user_toml, _extract_root_keys(cur_lines), cur_sections)
    parts = [
        "\n".join(add_root).strip(),
        "\n".join(cur_lines).strip(),
        "\n".join(add_sections).strip(),
    ]
    write_lf(codex_toml, "\n\n".join(p for p in parts if p) + "\n")


def _detect_event_kind(ev_name: str) -> str:
    ev_low = ev_name.lower()
    if "prompt" in ev_low or "submit" in ev_low:
        return "prompt"
    if "failure" in ev_low:
        return "error"
    for key in ("start", "stop", "post"):
        if key in ev_low:
            return key
    return "pre"


def _patch_adapter_handler(h: dict, target_name: str, ev_kind: str, fallback: str) -> bool:
    cmd = str(h.get("command") or "")
    if "memory_recall.py" in cmd:
        extra = ("--target", target_name, "--event", "error" if ev_kind == "error" else "prompt")
        h["command"] = hook_command("memory_recall.py", "{}", extra_args=extra)
        return True
    if "dispatch.py" in cmd:
        h["command"] = hook_command("dispatch.py", fallback, extra_args=("--target", target_name, "--event", ev_kind))
        return True
    if "hook_adapter.py" not in cmd:
        return False
    m = re.search(r"--script\s+(\S+)", cmd)
    if not m:
        return False
    extra = ("--target", target_name, "--script", m.group(1), "--event", ev_kind)
    h["command"] = hook_command("hook_adapter.py", fallback, extra_args=extra)
    return True


def _rewrite_adapter_hooks_file(path: Path, target_name: str) -> None:
    """Rewrites dispatch/memory_recall/hook_adapter commands inside Codex, Copilot, or Cursor hooks JSON."""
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
        ev_kind = _detect_event_kind(ev_name)
        fallback = (
            '{"permissionDecision":"allow"}' if target_name == "copilot" and ev_kind == "pre"
            else '{"permission":"allow"}' if target_name == "cursor" and ev_kind == "pre"
            else "{}"
        )
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            if isinstance(entry.get("hooks"), list):
                for h in entry["hooks"]:
                    if isinstance(h, dict):
                        changed = _patch_adapter_handler(h, target_name, ev_kind, fallback) or changed
            elif "command" in entry:
                changed = _patch_adapter_handler(entry, target_name, ev_kind, fallback) or changed
    if changed:
        write_json(path, data)


def snapshot_user_hooks_map(path: Path) -> dict[str, list]:
    """Captures non-managed hook entries per event from a JSON hooks file."""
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


def merge_user_hooks(data: dict, prev_hooks: dict[str, list]) -> None:
    """Prepends preserved user hooks ahead of generated hooks for each event."""
    if not prev_hooks:
        return
    raw_cur = data.get("hooks")
    cur_hooks: dict = raw_cur if isinstance(raw_cur, dict) else {}
    for ev, entries in prev_hooks.items():
        existing = cur_hooks.get(ev)
        cur_hooks[ev] = [*entries, *(existing if isinstance(existing, list) else [])]
    data["hooks"] = cur_hooks


def ensure_non_empty_json_files(paths: tuple[Path, ...]) -> None:
    for cfg_path in paths:
        if cfg_path.is_file() and not cfg_path.read_text(encoding="utf-8", errors="replace").strip():
            write_json(cfg_path, {})


def _rewrite_agy_cmd(h: dict, ev_name: str) -> None:
    cmd = h.get("command", "")
    if "dispatch.py" in cmd:
        ev_kind = "stop" if ev_name == "Stop" else "pre"
        fallback = "{}" if ev_kind == "stop" else '{"decision":"allow"}'
        h["command"] = hook_command("dispatch.py", fallback, extra_args=("--target", "agy", "--event", ev_kind))
        return
    for script_name, fallback, extra in _AGY_HOOK_REWRITES:
        if script_name in cmd:
            h["command"] = hook_command(script_name, fallback, extra_args=extra)
            return


def rewrite_agy_hooks_file(agy_hooks_file: Path, prev_agy_hooks: dict) -> None:
    """Rewrites Antigravity hook commands for the current OS and restores non-rulesync hook groups."""
    if not agy_hooks_file.exists():
        return
    hooks = read_json(agy_hooks_file)
    rulesync_hooks = hooks.get("rulesync")
    if isinstance(rulesync_hooks, dict):
        for ev in ("PreToolUse", "PostToolUse"):
            for entry in rulesync_hooks.get(ev, []):
                for h in entry.get("hooks", []):
                    if isinstance(h, dict):
                        _rewrite_agy_cmd(h, ev)
        for ev in ("SessionStart", "PreInvocation", "Stop"):
            for h in rulesync_hooks.get(ev, []):
                if isinstance(h, dict):
                    _rewrite_agy_cmd(h, ev)
        rulesync_hooks["PostInvocation"] = [
            {"type": "command", "command": hook_command("drift_notify.py", "{}"), "timeout": 5}
        ]
    write_json(agy_hooks_file, {**prev_agy_hooks, **hooks})


def sync_machine_rules(home: Path) -> None:
    """Writes OS-specific machine rules for Claude, Antigravity, Copilot, and Codex."""
    machine_md = render_machine_rules()
    for dest in (
        home / ".claude" / "rules" / "machine.md",
        home / ".gemini" / "config" / "rules" / "machine.md",
        home / ".copilot" / "instructions" / "machine.instructions.md",
    ):
        write_lf(dest, machine_md)
    codex_agents_md = home / ".codex" / "AGENTS.md"
    if not codex_agents_md.is_file():
        return
    codex_txt = codex_agents_md.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    machine_body = strip_frontmatter(machine_md).strip()
    placeholder_re = re.compile(
        r"# This machine\s*\n\s*- Deployed copies are generated per OS.*?(?=\n#\s|\Z)",
        re.S,
    )
    if placeholder_re.search(codex_txt):
        write_lf(codex_agents_md, placeholder_re.sub(lambda _: machine_body + "\n", codex_txt, count=1))
    elif "Deployed copies are generated per OS" in codex_txt:
        write_lf(codex_agents_md, re.sub(r"(?m)^.*Deployed copies are generated per OS.*$", machine_body, codex_txt, count=1))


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
