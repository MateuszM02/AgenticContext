#!/usr/bin/env python3
"""Packages AgenticContext customizations into an Antigravity plugin bundle and validates its schema."""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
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


def split_frontmatter(text: str) -> tuple[dict, str]:
    norm = text.replace("\r\n", "\n")
    if not norm.startswith("---\n"):
        return {}, norm.strip()
    end = norm.find("\n---\n", 4)
    if end == -1:
        if norm.rstrip().endswith("\n---"):
            end = norm.rstrip().rfind("\n---")
            fm_raw, body = norm[4:end], ""
        else:
            return {}, norm.strip()
    else:
        fm_raw, body = norm[4:end], norm[end + 5:].strip()
    return parse_simple_yaml(fm_raw), body


def parse_yaml_scalar(raw: str):
    s = raw.strip()
    if s in ("true", "True"):
        return True
    if s in ("false", "False"):
        return False
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
        return s[1:-1]
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        if not inner:
            return []
        return [parse_yaml_scalar(p) for p in inner.split(",")]
    return s


def parse_simple_yaml(text: str) -> dict:
    """Parses 2-level YAML frontmatter blocks used in .rulesync rules, skills, and subagents."""
    root: dict = {}
    cur_map: dict | None = None
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        if indent == 0:
            cur_map = None
            if ":" not in line:
                continue
            k, v = line.split(":", 1)
            k = k.strip()
            if v.strip() == "":
                root[k] = {}
                cur_map = root[k]
            else:
                root[k] = parse_yaml_scalar(v)
        elif cur_map is not None and ":" in line:
            k, v = line.strip().split(":", 1)
            cur_map[k.strip()] = parse_yaml_scalar(v)
    return root


def strip_frontmatter(text: str) -> str:
    _, body = split_frontmatter(text)
    return body


def fmt_yaml_val(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, list):
        return "[" + ", ".join(json.dumps(str(x)) for x in v) + "]"
    s = str(v)
    return json.dumps(s) if any(c in s for c in ":#[]{}\"'") or s == "" else s


def build_agent_markdown(src: Path) -> str:
    meta, body = split_frontmatter(src.read_text(encoding="utf-8"))
    agy = meta.get("antigravity-ide") if isinstance(meta.get("antigravity-ide"), dict) else {}
    out_meta = {"name": meta.get("name") or src.stem, "description": meta.get("description") or src.stem}
    for k, v in agy.items():
        if k not in out_meta:
            out_meta[k] = v
    lines = ["---", *(f"{k}: {fmt_yaml_val(v)}" for k, v in out_meta.items()), "---", "", body, ""]
    return "\n".join(lines)


