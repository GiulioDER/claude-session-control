"""Tests for the bar window, driven with real Tk events against a temporary bridge folder.

Run: python window/test_titlebar.py   (needs a desktop session: it opens small windows, transparent through unseen_tk)

Red proof, recorded 2026-11-29 on a scratch copy of titlebar.pyw:
- redraw() resizing the canvas to its headline text (the layout of the bar in the user's
  recording): test_hover_never_moves_the_keys fails, the width changes between states.
- headline() checking the hovered key before "sent": test_feedback_beats_the_hover_label
  fails, it reads "Pause" instead of "pause sent…".
- headline() returning the hovered key's name (the label the user asked to remove):
  test_hover_keeps_the_count fails, it reads "Resume".
- follow() without the EXIT_AFTER_SECONDS exit: test_exits_after_claude_closes fails, the
  window still exists with Claude gone.
- follow() without the bar.json write: test_heartbeat_is_written_each_tick fails, the file
  is missing.
- press() sending Stop at once instead of asking: test_stop_asks_before_sending fails, the
  command file exists after one click.
- press() keeping the old two-click Resume: test_resume_sends_on_one_click fails, no command.
- apply_background() not recolouring: test_background_follows_a_light_title_bar fails, the
  key corner keeps the dark background.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import io
import json
import re
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
_loader = importlib.machinery.SourceFileLoader("titlebar", str(HERE / "titlebar.pyw"))
_spec = importlib.util.spec_from_loader("titlebar", _loader)
titlebar = importlib.util.module_from_spec(_spec)
sys.modules["titlebar"] = titlebar
_loader.exec_module(titlebar)

from desktop import Rect
import unseen_tk

unseen_tk.install()


class BarTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        status = {"updatedAt": time.time() * 1000, "working": 2, "subagents": 3, "isScanned": True,
                  "pending": 0, "busy": None, "error": None, "log": [], "lastCommand": ""}
        (self.folder / "status.json").write_text(json.dumps(status))
        self.bar = titlebar.Bar(self.folder)
        self.bar.status = status
        self.bar.root.deiconify()
        self.bar.root.geometry("+40+40")
        self.bar.redraw()
        self.bar.root.update()

    def tearDown(self) -> None:
        try:
            self.bar.root.destroy()
        except titlebar.tk.TclError:
            pass  # test_exits_after_claude_closes has destroyed it already, which is what it checks
        self.tmp.cleanup()

    def event(self, name: str, key: str) -> None:
        pill = self.bar.pills[key]
        x = pill.x + titlebar.KEY_WIDTH // 2
        self.bar.canvas.event_generate(name, x=x, y=titlebar.BAR_HEIGHT // 2)
        self.bar.root.update()

    def click(self, key: str) -> None:
        self.event("<Motion>", key)
        self.event("<ButtonPress-1>", key)
        self.event("<ButtonRelease-1>", key)

    def layout(self) -> tuple[int, tuple[int, ...]]:
        self.bar.root.update()
        return self.bar.canvas.winfo_width(), tuple(p.x for p in self.bar.pills.values())

    def test_hover_never_moves_the_keys(self) -> None:
        """Invariant: the bar's size and key positions do not depend on the headline text."""
        first = self.layout()
        for key in ("resume", "pause", "stop"):
            self.event("<Motion>", key)
            self.assertEqual(self.layout(), first, f"hovering {key}")
        self.click("stop")
        self.assertEqual(self.layout(), first, "stop asking")
        self.bar.cancel_stop()
        self.click("pause")
        self.assertEqual(self.layout(), first, "pause sent")

    def test_hover_keeps_the_count(self) -> None:
        """Invariant: resting the pointer on a key leaves the headline on the session count."""
        for key in ("resume", "pause", "stop"):
            self.event("<Motion>", key)
            self.assertEqual(self.bar.headline()[1], "2 working · 3 subagents", f"hovering {key}")

    def command(self) -> str | None:
        path = self.folder / "command.json"
        return json.loads(path.read_text())["action"] if path.exists() else None

    def test_resume_sends_on_one_click(self) -> None:
        self.click("resume")
        self.assertEqual(self.command(), "resume")

    def test_stop_asks_before_sending(self) -> None:
        """Invariant: Stop sends nothing until the popup is confirmed, and nothing on Cancel."""
        self.click("stop")
        self.assertIsNone(self.command())
        self.assertIsNotNone(self.bar.confirm_window)
        self.bar.cancel_stop()
        self.assertIsNone(self.command())
        self.assertIsNone(self.bar.confirm_window)
        self.click("stop")
        self.bar.confirm_stop()
        self.assertEqual(self.command(), "stop")
        self.assertIsNone(self.bar.confirm_window)

    def test_test_windows_cannot_be_seen(self) -> None:
        """Invariant: the windows these tests open, the bar and its popups, are fully transparent.

        Opaque, each run flashed about 150 windows on the person's screen (2026-12-01).
        Red proof 2026-12-01: this file without its `unseen_tk.install()` call fails on the
        first `assertEqual`, alpha 1.0.
        """
        self.assertEqual(float(self.bar.root.attributes("-alpha")), 0.0)
        self.click("stop")
        self.assertEqual(float(self.bar.confirm_window.attributes("-alpha")), 0.0)
        self.bar.cancel_stop()

    def test_background_follows_a_light_title_bar(self) -> None:
        """Invariant: the bar takes the title bar's colour, keys and text included."""
        self.bar.apply_background("#f3f2ef")
        self.bar.root.update()
        images = self.bar.pills["resume"].images
        self.assertIn((titlebar.GRAPHITE, False, "#f3f2ef"), images, "keys not redrawn on the new background")
        image = images[(titlebar.GRAPHITE, False, "#f3f2ef")]
        self.assertEqual(image.get(0, 0), (0xF3, 0xF2, 0xEF))
        self.assertEqual(self.bar.canvas.cget("bg"), "#f3f2ef")
        self.assertEqual(self.bar.muted, titlebar.LIGHT_MUTED)

    def test_pause_sends_on_one_click(self) -> None:
        self.click("pause")
        self.assertEqual(json.loads((self.folder / "command.json").read_text())["action"], "pause")

    def test_feedback_beats_the_hover_label(self) -> None:
        """Invariant: while the pointer rests on a key, a sent command still shows."""
        self.click("pause")
        self.assertTrue(self.bar.pills["pause"].is_hover)
        self.assertEqual(self.bar.headline()[1], "pause sent…")

    def test_exits_after_claude_closes(self) -> None:
        """Invariant: with no Claude window for EXIT_AFTER_SECONDS the bar ends its own process."""
        find, wait = self.bar.desktop.find_claude, titlebar.EXIT_AFTER_SECONDS
        self.bar.desktop.find_claude, titlebar.EXIT_AFTER_SECONDS = (lambda: None), 0.2
        try:
            self.bar.follow()
            time.sleep(0.3)
            self.bar.follow()
            with self.assertRaises(titlebar.tk.TclError):
                self.bar.root.winfo_exists()
        finally:
            self.bar.desktop.find_claude, titlebar.EXIT_AFTER_SECONDS = find, wait
        log = (self.folder / "bar.log").read_text(encoding="utf-8")
        self.assertIn("claude window gone", log)
        self.assertIn("exit: claude closed", log)

    def test_a_failed_tick_keeps_the_bar_ticking(self) -> None:
        """Invariant: an error in one tick (a slow osascript, a file in use) does not end the loop.

        Red proof 2026-11-29 against the pre-fix titlebar.pyw (snapshot of 48ae74c): fails on
        `assertTrue(pending)` with no tick scheduled, because follow() re-armed itself only on
        its last line.
        """
        def slow() -> None:
            raise subprocess.TimeoutExpired("osascript", 5)

        find = self.bar.desktop.find_claude
        self.bar.desktop.find_claude = slow
        try:
            with self.assertRaises(subprocess.TimeoutExpired):
                self.bar.follow()
        finally:
            self.bar.desktop.find_claude = find
        pending = self.bar.root.tk.splitlist(self.bar.root.tk.call("after", "info"))
        self.assertTrue(pending, "no next tick scheduled after a failed one")

    def confirm_text(self) -> str:
        texts = []
        pending = [self.bar.confirm_window]
        while pending:
            widget = pending.pop()
            pending.extend(widget.winfo_children())
            if isinstance(widget, titlebar.tk.Label):
                texts.append(widget.cget("text"))
        return " | ".join(texts)

    def test_stop_prompt_never_counts_from_a_stale_status(self) -> None:
        """Invariant: with the controller offline the Stop prompt claims no count it cannot know.

        The command carries no target list: Stop reaches every session working when it runs.
        Red proof 2026-11-29 against the pre-fix titlebar.pyw (snapshot of f748774): fails on
        `assertNotIn("Stop 2", ...)` with "Stop 2 working sessions?" read from a status 60 s
        old, because open_confirm counted from self.status without checking it was current
        (BUG-003).
        """
        self.bar.status = dict(self.bar.status, updatedAt=(time.time() - 60) * 1000)
        self.click("stop")
        text = self.confirm_text()
        self.assertNotIn("Stop 2", text)
        self.assertIn("every working session", text)
        self.bar.cancel_stop()

    def test_bar_hides_where_the_title_bar_has_no_room(self) -> None:
        """Invariant: the bar never covers the window's own title bar buttons; with no room it hides.

        Red proof 2026-11-29 against the pre-fix titlebar.pyw (snapshot of f748774): fails on
        `assertEqual(state, "withdrawn")` with the bar shown at x 560 over the buttons of a
        900 px window, because place() clamped it rightward past the reserved gap (ENV-001).
        """
        desk = self.bar.desktop
        saved = (desk.find_claude, desk.is_alive, desk.is_hidden, desk.bounds, desk.attach, desk.background)
        desk.find_claude, desk.is_alive, desk.is_hidden = (lambda: 1), (lambda _h: True), (lambda _h: False)
        desk.attach, desk.background = (lambda _w, _h: None), (lambda _x, _y: None)
        try:
            desk.bounds = lambda _h: Rect(0, 0, 900, 800)
            self.bar.owner = None
            self.bar.track()
            self.assertEqual(self.bar.root.state(), "withdrawn")
            desk.bounds = lambda _h: Rect(0, 0, 1920, 1000)
            self.bar.track()
            self.assertEqual(self.bar.root.state(), "normal")
            self.assertTrue(self.bar.geometry.endswith(f"+{1920 - desk.right_gap - titlebar.BAR_WIDTH}+{desk.top_offset}"))
        finally:
            desk.find_claude, desk.is_alive, desk.is_hidden, desk.bounds, desk.attach, desk.background = saved

    def test_key_images_are_kept_for_the_current_background_only(self) -> None:
        """Invariant: a background change drops the key images drawn for the old background.

        Red proof 2026-11-29 against titlebar.pyw at 549f1fb: fails on `assertLessEqual` with
        an image per background ever seen, because apply_background cleared the dots but not
        the keys' images (PERF-003).
        """
        for color in ("#101010", "#202020", "#303030", "#404040"):
            self.bar.apply_background(color)
            self.bar.root.update()
        images = self.bar.pills["pause"].images
        self.assertLessEqual(len(images), 2)
        self.assertTrue(all(state[2] == "#404040" for state in images))

    def test_an_old_confirm_timer_leaves_a_new_confirm_open(self) -> None:
        """Invariant: only the open Stop confirmation's own timer may close it.

        Red proof 2026-11-29 against titlebar.pyw at 549f1fb: fails on `assertEqual` with 2
        cancel timers pending, because open_confirm never cancelled the 10 s timer of an
        earlier, closed confirmation (STAKES-010).
        """
        self.click("stop")
        self.bar.cancel_stop()
        self.click("stop")
        pending = [i for i in self.bar.root.tk.splitlist(self.bar.root.tk.call("after", "info"))
                   if "cancel_stop" in str(self.bar.root.tk.call("after", "info", i)[0])]
        self.assertEqual(len(pending), 1)
        self.bar.cancel_stop()

    def test_a_press_waits_for_the_previous_one(self) -> None:
        """Invariant: a press is not overwritten by the next one before the controller has taken it.

        Red proof 2026-11-29 against titlebar.pyw at 549f1fb: fails on `assertEqual` with
        "resume" in command.json, because send() replaced a pause the controller had not yet
        read (STAKES-009).
        """
        self.click("pause")
        self.click("resume")
        self.assertEqual(self.command(), "pause")
        self.assertEqual(self.bar.headline()[1], "pause sent…")

    def test_a_confirmed_stop_replaces_a_waiting_press(self) -> None:
        """Invariant: Stop, once confirmed, is never held back by a press still waiting.

        Red proof 2026-11-29 against the first STAKES-009 fix: fails on `assertEqual` with
        "pause", because send() refused every press while an earlier one was unread.
        """
        self.click("pause")
        self.click("stop")
        self.bar.confirm_stop()
        self.assertEqual(self.command(), "stop")

    def wait_for(self, *ages: float) -> None:
        now = time.time()
        waiting = [{"sessionId": f"local_{i}", "title": f"Session {i}", "since": (now - age) * 1000, "reason": "question"}
                   for i, age in enumerate(ages)]
        self.bar.status = dict(self.bar.status, waiting=waiting)

    def test_waiting_sessions_lead_the_headline_with_the_oldest_timer(self) -> None:
        """Invariant: with sessions waiting, the headline counts them and shows how long the oldest
        has waited, a timer that grows between controller polls.

        Red proof 2026-11-30 by mutation of titlebar.headline: timing `waiting[-1]` (the newest)
        fails on the first `assertEqual` with "2 waiting · 1m · 2 working".
        """
        self.wait_for(65, 245)
        color, text = self.bar.headline()
        self.assertEqual(text, "2 waiting · 4m · 2 working")
        self.assertEqual(color, titlebar.ASKING)
        real = titlebar.time.time
        later = real() + 120
        titlebar.time.time = lambda: later
        self.bar.status = dict(self.bar.status, updatedAt=later * 1000)
        try:
            self.assertEqual(self.bar.headline()[1], "2 waiting · 6m · 2 working")
        finally:
            titlebar.time.time = real

    def test_waited_reads_short(self) -> None:
        """Invariant: a wait reads in the largest units that fit the bar.

        Red proof 2026-11-30 by mutation of titlebar.waited: `s // 60` written `s // 3600`
        in the minutes branch fails on the second `assertEqual` with "0m".
        """
        self.assertEqual(titlebar.waited(40), "40s")
        self.assertEqual(titlebar.waited(4 * 60 + 59), "4m")
        self.assertEqual(titlebar.waited(3600 + 5 * 60), "1h 05m")
        self.assertEqual(titlebar.waited(2 * 86400 + 3 * 3600), "2d 3h")

    def popup_text(self, window) -> list[str]:
        texts, pending = [], [window]
        while pending:
            widget = pending.pop(0)
            pending.extend(widget.winfo_children())
            if isinstance(widget, titlebar.tk.Label):
                texts.append(widget.cget("text"))
        return texts

    def test_a_click_on_the_count_lists_the_waiting_sessions(self) -> None:
        """Invariant: the count's popup lists each waiting session by title with its wait, oldest first.

        Red proof 2026-11-30 by mutation of titlebar.toggle_log: the waiting block removed
        fails on `assertEqual` with [] (no waiting line in the popup).
        """
        self.wait_for(30, 300)
        self.bar.canvas.event_generate("<ButtonPress-1>", x=titlebar.TEXT_LEFT + 4, y=titlebar.BAR_HEIGHT // 2)
        self.bar.root.update()
        self.assertIsNotNone(self.bar.log_window)
        lines = [t for t in self.popup_text(self.bar.log_window) if "Session" in t or "Waiting" in t]
        self.assertEqual([" ".join(line.split()) for line in lines],
                         ["Waiting on you", "5m Session 1 (question)", "30s Session 0 (question)"])
        self.bar.toggle_log()

    def test_a_stuck_session_is_named_as_stuck(self) -> None:
        """Invariant: a session the scanner found stuck reads as stuck in the popup, not as a bare code.

        Red proof 2026-11-30 by mutation of titlebar.REASONS: without the "stuck" entry the line
        reads "(stuck)" and `assertEqual` fails.
        """
        waiting = [{"sessionId": "local_a", "title": "Audit", "since": time.time() * 1000 - 600_000, "reason": "stuck"}]
        self.bar.status = dict(self.bar.status, updatedAt=time.time() * 1000, waiting=waiting)
        self.bar.toggle_log()
        lines = [" ".join(t.split()) for t in self.popup_text(self.bar.log_window) if "Audit" in t]
        self.assertEqual(lines, ["10m Audit (stuck: queue not moving)"])
        self.bar.toggle_log()

    def chimes(self) -> list[int]:
        played: list[int] = []
        self.bar.desktop.chime = lambda: played.append(1)
        return played

    def poll(self, *waits: tuple[str, float], working: int = 2) -> None:
        """One status read as the controller writes it: these (sessionId, since) waits, this many working."""
        waiting = [{"sessionId": sid, "title": sid, "since": since, "reason": "question"} for sid, since in waits]
        self.bar.status = dict(self.bar.status, updatedAt=time.time() * 1000, working=working, waiting=waiting)
        self.bar.announce()

    def test_a_new_wait_sounds_once(self) -> None:
        """Invariant: a wait sounds once, when it first appears; later polls of the same wait are silent,
        and the same session waiting again (a new start time) sounds again.

        Red proof 2026-11-30 by mutation of titlebar.announce: `fresh = current` (every listed wait
        counts as new) fails on the second `assertEqual` with [1, 1, 1] after two repeat polls.
        """
        played = self.chimes()
        self.poll()
        self.poll(("local_a", 1000.0))
        self.assertEqual(played, [1])
        self.poll(("local_a", 1000.0))
        self.poll(("local_a", 1000.0))
        self.assertEqual(played, [1])
        self.poll(("local_a", 1000.0), ("local_b", 2000.0))
        self.poll()
        self.poll(("local_a", 9000.0))
        self.assertEqual(played, [1, 1, 1])

    def test_finished_or_working_sessions_make_no_sound(self) -> None:
        """Invariant: only a new wait sounds: a change in the working count, or a wait that ends
        because its session finished or went back to work, is silent.

        Red proof 2026-11-30 by mutation of titlebar.announce: `fresh = current ^ self.announced`
        (any change in the list sounds) fails on `assertEqual` with [1, 1], local_a's ended wait
        sounding on each later poll.
        """
        self.poll(("local_a", 1000.0))
        played = self.chimes()
        self.poll(("local_a", 1000.0), working=0)
        self.poll(working=5)
        self.poll(working=0)
        self.assertEqual(played, [])

    def test_waits_open_when_the_bar_starts_are_silent(self) -> None:
        """Invariant: the bar's first status read only learns the waits already open; it plays nothing.

        Red proof 2026-11-30 by mutation of titlebar.announce: `fresh = current - (self.announced or
        set())` (the first read counts as new) fails on `assertEqual` with [1].
        """
        played = self.chimes()
        self.poll(("local_a", 1000.0), ("local_b", 2000.0))
        self.assertEqual(played, [])

    def test_sound_can_be_turned_off(self) -> None:
        """Invariant: `"sound": false` in config.json silences the bar; the waits still show.

        Red proof 2026-11-30 by mutation of titlebar.announce: the `config_flag(...)` test removed
        fails on `assertEqual` with [1].
        """
        (self.folder / "config.json").write_text(json.dumps({"sound": False}))
        played = self.chimes()
        self.poll()
        self.poll(("local_a", 1000.0))
        self.assertEqual(played, [])
        self.assertTrue(self.bar.headline()[1].startswith("1 waiting"))

    def test_a_wait_that_starts_while_claude_is_minimized_still_sounds(self) -> None:
        """Invariant: the bar reads status.json and sounds while it is hidden, which is when a sound matters.

        Red proof 2026-11-30 by mutation of titlebar.track: the status read and announce() removed
        from the top of track() (so status.json is never read while the bar is hidden) fails on
        `assertEqual` with [].
        """
        desk = self.bar.desktop
        saved = (desk.find_claude, desk.is_alive, desk.is_hidden)
        desk.find_claude, desk.is_alive, desk.is_hidden = (lambda: 1), (lambda _h: True), (lambda _h: True)
        played = self.chimes()
        status = dict(self.bar.status, updatedAt=time.time() * 1000, waiting=[])
        try:
            (self.folder / "status.json").write_text(json.dumps(status))
            self.bar.track()
            wait = {"sessionId": "local_a", "title": "A", "since": 1000.0, "reason": "permission"}
            (self.folder / "status.json").write_text(json.dumps(dict(status, waiting=[wait])))
            self.bar.track()
            self.assertEqual(self.bar.root.state(), "withdrawn")
            self.assertEqual(played, [1])
        finally:
            desk.find_claude, desk.is_alive, desk.is_hidden = saved

    def test_heartbeat_is_written_each_tick(self) -> None:
        """Invariant: the bar tells the mod it is alive, so the mod does not launch a second one."""
        self.bar.follow()
        self.assertTrue((self.folder / "bar.json").exists(), "no heartbeat file after a tick")
        beat = json.loads((self.folder / "bar.json").read_text())
        self.assertGreater(beat["pid"], 0)
        self.assertLess(abs(beat["at"] / 1000 - time.time()), 5)


FILE_SHARE_ALL = 0x7
GENERIC_READ = 0x80000000
OPEN_EXISTING = 3


@unittest.skipUnless(sys.platform == "win32", "the sharing violation is Windows behaviour")
class ReplaceWhileReadTest(unittest.TestCase):
    def test_write_lands_while_the_mod_has_the_file_open(self) -> None:
        """Invariant: a bridge file is replaced even while the mod is reading it.

        The reader holds the file the way Node and Bun open it (read, write and delete
        sharing); measured 2026-11-29, os.replace failed 5,352 times in 8,258 under such
        readers and the POSIX-semantics rename 0 times in 5,653.
        Red proof 2026-11-29 against the pre-fix titlebar.pyw (snapshot of 48ae74c): fails on
        `self.fail` with "[WinError 5] Access is denied", because write_json used os.replace.
        """
        import ctypes
        import ctypes.wintypes as wt

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateFileW.restype = wt.HANDLE
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bar.json"
            path.write_text("{}", encoding="utf-8")
            handle = kernel32.CreateFileW(str(path), GENERIC_READ, FILE_SHARE_ALL, None, OPEN_EXISTING, 0, None)
            self.assertNotEqual(handle, wt.HANDLE(-1).value)
            try:
                titlebar.write_json(path, {"at": 1})
            except PermissionError as err:
                self.fail(f"write refused while the file was open: {err}")
            finally:
                kernel32.CloseHandle(handle)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"at": 1})


