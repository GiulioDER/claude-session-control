"""Tests for the macOS side of the bar, run against recorded answers (no Mac needed).

Run: python window/test_desktop.py

These check the parsing and decisions the macOS code makes; they cannot show that
System Events answers this way on a real Mac, which is why macOS is marked experimental.

Red proof, recorded 2026-11-29 on a scratch copy of desktop.py:
- is_hidden() without the MAC_SHOWN_WITH set (Claude alone): test_bar_stays_while_it_is_clicked
  fails, the bar hides when its own Python process is in front.
- read_window() without the 0.5 s cache: test_window_is_asked_at_most_twice_a_second fails
  with 3 osascript calls.
- default_roots() without the darwin branch: test_mac_folders_are_found fails, the Windows
  layout is searched.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import activity  # noqa: E402 the path line above makes the sibling module importable
from desktop import MacDesktop, Rect, config_number  # noqa: E402 same reason


class Clock:
    def __init__(self) -> None:
        self.t = 100.0

    def __call__(self) -> float:
        return self.t


class Recorded:
    """Answers osascript and defaults the way they were scripted to."""

    def __init__(self, window: str, appearance: str = "Dark") -> None:
        self.window = window
        self.appearance = appearance
        self.calls: list[list[str]] = []

    def __call__(self, argv: list[str]) -> str:
        self.calls.append(argv)
        return self.window if argv[0] == "osascript" else self.appearance


class MacDesktopTest(unittest.TestCase):
    def test_claude_window_bounds_are_read(self) -> None:
        mac = MacDesktop(Recorded("window|Claude|80|25|1440|875"), Clock())
        self.assertEqual(mac.find_claude(), "claude")
        self.assertEqual(mac.bounds("claude"), Rect(80, 25, 1520, 900))
        self.assertFalse(mac.is_hidden("claude"))

    def test_no_claude_window(self) -> None:
        mac = MacDesktop(Recorded("none|Finder"), Clock())
        self.assertIsNone(mac.find_claude())

    def test_bar_hides_behind_another_app(self) -> None:
        mac = MacDesktop(Recorded("window|Safari|80|25|1440|875"), Clock())
        self.assertTrue(mac.is_hidden("claude"))

    def test_bar_stays_while_it_is_clicked(self) -> None:
        """Invariant: clicking the bar makes Python frontmost, which must not hide the bar."""
        mac = MacDesktop(Recorded("window|Python|80|25|1440|875"), Clock())
        self.assertFalse(mac.is_hidden("claude"))

    def test_window_is_asked_at_most_twice_a_second(self) -> None:
        run, clock = Recorded("window|Claude|0|0|100|100"), Clock()
        mac = MacDesktop(run, clock)
        for _ in range(3):
            mac.find_claude()
        clock.t += 0.6
        mac.find_claude()
        self.assertEqual(sum(1 for c in run.calls if c[0] == "osascript"), 2)

    def test_appearance_picks_the_background(self) -> None:
        self.assertEqual(MacDesktop(Recorded("none|Finder", "Dark"), Clock()).background(0, 0), "#262624")
        self.assertEqual(MacDesktop(Recorded("none|Finder", ""), Clock()).background(0, 0), "#efeeea")

    def test_garbled_answer_finds_nothing(self) -> None:
        mac = MacDesktop(Recorded("window|Claude|x|y|w|h"), Clock())
        self.assertIsNone(mac.find_claude())


class MacFoldersTest(unittest.TestCase):
    def test_mac_folders_are_found(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            sessions = home / "Library" / "Application Support" / "Claude-Data" / "p1" / "claude-code-sessions"
            sessions.mkdir(parents=True)
            temp = Path(tmp) / "T" / "claude"
            temp.mkdir(parents=True)
            roots = activity.default_roots("darwin", {"TMPDIR": str(Path(tmp) / "T")}, home)
            self.assertEqual(roots.sessions, sessions)
            self.assertEqual(roots.temp, temp)
            self.assertEqual(roots.projects, home / ".claude" / "projects")


class ConfigTest(unittest.TestCase):
    def test_a_config_that_is_not_an_object_gives_the_defaults(self) -> None:
        """Invariant: config.json holding valid JSON that is not an object leaves the placement at its defaults.

        Red proof 2026-11-29 against the pre-fix desktop.py (snapshot of f748774): fails on
        `self.fail` with "'list' object has no attribute 'get'", raised from every tick's
        place(), because config_number called .get on whatever json.loads returned (DAT-001
        sibling).
        """
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "config.json").write_text("[]", encoding="utf-8")
            try:
                value = config_number(Path(tmp), "barRight", 352)
            except AttributeError as err:
                self.fail(f"a non-object config.json raised: {err}")
            self.assertEqual(value, 352)


if __name__ == "__main__":
    unittest.main()
