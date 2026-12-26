#!/usr/bin/env python3
"""Unit and edge-case test suite for the modularized agentic package and CLI entrypoints.

Run: python3 -I scripts/test_modular.py
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from _test_modular_cli import (  # noqa: E402
    test_agentic_cli_and_completions,
    test_cli_regressions,
    test_installer_helpers_and_keep_tools,
    test_plugin_negative_validation_and_no_mcp,
)
from _test_modular_core import (  # noqa: E402
    test_architecture_and_frozen_tests,
    test_common_utils,
    test_guard_wrappers_self_protect_and_fail_closed,
    test_memory_edge_cases,
    test_security_patterns,
    test_yaml_frontmatter,
)

results: list[tuple[str, bool, str]] = []


def check(name: str, fn) -> None:
    try:
        fn()
        results.append((name, True, ""))
        print(f"PASS {name}")
    except Exception as e:
        results.append((name, False, str(e)))
        print(f"FAIL {name}: {e}")


TESTS = [
    ("M1 architecture_and_frozen_tests", test_architecture_and_frozen_tests),
    ("M2 common_utils", test_common_utils),
    ("M3 yaml_frontmatter", test_yaml_frontmatter),
    ("M4 security_patterns", test_security_patterns),
    ("M5 guard_wrappers_self_protect_and_fail_closed", test_guard_wrappers_self_protect_and_fail_closed),
    ("M6 memory_edge_cases", test_memory_edge_cases),
    ("M7 plugin_negative_validation_and_no_mcp", test_plugin_negative_validation_and_no_mcp),
    ("M8 installer_helpers_and_keep_tools", test_installer_helpers_and_keep_tools),
    ("M9 cli_regressions", test_cli_regressions),
    ("M10 agentic_cli_and_completions", test_agentic_cli_and_completions),
]

if __name__ == "__main__":
    for name, fn in TESTS:
        check(name, fn)
    passed = sum(1 for _, ok, _ in results if ok)
    print(f"\n{passed}/{len(results)} passed")
    sys.exit(0 if passed == len(results) else 1)