def build_plugin(out_dir: Path, include_mcp: bool = True, platform_name: str | None = None) -> Path:
    repo_str = str(REPO)
    scripts_dir = str(REPO / "scripts")
    for p in (repo_str, scripts_dir):
        if p not in sys.path:
            sys.path.insert(0, p)
    import install  # type: ignore

    archive_index = REPO / ".rulesync" / "skills" / "memory-archive" / "references" / "INDEX.md"
    if not archive_index.is_file():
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
    install.write_lf(out_dir / "plugin.json", json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    install.write_lf(
        out_dir / "README.md",
        "# AgenticContext Plugin\n\nBundled Antigravity plugin generated from `.rulesync/` by `scripts/build_plugin.py`.\n",
    )

    global_body = strip_frontmatter((REPO / ".rulesync" / "rules" / "global.md").read_text(encoding="utf-8"))
    machine_body = strip_frontmatter(install.render_machine_rules(platform_name))
    install.write_lf(out_dir / "rules" / "AGENTS.md", f"{global_body}\n\n{machine_body}\n")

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
            install.write_lf(out_dir / "agents" / af.name, build_agent_markdown(af))

    raw_hooks = install.read_json(REPO / ".rulesync" / "hooks.jsonc").get("antigravity-ide", {}).get("hooks", {})
    plugin_hooks = {
        "PreToolUse": [
            {
                "matcher": e["matcher"],
                "hooks": [{"type": "command", "command": install.hook_command("pretool.py", '{"decision":"allow"}'),
                           "timeout": e.get("timeout", 15)}],
            }
            for e in raw_hooks.get("preToolUse", [])
        ],
        "PostToolUse": [
            {
                "matcher": e["matcher"],
                "hooks": [{"type": "command", "command": install.hook_command("memory_commit.py", "{}"),
                           "timeout": e.get("timeout", 30)}],
            }
            for e in raw_hooks.get("postToolUse", [])
        ],
        "SessionStart": [
            {"type": "command", "command": install.hook_command("session_start.py", "{}", extra_args=("--format", "agy")),
             "timeout": e.get("timeout", 10)}
            for e in raw_hooks.get("sessionStart", [])
        ],
        "Stop": [
            {"type": "command", "command": install.hook_command("session_end.py", "{}", extra_args=("--format", "agy")),
             "timeout": e.get("timeout", 15)}
            for e in raw_hooks.get("stop", [])
        ],
    }
    plugin_hooks = {k: v for k, v in plugin_hooks.items() if v}
    install.write_lf(out_dir / "hooks.json", json.dumps({"agentic-context": plugin_hooks}, indent=2, ensure_ascii=False) + "\n")

    if include_mcp:
        mcp_file = REPO / ".rulesync" / "mcp.jsonc"
        servers_in = install.mcp_servers_of(install.read_json(mcp_file), mcp_file)
        servers_out = {}
        for sname, spec in servers_in.items():
            if isinstance(spec, dict) and spec.get("url"):
                entry = {"serverUrl": spec["url"]}
                if spec.get("headers"):
                    entry["headers"] = spec["headers"]
                servers_out[sname] = entry
            else:
                servers_out[sname] = spec
        install.write_lf(out_dir / "mcp_config.json", json.dumps({"mcpServers": servers_out}, indent=2, ensure_ascii=False) + "\n")

    return out_dir


def validate_plugin(plugin_dir: Path, run_agy_cli: bool = True) -> list[str]:
    repo_str = str(REPO)
    if repo_str not in sys.path:
        sys.path.insert(0, repo_str)
    import install  # type: ignore

    errors: list[str] = []
    pj = plugin_dir / "plugin.json"
    if not pj.is_file():
        return [f"missing {pj}"]
    try:
        manifest = json.loads(install.strip_jsonc(pj.read_text(encoding="utf-8")))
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
            hdata = json.loads(install.strip_jsonc(hf.read_text(encoding="utf-8")))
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
                        if not isinstance(lst, list):
                            errors.append(f"hooks.json {hname}.{ev} must be a list")
                            continue
                        if ev in FLAT_HOOK_EVENTS and any(not isinstance(x, dict) or "command" not in x for x in lst):
                            errors.append(f"hooks.json {hname}.{ev} must be a flat list of command handlers")
                        if ev in GROUPED_HOOK_EVENTS and any(not isinstance(x, dict) or "hooks" not in x for x in lst):
                            errors.append(f"hooks.json {hname}.{ev} must use matcher+hooks wrapper")
        except ValueError as e:
            errors.append(f"invalid hooks.json: {e}")

    mf = plugin_dir / "mcp_config.json"
    if mf.is_file():
        try:
            mdata = json.loads(install.strip_jsonc(mf.read_text(encoding="utf-8")))
            if not isinstance(mdata, dict) or not isinstance(mdata.get("mcpServers"), dict):
                errors.append("mcp_config.json must have dict mcpServers")
        except ValueError as e:
            errors.append(f"invalid mcp_config.json: {e}")

    agy = shutil.which("agy") if run_agy_cli else None
    if agy and not errors:
        r = subprocess.run([agy, "plugin", "validate", "--strict", str(plugin_dir)],
                           capture_output=True, text=True, timeout=15)
        if r.returncode != 0:
            errors.append(f"agy plugin validate failed: {(r.stderr or r.stdout).strip()}")

    return errors


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, required=True, help="output plugin directory")
    ap.add_argument("--no-mcp", action="store_true", help="omit mcp_config.json from the plugin")
    ap.add_argument("--validate", action="store_true", help="validate generated plugin bundle")
    args = ap.parse_args()

    out = build_plugin(args.out, include_mcp=not args.no_mcp)
    if args.validate:
        errs = validate_plugin(out)
        if errs:
            for e in errs:
                print(f"ERROR: {e}", file=sys.stderr)
            sys.exit(1)
    print(f"built Antigravity plugin: {out}")


if __name__ == "__main__":
    main()
