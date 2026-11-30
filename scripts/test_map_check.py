"""Tests for the map check: each breaks a copy of this repository in one way.

Run: python scripts/test_map_check.py

Invariant: every way the map can drift from the code fails the check with its own message, and
the repository as committed passes.

Red proof, recorded 2026-11-30: each line below was a one-line mutation of scripts/map_check.py,
run with `python -B` (no cached bytecode) and restored after; each failed the tests named.
- 'for fid in sorted(found.keys() - features.keys()):' made 'for fid in []:': fails test_a_feature_missing_from_the_map_fails.
- 'for fid in sorted(features.keys() - found.keys()):' made 'for fid in []:': fails test_an_entry_the_code_lacks_fails.
- 'if not ids:' made 'if False:': fails test_a_source_that_yields_nothing_fails.
- 'if fid in found and f["kind"] != found[fid]:' made 'if False:': fails test_a_kind_the_code_disagrees_with_fails.
- 'if rivals:' made 'if False:': fails test_a_whole_file_claim_conflicts_with_an_anchor, test_code_claimed_twice_fails.
- '(k[1] is None or key[1] is None or k[1] == key[1])' made '(k[1] == key[1])': fails test_a_whole_file_claim_conflicts_with_an_anchor.
- 'if not named:' made 'if False:': fails test_a_path_that_does_not_exist_fails.
- 'if anchor is not None and anchor not in' made 'if False and anchor not in': fails test_an_anchor_the_file_lacks_fails.
- 'if len(marked) != 1:' made 'if len(marked) > 1:': fails test_a_kind_without_an_example_fails.
- 'if len(marked) != 1:' made 'if len(marked) < 1:': fails test_a_kind_with_two_examples_fails.
- 'if not page.is_file() or page.read_text(encoding="utf-8") != render(fe' made 'if not page.is_file():': fails test_a_stale_page_fails.
- 'if not re.search(rf"^{re.escape(section)}' made 'if False and not re.search(rf"^{re.escap': fails test_a_verify_file_missing_a_section_fails.
- 'if text is not None and not VERIFY_BLOCK.search(text):' made 'if False:': fails test_an_example_without_a_runnable_block_fails.
- 'if mark and not re.search(r"[a-z]{3,}", reason):' made 'if False:': fails test_an_example_with_a_bare_suppression_fails.
- 'if ESCAPE_NOTE.search(line):' made 'if False:': fails test_an_example_with_an_escape_note_fails.
- 'if not f["tests"]:' made 'if False:': fails test_an_example_without_tests_fails.

Added 2026-12-01, when each problem gained its fix and 'if len(marked) != 1:' became two branches
(so the two lines above that name it describe code that is gone); same method:
- 'f"{PAGE} is stale; fix: run' made 'f"{PAGE} is stale: run': fails test_a_stale_page_fails and every
  other test whose fixture leaves the page stale, through the helper's "; fix: " assertion.
- 'if not marked:' made 'if False:': fails test_a_kind_without_an_example_fails.
- 'elif len(marked) > 1:' made 'elif False:': fails test_a_kind_with_two_examples_fails.
"""

from __future__ import annotations

import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

import map_check  # noqa: E402 the path line above makes the sibling module importable
from repo_files import repo_files  # noqa: E402 same reason


class MapCheckTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        for rel in repo_files(map_check.ROOT):
            dst = self.root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(map_check.ROOT / rel, dst)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def edit(self, rel: str, old: str, new: str) -> None:
        path = self.root / rel
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text, f"the fixture expects {old!r} in {rel}")
        path.write_text(text.replace(old, new, 1), encoding="utf-8", newline="\n")

    def append(self, rel: str, text: str) -> None:
        with open(self.root / rel, "a", encoding="utf-8", newline="\n") as f:
            f.write(text)

    def problems(self) -> str:
        problems = map_check.check(self.root)[0]
        for p in problems:
            self.assertIn("; fix: ", p, "every problem names its fix")
        return "\n".join(problems)

    def test_the_repository_passes(self) -> None:
        self.assertEqual(self.problems(), "")

    def test_a_feature_missing_from_the_map_fails(self) -> None:
        text = (self.root / map_check.MAP).read_text(encoding="utf-8")
        text = re.sub(r"\[features\.status\].*?(?=\n\[)", "", text, flags=re.DOTALL)
        (self.root / map_check.MAP).write_text(text, encoding="utf-8")
        self.assertIn("status: the code has this tool but the map has no entry", self.problems())

    def test_an_entry_the_code_lacks_fails(self) -> None:
        self.edit("types/index.d.ts", "'pause' | 'resume' | 'stop'", "'pause' | 'resume'")
        self.assertIn("stop: the map has this entry but the code has no such feature", self.problems())

    def test_a_source_that_yields_nothing_fails(self) -> None:
        self.edit("types/index.d.ts", "export type Action =", "export type Verb =")
        self.assertIn("no action found", self.problems())

    def test_a_kind_the_code_disagrees_with_fails(self) -> None:
        self.edit(map_check.MAP, 'kind     = "tool"', 'kind     = "command"')
        self.assertIn("status: kind is 'command' but the code makes it a tool", self.problems())

    def test_code_claimed_twice_fails(self) -> None:
        self.edit(map_check.MAP, 'code     = ["hooks/register.tsx#function resumeText"',
                  'code     = ["hooks/register.tsx#function pauseText", "hooks/register.tsx#function resumeText"')
        self.assertIn("hooks/register.tsx#function pauseText is also claimed by", self.problems())

    def test_a_whole_file_claim_conflicts_with_an_anchor(self) -> None:
        self.edit(map_check.MAP, 'code     = ["hooks/register.tsx#on(\'tool.call\'"]',
                  'code     = ["hooks/register.tsx"]')
        self.assertIn("is also claimed by", self.problems())

    def test_a_path_that_does_not_exist_fails(self) -> None:
        self.edit(map_check.MAP, 'tests    = ["window/test_desktop.py"]', 'tests    = ["window/test_nope.py"]')
        self.assertIn("desktop.tests: `window/test_nope.py` names no file", self.problems())

    def test_an_anchor_the_file_lacks_fails(self) -> None:
        self.edit("hooks/register.tsx", "async function doResume(", "async function resumeAll(")
        self.assertIn("`async function doResume` does not appear in hooks/register.tsx", self.problems())

    def test_a_kind_without_an_example_fails(self) -> None:
        self.edit(map_check.MAP, 'exemplar = true\nverify   = "verify/activity.md"', 'verify   = "verify/activity.md"')
        self.assertIn("kind bar-module: 0 entries are marked exemplar", self.problems())

    def test_a_kind_with_two_examples_fails(self) -> None:
        self.edit(map_check.MAP, 'verify   = "verify/desktop.md"', 'exemplar = true\nverify   = "verify/desktop.md"')
        self.assertIn("kind bar-module: 2 entries are marked exemplar", self.problems())

    def test_a_stale_page_fails(self) -> None:
        self.append(map_check.PAGE, "\nAn edit by hand.\n")
        self.assertIn("docs/features.md is stale", self.problems())

    def test_a_verify_file_missing_a_section_fails(self) -> None:
        self.edit("verify/desktop.md", "## Gotchas", "## Notes")
        self.assertIn("desktop: verify/desktop.md has no '## Gotchas' section", self.problems())

    def test_an_example_without_a_runnable_block_fails(self) -> None:
        self.edit("verify/activity.md", "```verify", "```sh")
        self.assertIn("activity: a starting example's verify file needs a runnable ```verify block", self.problems())

    def test_an_example_with_a_bare_suppression_fails(self) -> None:
        self.append("window/activity.py", "\nUNUSED = 1  # noqa\n")
        self.assertIn("window/activity.py:", self.problems())
        self.assertIn("without a code and a reason", self.problems())

    def test_a_suppression_with_its_reason_passes(self) -> None:
        self.append("window/activity.py", "\nUNUSED = 1  # noqa: F841 kept for the test of the map check\n")
        self.assertEqual(self.problems(), "")

    def test_an_example_with_an_escape_note_fails(self) -> None:
        self.append("window/activity.py", "\n# TODO handle macOS later\n")
        self.assertIn("holds an escape note", self.problems())

    def test_an_example_without_tests_fails(self) -> None:
        self.edit(map_check.MAP, 'tests    = ["window/test_activity.py"]', "tests    = []")
        self.assertIn("activity: a starting example needs tests", self.problems())

    def test_unassigned_tests_are_reported(self) -> None:
        (self.root / "window/test_extra.py").write_text("", encoding="utf-8")
        self.assertIn("window/test_extra.py", map_check.check(self.root)[1]["tests_in_no_feature"])


if __name__ == "__main__":
    unittest.main()
