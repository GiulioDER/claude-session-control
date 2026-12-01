# Verify: pause

## Reach it

The ❚❚ key on the bar in the Claude title bar, or the Pause button in the mod's pane. Either one
runs `doPause` in the controlling session (`hooks/register.tsx`); the bar reaches it by writing
`command.json` in `~/.claude/session-control/`.

## Drive it

The mod's test and the bar's test for Pause, against a faked engine and a temporary bridge folder:

```verify
log=$(mktemp)
claude plugin test . >"$log" 2>&1 || { cat "$log"; exit 1; }
grep -F "(pass) Pause messages each running session once" "$log"
grep -F "(pass) Pause interrupts running turns first" "$log"
python window/test_titlebar.py BarTest.test_pause_sends_on_one_click
```

It works when both commands exit 0: the first prints `(pass)` for the two Pause tests, the second `OK`.
The bar's test opens a small Tk window, so it needs a desktop session on Windows or macOS; CI walks on `windows-latest`.

By hand, in the desktop app, with at least one other session working: press ❚❚. Within a few
seconds the working session's turn is interrupted and it receives a message asking it to write a
handoff note to `~/.claude/handoff/<session id>.md` and wait, and the bar's log reads "paused N of N". Do this
only with sessions you are willing to pause: it messages every working session.

## Evidence

The `(pass)` line and the `OK` line. By hand: the handoff note written by the paused session, and
`~/.claude/session-control/bar.log`.

## Gotchas

- The controlling session pauses itself last, through its own prompt: the app refuses session
  tools for the calling session.
- A session busy only with subagents counts as working and is paused too.
- A session that refuses the message does not stop the others; the log says "paused 1 of 2,
  1 failed".
