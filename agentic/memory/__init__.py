"""Shared AppForge/hippo Markdown memory store package (lazy-loaded submodules)."""
from __future__ import annotations

import importlib

_LAZY_MAP: dict[str, tuple[str, str]] = {
    "audit_store": ("agentic.memory.audit", "audit_store"),
    "format_audit": ("agentic.memory.audit", "format_audit"),
    "backup321_config_dir": ("agentic.memory.paths", "backup321_config_dir"),
    "ensure_project": ("agentic.memory.paths", "ensure_project"),
    "invalidate_db": ("agentic.memory.paths", "invalidate_db"),
    "iter_roots": ("agentic.memory.paths", "iter_roots"),
    "normalise_remote": ("agentic.memory.paths", "normalise_remote"),
    "now_iso": ("agentic.memory.paths", "now_iso"),
    "project_from_dir": ("agentic.memory.paths", "project_from_dir"),
    "project_name": ("agentic.memory.paths", "project_name"),
    "resolve_default_memory_dir": ("agentic.memory.paths", "resolve_default_memory_dir"),
    "resolve_project": ("agentic.memory.paths", "resolve_project"),
    "resolve_store": ("agentic.memory.paths", "resolve_store"),
    "validate_project_key": ("agentic.memory.paths", "validate_project_key"),
    "with_memory_lock": ("agentic.memory.lock", "with_memory_lock"),
    "flush_recall_hits": ("agentic.memory.recall", "flush_recall_hits"),
    "format_recall_block": ("agentic.memory.recall", "format_recall_block"),
    "jit_recall": ("agentic.memory.recall", "jit_recall"),
    "matching_project_keys": ("agentic.memory.recall", "matching_project_keys"),
    "record_recall_hits": ("agentic.memory.recall", "record_recall_hits"),
    "bm25_rank": ("agentic.memory.scoring", "bm25_rank"),
    "calculate_strength": ("agentic.memory.scoring", "calculate_strength"),
    "parse_iso": ("agentic.memory.scoring", "parse_iso"),
    "text_overlap": ("agentic.memory.scoring", "text_overlap"),
    "tokenize": ("agentic.memory.scoring", "tokenize"),
    "DEFAULT_GLOBAL_KINDS": ("agentic.memory.store", "DEFAULT_GLOBAL_KINDS"),
    "DEFAULT_MAX_ENTRIES": ("agentic.memory.store", "DEFAULT_MAX_ENTRIES"),
    "DEFAULT_MAX_MB": ("agentic.memory.store", "DEFAULT_MAX_MB"),
    "KINDS": ("agentic.memory.store", "KINDS"),
    "archive_entry": ("agentic.memory.store", "archive_entry"),
    "check_secrets": ("agentic.memory.store", "check_secrets"),
    "clean_title": ("agentic.memory.store", "clean_title"),
    "compute_stats": ("agentic.memory.store", "compute_stats"),
    "consolidate_store": ("agentic.memory.store", "consolidate_store"),
    "default_meta": ("agentic.memory.store", "default_meta"),
    "enforce_limits": ("agentic.memory.store", "enforce_limits"),
    "feedback_entry": ("agentic.memory.store", "feedback_entry"),
    "forget_entry": ("agentic.memory.store", "forget_entry"),
    "load_entries": ("agentic.memory.store", "load_entries"),
    "locate_id": ("agentic.memory.store", "locate_id"),
    "public_item": ("agentic.memory.store", "public_item"),
    "strengthen_entry": ("agentic.memory.store", "strengthen_entry"),
    "update_entry": ("agentic.memory.store", "update_entry"),
    "write_entry": ("agentic.memory.store", "write_entry"),
    "write_format_md": ("agentic.memory.store", "write_format_md"),
    "write_index": ("agentic.memory.store", "write_index"),
    "merge_archive_conflict": ("agentic.memory.sync", "merge_archive_conflict"),
    "merge_conflict_memory": ("agentic.memory.sync", "merge_conflict_memory"),
    "merge_project_conflict": ("agentic.memory.sync", "merge_project_conflict"),
    "merge_stats_file": ("agentic.memory.sync", "merge_stats_file"),
    "quarantine_conflict": ("agentic.memory.sync", "quarantine_conflict"),
    "sync_store": ("agentic.memory.sync", "sync_store"),
}

__all__ = sorted(_LAZY_MAP)


def __getattr__(name: str) -> object:
    spec = _LAZY_MAP.get(name)
    if spec is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod_name, attr_name = spec
    val = getattr(importlib.import_module(mod_name), attr_name)
    globals()[name] = val
    return val
