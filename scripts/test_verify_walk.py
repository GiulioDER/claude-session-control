"""Tests for the verify walk.

Run: python scripts/test_verify_walk.py

Invariant: a ```verify block whose command or pipe fails is reported as a failure, a passing one
is not, a failure prints its command and its last output lines, and blocks of other languages
never run.

Red proof, recorded 2026-11-30: each line below was a one-line mutation of scripts/verify_walk.py,
run with `python -B` (no cached bytecode) and restored after; each failed the tests named.
- '[bash, "-eo", "pipefail", "-c", block]' made '[bash, "-e", "-c", block]': fails test_a_failing_pipe_fails_the_block.
- '[bash, "-eo", "pipefail", "-c", block]' made '[bash, "-o", "pipefail", "-c", block]': fails test_a_failing_first_command_fails_the_block.
- 'BLOCK = re.compile(r"^```verify\\s*\\n' made 'BLOCK = re.compile(r"^```\\w*\\s*\\n': fails test_other_blocks_never_run.
- the two `print` lines after a failure removed: fails test_a_failure_prints_its_command_and_output
  ("'echo the cause >&2; false' not found in 'verify/a.md: FAILED (1)'").
- 'if run.returncode != 0:' made 'if False:': fails test_a_failing_block_is_reported, test_a_failing_first_command_fails_the_block, test_a_failing_pipe_fails_the_block.
"""

from __future__ import annotations

import io
import sys
import tempfile
from contextlib import redirect_stdout
import unittest
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

import verify_walk  # noqa: E402 the path line above makes the sibling module importable


class WalkTest(unittest.TestCase):
    def walk(self, files: dict[str, str]) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "verify").mkdir()
            for name, text in files.items():
                (root / "verify" / name).write_text(text, encoding="utf-8", newline="\n")
            return [name for name, _, _ in verify_walk.walk(root, [])]

    def test_a_failing_block_is_reported(self) -> None:
        self.assertEqual(self.walk({"a.md": "```verify\ntrue\n```\n", "b.md": "```verify\nfalse\n```\n"}),
                         ["verify/b.md"])

    def test_a_failing_pipe_fails_the_block(self) -> None:
        self.assertEqual(self.walk({"a.md": "```verify\nfalse | cat\n```\n"}), ["verify/a.md"])

    def test_a_failing_first_command_fails_the_block(self) -> None:
        self.assertEqual(self.walk({"a.md": "```verify\nfalse; true\n```\n"}), ["verify/a.md"])

    def test_a_failure_prints_its_command_and_output(self) -> None:
        out = io.StringIO()
        with redirect_stdout(out):
            self.walk({"a.md": "```verify\necho the cause >&2; false\n```\n"})
        self.assertIn("echo the cause >&2; false", out.getvalue())
        self.assertIn("    the cause", out.getvalue())

    def test_other_blocks_never_run(self) -> None:
        self.assertEqual(self.walk({"a.md": "```sh\nfalse\n```\n\n```\nfalse\n```\n"}), [])


if __name__ == "__main__":
    unittest.main()
