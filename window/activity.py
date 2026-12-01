"""Find Claude desktop sessions that are working, including after their turn has ended.

The app's own session list marks a session running only while a turn is in progress, so a
session whose subagents or background tasks are still going reads as idle. This scanner
reads the files those keep writing:

- the app's session record (Claude-Data/<profile>/claude-code-sessions/*/*/local_*.json),
  which links a desktop session id to its transcript id (cliSessionId);
- the transcript, ~/.claude/projects/<folder>/<cliSessionId>.jsonl;
- subagent logs, ~/.claude/projects/<folder>/<cliSessionId>/subagents/agent-*.jsonl, with
  a .meta.json that says "finished": true once the subagent is done;
- background task output, %TEMP%/claude/<hash>/<cliSessionId>/tasks/*.output.

These are the app's internal files (layout observed 2026-11-29, Claude Code 2.1.330), not
a public interface: a layout change makes the scan find nothing, with one exception: a
subagent whose .meta.json is missing or has no "finished" key counts as running until its
log is SUBAGENT_STALE_SECONDS old.

A session waits on the user when it has a question, a plan or a permission dialog open, or
ended its turn asking something. The mod in each session writes that state to
<bridge>/waiting-<cliSessionId>.json; neither the session tools nor the record carry it
(checked 2026-11-30: list_sessions and get_session report only isRunning, and the record's
interruptedAwaitingPerson was null in all 193 records). A session whose mod never wrote the
file (an older plugin) is judged from its transcript instead, which cannot show a
permission dialog: that leaves no entry until it is answered.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from dataclasses import dataclass, field
from pathlib import Path

RECENT_SECONDS = 120.0
SUBAGENT_STALE_SECONDS = 600.0
TAIL_BYTES = 65536
# A turn's wrap-up call can sit far above its last line: tool results and the app's own
# request records come between (one session's last turn spanned 1.2 MB, seen 2026-11-30).
WAIT_TAIL_MAX_BYTES = 4 * 1024 * 1024
WAIT_HOURS = 8
# An idle session takes a queued item within a second (enqueue 20:33:02, taken 20:33:03 on
# 2026-11-30); the freeze seen that day left one untaken for 29 minutes.
STUCK_SECONDS = 180.0
STUCK_TAIL_BYTES = 262_144
PERSON_TOOLS = {"AskUserQuestion": "question", "ExitPlanMode": "plan"}
WRAP_UP = "mcp__ccd_turn__wrap_up"


@dataclass
class Session:
    local_id: str
    cli_ids: set[str]
    is_archived: bool
    title: str = ""
    last_write: float = 0.0
    subagents: int = 0
    tasks: int = 0
    reasons: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Roots:
    sessions: Path
    projects: Path
    temp: Path


def first_existing(candidates: list[Path]) -> Path:
    return next((path for path in candidates if path.is_dir()), candidates[0] if candidates else Path("missing"))


def is_own(path: Path) -> bool:
    """False for an existing folder another user owns (a world-writable /tmp entry); True where uids do not apply."""
    try:
        owner = path.stat().st_uid
    except OSError:
        return True
    return not hasattr(os, "getuid") or owner == os.getuid()


def default_roots(platform: str = sys.platform, env: dict | None = None, home: Path | None = None) -> Roots:
    """The app's folders. Windows layout observed 2026-11-29; the macOS ones are best guesses."""
    env = dict(os.environ) if env is None else env
    home = Path.home() if home is None else home
    if platform == "darwin":
        support = home / "Library" / "Application Support"
        sessions = sorted(support.glob("Claude-Data/*/claude-code-sessions")) + [support / "Claude" / "claude-code-sessions"]
        temps = [Path(env.get("TMPDIR", "/tmp")) / "claude", Path("/tmp/claude"), Path("/private/tmp/claude")]
        temps = [path for path in temps if is_own(path)]
    else:
        local = Path(env.get("LOCALAPPDATA", ""))
        sessions = sorted((local / "Claude-Data").glob("claude_*/claude-code-sessions"))
        temps = [Path(env.get("TEMP", "")) / "claude"]
    return Roots(sessions=first_existing(sessions), projects=home / ".claude" / "projects", temp=first_existing(temps))


def mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def newest_stamp(text: str) -> float | None:
    for line in reversed(text.splitlines()):
        try:
            stamp = json.loads(line).get("timestamp")
        except (ValueError, AttributeError):
            continue
        if isinstance(stamp, str):
            try:
                return datetime.fromisoformat(stamp).timestamp()
            except ValueError:
                continue
    return None


