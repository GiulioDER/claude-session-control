"""Run every ```verify block of every verify/<id>.md file, from the repository root.

Run: python scripts/verify_walk.py [id ...]          (exit 1 when a block fails)
     python scripts/verify_walk.py --report FILE     (also write a Markdown report of failures)

Each block runs in `bash -eo pipefail`, so a failing command or pipe fails the block. Steps that
need the desktop app are prose in the verify file, not ```verify blocks, and are not run here.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path
from textwrap import indent

ROOT = Path(__file__).resolve().parent.parent
BLOCK = re.compile(r"^```verify\s*\n(.*?)^```\s*$", re.MULTILINE | re.DOTALL)
TIMEOUT_S = 600
TAIL_LINES = 40


def walk(root: Path, only: list[str]) -> list[tuple[str, str, str]]:
    """(verify file, block, output) for each block that failed."""
    # A bare "bash" would go through CreateProcess on Windows, which searches System32 (the WSL
    # launcher) before PATH; shutil.which follows PATH order and finds Git Bash.
    bash = shutil.which("bash") or "bash"
    failures = []
    for path in sorted((root / "verify").glob("*.md")):
        if only and path.stem not in only:
            continue
        for block in BLOCK.findall(path.read_text(encoding="utf-8")):
            run = subprocess.run(
                [bash, "-eo", "pipefail", "-c", block], cwd=root,
                capture_output=True, text=True, timeout=TIMEOUT_S,
            )
            status = "ok" if run.returncode == 0 else f"FAILED ({run.returncode})"
            print(f"{path.relative_to(root).as_posix()}: {status}")
            if run.returncode != 0:
                out = (run.stdout + run.stderr)[-3000:]
                print(f"  block:\n{indent(block, '    ')}  last {TAIL_LINES} lines of output:")
                print(indent("\n".join(out.splitlines()[-TAIL_LINES:]), "    "))
                failures.append((path.relative_to(root).as_posix(), block, out))
    return failures


def main(argv: list[str]) -> int:
    report = None
    if "--report" in argv:
        at = argv.index("--report")
        report = Path(argv[at + 1])
        argv = argv[:at] + argv[at + 2:]
    failures = walk(ROOT, argv)
    if report is not None:
        parts = [f"## {name}\n\n```\n{block}```\n\nOutput (last 3000 characters):\n\n```\n{out}\n```\n"
                 for name, block, out in failures]
        report.write_text("\n".join(parts), encoding="utf-8")
    print(f"{len(failures)} verify blocks failed.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
