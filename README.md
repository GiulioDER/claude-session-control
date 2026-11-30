![SessionControl](assets/banner.png)

# SessionControl for Claude Code

**I was bored of going into each session, so I automated it.**

Your girlfriend is transforming into a werewolf?<br>
Your mom has called you for dinner?<br>
Your toddler is riding a bull in the yard?<br>
Your cat has decided to show the pit-bull neighbour who's castrated?

Use **SessionControl**. Life calls, you press pause. Life settles, you press play.

- **▶ Resume** restarts every paused session from its handoff note, and the sessions that were working when the app crashed.
- **❚❚ Pause** tells every working session to finish its current step, write a handoff note to `~/.claude/handoff/`, and wait.
- **■ Stop** interrupts every working session and tells it to stop its subagents and background tasks. It asks for confirmation first.
- **● Count** shows working sessions and their subagents separately, for example "2 working · 1 subagent". Click it for the log.

**Available for Windows and macOS.** Windows is tested live; macOS is experimental and not yet tested on a Mac.

![SessionControl in the title bar of the Claude desktop app](assets/screenshot.png)

## Install

At the prompt of a terminal session:

```
/plugin install session-control --marketplace GiulioDER/claude-session-control
```

From a shell:

```
claude plugin install session-control --marketplace GiulioDER/claude-session-control
```

In the desktop app: click + next to the prompt box, then Plugins, Add marketplace with `GiulioDER/claude-session-control`, then Add plugin.

That is all. The first desktop session you open takes control and the bar appears in the title bar. Type `/session-control` in another session to move control there.

## How it works

- **The mod** (`hooks/register.tsx`) runs in every session; the one holding a short lease is the controller and uses the app's own session tools to list, message and stop every working session, its own last. The app refuses those tools for the session calling them, so the controller tells itself through its own prompt instead, which it reads once its current turn ends (Stop ends that turn first).
- **The bar** (`window/titlebar.pyw`) is a small window docked into the title bar; on Windows it takes the title bar's colour, so light and dark themes both fit (on macOS it follows the system light or dark setting); it follows the Claude window and closes when the app closes. `window/desktop.py` holds the Windows and macOS sides.
- **The bridge** is a few files in `~/.claude/session-control/`: the mod writes `status.json` and `lease.json` (which session controls); the bar writes `command.json` when a key is pressed, `activity.json` (the scan), `bar.json` (its heartbeat) and `bar.log`, the place to look when the bar does not appear. `config.json` holds your options.
- **The pane** is the mod's own view inside the app (the `ui.render` handler in `hooks/register.tsx`): the same count, Pause, Resume and Stop buttons, the last error and the log, and a line saying when another session controls the bar.
- **The status tool** (`mcp__session-control__status`) lets an agent in any session diagnose the bar: it polls the sessions at once and returns the bar state, the last error and the bridge folder.
- **The scanner** (`window/activity.py`) counts a session as working when its transcript, a running subagent or a background task wrote in the last 2 minutes (10 for a subagent that has not finished).

## Options

- To limit the bar to one sidebar group, write `{"group": "Group name"}` to `~/.claude/session-control/config.json`. Remove the `"group"` key to control every session again. With a group set, the controller's own session is left out, since the app's list never shows a session to itself.
- If the bar sits in the wrong place, set `barRight` (pixels from the window's right edge) and `barTop` in the same file.
- If the desktop app does not find the right Python, set `python` in the same file to its full path, for example `{"python": "/opt/homebrew/bin/python3"}`.

## Requirements

- The Claude desktop app, and Python 3.11 or newer with tkinter. Standard library only.
- **Windows:** `pythonw` on the PATH. Tested live.
- **macOS (experimental):** `python3` on the PATH, and Accessibility permission for it (System Settings, Privacy and Security, Accessibility), so the bar can find the Claude window. Not yet tested on a Mac: reports welcome.

## Limits

- The bar appears with the first session you open after the app starts, not with the app itself: a plugin runs only inside a session.
- A session counts as working until 2 minutes after its last activity (10 while a subagent has not reported that it finished), so the count drops to 0 with that delay.
- The bar hides while the Claude window is too narrow to hold it clear of the window's own buttons; a smaller `barRight` makes room.
- The scanner reads the app's internal files. An app update that changes their layout makes it count only sessions in a turn, except that a subagent whose finished marker moves keeps counting for up to 10 minutes.

## Tests

```
claude plugin test .
python window/test_activity.py
python window/test_titlebar.py
python window/test_desktop.py
```

`tsconfig.json` extends `.claude-plugin/types/tsconfig.json`, which the engine writes when it loads the mod; in a fresh clone, editors and `tsc` resolve the types only after that.

## License

MIT