def last_entry_time(path: Path) -> float:
    """The newest entry's own timestamp: the app rewrites old transcripts without adding work.

    Reads the last TAIL_BYTES, and further back while no entry there carries a timestamp
    (a newest record longer than the tail is one partial line).
    """
    window = TAIL_BYTES
    try:
        size = path.stat().st_size
        with path.open("rb") as handle:
            while True:
                handle.seek(max(0, size - window))
                stamp = newest_stamp(handle.read().decode("utf-8", errors="replace"))
                if stamp is not None or window >= size:
                    return stamp or 0.0
                window *= 4
    except OSError:
        return 0.0


Record = tuple[str, frozenset[str], bool, str]

# path -> ((st_mtime_ns, st_size), parsed record or None): the app keeps every record it
# ever wrote, so a scan re-parses only the files whose stat changed since the last one.
_records: dict[Path, tuple[tuple[int, int], Record | None]] = {}


def parse_record(path: Path) -> Record | None:
    """The record's fields, None for a file that is not one; an OSError (a file briefly in use) propagates."""
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return None
    if not isinstance(record, dict):
        return None
    local_id = record.get("sessionId")
    if not isinstance(local_id, str):
        return None
    cli_ids = frozenset(
        value
        for value in (record.get("cliSessionId"), record.get("lastAssistantCliSessionId"))
        if isinstance(value, str) and value
    )
    title = record.get("title")
    return local_id, cli_ids, bool(record.get("isArchived")), title if isinstance(title, str) else ""


# Records sit two folders below the root; deeper folders hold other files under the same
# names (waiting-input/local_*.json, a saved prompt draft; layout seen 2026-11-29).
RECORD_DEPTH = 2


def record_files(root: Path):
    """Each local_*.json two folders below root with its stat, from the directory listing (no stat call per file on Windows)."""
    folders = [(root, 0)]
    while folders:
        folder, depth = folders.pop()
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        for entry in entries:
            if entry.is_dir(follow_symlinks=False):
                if depth < RECORD_DEPTH:
                    folders.append((Path(entry.path), depth + 1))
            elif depth == RECORD_DEPTH and entry.name.startswith("local_") and entry.name.endswith(".json"):
                try:
                    yield Path(entry.path), entry.stat()
                except OSError:
                    continue


def read_sessions(root: Path) -> list[Session]:
    found: list[Session] = []
    seen: dict[Path, tuple[tuple[int, int], Record | None]] = {}
    for path, stat in record_files(root):
        key = (stat.st_mtime_ns, stat.st_size)
        cached = _records.get(path)
        if cached is None or cached[0] != key:
            try:
                cached = (key, parse_record(path))
            except OSError:
                if cached is None:
                    continue
        seen[path] = cached
        record = cached[1]
        if record is not None:
            found.append(Session(record[0], set(record[1]), record[2], record[3]))
    _records.clear()
    _records.update(seen)
    return found


def index_children(root: Path) -> dict[str, list[Path]]:
    """Map a child name to every path with that name one level below each folder of root."""
    index: dict[str, list[Path]] = {}
    try:
        folders = [entry for entry in os.scandir(root) if entry.is_dir()]
    except OSError:
        return index
    for folder in folders:
        try:
            children = list(os.scandir(folder.path))
        except OSError:
            continue
        for child in children:
            index.setdefault(child.name, []).append(Path(child.path))
    return index


def subagent_logs(folder: Path) -> list[tuple[Path, float]]:
    """Each agent-*.jsonl in folder with its mtime, from the directory listing."""
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return []
    logs = []
    for entry in entries:
        if entry.name.startswith("agent-") and entry.name.endswith(".jsonl"):
            try:
                logs.append((Path(entry.path), entry.stat().st_mtime))
            except OSError:
                continue
    return logs


