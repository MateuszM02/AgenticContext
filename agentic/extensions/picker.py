"""Interactive 1-line-per-extension multi-select TUI and 3-choice confirmation gate."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Callable

from agentic.common import read_json, write_json
from agentic.extensions.registry import EXTENSIONS, EXT_BY_ID, format_extension_line


def settings_path(home: Path | None = None) -> Path:
    """Returns persistent user settings path (honors AGENTIC_SETTINGS_FILE override)."""
    override = os.environ.get("AGENTIC_SETTINGS_FILE", "").strip()
    if override:
        return Path(override).expanduser()
    base_home = (home or Path.home()).resolve()
    xdg = os.environ.get("XDG_CONFIG_HOME", "").strip()
    cfg_root = Path(xdg).expanduser() if (xdg and home is None) else (base_home / ".config")
    return cfg_root / "agentic-context" / "settings.json"


def load_user_settings(home: Path | None = None) -> dict:
    """Loads user settings dict safely, returning {} when absent, unreadable, or invalid."""
    p = settings_path(home)
    try:
        if not p.is_file():
            return {}
        return read_json(p)
    except (SystemExit, OSError):
        return {}


def save_user_settings(updates: dict, home: Path | None = None) -> Path:
    """Merges and atomically writes user settings JSON, backing up corrupt files before replacing."""
    import datetime

    p = settings_path(home)
    cur: dict = {}
    if p.is_file():
        try:
            if p.stat().st_size > 0:
                cur = read_json(p)
        except (SystemExit, OSError, ValueError):
            stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            backup = p.with_name(f"{p.name}.corrupt.{stamp}")
            try:
                p.replace(backup)
            except OSError:
                pass
            cur = {}
    cur.update(updates)
    write_json(p, cur)
    return p


def confirm_extension_changes(
    to_install: list[str],
    to_remove: list[str],
    *,
    home: Path | None = None,
    auto_yes: bool = False,
    force_ask: bool = False,
    input_fn: Callable[[str], str] = input,
    emit: Callable[[str], None] = print,
) -> str:
    """Confirms extension additions/removals with [y] Yes / [a] Always / [n] No.

    Returns 'yes', 'always', or 'no'.
    """
    if not to_install and not to_remove:
        return "yes"
    if auto_yes and not force_ask:
        return "yes"
    if not force_ask and bool(load_user_settings(home).get("skip_extension_confirm")):
        return "yes"

    if to_install:
        est_mb = sum(EXT_BY_ID[eid].est_mb for eid in to_install if eid in EXT_BY_ID)
        emit(f"{len(to_install)} extension(s) will be installed (~{est_mb} MB): {', '.join(to_install)}")
    if to_remove:
        emit(f"{len(to_remove)} extension(s) will be removed: {', '.join(to_remove)}")

    while True:
        try:
            raw = input_fn("Approve? [y] Yes  [a] Yes and don't ask again  [n] No: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            return "no"
        if raw in ("y", "yes"):
            return "yes"
        if raw in ("a", "always"):
            save_user_settings({"skip_extension_confirm": True}, home=home)
            return "always"
        if raw in ("n", "no", ""):
            return "no"
        emit("Please enter y, a, or n.")


def _parse_number_selection(raw: str, current: set[str]) -> set[str] | None:
    text = raw.strip().lower()
    if text in ("q", "quit", "cancel"):
        return None
    if not text:
        return set(current)
    if text == "none":
        return set()
    if text == "all":
        return {s.id for s in EXTENSIONS}
    tokens = text.replace(",", " ").split()
    toggled = set(current)
    for tok in tokens:
        if tok.isdigit():
            idx = int(tok) - 1
            if 0 <= idx < len(EXTENSIONS):
                eid = EXTENSIONS[idx].id
                if eid in toggled:
                    toggled.remove(eid)
                else:
                    toggled.add(eid)
        elif tok in EXT_BY_ID:
            if tok in toggled:
                toggled.remove(tok)
            else:
                toggled.add(tok)
        else:
            raise ValueError(f"unknown extension selection token: {tok!r}")
    return toggled


def _enable_win_vt() -> None:
    if os.name != "nt":
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = ctypes.c_uint32()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
    except Exception:
        pass


def _read_key() -> str:
    if os.name == "nt":
        import msvcrt

        ch = msvcrt.getwch()  # type: ignore[attr-defined]
        if ch in ("\x00", "\xe0"):
            nxt = msvcrt.getwch()  # type: ignore[attr-defined]
            return {"H": "up", "P": "down"}.get(nxt, "")
        return {"\r": "enter", "\n": "enter", " ": "space", "\x1b": "esc", "\x03": "esc"}.get(ch, ch.lower())
    import select
    import termios
    import tty

    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        ch = sys.stdin.read(1)
        if ch == "\x1b":
            if not select.select([fd], [], [], 0.05)[0]:
                return "esc"
            nxt = sys.stdin.read(1)
            if nxt in ("[", "O") and select.select([fd], [], [], 0.05)[0]:
                code = sys.stdin.read(1)
                return {"A": "up", "B": "down"}.get(code, "esc")
            return "esc"
        return {"\r": "enter", "\n": "enter", " ": "space", "\x03": "esc"}.get(ch, ch.lower())
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


def _render_tui(header: str, selected: set[str], cursor: int, *, first_draw: bool) -> None:
    if first_draw:
        _enable_win_vt()
    lines = [
        header,
        "Controls: Up/Down move | Space toggle | a all/none | Enter confirm | q cancel",
        *(format_extension_line(s, i, checked=(s.id in selected), cursor=(i - 1 == cursor)) for i, s in enumerate(EXTENSIONS, 1)),
    ]
    if not first_draw:
        sys.stdout.write(f"\x1b[{len(lines)}A\x1b[J")
    sys.stdout.write("\n".join(lines) + "\n")
    sys.stdout.flush()


def _run_raw_tui(header: str, selected: set[str]) -> set[str] | None:
    cursor = 0
    picked = set(selected)
    first_draw = True
    while True:
        _render_tui(header, picked, cursor, first_draw=first_draw)
        first_draw = False
        key = _read_key()
        if key in ("up", "k"):
            cursor = (cursor - 1) % len(EXTENSIONS)
        elif key in ("down", "j"):
            cursor = (cursor + 1) % len(EXTENSIONS)
        elif key == "space":
            eid = EXTENSIONS[cursor].id
            if eid in picked:
                picked.remove(eid)
            else:
                picked.add(eid)
        elif key == "a":
            if len(picked) == len(EXTENSIONS):
                picked.clear()
            else:
                picked = {s.id for s in EXTENSIONS}
        elif key == "enter":
            return picked
        elif key in ("q", "esc"):
            return None


def _run_fallback_prompt(header: str, selected: set[str], input_fn: Callable[[str], str], emit: Callable[[str], None]) -> set[str] | None:
    while True:
        emit(header)
        for i, spec in enumerate(EXTENSIONS, 1):
            emit(format_extension_line(spec, i, checked=(spec.id in selected)))
        emit("Enter numbers/IDs to toggle (e.g. '1 3'), 'all', 'none', Enter to confirm, or 'q' to cancel:")
        try:
            raw = input_fn("> ")
        except (EOFError, KeyboardInterrupt):
            return None
        try:
            return _parse_number_selection(raw, selected)
        except ValueError as exc:
            emit(str(exc))


def select_extensions_interactive(
    installed: set[str],
    *,
    first_install: bool,
    home: Path | None = None,
    force_ask: bool = False,
    input_fn: Callable[[str], str] | None = None,
    emit: Callable[[str], None] = print,
) -> set[str] | None:
    """Runs multi-select picker + 3-choice confirmation; returning 'n' loops back to adjust picks."""
    header = (
        "Optional extensions — selecting an item will download & install it (all OFF by default):"
        if first_install
        else "Manage extensions — checking downloads/installs, unchecking removes:"
    )
    selected = set() if first_install else set(installed)
    use_tui = input_fn is None and sys.stdin.isatty() and sys.stdout.isatty() and os.environ.get("TERM") != "dumb"
    eff_input = input_fn or input

    while True:
        picked = _run_raw_tui(header, selected) if use_tui else _run_fallback_prompt(header, selected, eff_input, emit)
        if picked is None:
            return None
        selected = picked
        to_install = [s.id for s in EXTENSIONS if s.id in selected and s.id not in installed]
        to_remove = [s.id for s in EXTENSIONS if s.id not in selected and s.id in installed]
        if not to_install and not to_remove:
            return set(selected)
        decision = confirm_extension_changes(
            to_install,
            to_remove,
            home=home,
            force_ask=force_ask,
            input_fn=eff_input,
            emit=emit,
        )
        if decision in ("yes", "always"):
            return set(selected)
        emit("Returning to extension selection.")
