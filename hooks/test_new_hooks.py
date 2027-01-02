#!/usr/bin/env python3
"""Regression tests for commit_guard, agy_guard, verify_stop, drift_notify, dispatch, and memory recall.

Run: python3 -I hooks/test_new_hooks.py
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from _test_guard_hooks import (  # noqa: E402
    test_agy_guard,
    test_commit_guard,
    test_dispatch_and_session_start_targets,
    test_v150_hardening_and_hooks,
)
from _test_guard_hardening import (  # noqa: E402
    test_extended_hooks_coverage,
    test_privacy_and_local_guards,
)
from _test_hooks_wave1 import (  # noqa: E402
    test_commit_linters_and_guard_edges,
    test_drift_notify_and_session_end,
    test_hook_adapter_edges,
    test_memory_recall_and_dispatch_guards,
)
from _test_extended_coverage import test_extended_coverage_wave3  # noqa: E402
from _test_scope_guard import test_scope_lock  # noqa: E402
from _test_lifecycle_hooks import (  # noqa: E402
    test_dispatch_stop,
    test_drift_notify,
    test_memory_recall_and_tracking,
    test_session_start_optional_tools,
    test_subscription_usage_alerts,
    test_verify_stop,
)

if __name__ == "__main__":
    test_commit_guard()
    test_agy_guard()
    test_verify_stop()
    test_drift_notify()
    test_session_start_optional_tools()
    test_dispatch_and_session_start_targets()
    test_memory_recall_and_tracking()
    test_subscription_usage_alerts()
    test_v150_hardening_and_hooks()
    test_privacy_and_local_guards()
    test_scope_lock()
    test_dispatch_stop()
    test_extended_hooks_coverage()
    test_extended_coverage_wave3()
    test_hook_adapter_edges()
    test_commit_linters_and_guard_edges()
    test_drift_notify_and_session_end()
    test_memory_recall_and_dispatch_guards()
    print(
        "PASS: test_new_hooks (commit_guard, agy_guard, verify_stop, drift_notify, "
        "session_start_optional_tools, dispatch_5agent, memory_recall, usage_alerts, v150, privacy, scope_lock, dispatch_stop)"
    )
