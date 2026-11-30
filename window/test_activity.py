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


def prompt(at: float) -> dict:
    return {"type": "user", "timestamp": stamp(at), "message": {"role": "user", "content": "Go on."}}


def result(at: float) -> dict:
    content = [{"type": "tool_result", "tool_use_id": "u1", "content": "ok"}]
    return {"type": "user", "timestamp": stamp(at), "message": {"role": "user", "content": content}}


def answer(at: float, text: str, stop_reason: str = "end_turn") -> dict:
    message = {"role": "assistant", "stop_reason": stop_reason, "content": [{"type": "text", "text": text}]}
    return {"type": "assistant", "timestamp": stamp(at), "message": message}


def tool_use(at: float, name: str, given: dict) -> dict:
    content = [{"type": "tool_use", "id": "u1", "name": name, "input": given}]
    return {"type": "assistant", "timestamp": stamp(at), "message": {"role": "assistant", "stop_reason": "tool_use", "content": content}}


def ask(at: float) -> dict:
    return tool_use(at, "AskUserQuestion", {"questions": []})


def wrap_up(at: float, **given) -> dict:
    return tool_use(at, activity.WRAP_UP, {"recap": "Done.", **given})


class Layout:
    def __init__(self, root: Path) -> None:
        self.roots = activity.Roots(root / "sessions", root / "projects", root / "temp")
        self.bridge = root / "bridge"
        for path in (self.roots.sessions / "a" / "b", self.roots.projects / "proj", self.roots.temp / "hash", self.bridge):
            path.mkdir(parents=True)

    def session(self, local_id: str, cli_id: str, is_archived: bool = False, title: str = "") -> None:
        record = {"sessionId": local_id, "cliSessionId": cli_id, "isArchived": is_archived, "title": title}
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

    def conversation(self, cli_id: str, entries: list[dict], written_at: float = NOW - 30) -> None:
        """A transcript of main-thread entries, oldest first, between bookkeeping lines the scan skips."""
        path = self.roots.projects / "proj" / f"{cli_id}.jsonl"
        lines = [json.dumps({"type": "queue-operation"})]
        for entry in entries:
            lines += [json.dumps(entry), json.dumps({"type": "api-request", "timestamp": entry["timestamp"]})]
        path.write_text("\n".join(lines) + "\n")
        os.utime(path, (written_at, written_at))

    def mark(self, cli_id: str, since: float | None, reason: str | None = None, kind: str = "call") -> None:
        mark = {"since": None if since is None else int(since * 1000), "reason": reason, "kind": kind}
        (self.bridge / f"waiting-{cli_id}.json").write_text(json.dumps(mark))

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

    def waiting(self, wait_hours: float = activity.WAIT_HOURS) -> list[dict]:
        return activity.report(self.layout.roots, NOW, self.layout.bridge, wait_hours)["waiting"]

    def test_an_open_question_waits_from_when_it_was_asked(self) -> None:
        """Invariant: a conversation whose last entry asks the person (AskUserQuestion) waits since that entry.

        Red proof 2026-11-30 by mutation of activity.classify: the PERSON_TOOLS loop removed
        fails on `assertEqual` with [] (the open question read as a running tool call).
        """
        self.layout.session("local_a", "cli-a", title="Pick a colour")
        self.layout.conversation("cli-a", [prompt(NOW - 300), ask(NOW - 240)])
        self.assertEqual(self.waiting(), [{"sessionId": "local_a", "title": "Pick a colour",
                                           "since": int((NOW - 240) * 1000), "reason": "question"}])

    def test_a_finished_turn_does_not_wait(self) -> None:
        """Invariant: a turn that ended with a statement and a wrap-up that asks nothing is not waiting.

        Red proof 2026-11-30 by mutation of activity.classify: the wrap-up test reduced to
        `given.get("ask") or True` fails on `assertEqual` with local_a listed as "wrap-up".
        """
        self.layout.session("local_a", "cli-a")
        self.layout.conversation("cli-a", [prompt(NOW - 300), wrap_up(NOW - 200), result(NOW - 199), answer(NOW - 190, "The fix is in.")])
        self.assertEqual(self.waiting(), [])

    def test_a_wrap_up_question_waits_from_the_end_of_the_turn(self) -> None:
        """Invariant: a turn whose wrap-up asked something or said it was blocked waits since its last entry.

        Red proof 2026-11-30 by mutation of activity.classify: the wrap-up loop removed fails
        on the first `assertEqual` with [] (the answer ends on a statement).
        """
        self.layout.session("local_a", "cli-a")
        self.layout.session("local_b", "cli-b")
        self.layout.conversation("cli-a", [prompt(NOW - 300), wrap_up(NOW - 200, ask="Push it?"), result(NOW - 199), answer(NOW - 190, "Done.")])
        self.layout.conversation("cli-b", [prompt(NOW - 300), wrap_up(NOW - 100, blocked=True), result(NOW - 99), answer(NOW - 90, "I need the key.")])
        self.assertEqual([(w["sessionId"], w["since"], w["reason"]) for w in self.waiting()],
                         [("local_a", int((NOW - 190) * 1000), "wrap-up"), ("local_b", int((NOW - 90) * 1000), "wrap-up")])

    def test_a_question_from_an_earlier_turn_no_longer_waits(self) -> None:
        """Invariant: only the last turn's wrap-up counts; the person's next prompt answered the earlier one.

        Red proof 2026-11-30 by mutation of activity.classify: `start = -1` (search the whole
        tail) fails on `assertEqual` with local_a listed as "wrap-up".
        """
        self.layout.session("local_a", "cli-a")
        self.layout.conversation("cli-a", [prompt(NOW - 900), wrap_up(NOW - 800, ask="Push it?"), result(NOW - 799),
                                           answer(NOW - 790, "Done."), prompt(NOW - 300), answer(NOW - 200, "Pushed.")])
        self.assertEqual(self.waiting(), [])

    def test_a_reply_ending_in_a_question_waits(self) -> None:
        """Invariant: an answer whose last line asks something waits; a question mark inside a statement does not.

        Red proof 2026-11-30 by mutation of activity.ends_with_question: testing `"?" in`
        the whole text fails on `assertEqual` with local_b listed as well.
        """
        self.layout.session("local_a", "cli-a")
        self.layout.session("local_b", "cli-b")
        self.layout.conversation("cli-a", [prompt(NOW - 300), answer(NOW - 200, "Two ways.\n\n**Shall I open the PR?**\n")])
        self.layout.conversation("cli-b", [prompt(NOW - 300), answer(NOW - 200, 'I read "why?" in the log.\n\nIt was fine.')])
        self.assertEqual([(w["sessionId"], w["reason"]) for w in self.waiting()], [("local_a", "reply")])

    def test_a_working_session_does_not_wait(self) -> None:
        """Invariant: a turn in progress (a tool running, a tool result just in) is working, not waiting.

        Red proof 2026-11-30 by mutation of activity.classify: the `stop_reason != "end_turn"`
        return removed fails on `assertEqual` with local_a listed (its text ends in "?").
        """
        self.layout.session("local_a", "cli-a")
        self.layout.session("local_b", "cli-b")
        running = answer(NOW - 20, "Is the build green?", stop_reason="tool_use")
        running["message"]["content"].append({"type": "tool_use", "name": "Bash", "input": {}})
        self.layout.conversation("cli-a", [prompt(NOW - 300), running])
        self.layout.conversation("cli-b", [prompt(NOW - 300), ask(NOW - 60), result(NOW - 10)])
        self.assertEqual(self.waiting(), [])

    def test_the_session_s_own_word_wins_over_its_transcript(self) -> None:
        """Invariant: where the mod wrote waiting-<id>.json, its state decides, transcript or not.

        A permission dialog leaves no transcript entry; only the mod sees it.
        Red proof 2026-11-30 by mutation of activity.find_waiting: `marked = []` (marks
        ignored) fails on `assertEqual` with local_a listed from its transcript and local_b missing.
        """
        self.layout.session("local_a", "cli-a")
        self.layout.session("local_b", "cli-b")
        self.layout.conversation("cli-a", [prompt(NOW - 300), ask(NOW - 240)])
        self.layout.mark("cli-a", None)
        self.layout.conversation("cli-b", [prompt(NOW - 300), answer(NOW - 200, "Running it.", stop_reason="tool_use")])
        self.layout.mark("cli-b", NOW - 45, "permission")
        self.assertEqual([(w["sessionId"], w["since"], w["reason"]) for w in self.waiting()],
                         [("local_b", int((NOW - 45) * 1000), "permission")])

    def test_waits_older_than_the_window_are_left_out_and_the_rest_come_oldest_first(self) -> None:
        """Invariant: only waits younger than wait_hours are listed, the oldest first.

        Red proof 2026-11-30 by mutation of activity.find_waiting: `and w[0] >= since_at_least`
        removed fails on the first `assertEqual` with local_old listed first; the final
        `sorted(...)` removed fails on the second with the records' order
        ['local_mid', 'local_new', 'local_old'].
        """
        for name, age in (("new", 60), ("old", 9 * 3600), ("mid", 3600)):
            self.layout.session(f"local_{name}", f"cli-{name}")
            self.layout.conversation(f"cli-{name}", [prompt(NOW - age - 10), ask(NOW - age)])
        self.assertEqual([w["sessionId"] for w in self.waiting()], ["local_mid", "local_new"])
        self.assertEqual([w["sessionId"] for w in self.waiting(wait_hours=10)], ["local_old", "local_mid", "local_new"])

    def test_a_wrap_up_far_above_the_tail_is_still_found(self) -> None:
        """Invariant: the turn's wrap-up counts however far above the last entry it sits, up to WAIT_TAIL_MAX_BYTES.

        Red proof 2026-11-30 by mutation of activity.transcript_wait: returning classify() on
        the first window fails on `assertEqual` with [] (the 200 KB tool result between the
        wrap-up and the answer kept the wrap-up out of the 64 KiB tail).
        """
        self.layout.session("local_a", "cli-a")
        big = result(NOW - 199)
        big["message"]["content"][0]["content"] = "x" * 200_000
        self.layout.conversation("cli-a", [prompt(NOW - 300), wrap_up(NOW - 200, ask="Push it?"), big, answer(NOW - 190, "Done.")])
        self.assertEqual([w["reason"] for w in self.waiting()], ["wrap-up"])

    def test_readme_states_the_waiting_window(self) -> None:
        """Invariant: the README's waiting window is WAIT_HOURS.

        Red proof 2026-11-30 by mutation: WAIT_HOURS = 12 fails on `assertIn` ("12 hours"
        not in the README).
        """
        readme = (Path(__file__).parent.parent / "README.md").read_text(encoding="utf-8")
        self.assertIn(f"in the last {activity.WAIT_HOURS} hours", readme)

    def test_missing_layout_finds_nothing(self) -> None:
        roots = activity.Roots(Path(self.tmp.name) / "no", Path(self.tmp.name) / "no", Path(self.tmp.name) / "no")
        self.assertEqual(activity.scan(roots, time.time()), [])