class TimingTest(unittest.TestCase):
    def test_the_bar_and_the_mod_agree_on_their_timings(self) -> None:
        """Invariant: the bar's timings fit inside the windows the mod allows them (and back).

        The two sides are separate languages and nothing else ties the numbers together.
        Red proof 2026-11-29 by mutation of titlebar.pyw: COMMAND_TTL_SECONDS = 20.0 fails on
        the first `assertEqual`, and HEARTBEAT_SECONDS = 6.0 fails on the `assertLess` for
        BAR_ALIVE_MS (CODE-002).
        """
        mod = (HERE.parent / "hooks" / "register.tsx").read_text(encoding="utf-8")

        def ms(name: str) -> int:
            match = re.search(rf"^const {name} = (\d+)$", mod, re.MULTILINE)
            self.assertIsNotNone(match, name)
            return int(match.group(1))

        self.assertEqual(titlebar.COMMAND_TTL_SECONDS * 1000, ms("COMMAND_TTL_MS"))
        self.assertLess(titlebar.HEARTBEAT_SECONDS * 1000, ms("BAR_ALIVE_MS"))
        self.assertLess(titlebar.TICK_MS, ms("BAR_ALIVE_MS"))
        self.assertLess(titlebar.SCAN_SECONDS * 1000, ms("ACTIVITY_FRESH_MS"))
        self.assertGreater(titlebar.OFFLINE_SECONDS * 1000, ms("POLL_MS"))


