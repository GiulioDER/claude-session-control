"""Tests for the bar window, driven with real Tk events against a temporary bridge folder.

Run: python window/test_titlebar.py   (needs a desktop session: it opens a small window)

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
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
_loader = importlib.machinery.SourceFileLoader("titlebar", str(HERE / "titlebar.pyw"))
_spec = importlib.util.spec_from_loader("titlebar", _loader)
titlebar = importlib.util.module_from_spec(_spec)
sys.modules["titlebar"] = titlebar
_loader.exec_module(titlebar)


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

    def test_heartbeat_is_written_each_tick(self) -> None:
        """Invariant: the bar tells the mod it is alive, so the mod does not launch a second one."""
        self.bar.follow()
        self.assertTrue((self.folder / "bar.json").exists(), "no heartbeat file after a tick")
        beat = json.loads((self.folder / "bar.json").read_text())
        self.assertGreater(beat["pid"], 0)
        self.assertLess(abs(beat["at"] / 1000 - time.time()), 5)


if __name__ == "__main__":
    unittest.main()
