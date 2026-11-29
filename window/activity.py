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


@dataclass
class Session:
    local_id: str
    cli_ids: set[str]
    is_archived: bool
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


Record = tuple[str, frozenset[str], bool]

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
    return local_id, cli_ids, bool(record.get("isArchived"))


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
            found.append(Session(record[0], set(record[1]), record[2]))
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


def report(roots: Roots, now: float) -> dict:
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
    }