class StatusTest(unittest.TestCase):
    def test_a_status_that_is_not_an_object_reads_as_none(self) -> None:
        """Invariant: a status.json holding valid JSON that is not an object reads as no status.

        Red proof 2026-11-29 against the pre-fix titlebar.pyw (snapshot of f748774): fails on
        `assertIsNone` with [] returned, which every later status.get(...) in headline() and
        redraw() would raise on (DAT-001 sibling).
        """
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "status.json"
            path.write_text("[]", encoding="utf-8")
            self.assertIsNone(titlebar.read_status(path))


class VersionTest(unittest.TestCase):
    def test_older_python_is_refused_with_a_message(self) -> None:
        """Invariant: under Python older than 3.11 the bar exits with code 2 and says why, before
        it imports anything that older Pythons cannot load.

        On 3.8 `import activity` raises TypeError (activity.py subscripts the builtin tuple at
        module level), so the run below makes that import fail and reports 3.8.
        Red proof 2026-11-30 against titlebar.pyw at 1bd728b: fails on `assertEqual(run.returncode, 2)`
        with 1 and a traceback, because the version check sat in main(), after the imports.
        """
        script = Path(__file__).with_name("titlebar.pyw")
        probe = "; ".join([
            "import runpy, sys",
            "sys.version_info = (3, 8, 18)",
            "sys.modules['activity'] = None",
            f"sys.argv = [{str(script)!r}, 'unused']",
            f"runpy.run_path({str(script)!r}, run_name='__main__')",
        ])
        run = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=30)
        self.assertEqual(run.returncode, 2, run.stderr)
        self.assertIn("needs Python 3.11 or newer, not 3.8", run.stderr)



