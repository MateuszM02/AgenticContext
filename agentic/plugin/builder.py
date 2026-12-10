"""Packages AgenticContext customizations into an Antigravity plugin bundle."""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

from agentic import REPO
from agentic.common import mcp_servers_of, read_json, write_lf
from agentic.rules_gen import hook_command, render_machine_rules
from agentic.yaml_frontmatter import fmt_yaml_val, split_frontmatter, strip_frontmatter


def build_agent_markdown(src: Path) -> str:
    """Renders an Antigravity-compatible agent Markdown file from a .rulesync subagent template."""
    meta, body = split_frontmatter(src.read_text(encoding="utf-8"))
    agy = meta.get("antigravity-ide") if isinstance(meta.get("antigravity-ide"), dict) else {}
    out_meta = {"name": meta.get("name") or src.stem, "description": meta.get("description") or src.stem}
    for k, v in agy.items():
        if k not in out_meta:
            out_meta[k] = v
    lines = ["---", *(f"{k}: {fmt_yaml_val(v)}" for k, v in out_meta.items()), "---", "", body, ""]
    return "\n".join(lines)


def build_plugin(out_dir: Path, include_mcp: bool = True, platform_name: str | None = None) -> Path:
    """Builds a self-contained Antigravity plugin directory at out_dir from .rulesync/."""
    archive_index = REPO / ".rulesync" / "skills" / "memory-archive" / "references" / "INDEX.md"
    if not archive_index.is_file():
        scripts_dir = str(REPO / "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        import build_archive  # type: ignore

        build_archive.main()

    out_dir = out_dir.resolve()
    shutil.rmtree(out_dir, ignore_errors=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    manifest = {
        "name": "agentic-context",
        "displayName": "AgenticContext",
        "description": "Cross-agent rules, safety & RTK hooks, shared agent-memory workflow, repository skills, and specialized subagents.",
        "version": "1.0.0",
        "author": "MateuszM02",
        "repository": "https://github.com/MateuszM02/AgenticContext",
        "suggestedPrompts": [
            "Check repository health and security issues with security-scan",
            "Recall lessons and decisions from agent-memory for this project",
            "Audit recent changes with the adversarial-verifier subagent",
        ],
    }
    write_lf(out_dir / "plugin.json", json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    write_lf(
        out_dir / "README.md",
        "# AgenticContext Plugin\n\nBundled Antigravity plugin generated from `.rulesync/` by `scripts/build_plugin.py`.\n",
    )

    global_body = strip_frontmatter((REPO / ".rulesync" / "rules" / "global.md").read_text(encoding="utf-8"))
    machine_body = strip_frontmatter(render_machine_rules(platform_name))
    write_lf(out_dir / "rules" / "AGENTS.md", f"{global_body}\n\n{machine_body}\n")

    skills_src = REPO / ".rulesync" / "skills"
    if skills_src.is_dir():
        for sd in sorted(skills_src.iterdir()):
            if sd.is_dir():
                shutil.copytree(
                    sd,
                    out_dir / "skills" / sd.name,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"),
                )

    agents_src = REPO / ".rulesync" / "subagents"
    if agents_src.is_dir():
        for af in sorted(agents_src.glob("*.md")):
            write_lf(out_dir / "agents" / af.name, build_agent_markdown(af))

    raw_hooks = read_json(REPO / ".rulesync" / "hooks.jsonc").get("antigravity-ide", {}).get("hooks", {})
    plugin_hooks = {
        "PreToolUse": [
            {
                "matcher": e["matcher"],
                "hooks": [
                    {
                        "type": "command",
                        "command": hook_command("pretool.py", '{"decision":"allow"}'),
                        "timeout": e.get("timeout", 15),
                    }
                ],
            }
            for e in raw_hooks.get("preToolUse", [])
        ],
        "PostToolUse": [
            {
                "matcher": e["matcher"],
                "hooks": [
                    {
                        "type": "command",
                        "command": hook_command("memory_commit.py", "{}"),
                        "timeout": e.get("timeout", 30),
                    }
                ],
            }
            for e in raw_hooks.get("postToolUse", [])
        ],
        "SessionStart": [
            {
                "type": "command",
                "command": hook_command("session_start.py", "{}", extra_args=("--format", "agy")),
                "timeout": e.get("timeout", 10),
            }
            for e in raw_hooks.get("sessionStart", [])
        ],
        "Stop": [
            {
                "type": "command",
                "command": hook_command("session_end.py", "{}", extra_args=("--format", "agy")),
                "timeout": e.get("timeout", 15),
            }
            for e in raw_hooks.get("stop", [])
        ],
    }
    plugin_hooks = {k: v for k, v in plugin_hooks.items() if v}
    write_lf(out_dir / "hooks.json", json.dumps({"agentic-context": plugin_hooks}, indent=2, ensure_ascii=False) + "\n")

    if include_mcp:
        mcp_file = REPO / ".rulesync" / "mcp.jsonc"
        servers_in = mcp_servers_of(read_json(mcp_file), mcp_file)
        servers_out = {}
        for sname, spec in servers_in.items():
            if isinstance(spec, dict) and spec.get("url"):
                entry = {"url": spec["url"]}
                if spec.get("headers"):
                    entry["headers"] = spec["headers"]
                servers_out[sname] = entry
            else:
                servers_out[sname] = spec
        write_lf(out_dir / "mcp_config.json", json.dumps({"mcpServers": servers_out}, indent=2, ensure_ascii=False) + "\n")

    return out_dir
