"""Tests for scripts/check and scripts/new, on the fixture repository (scripts/fixture.py).

Run: python scripts/test_commands.py

Invariant: scripts/check fails on any map, doc or changed verify failure, each with its fix, and
walks only the verify files that changed; scripts/new prints the kind's starting example and
recipe, and writes stubs that scripts/check refuses until every placeholder is filled.

Red proof, recorded 2026-12-01: each line below was a one-line mutation, run with `python -B` and
restored after; each failed (FAIL, not ERROR) the tests named.
- scripts/check 'if "scripts/verify_walk.py" in changed:' made 'if False:': fails test_only_changed_verify_files_are_walked.
- scripts/check 'ids = sorted(Path(f).stem for f in changed if ...)' made 'ids = []': fails test_a_changed_verify_block_that_fails_fails_the_check, test_only_changed_verify_files_are_walked.
- scripts/check 'for name, _, _ in verify_walk.walk(root, ids)]' made 'for name, _, _ in []]': fails test_a_changed_verify_block_that_fails_fails_the_check.
- scripts/check 'if found:' (before the walk) made 'if False:': fails test_the_walk_waits_for_the_map_and_doc_checks.
- scripts/check 'if ids is None:' made 'if False:': fails test_an_unchanged_failing_verify_block_is_not_walked, test_a_stub_is_refused_until_it_is_filled, test_the_repository_passes.
- scripts/new 'ENTRY.format(id=fid, kind=kind, fill=PLACEHOLDER)' made 'fill="TBD"': fails test_a_stub_is_refused_until_it_is_filled.
- scripts/new 'VERIFY.format(id=fid, fill=PLACEHOLDER)' made 'fill="TBD"': fails test_a_stub_is_refused_until_it_is_filled.
- scripts/new 'for item in example["change"]:' made 'example["change"][:1]': fails test_new_prints_the_example_and_its_whole_recipe.
- scripts/new 'print(entry_text(text, examples[0]))' made 'print(examples[0])': fails test_new_prints_the_example_and_its_whole_recipe.
- scripts/new 'if fid in features or (root' made 'if False and (root': fails test_new_refuses_an_unknown_kind_and_a_taken_id.
- scripts/map_check.py 'if PLACEHOLDER in str(f[field]):' made 'if False:': fails test_a_stub_is_refused_until_it_is_filled.
- scripts/map_check.py 'held = [... if PLACEHOLDER in line]' made 'held = []': fails test_a_stub_is_refused_until_it_is_filled.
- scripts/map_check.py 'fix: run scripts/new {found[fid]} {fid}' made 'fix: add an entry': fails test_a_missing_entry_points_at_scripts_new.

Added 2026-12-01, when scripts/check began to rewrite the page and run the tooling tests; same method:
- 'map_check.write_page(root)' made 'None': fails test_the_page_is_rewritten_from_the_map.
- 'if not any(f.startswith("scripts/") for f in changed):' made 'if True:': fails test_the_tooling_tests_run_only_when_scripts_changed.
- the same line made 'if False:': fails test_the_tooling_tests_run_only_when_scripts_changed, run alone, because
  with the tests always running every other test here makes each copy run its own test_commands.py without end.
- 'if run.returncode != 0:' made 'if False:': fails test_the_tooling_tests_run_only_when_scripts_changed.
- 'found += failed_tests(root, changed)' made 'found += []': fails test_the_tooling_tests_run_only_when_scripts_changed.
  (Both 'found += failed_tests' and the walk's own 'if found:' then became the one gate below.)
- 'if found:' before 'tooling tests and verify walk: not run' made 'if False:': fails
  test_the_tooling_tests_wait_for_the_map_and_doc_checks and test_the_walk_waits_for_the_map_and_doc_checks, run
  alone for the reason above.
- scripts/map_check.py 'if not page.is_file() or page.read_text(encoding="utf-8") != text:' in write_page made
  'if True:': fails test_a_current_page_is_left_as_it_is.

Added 2026-12-01, when the tests moved from a copy of this repository to scripts/fixture.py and the
gate above was removed (the tooling tests no longer read this tree, so they run whatever the map and
doc checks find; the 'run alone' notes above no longer apply). Same method, whole file each time:
- 'found += failed_tests(root, changed)' made 'found += [] if found else failed_tests(root, changed)':
  fails test_the_tooling_tests_run_when_a_check_fails.
- 'if not any(f.startswith("scripts/") for f in changed):' made 'if True:': fails
  test_the_tooling_tests_run_only_when_scripts_changed, test_the_tooling_tests_run_when_a_check_fails.
- the same line made 'if False:': fails test_the_tooling_tests_run_only_when_scripts_changed and six others
  that pass no scripts/ path, and now ends instead of running without end.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import sys
import tempfile
import unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

import map_check  # noqa: E402 the path line above makes the sibling module importable
import fixture  # noqa: E402 same reason

def load(name: str):
    """Import scripts/<name>, which has no .py extension so that it runs as a command."""
    loader = SourceFileLoader(name, str(HERE / name))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(module)
    return module


check = load("check")
new = load("new")

FAILING_VERIFY = """# Verify: pause

