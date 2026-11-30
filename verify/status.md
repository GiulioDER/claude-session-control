# Verify: status

## Reach it

An agent in any desktop session with the plugin installed calls the tool
`mcp__session-control__status` (no arguments). It is listed among the session's deferred tools.

## Drive it

```verify
log=$(mktemp)
claude plugin test . >"$log" 2>&1 || { cat "$log"; exit 1; }
grep -F "(pass) the status tool polls at once and reports the working sessions" "$log"
```

It works when this exits 0. By hand: call the tool from an agent. It returns one JSON object with
`view` (the bar state: `working`, `subagents`, `pending`, `error`, `log`), `heartbeat`,
`lastRunning`, `bridge` (the bridge folder) and `isWindowStarted`.

## Evidence

The `(pass)` line; by hand, the returned JSON.

## Gotchas

- The tool polls before it answers, so `view.working` is the count now, not the last tick's.
- `isWindowStarted` is false in a session that does not hold the lease; that session never
  starts the bar.
