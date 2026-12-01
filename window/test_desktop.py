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

import re
import sys
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import activity  # noqa: E402 the path line above makes the sibling module importable
from desktop import (  # noqa: E402 same reason
    Desktop,
    MacDesktop,
    WindowsDesktop,
    Rect,
    config_number,
    run_command,
)
import desktop as desktop_module  # noqa: E402 same reason
import unseen_tk  # noqa: E402 same reason

unseen_tk.install()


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

    def test_chime_plays_a_system_sound_without_waiting(self) -> None:
        """Invariant: on macOS the chime starts afplay on a system sound and returns at once.

        Red proof 2026-11-30 by mutation of MacDesktop.chime: a body that starts nothing
        fails on `assertEqual` with [] started.
        """
        started: list[list[str]] = []
        real = desktop_module.subprocess.Popen
        desktop_module.subprocess.Popen = lambda argv, **_kw: started.append(argv)
        try:
            MacDesktop(Recorded(""), Clock()).chime()
        finally:
            desktop_module.subprocess.Popen = real
        self.assertEqual(started, [["afplay", "/System/Library/Sounds/Glass.aiff"]])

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

    def test_mac_scan_never_trusts_the_shared_tmp(self) -> None:
        """Invariant: on macOS the task folder is the user's own TMPDIR, never the world-writable /tmp.

        Red proof 2026-11-29 against activity.py at 549f1fb: fails on `assertEqual` with a
        shared /tmp candidate chosen when TMPDIR/claude does not exist, because default_roots
        fell back to /tmp/claude and /private/tmp/claude (SEC-001). Read-only check of the
        macOS branch; it does not show the layout on a real Mac.
        Fixture fixed 2026-11-30: the fake is_own refused every path under /tmp, which on Linux
        includes this test's own temporary TMPDIR, so the test failed there with `[]`. It now
        refuses only the two shared folders.
        """
        seen: list[list[Path]] = []
        real = activity.first_existing

        def recording(candidates: list[Path]) -> Path:
            seen.append(list(candidates))
            return real(candidates)

        is_own = activity.is_own
        activity.first_existing = recording
        activity.is_own = lambda path: path not in (Path("/tmp/claude"), Path("/private/tmp/claude"))
        try:
            with tempfile.TemporaryDirectory() as tmp:
                activity.default_roots("darwin", {"TMPDIR": str(Path(tmp) / "T")}, Path(tmp) / "home")
        finally:
            activity.first_existing, activity.is_own = real, is_own
        self.assertEqual(seen[-1], [Path(tmp) / "T" / "claude"])

    def test_a_folder_another_user_owns_is_not_trusted(self) -> None:
        """Invariant: is_own is False for an existing folder whose owner is not this user.

        Red proof 2026-11-29: activity.py at 549f1fb has no is_own and fell back to /tmp/claude
        whoever owned it (SEC-001); this test fails there with AttributeError, so its proof
        is the mutation `return True` in is_own, which fails on `assertFalse`.
        """
        had = hasattr(activity.os, "getuid")
        real = getattr(activity.os, "getuid", None)
        activity.os.getuid = lambda: -12345
        try:
            with tempfile.TemporaryDirectory() as tmp:
                self.assertFalse(activity.is_own(Path(tmp)))
                self.assertTrue(activity.is_own(Path(tmp) / "missing"))
        finally:
            if had:
                activity.os.getuid = real
            else:
                del activity.os.getuid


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


    def test_config_numbers_that_are_not_finite_give_the_defaults(self) -> None:
        """Invariant: barRight or barTop of Infinity or NaN (json accepts both) leaves the default.

        Red proof 2026-11-29 against desktop.py at 549f1fb: fails on `self.fail` with
        "cannot convert float infinity to integer", raised from every tick's slot(), because
        config_number passed any float to int() (DAT-006).
        """
        for text in ('{"barRight": Infinity}', '{"barRight": NaN}', '{"barRight": 1e400}', '{"barRight": 1' + "0" * 400 + "}"):
            with tempfile.TemporaryDirectory() as tmp:
                (Path(tmp) / "config.json").write_text(text, encoding="utf-8")
                try:
                    value = config_number(Path(tmp), "barRight", 352)
                except (OverflowError, ValueError) as err:
                    self.fail(f"{text[:20]} raised: {err}")
                self.assertEqual(value, 352, text[:20])

    def test_a_config_saved_with_a_bom_is_read(self) -> None:
        """Invariant: a config.json saved with a UTF-8 byte-order mark (Windows PowerShell 5.1) is read.

        Red proof 2026-11-29 against desktop.py at 549f1fb: fails on `assertEqual` with 352,
        the default, because config_number read with "utf-8" and the BOM failed the parse
        (DAT-004, the bar's half).
        """
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "config.json").write_bytes(b'\xef\xbb\xbf{"barRight": 100}')
            self.assertEqual(config_number(Path(tmp), "barRight", 352), 100)