## Reach it

The Pause key.

## Drive it

```verify
echo the cause >&2; false
```

## Evidence

None.

## Gotchas

None.
"""


class CommandsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        fixture.write(self.root)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def edit(self, rel: str, old: str, new_text: str) -> None:
        path = self.root / rel
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text, f"the fixture expects {old!r} in {rel}")
        path.write_text(text.replace(old, new_text, 1), encoding="utf-8", newline="\n")

    def failures(self, changed: set[str] = frozenset()) -> list[str]:
        with contextlib.redirect_stdout(io.StringIO()):
            return check.failures(self.root, set(changed))

    def new(self, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = new.main(list(argv), self.root)
        return code, out.getvalue()

    def test_the_fixture_passes(self) -> None:
        self.assertEqual(self.failures(), [])

    def test_map_and_doc_failures_each_name_their_fix(self) -> None:
        self.edit("README.md", "# ", "[a guide](docs/GUIDE.md)\n\n# ")
        self.edit("verify/desktop.md", "## Gotchas", "## Notes")
        found = self.failures()
        self.assertTrue(any(f.startswith("map check: desktop:") for f in found), found)
        self.assertTrue(any(f.startswith("doc check: README.md:") for f in found), found)
        for line in found:
            self.assertIn("; fix: ", line)

    def test_the_page_is_rewritten_from_the_map(self) -> None:
        self.edit(map_check.MAP, 'summary  = "Finds the working sessions"', 'summary  = "Finds the pinged sessions"')
        self.assertEqual(self.failures(), [])
        self.assertIn("Finds the pinged sessions",(self.root / map_check.PAGE).read_text(encoding="utf-8"))

    def test_a_current_page_is_left_as_it_is(self) -> None:
        page = self.root / map_check.PAGE
        page.write_bytes(page.read_text(encoding="utf-8").replace("\n", "\r\n").encode("utf-8"))
        before = page.read_bytes()
        self.assertEqual(self.failures(), [])
        self.assertEqual(page.read_bytes(), before)

    def test_the_tooling_tests_run_only_when_scripts_changed(self) -> None:
        for test in check.TESTS:
            (self.root / test).write_text("print('ran')\n", encoding="utf-8")
        (self.root / "scripts/test_doc_check.py").write_text("raise SystemExit('the cause')\n", encoding="utf-8")
        self.assertEqual(self.failures({"README.md"}), [])
        found = self.failures({"scripts/doc_check.py"})
        self.assertEqual(len(found), 1, found)
        self.assertIn("tooling tests: scripts/test_doc_check.py failed", found[0])
        self.assertIn("; fix: ", found[0])

    def test_the_tooling_tests_run_when_a_check_fails(self) -> None:
        for test in check.TESTS:
            (self.root / test).write_text("raise SystemExit('the cause')\n", encoding="utf-8")
        self.edit("verify/desktop.md", "## Gotchas", "## Notes")
        found = self.failures({"scripts/doc_check.py"})
        self.assertTrue([f for f in found if f.startswith("map check: desktop:")], found)
        self.assertEqual(len([f for f in found if f.startswith("tooling tests:")]), len(check.TESTS), found)

    def test_only_changed_verify_files_are_walked(self) -> None:
        self.assertIsNone(check.walk_ids({"README.md", "hooks/register.tsx"}))
        self.assertEqual(check.walk_ids({"verify/pause.md", "README.md"}), ["pause"])
        self.assertEqual(check.walk_ids({"scripts/verify_walk.py"}), [])

    def test_a_changed_verify_block_that_fails_fails_the_check(self) -> None:
        (self.root / "verify/pause.md").write_text(FAILING_VERIFY, encoding="utf-8", newline="\n")
        found = self.failures({"verify/pause.md"})
        self.assertEqual(len(found), 1, found)
        self.assertIn("verify walk: verify/pause.md: a verify block failed", found[0])
        self.assertIn("; fix: ", found[0])

    def test_the_walk_waits_for_the_map_and_doc_checks(self) -> None:
        (self.root / "verify/pause.md").write_text(FAILING_VERIFY.replace("## Gotchas", "## Notes"),
                                                   encoding="utf-8", newline="\n")
        found = self.failures({"verify/pause.md"})
        self.assertTrue(found)
        self.assertFalse([f for f in found if f.startswith("verify walk:")], found)

    def test_an_unchanged_failing_verify_block_is_not_walked(self) -> None:
        (self.root / "verify/pause.md").write_text(FAILING_VERIFY, encoding="utf-8", newline="\n")
        self.assertEqual(self.failures({"README.md"}), [])

    def test_a_missing_entry_points_at_scripts_new(self) -> None:
        self.edit("types/index.d.ts", "'pause' | 'resume' | 'stop'", "'pause' | 'resume' | 'stop' | 'wave'")
        self.assertIn("map check: wave: the code has this action but the map has no entry; "
                      "fix: run scripts/new action wave", self.failures())

    def test_new_prints_the_example_and_its_whole_recipe(self) -> None:
        code, out = self.new("action", "wave")
        self.assertEqual(code, 0, out)
        self.assertIn("Starting example of kind action: pause", out)
        self.assertIn("[features.pause]", out)
        for item in map_check.tomllib.loads((self.root / map_check.MAP).read_text(encoding="utf-8"))[
                "features"]["pause"]["change"]:
            self.assertIn(item["path"] if isinstance(item, dict) else item, out)

    def test_a_stub_is_refused_until_it_is_filled(self) -> None:
        self.assertEqual(self.new("tooling", "lint-x")[0], 0)
        (self.root / "scripts/lint_x.py").write_text('"""Lint x."""\n', encoding="utf-8")
        found = "\n".join(self.failures())
        for field in ("summary", "code", "tests", "docs", "change"):
            self.assertIn(f"lint-x.{field}: still holds the placeholder FILL IN; fix: ", found)
        self.assertIn("lint-x: verify/lint-x.md still holds the placeholder FILL IN on line", found)

        map_text = (self.root / map_check.MAP).read_text(encoding="utf-8")
        start = map_text.index("[features.lint-x]")
        end = map_text.index("\n\n", start)
        map_text = map_text[:start] + (
            '[features.lint-x]\nkind     = "tooling"\nsummary  = "Lints x"\n'
            'code     = ["scripts/lint_x.py"]\ntests    = []\ndocs     = ["README.md#How it works"]\n'
            'change   = ["README.md"]\nverify   = "verify/lint-x.md"') + map_text[end:]
        (self.root / map_check.MAP).write_text(map_text, encoding="utf-8", newline="\n")
        (self.root / "verify/lint-x.md").write_text(
            FAILING_VERIFY.replace("pause", "lint-x").replace("echo the cause >&2; false", "true"),
            encoding="utf-8", newline="\n")
        features = map_check.tomllib.loads(map_text)["features"]
        (self.root / map_check.PAGE).write_text(map_check.render(features), encoding="utf-8", newline="\n")
        self.assertEqual(self.failures(), [])

    def test_new_refuses_an_unknown_kind_and_a_taken_id(self) -> None:
        code, out = self.new("widget", "w")
        self.assertEqual(code, 2)
        self.assertIn("the kinds are: action, bar-module", out)
        self.assertEqual(self.new("action", "pause")[0], 2)


if __name__ == "__main__":
    unittest.main()
