"""Shared helpers for the repository checks: the file list and path patterns."""

from __future__ import annotations

import subprocess
from fnmatch import fnmatchcase
from pathlib import Path

SKIPPED_DIRS = {".git", "__pycache__", "node_modules", ".claude"}


def repo_files(root: Path) -> list[str]:
    """Files of the repository at root (tracked, or new and not ignored), as posix paths relative to it.

    A folder that is not the top of a git work tree (the test fixtures) is walked instead.
    """
    try:
        top = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--show-toplevel"],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        top = ""
    if top and Path(top).resolve() == root.resolve():
        out = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"], capture_output=True, check=True,
        ).stdout.decode("utf-8")
        return sorted(p for p in out.split("\0") if p and (root / p).exists())
    files = []
    for path in root.rglob("*"):
        rel = path.relative_to(root)
        if path.is_file() and not SKIPPED_DIRS.intersection(rel.parts):
            files.append(rel.as_posix())
    return sorted(files)


def matches(pattern: str, path: str) -> bool:
    """True when path matches pattern segment by segment; `*` never crosses a `/`."""
    want = pattern.strip("/").split("/")
    have = path.split("/")
    return len(want) == len(have) and all(fnmatchcase(h, w) for h, w in zip(have, want))


def expand(pattern: str, files: list[str]) -> list[str]:
    """The files a pattern names: itself, the files under it when it is a folder, or its glob."""
    pattern = pattern.strip("/")
    if pattern in files:
        return [pattern]
    under = [f for f in files if f.startswith(pattern + "/")]
    if under:
        return under
    return [f for f in files if matches(pattern, f)]
