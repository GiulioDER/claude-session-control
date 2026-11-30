# Verify: titlebar

## Reach it

The bar in the Claude title bar, started by the controlling session's mod. When it does not
appear, read `~/.claude/session-control/bar.log`.

## Drive it

```verify
python window/test_titlebar.py
```

It works when the tests print `OK`. They open a small Tk window, so they need a desktop session
(CI walks on `windows-latest`). The bar refuses Linux by design, so these tests cannot run there.

## Evidence

The `OK` line; by hand, a screenshot of the bar in the title bar.

## Gotchas

- The bar hides while the Claude window is too narrow to hold it clear of the window's buttons.
- It closes on its own a few seconds after the Claude window closes.
