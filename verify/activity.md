# Verify: activity

## Reach it

The bar runs the scanner every few seconds and writes the result to
`~/.claude/session-control/activity.json`; the mod reads it to count working sessions and to
list the ones waiting on the user. It has no user interface of its own.

## Drive it

```verify
python window/test_activity.py
python -c "import sys, time; sys.path.insert(0, 'window'); import activity; r = activity.report(activity.default_roots(), time.time()); assert set(r) == {'scannedAt', 'working', 'sessions', 'waiting'}, r; print(len(r['working']), 'working and', len(r['waiting']), 'waiting of', len(r['sessions']), 'sessions')"
```

It works when both exit 0: the tests print `OK`, and the second command prints the counts. On a
machine with the desktop app open, the session running the command is among the working ones,
and a session whose last turn asked you something in the last 8 hours is among the waiting ones;
on a machine without the app (CI) it prints `0 working and 0 waiting of 0 sessions`, which is
correct there.

## Evidence

The `OK` line and the printed count.

## Gotchas

- A session counts as working until 2 minutes after its last activity, 10 while a subagent has
  not finished, so the count drops with that delay.
- The macOS folders are best guesses; only the Windows layout was observed.
- Run this way, with no bridge folder, the scanner judges waiting from transcripts alone, which
  never show a permission prompt; the bar passes the bridge folder, where each session's mod
  writes `waiting-<id>.json`.
