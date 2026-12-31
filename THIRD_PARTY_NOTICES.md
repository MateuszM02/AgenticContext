# Third-Party Notices

AgenticContext itself is licensed under the [Apache License, Version 2.0](LICENSE.md).
The following components, formats, or pinned on-demand sidecars incorporate or adapt MIT-licensed upstream work:

## AppForge (`MateuszM02/AppForge`)
- License: MIT
- Copyright: MateuszM02
- Used for: memory store hardening (`FORMAT.md`, lock/remote normalization, archive stats), shared GitHub ETag SQLite client (`agentic/github_client.py`), remote repo inspection (`agentic/repo_inspect.py`), skills/plugins FTS5 catalog and risk-gated installer (`agentic/skills_catalog/`), VS Code `mcp.json` JSONC backup/cleanup logic (`agentic/tools_mgr.py`), and `skills-hub` / `repos` / `stealth-browser` / `ml-repo-search` integration designs.

## hippo-memory format
- License: MIT
- Used for: Markdown frontmatter memory schema, `INDEX.md` layout, and exponential decay + retrieval boost scoring compatibility.

## camofox-browser (`jo-inc/camofox-browser`)
- License: MIT
- Used via: on-demand `stealth-browser` sidecar (`extensions/stealth-browser/upstream.json`), downloaded only when the user installs `stealth-browser`.

## RepoRadar (`Panther114/RepoRadar`)
- License: MIT
- Used via: on-demand `ml-repo-search` sidecar (`extensions/ml-repo-search/upstream.json`), downloaded only when the user installs `ml-repo-search`.

## skills-mcp / Anthropic skill catalog conventions
- License: MIT (community index conventions)
- Default synced catalogs: `anthropics/skills` and `anthropics/claude-plugins-official` (subject to their respective repository licenses).
