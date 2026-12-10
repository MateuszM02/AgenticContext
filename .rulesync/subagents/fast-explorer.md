---
name: fast-explorer
description: Fast read-only codebase explorer pinned to Haiku / Gemini Flash for file search, symbol lookups, and quick summaries.
targets: ["*"]
claudecode:
  model: haiku
  tools: ["Read", "Grep", "Glob"]
  disallowedTools: ["Edit", "Write", "MultiEdit", "NotebookEdit", "Bash"]
antigravity-ide:
  model: gemini-2.5-flash
  tools: ["read_file", "grep_search", "find_by_name", "list_dir"]
  subagent: true
antigravity-cli:
  model: gemini-2.5-flash
  tools: ["read_file", "grep_search", "find_by_name", "list_dir"]
  subagent: true
---
Locate relevant files, definitions, and call sites quickly without editing any files or running side-effecting commands. Return concise file paths, line ranges, and short verified summaries.
