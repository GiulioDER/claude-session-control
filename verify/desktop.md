# Verify: desktop

## Reach it

Used by the bar (`window/titlebar.pyw`) to find the Claude window, its title bar colour and the
numbers in `config.json`. No user interface of its own.

## Drive it

```verify
python window/test_desktop.py
```

It works when the tests print `OK`. By hand on Windows: start the app; the bar sits in the title
bar and takes its colour.

## Evidence

The `OK` line.

## Gotchas

- The macOS side is tested against recorded answers only; it has never run on a Mac.
- A `config.json` saved with a byte order mark is read, not rejected.