def is_finished(meta: Path) -> bool:
    try:
        data = json.loads(meta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and data.get("finished") is True


def scan(roots: Roots, now: float, sessions: list[Session] | None = None) -> list[Session]:
    projects = index_children(roots.projects)
    temp = index_children(roots.temp)
    working: list[Session] = []
    for session in read_sessions(roots.sessions) if sessions is None else sessions:
        if session.is_archived:
            continue
        for cli_id in session.cli_ids:
            for transcript in projects.get(f"{cli_id}.jsonl", []):
                if now - mtime(transcript) <= RECENT_SECONDS:
                    session.last_write = max(session.last_write, last_entry_time(transcript))
            for folder in projects.get(cli_id, []):
                for log, written in subagent_logs(folder / "subagents"):
                    if now - written > SUBAGENT_STALE_SECONDS:
                        continue
                    if not is_finished(log.with_name(log.name[: -len(".jsonl")] + ".meta.json")):
                        session.subagents += 1
            for folder in temp.get(cli_id, []):
                for output in (folder / "tasks").glob("*.output"):
                    if now - mtime(output) <= RECENT_SECONDS:
                        session.tasks += 1
        if now - session.last_write <= RECENT_SECONDS:
            session.reasons.append("transcript")
        if session.subagents:
            session.reasons.append(f"{session.subagents} subagents")
        if session.tasks:
            session.reasons.append(f"{session.tasks} tasks")
        if session.reasons:
            working.append(session)
    return working


Wait = tuple[float, str]


def stamp_of(entry: dict) -> float:
    try:
        return datetime.fromisoformat(entry["timestamp"]).timestamp()
    except (KeyError, TypeError, ValueError):
        return 0.0


def blocks(entry: dict) -> list:
    content = (entry.get("message") or {}).get("content")
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def is_prompt(entry: dict) -> bool:
    """A user entry the person (or another session) typed, as against a tool result."""
    if entry.get("type") != "user":
        return False
    content = (entry.get("message") or {}).get("content")
    return isinstance(content, str) or any(b.get("type") != "tool_result" for b in blocks(entry))


def main_entries(text: str) -> list[dict]:
    entries = []
    for line in text.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and entry.get("type") in ("user", "assistant") and not entry.get("isSidechain"):
            entries.append(entry)
    return entries


def ends_with_question(entry: dict) -> bool:
    texts = [b.get("text") for b in blocks(entry) if b.get("type") == "text" and isinstance(b.get("text"), str)]
    lines = [line for line in (texts[-1] if texts else "").splitlines() if line.strip()]
    return bool(lines) and lines[-1].strip().rstrip("*_`").endswith("?")


def classify(entries: list[dict]) -> Wait | None:
    """Whether the conversation ends waiting on the user, and since when; entries oldest first."""
    if not entries or entries[-1].get("type") != "assistant":
        return None
    last = entries[-1]
    for block in blocks(last):
        if block.get("type") == "tool_use" and block.get("name") in PERSON_TOOLS:
            return stamp_of(last), PERSON_TOOLS[block["name"]]
    if (last.get("message") or {}).get("stop_reason") != "end_turn":
        return None
    start = max((i for i, e in enumerate(entries) if is_prompt(e)), default=-1)
    for entry in entries[start + 1 :]:
        for block in blocks(entry):
            given = block.get("input") if isinstance(block.get("input"), dict) else {}
            if block.get("type") == "tool_use" and block.get("name") == WRAP_UP and (given.get("ask") or given.get("blocked") is True):
                return stamp_of(last), "wrap-up"
    return (stamp_of(last), "reply") if ends_with_question(last) else None


def transcript_wait(path: Path) -> Wait | None:
    """classify() over the transcript's tail, read further back until it holds the turn's start."""
    window = TAIL_BYTES
    try:
        size = path.stat().st_size
        with path.open("rb") as handle:
            while True:
                handle.seek(max(0, size - window))
                entries = main_entries(handle.read().decode("utf-8", errors="replace"))
                if any(is_prompt(e) for e in entries) or window >= min(size, WAIT_TAIL_MAX_BYTES):
                    return classify(entries)
                window *= 4
    except OSError:
        return None


# path -> ((st_mtime_ns, st_size), wait): a session waiting for days keeps an unchanged
# transcript, so each scan re-reads only the transcripts that changed.
_waits: dict[Path, tuple[tuple[int, int], Wait | None]] = {}


def cached_wait(path: Path, seen: dict[Path, tuple[tuple[int, int], Wait | None]]) -> Wait | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    key = (stat.st_mtime_ns, stat.st_size)
    cached = _waits.get(path)
    if cached is None or cached[0] != key:
        cached = (key, transcript_wait(path))
    seen[path] = cached
    return cached[1]


def transcript_stuck(path: Path) -> float | None:
    """When an idle session's queue stopped moving, or None.

    The signature seen on 2026-11-30: the turn ended (a stop_hook_summary entry), items were
    queued after it, and no user or assistant entry ever followed, only more queue operations
    (an edit to a queued message shows as a dequeue and an enqueue). A session busy in a long
    tool call does not match, since its turn has not ended.
    """
    try:
        with path.open("rb") as handle:
            handle.seek(max(0, path.stat().st_size - STUCK_TAIL_BYTES))
            tail = handle.read().decode("utf-8", errors="replace")
    except OSError:
        return None
    idle = False
    pending = 0
    first: float | None = None
    for line in tail.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict):
            continue
        kind = entry.get("type")
        if kind in ("user", "assistant"):
            idle, pending, first = False, 0, None
        elif kind == "system" and entry.get("subtype") == "stop_hook_summary":
            idle, pending, first = True, 0, None
        elif kind == "queue-operation" and idle:
            operation = entry.get("operation")
            if operation == "enqueue":
                pending += 1
                if first is None:
                    first = entry_time(entry)
            elif operation == "dequeue" and pending > 0:
                pending -= 1
    return first if idle and pending > 0 else None


