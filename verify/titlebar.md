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

By hand: leave one session waiting on a question (ask it to use AskUserQuestion and do not
answer). Within a few seconds the bar plays the notification sound once, the count reads
`1 waiting · 10s · …` with a blue dot, and the timer grows (`1m`, `2m`) while you leave it, with
no second sound; click the count and the session is listed by title. Answer it and the session
leaves the list and counts as working again. A session that only finished its turn is not listed.

## Evidence

The `OK` line; by hand, a screenshot of the bar in the title bar, and of the waiting list.

## Gotchas

- The bar hides while the Claude window is too narrow to hold it clear of the window's buttons.
- It closes on its own a few seconds after the Claude window closes.
- It reads `status.json` and plays the sound while it is hidden too, so a wait that begins
  while Claude is minimized still sounds; `"sound": false` in `config.json` silences it.
