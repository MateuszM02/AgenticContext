"""Reusable cross-OS test helpers (Windows .cmd fake CLIs, LF git repos, FakeWinPath)."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path, PureWindowsPath

DEFAULT_TEST_EMAIL = "96058912+MateuszM02@users.noreply.github.com"


def make_fake_cli(bin_dir: Path, name: str, py_body: str) -> Path:
    """Writes an executable POSIX Python script or Windows `.py` + `.cmd` shim in `bin_dir`."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        py_file = bin_dir / f"{name}.py"
        py_file.write_text(py_body, encoding="utf-8")
        cmd_file = bin_dir / f"{name}.cmd"
        with cmd_file.open("w", encoding="utf-8", newline="") as fh:
            fh.write(f'@echo off\r\n"{sys.executable}" "{py_file}" %*\r\n')
        return cmd_file
    exe = bin_dir / name
    exe.write_text("#!/usr/bin/env python3\n" + py_body, encoding="utf-8")
    exe.chmod(0o755)
    return exe


def init_test_git(path: Path, email: str = DEFAULT_TEST_EMAIL, name: str = "Test") -> Path:
    """Initializes a git repo with `core.autocrlf=false` so LF/CRLF test fixtures stay exact."""
    path.mkdir(parents=True, exist_ok=True)
    for args in (
        ("init", "-q"),
        ("config", "user.email", email),
        ("config", "user.name", name),
        ("config", "core.autocrlf", "false"),
    ):
        subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True)
    return path


def init_test_bare_git(path: Path, branch: str = "main") -> Path:
    """Initializes a bare git repo with explicit HEAD branch ref (avoids master/main push mismatch)."""
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "--bare", "-q", str(path)], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(path), "symbolic-ref", "HEAD", f"refs/heads/{branch}"],
        check=True,
        capture_output=True,
    )
    return path


class FakeWinPath:
    """PureWindowsPath-backed test double for mocking `os.name == 'nt'` on POSIX hosts."""

    def __init__(self, p: object, existing: set[str] | None = None) -> None:
        self._p = PureWindowsPath(str(p))
        self._existing = {s.replace("\\", "/").lower() for s in existing} if existing is not None else None

    @property
    def parent(self) -> "FakeWinPath":
        return FakeWinPath(self._p.parent, self._existing)

    def resolve(self) -> "FakeWinPath":
        return self

    def __truediv__(self, other: object) -> "FakeWinPath":
        parts = list(self._p.parts)
        for seg in str(other).replace("\\", "/").split("/"):
            if seg == "..":
                if len(parts) > 1:
                    parts.pop()
            elif seg and seg != ".":
                parts.append(seg)
        return FakeWinPath(PureWindowsPath(*parts), self._existing)

    def is_file(self) -> bool:
        if self._existing is None:
            return False
        return str(self._p).replace("\\", "/").lower() in self._existing

    def __str__(self) -> str:
        return str(self._p)
