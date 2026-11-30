# Verify: session-control

## Reach it

Type `/session-control` at the prompt of any desktop session with the plugin installed.

## Drive it

```verify
log=$(mktemp)
claude plugin test . >"$log" 2>&1 || { cat "$log"; exit 1; }
grep -F "(pass) /session-control says when another session kept control" "$log"
grep -F "(pass) /session-control says when there is no home folder" "$log"
```

It works when both exit 0. By hand: type `/session-control` in a second session. It replies "This
session now controls the others. The bar sits in the title bar.", and the pane of the first
session says "Another session controls the bar".

## Evidence

The `(pass)` lines; by hand, the reply text and `~/.claude/session-control/lease.json` naming the
new session.

## Gotchas

- If two sessions write the lease at the same moment, the loser replies that another session kept
  control. Running the command again settles it.
- The reply names USERPROFILE when neither USERPROFILE nor HOME is set; that is the intended
  message, not a crash.
