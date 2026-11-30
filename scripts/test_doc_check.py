"""Tests for the doc check: each breaks a copy of this repository's documents in one way.

Run: python scripts/test_doc_check.py

Invariant: a broken link, a missing path, a record without its banner, an unclassified document,
a stale allowlist entry and any change in the dash count each fail the check, and the
repository as committed passes.

Red proof, recorded 2026-11-30: each line below was a one-line mutation of scripts/doc_check.py,
run with `python -B` (no cached bytecode) and restored after; each failed the tests named.
- 'if path.startswith("..") or not expand(path, files):' made 'if False:': fails test_a_broken_link_fails.
- 'elif not expand(path, files):' made 'elif False:': fails test_a_missing_path_in_backticks_fails.
- 'if re.search(r"\\s", span) or span.startswith(("~", "$", "/", "-", "<",' made 'if re.search(r"\\s", span):': fails test_a_link_up_and_back_resolves, test_a_record_with_its_banner_passes, test_bullets_code_and_hyphenated_words_are_not_dashes, test_paths_outside_the_repository_are_not_checked, test_the_repository_passes.
- 'if not used:' made 'if False:': fails test_an_unused_allowlist_entry_fails.
- 'if not str(entry.get("reason", "")).strip():' made 'if False:': fails test_an_allowlist_entry_without_a_reason_fails.
- 'if kind is None:' made 'if False:': fails test_an_unclassified_document_fails.
- 'and BANNER not in' made 'and False and BANNER not in': fails test_a_record_without_its_banner_fails.
- 'if count > was:' made 'if False:': fails test_a_rise_in_the_dash_count_fails, test_a_spaced_hyphen_counts_as_a_dash.
- 'elif count < was:' made 'elif False:': fails test_a_fall_in_the_dash_count_fails_until_the_baseline_is_lowered.
- 'sum(len(DASH.findall(CODE_SPAN.sub("", line)))' made 'sum(len(DASH.findall(line))': fails test_bullets_code_and_hyphenated_words_are_not_dashes.
- '|(?<=\\S) -{1,2} (?=\\S)' made '': fails test_a_spaced_hyphen_counts_as_a_dash.

Added 2026-12-01, when each problem gained its fix and dash_count became dash_lines (so the line
above that names 'sum(len(DASH.findall' describes code that is gone); same method:
- 'for _ in DASH.findall(CODE_SPAN.sub("", line))' made 'for _ in DASH.findall(line)': fails test_bullets_code_and_hyphenated_words_are_not_dashes.
- "{', '.join(map(str, sorted(set(lines))))}" made '{count}': fails test_a_rise_names_the_lines_to_fix.
- 'broken link to {target}; fix: point' made 'broken link to {target}: point': fails test_a_broken_link_fails, through the helper's "; fix: " assertion.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

import doc_check  # noqa: E402 the path line above makes the sibling module importable
from repo_files import repo_files  # noqa: E402 same reason


class DocCheckTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        for rel in repo_files(doc_check.ROOT):
            dst = self.root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(doc_check.ROOT / rel, dst)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def write(self, rel: str, text: str) -> None:
        (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
        (self.root / rel).write_text(text, encoding="utf-8", newline="\n")

    def append(self, rel: str, text: str) -> None:
        with open(self.root / rel, "a", encoding="utf-8", newline="\n") as f:
            f.write(text)

    def classify(self, pattern: str, kind: str) -> None:
        self.append(doc_check.MAP, f'"{pattern}" = "{kind}"\n')

    def problems(self) -> str:
        problems = doc_check.check(self.root)
        for p in problems:
            self.assertIn("; fix: ", p, "every problem names its fix")
        return "\n".join(problems)

    def test_the_repository_passes(self) -> None:
        self.assertEqual(self.problems(), "")

    def test_a_broken_link_fails(self) -> None:
        self.append("README.md", "\nSee [the guide](docs/GUIDE.md).\n")
        self.assertIn("broken link to docs/GUIDE.md", self.problems())

    def test_a_link_up_and_back_resolves(self) -> None:
        self.append("verify/pause.md", "\nSee [the map](../docs/features.toml).\n")
        self.assertEqual(self.problems(), "")

    def test_a_missing_path_in_backticks_fails(self) -> None:
        self.append("README.md", "\nThe bar lives in `window/bar.py`.\n")
        self.assertIn("`window/bar.py` names no file", self.problems())

    def test_paths_outside_the_repository_are_not_checked(self) -> None:
        self.append("README.md", "\nNotes go to `~/.claude/handoff/x.md`.\n")
        self.assertEqual(self.problems(), "")

    def test_an_unused_allowlist_entry_fails(self) -> None:
        self.append(doc_check.ALLOWLIST, '\n[[allow]]\npath = "gone.json"\nreason = "was named once"\n')
        self.assertIn("gone.json is no longer named by any document", self.problems())

    def test_an_allowlist_entry_without_a_reason_fails(self) -> None:
        self.append(doc_check.ALLOWLIST, '\n[[allow]]\npath = "gone.json"\nreason = ""\n')
        self.append("README.md", "\nAlso `gone.json`.\n")
        self.assertIn("gone.json has no reason", self.problems())

    def test_an_unclassified_document_fails(self) -> None:
        self.write("docs/NOTES.md", "# Notes\n")
        self.assertIn("docs/NOTES.md: not classified", self.problems())

    def test_a_record_without_its_banner_fails(self) -> None:
        self.write("docs/plan.md", "# Plan\n\nBuild the bar.\n")
        self.classify("docs/plan.md", "record")
        self.assertIn("docs/plan.md: a record needs the banner", self.problems())

    def test_a_record_with_its_banner_passes(self) -> None:
        self.write("docs/plan.md", "# Plan\n\nThis is a record, true as of 2026-11-30; the code may have moved on.\n")
        self.classify("docs/plan.md", "record")
        self.assertEqual(self.problems(), "")

    def test_a_rise_in_the_dash_count_fails(self) -> None:
        self.append("README.md", "\nThe bar — small as it is — sits in the title bar.\n")
        self.assertIn("README.md: 2 dashes used as punctuation, more than the baseline 0", self.problems())

    def test_a_rise_names_the_lines_to_fix(self) -> None:
        last = len((self.root / "README.md").read_text(encoding="utf-8").splitlines())
        self.append("README.md", "\nThe bar — small as it is — sits in the title bar.\n")
        self.assertIn(f"fix: on line {last + 2} use a comma", self.problems())

    def test_a_spaced_hyphen_counts_as_a_dash(self) -> None:
        self.append("README.md", "\nThe bar - small as it is - sits there.\n")
        self.assertIn("README.md: 2 dashes", self.problems())

    def test_a_fall_in_the_dash_count_fails_until_the_baseline_is_lowered(self) -> None:
        self.write(doc_check.BASELINE, json.dumps({"README.md": 1}))
        self.assertIn("README.md: 0 dashes used as punctuation, fewer than the baseline 1", self.problems())

    def test_bullets_code_and_hyphenated_words_are_not_dashes(self) -> None:
        self.append("README.md", "\n- a top-level bullet\n\n`a - b` in code\n\n```\nx - y — z\n```\n")
        self.assertEqual(self.problems(), "")


if __name__ == "__main__":
    unittest.main()
