# Verify: resume

## Reach it

The ▶ key on the bar, or the Resume button in the mod's pane, which shows how many sessions are
waiting ("Resume (2)"). Runs `doResume` in the controlling session.

## Drive it

```verify
log=$(mktemp)
claude plugin test . >"$log" 2>&1 || { cat "$log"; exit 1; }
grep -F "(pass) Resume also restarts sessions that were working" "$log"
python window/test_titlebar.py BarTest.test_resume_sends_on_one_click
```

It works when both exit 0. By hand: pause a working session, wait until it stops, press ▶; the
session receives a message to resume from its handoff note.

## Evidence

The `(pass)` and `OK` lines; by hand, the resumed session's first reply naming its handoff note.

## Gotchas

- A paused session that is still busy is kept for the next press ("still working, kept paused").
- Sessions that were working when the controller last ran (an app crash) are resumed too.
