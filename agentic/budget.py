"""Startup context token budget auditor and optional hook latency benchmark across all 5 agents."""
from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import re
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from agentic import REPO
from agentic.common import mcp_servers_of, read_json, safe_is_file as _safe_is_file
from agentic.yaml_frontmatter import split_frontmatter

TOKEN_WARN_THRESHOLD = 3000
_EST_MCP_TOKENS_PER_SERVER = 320  # rough average schema footprint per eager MCP server
_CHARS_PER_TOKEN = 3.8

_AGENT_PATHS = {
    "claude": {
        "rules": [Path(".claude") / "CLAUDE.md"],
        "machine": [Path(".claude") / "rules" / "machine.md"],
        "skills": [Path(".claude") / "skills"],
        "agents": [Path(".claude") / "agents"],
        "agent_glob": "*.md",
        "mcp_json": Path(".claude.json"),
        "target_flag": "claude",
    },
    "antigravity": {
        "rules": [Path(".gemini") / "GEMINI.md"],
        "machine": [Path(".gemini") / "config" / "rules" / "machine.md"],
        "skills": [Path(".gemini") / "config" / "skills"],
        "agents": [Path(".gemini") / "config" / "agents"],
        "agent_glob": "*.md",
        "mcp_json": Path(".gemini") / "config" / "mcp_config.json",
        "target_flag": "agy",
    },
    "codex": {
        "rules": [Path(".codex") / "AGENTS.md"],
        "machine": [],
        "skills": [Path(".agents") / "skills", Path(".codex") / "skills"],
        "agents": [Path(".codex") / "agents"],
        "agent_glob": "*.toml",
        "mcp_toml": Path(".codex") / "config.toml",
        "target_flag": "codex",
    },
    "copilot": {
        "rules": [Path(".copilot") / "copilot-instructions.md"],
        "machine": [Path(".copilot") / "instructions" / "machine.instructions.md"],
        "skills": [Path(".copilot") / "skills"],
        "agents": [Path(".copilot") / "agents"],
        "agent_glob": "*.agent.md",
        "mcp_json": Path(".copilot") / "mcp-config.json",
        "target_flag": "copilot",
    },
    "cursor": {
        "rules": [Path(".cursor") / "rules" / "global.mdc"],
        "rules_dirs": [Path(".cursor") / "rules"],
        "machine": [],
        "skills": [Path(".cursor") / "skills"],
        "agents": [Path(".cursor") / "agents"],
        "agent_glob": "*.md",
        "mcp_json": Path(".cursor") / "mcp.json",
        "target_flag": "cursor",
    },
}


def _est_tokens(chars: int) -> int:
    return round(chars / _CHARS_PER_TOKEN) if chars > 0 else 0


