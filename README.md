![SessionControl](assets/banner.png)

# SessionControl for Claude Code

**I was bored of going into each session, so I automated it.**

Your girlfriend is transforming into a werewolf?<br>
Your mom has called you for dinner?<br>
Your toddler is riding a bull in the yard?<br>
Your cat has decided to show the pit-bull neighbour who's castrated?

Use **SessionControl**, the app that makes you do the thing you don't want to do in real life, and resume when everything else is sorted.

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

- **The mod** (`hooks/register.tsx`) runs in every session; the one holding a short lease is the controller and uses the app's own session tools to list, message and stop the others.
- **The bar** (`window/titlebar.pyw`) is a small window docked into the title bar; it takes the title bar's colour, so light and dark themes both fit, follows the Claude window and closes when the app closes. `window/desktop.py` holds the Windows and macOS sides.
- **The bridge** is a few files in `~/.claude/session-control/`: the mod writes `status.json`, the bar writes `command.json` when a key is pressed.
- **The scanner** (`window/activity.py`) counts a session as working when its transcript, a running subagent or a background task wrote in the last 2 minutes (10 for a subagent that has not finished).

## Options

- To limit the bar to one sidebar group, write `{"group": "Group name"}` to `~/.claude/session-control/config.json`. Delete the file to control every session again.
- If the bar sits in the wrong place, set `barRight` (pixels from the window's right edge) and `barTop` in the same file.

## Requirements

- The Claude desktop app, and Python 3.11 or newer with tkinter. Standard library only.
- **Windows:** `pythonw` on the PATH. Tested live.
- **macOS (experimental):** `python3` on the PATH, and Accessibility permission for it (System Settings, Privacy and Security, Accessibility), so the bar can find the Claude window. Not yet tested on a Mac: reports welcome.

## Limits

- The bar appears with the first session you open after the app starts, not with the app itself: a plugin runs only inside a session.
- A session counts as working until 2 minutes after its last activity, so the count drops to 0 with that delay.
- The bar hides while the Claude window is too narrow to hold it clear of the window's own buttons; a smaller `barRight` makes room.
- The scanner reads the app's internal files. An app update that changes their layout makes it count only sessions in a turn; it never invents one.

## Tests

```
claude plugin test .
python window/test_activity.py
python window/test_titlebar.py
python window/test_desktop.py
```

## License

MIT