# path -> ((st_mtime_ns, st_size), since): a stuck transcript does not change, so each scan
# re-reads only the transcripts that did.
_stucks: dict[Path, tuple[tuple[int, int], float | None]] = {}


def cached_stuck(path: Path, seen: dict[Path, tuple[tuple[int, int], float | None]]) -> float | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    key = (stat.st_mtime_ns, stat.st_size)
    cached = _stucks.get(path)
    if cached is None or cached[0] != key:
        cached = (key, transcript_stuck(path))
    seen[path] = cached
    return cached[1]


def entry_time(entry: dict) -> float | None:
    stamp = entry.get("timestamp")
    if not isinstance(stamp, str):
        return None
    try:
        return datetime.fromisoformat(stamp).timestamp()
    except ValueError:
        return None


def read_marks(bridge: Path | None) -> dict[str, Wait | None]:
    """Each session's own word, by transcript id: the waiting-<id>.json files its mod writes."""
    marks: dict[str, Wait | None] = {}
    if bridge is None:
        return marks
    for path in bridge.glob("waiting-*.json"):
        try:
            mark = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        cli_id = path.name[len("waiting-") : -len(".json")]
        since = mark.get("since") if isinstance(mark, dict) else None
        reason = mark.get("reason") if isinstance(mark, dict) else None
        is_set = isinstance(since, (int, float)) and isinstance(reason, str)
        marks[cli_id] = (since / 1000, reason) if is_set else None
    return marks


def find_waiting(
    roots: Roots, sessions: list[Session], bridge: Path | None, since_at_least: float, now: float | None = None
) -> list[dict]:
    """Every unarchived session waiting on the user since since_at_least or later, oldest first.

    Its mod's word wins over its transcript. A session that has asked for weeks is not one
    of the few in flight: 20 of 282 open sessions had a question pending, the oldest from
    154 days earlier, measured on this workstation 2026-11-30.
    """
    marks = read_marks(bridge)
    projects = index_children(roots.projects)
    seen: dict[Path, tuple[tuple[int, int], Wait | None]] = {}
    seen_stuck: dict[Path, tuple[tuple[int, int], float | None]] = {}
    waiting = []
    for session in sessions:
        if session.is_archived:
            continue
        transcripts = [t for cli_id in session.cli_ids for t in projects.get(f"{cli_id}.jsonl", [])]
        stuck = [s for s in (cached_stuck(t, seen_stuck) for t in transcripts) if s is not None]
        if now is not None and stuck and now - min(stuck) >= STUCK_SECONDS:
            waiting.append({"sessionId": session.local_id, "title": session.title, "since": int(min(stuck) * 1000), "reason": "stuck"})
            continue
        marked = [cli_id for cli_id in session.cli_ids if cli_id in marks]
        if marked:
            waits = [marks[cli_id] for cli_id in marked]
        else:
            waits = [cached_wait(t, seen) for cli_id in session.cli_ids for t in projects.get(f"{cli_id}.jsonl", [])]
        found = [w for w in waits if w is not None and w[0] >= since_at_least]
        if found:
            since, reason = min(found)
            waiting.append({"sessionId": session.local_id, "title": session.title, "since": int(since * 1000), "reason": reason})
    _waits.clear()
    _waits.update(seen)
    _stucks.clear()
    _stucks.update(seen_stuck)
    return sorted(waiting, key=lambda w: w["since"])


def report(roots: Roots, now: float, bridge: Path | None = None, wait_hours: float = WAIT_HOURS) -> dict:
    sessions = read_sessions(roots.sessions)
    return {
        "scannedAt": int(now * 1000),
        "working": [
            {
                "sessionId": s.local_id,
                "cliIds": sorted(s.cli_ids),
                "subagents": s.subagents,
                "tasks": s.tasks,
                "reasons": s.reasons,
            }
            for s in scan(roots, now, sessions)
        ],
        "sessions": [{"sessionId": s.local_id, "cliIds": sorted(s.cli_ids)} for s in sessions if not s.is_archived],
        "waiting": find_waiting(roots, sessions, bridge, now - wait_hours * 3600, now),
    }