class FakeDesktop:
    """A desktop whose Claude window, minimized state and covering app a test sets by hand."""

    font_family = "Segoe UI"
    right_gap = 352
    top_offset = 8

    def __init__(self) -> None:
        self.window = 1
        self.minimized = False
        self.covered: str | None = None

    def prepare(self) -> None:
        return None

    def lock(self, folder: Path) -> bool:
        return True

    def find_claude(self):
        return self.window

    def is_alive(self, handle) -> bool:
        return handle == self.window

    def is_hidden(self, handle) -> bool:
        return self.minimized

    def bounds(self, handle) -> Rect:
        return Rect(0, 0, 1920, 1040)

    def attach(self, widget, handle) -> None:
        return None

    def background(self, left: int, y: int) -> str | None:
        return None

    def chime(self) -> None:
        return None

    def covered_app(self, widget, handle) -> str | None:
        return self.covered


class VisibilityLogTest(unittest.TestCase):
    """bar.log says when the bar shows, hides and is drawn above another app, once per change.

    Red proof, recorded 2026-11-30 on a scratch copy of titlebar.pyw:
    - track() without the note_visibility() calls: test_show_and_hide_are_logged_once_each fails
      with no show or hide line.
    - note_visibility() writing on every tick (no repeat check): the same test fails with 7 lines.
    - track() without the note_covered() call: test_drawn_above_another_app_is_logged fails, no line.
    """

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        status = {"updatedAt": time.time() * 1000, "working": 1, "subagents": 0, "isScanned": True,
                  "pending": 0, "busy": None, "error": None, "log": [], "lastCommand": ""}
        (self.folder / "status.json").write_text(json.dumps(status))
        self.desktop = FakeDesktop()
        self.bar = titlebar.Bar(self.folder, desktop=self.desktop)

    def tearDown(self) -> None:
        self.bar.root.destroy()
        self.tmp.cleanup()

    def events(self, *kinds: str) -> list[str]:
        path = self.folder / "bar.log"
        lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        found = [line.split(" ", 4)[4] for line in lines]
        return [e for e in found if e.startswith(kinds)]

    def ticks(self, n: int) -> None:
        for _ in range(n):
            self.bar.track()

    def test_show_and_hide_are_logged_once_each(self) -> None:
        self.ticks(3)
        self.desktop.minimized = True
        self.ticks(3)
        self.desktop.minimized = False
        self.ticks(2)
        self.assertEqual(self.events("show", "hide"), [
            "show: on claude window 1",
            "hide: claude minimized or not in front",
            "show: on claude window 1",
        ])

    def test_drawn_above_another_app_is_logged(self) -> None:
        self.ticks(2)
        self.desktop.covered = "brave.exe"
        self.ticks(3)
        self.desktop.covered = None
        self.ticks(2)
        self.assertEqual(self.events("wrong", "bar back"), [
            "wrong: bar drawn above brave.exe, which is in front",
            "bar back behind the app in front (brave.exe)",
        ])


if __name__ == "__main__":
    unittest.main()
