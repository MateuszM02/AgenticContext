"""Skill and plugin catalog, FTS5 search, security lint, and safe cross-agent installer (skills-hub extension)."""
from __future__ import annotations

from agentic.skills_catalog.catalog import SkillCatalog
from agentic.skills_catalog.installer import CLIENTS, install_skill_item, resolve_skill_dir
from agentic.skills_catalog.lint import lint_skill_path, lint_skill_text
from agentic.skills_catalog.sync import (
    DEFAULT_SOURCES,
    index_tree_by_dir,
    load_sources_config,
    save_sources_config,
    sync_source,
)

__all__ = [
    "CLIENTS",
    "DEFAULT_SOURCES",
    "SkillCatalog",
    "index_tree_by_dir",
    "install_skill_item",
    "lint_skill_path",
    "lint_skill_text",
    "load_sources_config",
    "resolve_skill_dir",
    "save_sources_config",
    "sync_source",
]