def _read_chars(paths: list[Path]) -> int:
    total = 0
    for p in paths:
        if _safe_is_file(p):
            try:
                total += len(p.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                pass
    return total


def _read_rules_chars(home: Path, spec: dict) -> int:
    seen: set[Path] = set()
    candidates: list[Path] = []
    for rel in spec["rules"]:
        p = home / rel
        if p not in seen:
            seen.add(p)
            candidates.append(p)
    for drel in spec.get("rules_dirs", ()):
        d = home / drel
        try:
            if not d.is_dir():
                continue
            for p in sorted(d.iterdir()):
                if p.suffix.lower() in (".mdc", ".md") and p not in seen:
                    seen.add(p)
                    candidates.append(p)
        except OSError:
            continue
    return _read_chars(candidates)


def _skills_meta_chars(dirs: list[Path]) -> tuple[int, int]:
    count = 0
    chars = 0
    seen_names: set[str] = set()
    for d in dirs:
        try:
            if not d.is_dir():
                continue
            entries = sorted(d.iterdir())
        except OSError:
            continue
        for sd in entries:
            if sd.name in seen_names:
                continue
            sm = sd / "SKILL.md"
            try:
                ok = sd.is_dir() and sm.is_file()
            except OSError:
                continue
            if ok:
                try:
                    fm, _ = split_frontmatter(sm.read_text(encoding="utf-8", errors="replace"))
                except OSError:
                    continue
                seen_names.add(sd.name)
                count += 1
                chars += len(str(fm.get("name") or sd.name)) + len(str(fm.get("description") or "")) + 8
    return count, chars


def _agents_meta_chars(dirs: list[Path], pattern: str) -> tuple[int, int]:
    count = 0
    chars = 0
    for d in dirs:
        try:
            if not d.is_dir():
                continue
            entries = sorted(d.glob(pattern))
        except OSError:
            continue
        for fpath in entries:
            try:
                raw = fpath.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            count += 1
            if pattern == "*.toml":
                m_n = re.search(r'(?m)^\s*name\s*=\s*"([^"]+)"', raw)
                m_d = re.search(r'(?m)^\s*description\s*=\s*"([^"]+)"', raw)
                chars += len(m_n.group(1) if m_n else fpath.stem) + len(m_d.group(1) if m_d else "") + 8
            else:
                fm, _ = split_frontmatter(raw)
                chars += len(str(fm.get("name") or fpath.stem)) + len(str(fm.get("description") or "")) + 8
    return count, chars


def _count_mcp_servers(home: Path, spec: dict) -> int | None:
    if "mcp_json" in spec:
        p = home / spec["mcp_json"]
        try:
            if not p.is_file():
                return 0
            data = read_json(p)
            return len(mcp_servers_of(data, p))
        except OSError:
            return None
        except (ValueError, SystemExit):
            return 0
    if "mcp_toml" in spec:
        p = home / spec["mcp_toml"]
        try:
            if not p.is_file():
                return 0
            raw = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        return len(set(re.findall(r"(?m)^\s*\[mcp_servers\.([A-Za-z0-9_-]+)\]\s*$", raw)))
    return 0


_SESSION_START_MODS: dict[Path, object] = {}


def _load_session_start(repo: Path):
    ss = repo / "hooks" / "session_start.py"
    if not ss.is_file():
        return None
    if ss in _SESSION_START_MODS:
        return _SESSION_START_MODS[ss]
    try:
        spec = importlib.util.spec_from_file_location("_ac_budget_session_start", ss)
        if spec is None or spec.loader is None:
            return None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _SESSION_START_MODS[ss] = mod
        return mod
    except Exception:
        return None


_ISOLATE_ENV_KEYS = (
    "HOME",
    "USERPROFILE",
    "APPFORGE_MEMORY_DIR",
    "BACKUP321_COMMON_DIR",
    "BACKUP321_HOME",
    "AGENTIC_AGENTS_DIR",
    "XDG_STATE_HOME",
    "LOCALAPPDATA",
    "AGENTIC_USAGE_CACHE_FILE",
)


def _isolated_home_env(home: Path) -> dict[str, str]:
    sub_env = {k: v for k, v in os.environ.items() if k not in _ISOLATE_ENV_KEYS}
    sub_env["HOME"] = str(home)
    sub_env["USERPROFILE"] = str(home)
    sub_env["XDG_STATE_HOME"] = str(home / ".local" / "state")
    sub_env["LOCALAPPDATA"] = str(home / "AppData" / "Local")
    sub_env["BACKUP321_HOME"] = str(home / ".no-backup321")
    sub_env["AGENTIC_USAGE_CACHE_FILE"] = str(home / ".local" / "state" / "agentic-context" / "usage-cache.json")
    return sub_env


@contextlib.contextmanager
def _with_isolated_env(isolated_env: dict[str, str] | None):
    if isolated_env is None:
        yield
        return
    saved = {k: os.environ.get(k) for k in _ISOLATE_ENV_KEYS}
    for k in _ISOLATE_ENV_KEYS:
        if k in isolated_env:
            os.environ[k] = isolated_env[k]
        else:
            os.environ.pop(k, None)
    try:
        yield
    finally:
        for k, old in saved.items():
            if old is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = old


def _safe_call(fn, default: str = "") -> str:
    try:
        return str(fn())
    except Exception:
        return default


def _session_start_inprocess(
    mod,
    target_flag: str,
    cwd: Path,
    shared_cache: dict[object, object] | None,
    isolated_env: dict[str, str] | None,
) -> int | None:
    with _with_isolated_env(isolated_env):
        try:
            is_agy = target_flag == "agy"
            cwd_s = str(cwd)
            if shared_cache is not None and cwd in shared_cache:
                handoff, mem_block = shared_cache[cwd]  # type: ignore[misc]
            else:
                handoff = mod.read_handoff(cwd_s)
                mem_block = _safe_call(lambda: mod.memory_context_block(cwd_s))
                if shared_cache is not None:
                    shared_cache[cwd] = (handoff, mem_block)
            agents_block = (
                "" if target_flag in ("claude", "agy")
                else _safe_call(lambda: mod.agents_context_block(is_agy, target_flag))
            )
            skills_block = (
                "" if target_flag in ("claude", "agy")
                else _safe_call(lambda: mod.skills_context_block(is_agy, target_flag))
            )
            tools_key = ("tools", is_agy)
            if shared_cache is not None and tools_key in shared_cache:
                tools_block = str(shared_cache[tools_key])
            else:
                tools_block = _safe_call(lambda: mod.optional_tools_block(is_agy))
                if shared_cache is not None:
                    shared_cache[tools_key] = tools_block
            ev = {"workspacePath": cwd_s} if is_agy else {"cwd": cwd_s}
            usage_block = _safe_call(
                lambda: mod.usage_context_block(target_flag, ev, cwd=cwd_s, allow_bg_refresh=False, read_only=True)
            )
            parts = [p for p in (handoff, mem_block, agents_block, skills_block, tools_block, usage_block) if p]
            return len("\n\n".join(parts))
        except Exception:
            return None


def _session_start_subproc(ss: Path, target_flag: str, cwd: Path, isolated_env: dict[str, str] | None) -> int:
    fmt = "agy" if target_flag == "agy" else "claude"
    ev = json.dumps({"workspacePath": str(cwd)} if fmt == "agy" else {"cwd": str(cwd)}).encode("utf-8")
    cmd = [sys.executable, "-I", str(ss), "--format", fmt, "--target", target_flag]
    if target_flag in ("claude", "agy"):
        cmd.append("--no-agents-hint")
    try:
        r = subprocess.run(cmd, input=ev, env=isolated_env, capture_output=True, timeout=10)
        out = r.stdout.decode("utf-8", errors="replace").strip()
        if fmt == "agy" and out:
            steps = json.loads(out).get("injectSteps") or []
            if steps and isinstance(steps[0], dict):
                return len(str((steps[0].get("systemMessage") or {}).get("systemMessage") or ""))
        return len(out)
    except Exception:
        return 0


def _session_start_chars(
    repo: Path,
    target_flag: str,
    cwd: Path,
    shared_cache: dict[object, object] | None = None,
    home: Path | None = None,
) -> int:
    ss = repo / "hooks" / "session_start.py"
    if not ss.is_file():
        return 0
    is_custom_home = False
    if home is not None:
        try:
            is_custom_home = home.resolve() != Path.home().resolve()
        except (OSError, RuntimeError):
            is_custom_home = True
    isolated_env = _isolated_home_env(home.resolve()) if (is_custom_home and home is not None) else None
    mod = _load_session_start(repo)
    if mod is not None:
        got = _session_start_inprocess(mod, target_flag, cwd, shared_cache, isolated_env)
        if got is not None:
            return got
    return _session_start_subproc(ss, target_flag, cwd, isolated_env)


def _median_ms(cmd: list[str], payload: bytes, runs: int = 3) -> float:
    samples: list[float] = []
    for _ in range(runs):
        t0 = time.perf_counter()
        subprocess.run(cmd, input=payload, capture_output=True, timeout=15)
        samples.append((time.perf_counter() - t0) * 1000.0)
    return round(statistics.median(samples), 1)


def compute_budget(home: Path, repo: Path = REPO, run_bench: bool = False) -> dict:
    """Computes per-agent startup context token estimates and optional hook latency benchmarks."""
    agents_out: dict[str, dict] = {}
    warnings: list[str] = []
    ss_cache: dict[object, object] = {}

    for name, spec in _AGENT_PATHS.items():
        rules_chars = _read_rules_chars(home, spec)
        machine_chars = _read_chars([home / r for r in spec["machine"]])
        ss_chars = _session_start_chars(repo, spec["target_flag"], repo, shared_cache=ss_cache, home=home)
        skills_n, skills_chars = _skills_meta_chars([home / d for d in spec["skills"]])
        agents_n, agents_chars = _agents_meta_chars([home / d for d in spec["agents"]], spec["agent_glob"])
        mcp_n = _count_mcp_servers(home, spec)

        static_chars = rules_chars + machine_chars + ss_chars + skills_chars + agents_chars
        static_tokens = _est_tokens(static_chars)
        mcp_num = 0 if mcp_n is None else mcp_n
        mcp_est_tokens = mcp_num * _EST_MCP_TOKENS_PER_SERVER
        total_est_tokens = static_tokens + mcp_est_tokens
        if mcp_n is None:
            warnings.append(f"{name}: MCP config unreadable (permission or OS error)")
        status = "warn" if static_tokens > TOKEN_WARN_THRESHOLD else "ok"
        if status == "warn":
            warnings.append(f"{name}: static startup context ~{static_tokens} tokens (> {TOKEN_WARN_THRESHOLD})")

        agents_out[name] = {
            "rules_tokens": _est_tokens(rules_chars),
            "machine_tokens": _est_tokens(machine_chars),
            "session_start_tokens": _est_tokens(ss_chars),
            "skills_count": skills_n,
            "skills_meta_tokens": _est_tokens(skills_chars),
            "agents_count": agents_n,
            "agents_meta_tokens": _est_tokens(agents_chars),
            "mcp_servers": mcp_n,
            "mcp_est_tokens": mcp_est_tokens,
            "static_tokens": static_tokens,
            "total_est_tokens": total_est_tokens,
            "status": status,
        }

    bench: dict[str, float] = {}
    if run_bench:
        tmp = tempfile.gettempdir()
        dispatch = repo / "hooks" / "dispatch.py"
        ss = repo / "hooks" / "session_start.py"
        py = [sys.executable, "-I"]
        if dispatch.is_file():
            bench["dispatch_agy_ms"] = _median_ms(
                [*py, str(dispatch), "--target", "agy", "--event", "pre"],
                json.dumps({"toolCall": {"name": "run_command", "args": {"CommandLine": "git status"}}, "cwd": tmp}).encode("utf-8"),
            )
            bench["dispatch_claude_ms"] = _median_ms(
                [*py, str(dispatch), "--target", "claude", "--event", "pre"],
                json.dumps({"tool_name": "Bash", "tool_input": {"command": "git status"}, "cwd": tmp}).encode("utf-8"),
            )
        if ss.is_file():
            bench["session_start_agy_ms"] = _median_ms(
                [*py, str(ss), "--format", "agy", "--target", "agy"],
                json.dumps({"workspacePath": str(repo)}).encode("utf-8"),
            )
            bench["session_start_claude_ms"] = _median_ms(
                [*py, str(ss), "--format", "claude", "--target", "claude"],
                json.dumps({"cwd": str(repo)}).encode("utf-8"),
            )

    return {
        "home": str(home),
        "threshold_static_tokens": TOKEN_WARN_THRESHOLD,
        "status": "warn" if warnings else "ok",
        "warnings": warnings,
        "agents": agents_out,
        "bench_ms": bench,
    }


def format_budget(report: dict) -> str:
    """Formats a budget report into a compact plain-text table."""
    lines = [
        f"AgenticContext startup token budget (home: {report['home']}, static warn > {report['threshold_static_tokens']} tok)",
        f"{'Agent':<12} {'Rules':>6} {'Mach':>5} {'Start':>6} {'Skills':>8} {'Agents':>8} {'MCPs':>10} {'Static':>7} {'Total~':>7}",
    ]
    for name, a in report["agents"].items():
        flag = " !" if a["status"] == "warn" else ""
        mcp_col = "?/??" if a["mcp_servers"] is None else f"{a['mcp_servers']:>2}/~{a['mcp_est_tokens']:<6}"
        lines.append(
            f"{name:<12} {a['rules_tokens']:>6} {a['machine_tokens']:>5} {a['session_start_tokens']:>6} "
            f"{a['skills_count']:>2}/{a['skills_meta_tokens']:<5} {a['agents_count']:>2}/{a['agents_meta_tokens']:<5} "
            f"{mcp_col:<10} {a['static_tokens']:>7} {a['total_est_tokens']:>7}{flag}"
        )
    if report.get("bench_ms"):
        lines.append("")
        lines.append("Hook latency (median of 3 runs):")
        for k, v in report["bench_ms"].items():
            lines.append(f"  {k:<26} {v:>6.1f} ms")
    if report.get("warnings"):
        lines.append("")
        for w in report["warnings"]:
            lines.append(f"[WARN] {w}")
    return "\n".join(lines)
