"""Schema and frontmatter validation for Antigravity plugin bundles."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

from agentic.common import strip_jsonc
from agentic.yaml_frontmatter import split_frontmatter

ALLOWED_PLUGIN_FIELDS = {
    "name",
    "displayName",
    "description",
    "version",
    "author",
    "homepage",
    "repository",
    "logo",
    "suggestedPrompts",
    "disabled",
}
MAX_RULES_BYTES = 24_576
FLAT_HOOK_EVENTS = {"SessionStart", "PreInvocation", "PostInvocation", "Stop"}
GROUPED_HOOK_EVENTS = {"PreToolUse", "PostToolUse"}


def validate_plugin(plugin_dir: Path, run_agy_cli: bool = True) -> list[str]:
    """Validates an Antigravity plugin bundle and returns human-readable error strings."""
    errors: list[str] = []
    pj = plugin_dir / "plugin.json"
    if not pj.is_file():
        return [f"missing {pj}"]
    try:
        manifest = json.loads(strip_jsonc(pj.read_text(encoding="utf-8")))
    except ValueError as e:
        return [f"invalid plugin.json: {e}"]
    if not isinstance(manifest, dict):
        return ["plugin.json must be a JSON object"]

    extra_keys = set(manifest.keys()) - ALLOWED_PLUGIN_FIELDS
    if extra_keys:
        errors.append(f"unknown top-level plugin.json fields: {sorted(extra_keys)}")
    name = manifest.get("name", "")
    if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name):
        errors.append(f"invalid plugin name: {name!r}")
    desc = manifest.get("description", "")
    if not isinstance(desc, str) or not desc.strip():
        errors.append("plugin description must be non-empty")
    prompts = manifest.get("suggestedPrompts")
    if prompts is not None:
        if not isinstance(prompts, list) or len(prompts) > 3 or any(not isinstance(x, str) or not x.strip() for x in prompts):
            errors.append("suggestedPrompts must be a list of <= 3 non-empty strings")

    agents_md = plugin_dir / "rules" / "AGENTS.md"
    if agents_md.is_file():
        raw = agents_md.read_bytes()
        if raw.startswith(b"---"):
            errors.append("rules/AGENTS.md must not have YAML frontmatter")
        if len(raw) > MAX_RULES_BYTES:
            errors.append(f"rules/AGENTS.md exceeds {MAX_RULES_BYTES} bytes ({len(raw)})")

    skills_dir = plugin_dir / "skills"
    if skills_dir.is_dir():
        for sd in sorted(skills_dir.iterdir()):
            if not sd.is_dir():
                continue
            sm = sd / "SKILL.md"
            if not sm.is_file():
                errors.append(f"missing {sm}")
                continue
            fm, _ = split_frontmatter(sm.read_text(encoding="utf-8"))
            if not fm.get("name") or not fm.get("description"):
                errors.append(f"{sm} missing name or description frontmatter")
            elif len(str(fm["description"])) > 300:
                errors.append(f"{sm} description > 300 chars")

    agents_dir = plugin_dir / "agents"
    if agents_dir.is_dir():
        for af in sorted(agents_dir.glob("*.md")):
            fm, _ = split_frontmatter(af.read_text(encoding="utf-8"))
            if not fm.get("name") or not fm.get("description"):
                errors.append(f"{af} missing name or description frontmatter")

    hf = plugin_dir / "hooks.json"
    if hf.is_file():
        try:
            hdata = json.loads(strip_jsonc(hf.read_text(encoding="utf-8")))
            if not isinstance(hdata, dict):
                errors.append("hooks.json must be a JSON object")
            else:
                for hname, cfg in hdata.items():
                    if not isinstance(cfg, dict):
                        errors.append(f"hooks.json[{hname!r}] must be an object")
                        continue
                    for ev, lst in cfg.items():
                        if ev == "enabled":
                            continue
                        if ev not in FLAT_HOOK_EVENTS and ev not in GROUPED_HOOK_EVENTS:
                            errors.append(f"hooks.json {hname}.{ev}: unsupported Antigravity event")
                            continue
                        if not isinstance(lst, list):
                            errors.append(f"hooks.json {hname}.{ev} must be a list")
                            continue
                        if ev in FLAT_HOOK_EVENTS and any(
                            not isinstance(x, dict) or not isinstance(x.get("command"), str) or not x["command"].strip()
                            for x in lst
                        ):
                            errors.append(f"hooks.json {hname}.{ev} must be a flat list of command handlers")
                        if ev in GROUPED_HOOK_EVENTS:
                            for g in lst:
                                hs = g.get("hooks") if isinstance(g, dict) else None
                                if not isinstance(hs, list) or not hs or any(
                                    not isinstance(h, dict) or not isinstance(h.get("command"), str) or not h["command"].strip()
                                    for h in hs
                                ):
                                    errors.append(f"hooks.json {hname}.{ev} must use matcher+hooks wrapper with command")
        except ValueError as e:
            errors.append(f"invalid hooks.json: {e}")

    mf = plugin_dir / "mcp_config.json"
    if mf.is_file():
        try:
            mdata = json.loads(strip_jsonc(mf.read_text(encoding="utf-8")))
            if not isinstance(mdata, dict) or not isinstance(mdata.get("mcpServers"), dict):
                errors.append("mcp_config.json must have dict mcpServers")
        except ValueError as e:
            errors.append(f"invalid mcp_config.json: {e}")

    agy = shutil.which("agy") if run_agy_cli else None
    if agy and not errors:
        r = subprocess.run([agy, "plugin", "validate", "--strict", str(plugin_dir)], capture_output=True, text=True, timeout=15)
        if r.returncode != 0:
            errors.append(f"agy plugin validate failed: {(r.stderr or r.stdout).strip()}")

    return errors
