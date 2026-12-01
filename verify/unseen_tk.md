# Verify: unseen_tk

## Reach it

`window/unseen_tk.py`, loaded by `window/test_titlebar.py` and `window/test_desktop.py` before
they open any window. It is test support: the bar itself never loads it.

## Drive it

```verify
python window/test_titlebar.py BarTest.test_test_windows_cannot_be_seen
```

It works when the test prints `OK`: the bar and its Stop popup, as the tests open them, have
alpha 0.

By hand, on Windows: run `python window/test_titlebar.py` and `python window/test_desktop.py`
while watching the top left of the screen. Nothing appears, though the tests open dozens of
windows.

## Evidence

The `OK` line. On 2026-12-01 a window-event log taken while the three window test files ran
recorded 44 test windows shown, every one at alpha 0; the same run of `window/test_titlebar.py` before
the change recorded 38, every one at alpha 255.

## Gotchas

- A transparent window is still mapped and stacked, so a test that needs the front window
  (the covered-app check in `window/test_desktop.py`) still takes the foreground for a few seconds.
- The window is created and then made transparent in the same call, before Tk first draws it.