def turn_end(at: float) -> dict:
    return {"type": "system", "subtype": "stop_hook_summary", "timestamp": stamp(at)}


def queued(at: float, operation: str = "enqueue") -> dict:
    return {"type": "queue-operation", "operation": operation, "timestamp": stamp(at)}


class StuckTest(unittest.TestCase):
    """A session whose turn ended and whose queue then stopped moving is listed as stuck.

    The fixture copies the shape of the freeze seen on 2026-11-30: the turn ended, an item was
    queued 54 s later, the user's edits to queued messages showed as dequeue and enqueue pairs,
    and no user or assistant entry followed for 29 minutes. The real transcript, cut during the
    freeze, gave 20:04:43, the moment the first item was queued.

    Red proof, recorded 2026-11-30 on a scratch copy of activity.py:
    - find_waiting() without the stuck branch: test_a_frozen_queue_is_listed_as_stuck fails, [] listed.
    - transcript_stuck() not resetting on a user or assistant entry: test_a_taken_item_is_not_stuck fails.
    - transcript_stuck() ignoring dequeue: test_items_taken_back_are_not_stuck fails.
    - find_waiting() without the STUCK_SECONDS age test: test_a_queue_only_seconds_old_is_not_stuck fails.
    - transcript_stuck() counting enqueues while a turn runs: test_a_long_tool_call_is_not_stuck fails.
    """

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.layout = Layout(Path(self.tmp.name))
        self.layout.session("local_a", "cli-a", title="A")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def stuck(self, entries: list[dict]) -> list[dict]:
        self.layout.conversation("cli-a", entries)
        waiting = activity.report(self.layout.roots, NOW, self.layout.bridge)["waiting"]
        return [w for w in waiting if w["reason"] == "stuck"]

    def frozen(self) -> list[dict]:
        return [
            {"type": "assistant", "timestamp": stamp(NOW - 1801)},
            turn_end(NOW - 1800),
            queued(NOW - 1746),
            queued(NOW - 1582),
            queued(NOW - 1340, "dequeue"),
            queued(NOW - 1339),
        ]

    def test_a_frozen_queue_is_listed_as_stuck(self) -> None:
        self.assertEqual(self.stuck(self.frozen()),
                         [{"sessionId": "local_a", "title": "A", "since": int((NOW - 1746) * 1000), "reason": "stuck"}])

    def test_a_taken_item_is_not_stuck(self) -> None:
        self.assertEqual(self.stuck(self.frozen() + [{"type": "user", "timestamp": stamp(NOW - 1330)}]), [])

    def test_items_taken_back_are_not_stuck(self) -> None:
        entries = [turn_end(NOW - 1800), queued(NOW - 1700), queued(NOW - 1690, "dequeue")]
        self.assertEqual(self.stuck(entries), [])

    def test_a_queue_only_seconds_old_is_not_stuck(self) -> None:
        self.assertEqual(self.stuck([turn_end(NOW - 100), queued(NOW - 60)]), [])

    def test_a_long_tool_call_is_not_stuck(self) -> None:
        """A message queued behind a turn still running is waiting its turn, not stuck."""
        entries = [{"type": "assistant", "timestamp": stamp(NOW - 1800)}, queued(NOW - 1700)]
        self.assertEqual(self.stuck(entries), [])

    def test_readme_states_the_stuck_window(self) -> None:
        readme = (Path(__file__).parent.parent / "README.md").read_text(encoding="utf-8")
        self.assertIn(f"not taken for {int(activity.STUCK_SECONDS // 60)} minutes", readme)


if __name__ == "__main__":
    unittest.main()
