"""Tests for activity.py on a temporary copy of the app's file layout.

Run: python window/test_activity.py

Red proof, recorded 2026-11-29 on a scratch copy of activity.py:
- scan() taking the transcript's file time instead of last_entry_time(): test_rewritten_old_transcript_is_idle
  fails (the 20 November transcript the app rewrote counted as working).
- scan() without the is_finished() check: test_finished_subagent_is_not_counted fails (1 subagent).
- scan() without the SUBAGENT_STALE_SECONDS guard: test_subagent_left_by_a_crash_is_not_counted fails.
- scan() without the is_archived skip: test_archived_session_is_skipped fails.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import activity  # noqa: E402 the path line above makes the sibling module importable

NOW = 1_800_000_000.0


def stamp(at: float) -> str:
    return datetime.fromtimestamp(at, tz=timezone.utc).isoformat().replace("+00:00", "Z")


class Layout:
    def __init__(self, root: Path) -> None:
        self.roots = activity.Roots(root / "sessions", root / "projects", root / "temp")
        for path in (self.roots.sessions / "a" / "b", self.roots.projects / "proj", self.roots.temp / "hash"):
            path.mkdir(parents=True)

    def session(self, local_id: str, cli_id: str, is_archived: bool = False) -> None:
        record = {"sessionId": local_id, "cliSessionId": cli_id, "isArchived": is_archived}
        (self.roots.sessions / "a" / "b" / f"{local_id}.json").write_text(json.dumps(record))

    def transcript(self, cli_id: str, entry_at: float, written_at: float) -> None:
        path = self.roots.projects / "proj" / f"{cli_id}.jsonl"
        path.write_text(json.dumps({"type": "assistant", "timestamp": stamp(entry_at)}) + "\n")
        os.utime(path, (written_at, written_at))

    def subagent(self, cli_id: str, name: str, finished: bool | None, written_at: float) -> None:
        folder = self.roots.projects / "proj" / cli_id / "subagents"
        folder.mkdir(parents=True, exist_ok=True)
        log = folder / f"agent-{name}.jsonl"
        log.write_text("{}\n")
        os.utime(log, (written_at, written_at))
        meta = {} if finished is None else {"finished": finished}
        (folder / f"agent-{name}.meta.json").write_text(json.dumps(meta))

    def task(self, cli_id: str, written_at: float) -> None:
        folder = self.roots.temp / "hash" / cli_id / "tasks"
        folder.mkdir(parents=True)
        output = folder / "x.output"
        output.write_text("line\n")
        os.utime(output, (written_at, written_at))


class ScanTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.layout = Layout(Path(self.tmp.name))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def working(self) -> dict[str, activity.Session]:
        return {s.local_id: s for s in activity.scan(self.layout.roots, NOW)}

    def test_recent_transcript_entry_is_working(self) -> None:
        self.layout.session("local_a", "cli-a")
        self.layout.transcript("cli-a", entry_at=NOW - 10, written_at=NOW - 10)
        self.assertEqual(self.working()["local_a"].reasons, ["transcript"])

    def test_rewritten_old_transcript_is_idle(self) -> None:
        """The app rewrites old transcripts: a fresh file time with an old newest entry is idle."""
        self.layout.session("local_a", "cli-a")
        self.layout.transcript("cli-a", entry_at=NOW - 9 * 86400, written_at=NOW - 5)
        self.assertNotIn("local_a", self.working())

    def test_running_subagent_counts_after_the_turn_ended(self) -> None:
        self.layout.session("local_a", "cli-a")
        self.layout.transcript("cli-a", entry_at=NOW - 3600, written_at=NOW - 3600)
        self.layout.subagent("cli-a", "one", finished=None, written_at=NOW - 30)
        self.layout.subagent("cli-a", "two", finished=False, written_at=NOW - 300)
        self.assertEqual(self.working()["local_a"].subagents, 2)

    def test_finished_subagent_is_not_counted(self) -> None:
        self.layout.session("local_a", "cli-a")
        self.layout.subagent("cli-a", "one", finished=True, written_at=NOW - 5)
        self.assertNotIn("local_a", self.working())

    def test_subagent_left_by_a_crash_is_not_counted(self) -> None:
        self.layout.session("local_a", "cli-a")
        self.layout.subagent("cli-a", "one", finished=None, written_at=NOW - 3 * 3600)
        self.assertNotIn("local_a", self.working())

    def test_background_task_output_counts(self) -> None:
        self.layout.session("local_a", "cli-a")
        self.layout.task("cli-a", written_at=NOW - 20)
        self.assertEqual(self.working()["local_a"].tasks, 1)

    def test_archived_session_is_skipped(self) -> None:
        self.layout.session("local_a", "cli-a", is_archived=True)
        self.layout.transcript("cli-a", entry_at=NOW - 5, written_at=NOW - 5)
        self.assertNotIn("local_a", self.working())

    def test_unchanged_records_are_not_read_again(self) -> None:
        """Invariant: a scan reads only the session records that changed since the last scan.

        Every 3 s the bar re-parsed every record the app ever wrote (337 records, 16.9 MB,
        about 0.4 s a scan, measured 2026-11-29). A changed record is still read.
        Red proof 2026-11-29 against the pre-fix activity.py (snapshot of 48ae74c): fails on
        `assertEqual(read, [])` with both records read again, because read_sessions parsed
        every file on every scan.
        """
        self.layout.session("local_a", "cli-a")
        self.layout.session("local_b", "cli-b")
        self.layout.transcript("cli-a", entry_at=NOW - 10, written_at=NOW - 10)
        self.working()
        read: list[str] = []
        real = Path.read_text

        def counting(path: Path, *args, **kwargs) -> str:
            if path.name.startswith("local_"):
                read.append(path.name)
            return real(path, *args, **kwargs)

        Path.read_text = counting
        try:
            self.assertIn("local_a", self.working())
            self.assertEqual(read, [])
            self.layout.session("local_a", "cli-a", is_archived=True)
            self.assertNotIn("local_a", self.working())
            self.assertEqual(read, ["local_a.json"])
        finally:
            Path.read_text = real

    def test_a_failed_read_is_retried_on_the_next_scan(self) -> None:
        """Invariant: a record that could not be read (a file briefly in use) is read again next scan.

        Red proof 2026-11-29 against the pass-1 snapshot of activity.py (FIX-008 as first
        written): fails on the second `assertIn` with local_a still missing, because the cache
        stored the failed read under the file's unchanged stat (FA-1-1).
        """
        self.layout.session("local_a", "cli-a")
        self.layout.transcript("cli-a", entry_at=NOW - 10, written_at=NOW - 10)
        real = Path.read_text

        def busy(path: Path, *args, **kwargs) -> str:
            if path.name == "local_a.json":
                raise PermissionError(13, "in use")
            return real(path, *args, **kwargs)

        Path.read_text = busy
        try:
            self.assertNotIn("local_a", self.working())
        finally:
            Path.read_text = real
        self.assertIn("local_a", self.working())

    def test_an_undecodable_record_is_skipped_alone(self) -> None:
        """Invariant: a record that is not UTF-8 (a read cut inside a character) costs only itself.

        Red proof 2026-11-29 against the pass-2 snapshot of activity.py (the FA-1-1 repair):
        fails on `self.fail` with "'utf-8' codec can't decode byte 0xc3", the whole scan lost,
        because the read had moved outside the ValueError guard (FA-2-1).
        """
        self.layout.session("local_a", "cli-a")
        self.layout.transcript("cli-a", entry_at=NOW - 10, written_at=NOW - 10)
        (self.layout.roots.sessions / "a" / "b" / "local_bad.json").write_bytes(b'{"sessionId": "caf\xc3')
        try:
            found = self.working()
        except UnicodeDecodeError as err:
            self.fail(f"one undecodable record failed the whole scan: {err}")
        self.assertIn("local_a", found)

    def test_records_that_are_not_objects_cost_only_themselves(self) -> None:
        """Invariant: a session record or subagent meta holding valid JSON that is not an object
        (a list, null) is skipped like any other non-record; the scan of the rest goes on.

        Red proof 2026-11-29 against the pre-fix activity.py (snapshot of f748774): fails on
        `self.fail` with "'list' object has no attribute 'get'", the whole scan lost, because
        parse_record and is_finished called .get on whatever json.loads returned (DAT-001).
        """
        self.layout.session("local_a", "cli-a")
        self.layout.transcript("cli-a", entry_at=NOW - 10, written_at=NOW - 10)
        (self.layout.roots.sessions / "a" / "b" / "local_bad.json").write_text("[]")
        self.layout.session("local_s", "cli-s")
        self.layout.subagent("cli-s", "one", finished=None, written_at=NOW - 30)
        (self.layout.roots.projects / "proj" / "cli-s" / "subagents" / "agent-one.meta.json").write_text("null")
        try:
            found = self.working()
        except AttributeError as err:
            self.fail(f"a non-object record failed the whole scan: {err}")
        self.assertIn("local_a", found)
        self.assertEqual(found["local_s"].subagents, 1)

    def test_report_lists_every_unarchived_session(self) -> None:
        """Invariant: the report names every unarchived session with its transcript ids, idle or not,
        so the mod can tell a session past the app's 50-row list from one archived or gone.

        Red proof 2026-11-29 against the pass-2 snapshot of activity.py: fails on
        `assertEqual` with no "sessions" key, because report() wrote only the working ones
        (FA-2-1).
        """
        self.layout.session("local_a", "cli-a")
        self.layout.session("local_idle", "cli-idle")
        self.layout.session("local_old", "cli-old", is_archived=True)
        self.layout.transcript("cli-a", entry_at=NOW - 10, written_at=NOW - 10)
        out = activity.report(self.layout.roots, NOW)
        self.assertEqual(sorted((s["sessionId"], s["cliIds"]) for s in out.get("sessions", [])),
                         [("local_a", ["cli-a"]), ("local_idle", ["cli-idle"])])
        self.assertEqual([w["sessionId"] for w in out["working"]], ["local_a"])

    def test_a_waiting_input_file_is_not_a_second_record(self) -> None:
        """Invariant: each session is reported once, from its record, with its transcript ids.

        The app keeps a file of the same name in a waiting-input folder below the records
        (keys cleanShutdown, entries, savedAt, sessionId and v; seen 2026-11-29). Read as a
        record it lists the session a second time with no transcript ids, and the mod, which
        keeps the last entry per id, could no longer tell the controller from another session
        (the bar log: "refusing to send a message to the current session").
        """
        self.layout.session("local_me", "cli-me")
        waiting = self.layout.roots.sessions / "a" / "b" / "waiting-input"
        waiting.mkdir()
        draft = {"cleanShutdown": True, "entries": [], "savedAt": 1, "sessionId": "local_me", "v": 1}
        (waiting / "local_me.json").write_text(json.dumps(draft))
        out = activity.report(self.layout.roots, NOW)
        self.assertEqual([(s["sessionId"], s["cliIds"]) for s in out["sessions"]], [("local_me", ["cli-me"])])

    def test_a_newest_record_longer_than_the_tail_still_counts(self) -> None:
        """Invariant: a transcript whose newest record is longer than TAIL_BYTES still dates its last entry.

        Red proof 2026-11-29 against activity.py at 549f1fb: fails on `assertIn` with local_a
        missing, because last_entry_time read only the last 64 KiB, found no whole line, and
        returned 0.0 (DAT-002).
        """
        self.layout.session("local_a", "cli-a")
        path = self.layout.roots.projects / "proj" / "cli-a.jsonl"
        big = {"type": "user", "x": "A" * 70_000, "timestamp": stamp(NOW - 10)}
        old = {"type": "user", "timestamp": stamp(NOW - 9000)}
        path.write_text("\n".join([json.dumps(old), json.dumps(big), ""]))
        os.utime(path, (NOW - 10, NOW - 10))
        self.assertIn("local_a", self.working())

    def test_a_known_record_that_fails_to_reread_keeps_its_session(self) -> None:
        """Invariant: a record the scan knew, rewritten and briefly unreadable, keeps its session for that scan.

        Red proof 2026-11-29 against activity.py at 549f1fb: fails on the second `assertIn`
        with local_a missing, because read_sessions dropped a path whose re-read raised
        OSError although its last good record was in hand (DAT-003).
        """
        self.layout.session("local_a", "cli-a")
        self.layout.transcript("cli-a", entry_at=NOW - 10, written_at=NOW - 10)
        self.assertIn("local_a", self.working())
        record = self.layout.roots.sessions / "a" / "b" / "local_a.json"
        record.write_text(record.read_text() + " ")
        real = Path.read_text

        def busy(path: Path, *args, **kwargs) -> str:
            if path.name == "local_a.json":
                raise PermissionError(13, "in use")
            return real(path, *args, **kwargs)

        Path.read_text = busy
        try:
            self.assertIn("local_a", self.working())
        finally:
            Path.read_text = real

    def test_readme_states_the_scanner_windows(self) -> None:
        """Invariant: the README's 2 and 10 minutes are RECENT_SECONDS and SUBAGENT_STALE_SECONDS.

        Red proof 2026-11-29 by mutation: RECENT_SECONDS = 180.0 fails on the first
        `assertIn` ("3 minutes" not in the README) (CODE-003).
        """
        readme = (Path(__file__).parent.parent / "README.md").read_text(encoding="utf-8")
        self.assertIn(f"in the last {int(activity.RECENT_SECONDS // 60)} minutes", readme)
        self.assertIn(f"({int(activity.SUBAGENT_STALE_SECONDS // 60)} for a subagent", readme)

    def test_missing_layout_finds_nothing(self) -> None:
        roots = activity.Roots(Path(self.tmp.name) / "no", Path(self.tmp.name) / "no", Path(self.tmp.name) / "no")
        self.assertEqual(activity.scan(roots, time.time()), [])


if __name__ == "__main__":
    unittest.main()