class RunCommandTest(unittest.TestCase):
    def test_a_command_that_cannot_run_answers_nothing(self) -> None:
        """Invariant: osascript or defaults missing or timing out reads as no answer, not an exception per tick.

        Red proof 2026-11-29 against desktop.py at 549f1fb: fails on `self.fail` with
        FileNotFoundError, because run_command let subprocess errors escape into every macOS
        tick (BUG-017). TimeoutExpired takes the same path; it is not timed here (5 s).
        """
        try:
            answer = run_command(["session-control-no-such-program"])
        except OSError as err:
            self.fail(f"run_command raised: {err}")
        self.assertEqual(answer, "")


class DesktopContractTest(unittest.TestCase):
    def test_the_bar_uses_only_what_both_desktops_provide(self) -> None:
        """Invariant: every desktop member the bar calls is in Desktop, and both classes have it,
        so a call added for Windows alone cannot pass the Windows tests and break the macOS bar.

        Mutation 2026-11-30: Bar.sample_background calling self.desktop.pixel (a Windows-only
        helper) fails on `assertEqual(used - members, set())` with {'pixel'}; MacDesktop without
        is_hidden fails on `assertEqual(missing, [])` with ('MacDesktop', 'is_hidden').
        """
        members = set(Desktop.__annotations__) | {n for n in vars(Desktop) if not n.startswith("_")}
        bar = Path(__file__).with_name("titlebar.pyw").read_text(encoding="utf-8")
        used = set(re.findall(r"self\.desktop\.(\w+)", bar))
        self.assertEqual(used - members, set())
        missing = [(cls.__name__, name) for cls in (WindowsDesktop, MacDesktop) for name in sorted(members)
                   if name not in vars(cls)]
        self.assertEqual(missing, [])


COVER_WINDOW = """
import tkinter as tk
r = tk.Tk(); r.title("covered-app-test"); r.geometry("400x200+60+60"); r.attributes("-alpha", 0.0)
r.after(300, r.focus_force); r.after(8000, r.destroy); r.mainloop()
"""


@unittest.skipUnless(sys.platform == "win32", "the real check is Windows only")
class WindowsCoveredAppTest(unittest.TestCase):
    """The real Windows check, with another process's window in front of the bar.

    Red proof, recorded 2026-11-30: covered_app() returning None unconditionally fails
    test_bar_above_the_front_window_names_it.
    """

    def setUp(self) -> None:
        import subprocess

        self.desktop = desktop_module.WindowsDesktop()
        self.root = tk.Tk()
        self.root.geometry("300x40+100+100")
        self.root.update()
        self.cover = subprocess.Popen([sys.executable, "-I", "-c", COVER_WINDOW])
        user32 = self.desktop.user32
        for _ in range(50):
            time.sleep(0.1)
            front = user32.GetForegroundWindow()
            buf = self.desktop.ctypes.create_unicode_buffer(64)
            user32.GetWindowTextW(front, buf, 64)
            if buf.value == "covered-app-test":
                break
        self.assertEqual(buf.value, "covered-app-test", "the cover window did not come to the front")

    def tearDown(self) -> None:
        self.cover.kill()
        self.cover.wait()
        self.root.destroy()

    def test_bar_behind_the_front_window_names_nothing(self) -> None:
        self.root.lower()
        self.root.update()
        self.assertIsNone(self.desktop.covered_app(self.root, 0))

    def test_bar_above_the_front_window_names_it(self) -> None:
        self.root.attributes("-topmost", True)
        self.root.update()
        self.assertEqual(self.desktop.covered_app(self.root, 0), Path(sys.executable).name)



class MacCoveredAppTest(unittest.TestCase):
    def test_mac_never_reports_a_covered_app(self) -> None:
        """macOS withdraws the bar whenever another app is in front, so nothing can be covered."""
        self.assertIsNone(desktop_module.MacDesktop(lambda argv: "", lambda: 0.0).covered_app(None, "claude"))

if __name__ == "__main__":
    unittest.main()
