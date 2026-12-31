"""Static registry of AgenticContext use-case extension bundles."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class ExtensionSpec:
    id: str
    size_label: str
    est_mb: int
    summary: str
    skills: tuple[str, ...] = ()
    subagents: tuple[str, ...] = ()
    pinned_tools: tuple[str, ...] = ()
    launchers: tuple[str, ...] = ()
    optional_clis: tuple[str, ...] = ()
    agy_disabled_plugins: tuple[str, ...] = ()
    mcp_servers: dict = field(default_factory=dict)
    opt_in_mcps: tuple[str, ...] = ()
    cli_commands: tuple[str, ...] = ()
    caches: tuple[str, ...] = ()
    sidecar: str | None = None
    has_venv: bool = False
    license: str = "Apache-2.0"


EXTENSIONS: tuple[ExtensionSpec, ...] = (
    ExtensionSpec(
        id="repos",
        size_label="~1 MB",
        est_mb=1,
        summary="GitHub search, health, tree/read",
        skills=("find-repo", "check-repo"),
        cli_commands=("repo", "harden-repo"),
        caches=("github.db",),
        license="Apache-2.0 / MIT (AppForge)",
    ),
    ExtensionSpec(
        id="skills-hub",
        size_label="~5 MB",
        est_mb=5,
        summary="Search, lint & install skills/plugins",
        subagents=("skill-plugin-packager.md",),
        optional_clis=("skillspector",),
        cli_commands=("skills",),
        caches=("skills.db",),
        license="Apache-2.0 / MIT (AppForge)",
    ),
    ExtensionSpec(
        id="web-browser",
        size_label="~35 MB",
        est_mb=35,
        summary="Web search, page text, browser & UI",
        skills=("frontend-design", "localhost-web-ui"),
        subagents=("web-researcher.md", "web-ui-verifier.md"),
        launchers=("web-research",),
        optional_clis=("agent-browser", "hurl"),
        opt_in_mcps=("chrome-devtools",),
        has_venv=True,
        license="Apache-2.0",
    ),
    ExtensionSpec(
        id="stealth-browser",
        size_label="~320 MB",
        est_mb=320,
        summary="Anti-bot Camoufox Firefox browser",
        cli_commands=("browser",),
        sidecar="stealth-browser",
        license="MIT (camofox-browser)",
    ),
    ExtensionSpec(
        id="ml-repo-search",
        size_label="~0.2-2.6GB",
        est_mb=1200,
        summary="Local ONNX/GGUF semantic repo search",
        cli_commands=("repo ml-search", "repo setup-models"),
        sidecar="ml-repo-search",
        license="MIT (RepoRadar)",
    ),
    ExtensionSpec(
        id="mcp-bridge",
        size_label="~0 MB",
        est_mb=0,
        summary="Stdio MCP server + VS Code mcp.json",
        cli_commands=("mcp",),
        opt_in_mcps=("agentic-mcp",),
        license="Apache-2.0",
    ),
    ExtensionSpec(
        id="agensi",
        size_label="~0 MB",
        est_mb=0,
        summary="Agensi skills marketplace MCP (HTTP)",
        mcp_servers={"agensi": {"type": "http", "url": "https://mcp.agensi.io/mcp/auth"}},
        license="Remote HTTP MCP",
    ),
    ExtensionSpec(
        id="cross-os-ci",
        size_label="~10 MB",
        est_mb=10,
        summary="Cross-OS CLIs, PS audits & 3-OS CI",
        skills=("cross-os-cli-kit", "ci-cd-workflows"),
        subagents=("cross-os-auditor.md",),
        optional_clis=("actionlint",),
        license="Apache-2.0",
    ),
    ExtensionSpec(
        id="code-analysis",
        size_label="~45 MB",
        est_mb=45,
        summary="Code graph, ast-grep, profiler & EGM",
        pinned_tools=("codebase-memory-mcp",),
        optional_clis=("fast-anything", "sg", "mcp2cli"),
        agy_disabled_plugins=("cbm", "fast-anything", "egm"),
        license="MIT / Apache-2.0",
    ),
    ExtensionSpec(
        id="data-and-llms",
        size_label="~15 MB",
        est_mb=15,
        summary="SQLite sync-safe, CLI LLMs & evals",
        skills=("sqlite-sync-safe", "subscription-cli-llm"),
        subagents=("state-and-sync-auditor.md", "eval-regression-analyst.md"),
        optional_clis=("sqlite-utils",),
        license="Apache-2.0",
    ),
    ExtensionSpec(
        id="writing-prose",
        size_label="~0 MB",
        est_mb=0,
        summary="EN/PL AI-text detector & humanizer",
        subagents=("ai-detector.md", "text-humanizer.md"),
        launchers=("ai-text-detect",),
        license="Apache-2.0",
    ),
)

EXT_BY_ID: dict[str, ExtensionSpec] = {spec.id: spec for spec in EXTENSIONS}


def validate_extension_ids(raw_ids: list[str] | tuple[str, ...]) -> list[str]:
    """Validates and deduplicates extension IDs while preserving order."""
    out: list[str] = []
    unknown: list[str] = []
    for raw in raw_ids:
        eid = raw.strip()
        if not eid:
            continue
        if eid not in EXT_BY_ID:
            unknown.append(eid)
        elif eid not in out:
            out.append(eid)
    if unknown:
        valid = ", ".join(s.id for s in EXTENSIONS)
        raise ValueError(f"unknown extension(s): {', '.join(unknown)} (valid: {valid})")
    return out


def format_extension_line(spec: ExtensionSpec, index: int, *, checked: bool = False, cursor: bool = False) -> str:
    """Formats one extension as a single <=78-column terminal row."""
    prefix = "> " if cursor else "  "
    box = "[x]" if checked else "[ ]"
    return f"{prefix}{box} {index:>2}. {spec.id:<15} ({spec.size_label:<10}) {spec.summary}"


def format_extension_table(installed: set[str] | frozenset[str]) -> str:
    """Formats all extensions with installed / not installed status on one line per extension."""
    lines = [f"{'ID':<16} {'Status':<14} {'Size':<11} Summary"]
    for spec in EXTENSIONS:
        status = "installed" if spec.id in installed else "not installed"
        lines.append(f"{spec.id:<16} {status:<14} {spec.size_label:<11} {spec.summary}")
    return "\n".join(lines)
