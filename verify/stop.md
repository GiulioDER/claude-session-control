# Verify: stop

## Reach it

The ■ key on the bar, which asks for confirmation in a small prompt, or the Stop button in the
pane, which turns into "Confirm stop" for 3 seconds. The second press runs `doStop`.

## Drive it

```verify
log=$(mktemp)
claude plugin test . >"$log" 2>&1 || { cat "$log"; exit 1; }
grep -F "(pass) one press on Stop interrupts nothing; a second press stops every running session" "$log"
python window/test_titlebar.py BarTest.test_stop_asks_before_sending
```

It works when both exit 0. Never drive Stop by hand in a desktop app whose sessions hold work
you need: it interrupts every working session.

## Evidence

The `(pass)` and `OK` lines.

## Gotchas

- One press stops nothing; that is the confirmation, not a defect.
- The controlling session stops itself last, by ending its own turn.
