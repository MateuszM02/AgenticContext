"""Use-case extension registry, interactive TUI picker, confirmation gate, and lifecycle manager."""
from __future__ import annotations

from agentic.extensions.manager import (
    deploy_extension_customizations,
    get_installed_extensions,
    install_extensions,
    remove_extension_customizations,
    remove_extensions,
    set_installed_extensions,
    sync_installed_extensions,
)
from agentic.extensions.picker import (
    confirm_extension_changes,
    load_user_settings,
    save_user_settings,
    select_extensions_interactive,
    settings_path,
)
from agentic.extensions.registry import (
    EXTENSIONS,
    EXT_BY_ID,
    ExtensionSpec,
    format_extension_line,
    format_extension_table,
    validate_extension_ids,
)

__all__ = [
    "EXTENSIONS",
    "EXT_BY_ID",
    "ExtensionSpec",
    "confirm_extension_changes",
    "deploy_extension_customizations",
    "format_extension_line",
    "format_extension_table",
    "get_installed_extensions",
    "install_extensions",
    "load_user_settings",
    "remove_extension_customizations",
    "remove_extensions",
    "save_user_settings",
    "select_extensions_interactive",
    "set_installed_extensions",
    "settings_path",
    "sync_installed_extensions",
    "validate_extension_ids",
]
