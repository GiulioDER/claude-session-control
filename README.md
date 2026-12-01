![SessionControl](assets/banner.png)

# SessionControl for Claude Code

**I was bored of going into each session, so I automated it.**

Your girlfriend is transforming into a werewolf?<br>
Your mom has called you for dinner?<br>
Your toddler is riding a bull in the yard?<br>
Your cat has decided to show the pit-bull neighbour who's castrated?

Use **SessionControl**. Life calls, you press pause. Life settles, you press play.

- **▶ Resume** restarts every paused session from its handoff note, and the sessions that were working when the app crashed. A subagent that was cut off is started afresh rather than revived.
- **❚❚ Pause** interrupts every working session and has it write a handoff note to `~/.claude/handoff/` at once, recording the step it was in, then wait; subagents and background tasks may finish, but nothing waits for them, so you can close the app soon after.
- **■ Stop** interrupts every working session and tells it to stop its subagents and background tasks. It asks for confirmation first.
- **● Count** shows working sessions and their subagents separately, for example "2 working · 1 subagent". Click it for the log.
- **Waiting on you** puts the sessions that need you first, with how long the oldest has waited, for example "1 waiting · 4m · 2 working", and the dot turns blue. A session waits when it has a question or a plan open for you, shows a permission prompt, or ended its turn asking something; a session that simply finished does not. Click the count for the list: each waiting session by title, how long it has waited and why, oldest first. The bar plays the system's notification sound once when a session starts waiting, even while the Claude window is minimized; it stays silent while the wait goes on and for sessions that finish or keep working.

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

- **The mod** (`hooks/register.tsx`) runs in every session; the one holding a short lease is the controller and uses the app's own session tools to list, message and stop every working session, its own last. The app refuses those tools for the session calling them, so the controller tells itself through its own prompt instead, which it reads once its current turn ends (Pause and Stop end that turn first).
- **The bar** (`window/titlebar.pyw`) is a small window docked into the title bar; on Windows it takes the title bar's colour, so light and dark themes both fit (on macOS it follows the system light or dark setting); it follows the Claude window and closes when the app closes. `window/desktop.py` holds the Windows and macOS sides.
- **The bridge** is a few files in `~/.claude/session-control/`: the mod writes `status.json` and `lease.json` (which session controls); the bar writes `command.json` when a key is pressed, `activity.json` (the scan), `bar.json` (its heartbeat) and `bar.log`, the place to look when the bar does not appear or misbehaves: it records each show and hide with its reason, and a `wrong:` line whenever the bar is drawn above another app that is in front. `config.json` holds your options.
- **The pane** is the mod's own view inside the app (the `ui.render` handler in `hooks/register.tsx`): the same count, Pause, Resume and Stop buttons, the last error and the log, and a line saying when another session controls the bar.
- **The status tool** (`mcp__session-control__status`) lets an agent in any session diagnose the bar: it polls the sessions at once and returns the bar state, the last error and the bridge folder.
- **The scanner** (`window/activity.py`) counts a session as working when its transcript, a running subagent or a background task wrote in the last 2 minutes (10 for a subagent that has not finished). It also lists a session as **stuck** when its turn ended and items queued after it were not taken for 3 minutes, so a frozen session shows up in the bar's list.
- **Waiting** is decided inside each session, because the app's session tools report only whether a turn is running. The mod in every session writes `waiting-<id>.json` to the bridge folder: waiting from the moment a question (AskUserQuestion) or plan (ExitPlanMode) opens until it returns; from the moment a permission prompt is shown until a tool of that agent reports back or the agent makes its next request; and from the end of a turn whose wrap-up asked a question or said it was blocked, or whose answer ends with a question, until the next turn starts. For a session whose mod has not written that file yet (one that started before this version), the scanner reads the end of its transcript for the same signs. A session counts as waiting only if it started waiting in the last 8 hours, and a waiting session is not also counted as working.

## Options

- To limit the bar to one sidebar group, write `{"group": "Group name"}` to `~/.claude/session-control/config.json`. Remove the `"group"` key to control every session again. With a group set, the controller's own session is left out, since the app's list never shows a session to itself.
- If the bar sits in the wrong place, set `barRight` (pixels from the window's right edge) and `barTop` in the same file.
- To see sessions that have waited longer than 8 hours, set `waitingHours` in the same file, for example `{"waitingHours": 48}`.
- To turn the sound off, set `"sound": false` in the same file.
- If the desktop app does not find the right Python, set `python` in the same file to its full path, for example `{"python": "/opt/homebrew/bin/python3"}`.

## Requirements

- The Claude desktop app, and Python 3.11 or newer with tkinter. Standard library only.
- **Windows:** `pythonw` on the PATH. Tested live.
- **macOS (experimental):** `python3` on the PATH, and Accessibility permission for it (System Settings, Privacy and Security, Accessibility), so the bar can find the Claude window. Not yet tested on a Mac: reports welcome.

## Limits

- The bar appears with the first session you open after the app starts, not with the app itself: a plugin runs only inside a session.
- A session counts as working until 2 minutes after its last activity (10 while a subagent has not reported that it finished), so the count drops to 0 with that delay.
- The bar hides while the Claude window is too narrow to hold it clear of the window's own buttons; a smaller `barRight` makes room.
- No event marks the moment you click Allow on a permission prompt, so a session reads as waiting until the tool you allowed reports back: a long command you approved shows as waiting while it runs.
- A wait that is already open when the bar starts makes no sound: the bar cannot tell how long ago it began to be news. On macOS the sound is `afplay` playing Glass, untested on a Mac.
- An answer counts as asking only when its last line ends with a question mark; "Tell me what to change" does not.
- A session that started before this version is judged from its transcript until it starts again, and a transcript does not show a permission prompt, so those sessions show a prompt as working.
- The scanner reads the app's internal files. An app update that changes their layout makes it count only sessions in a turn, except that a subagent whose finished marker moves keeps counting for up to 10 minutes.

## Tests

```
claude plugin test .
python window/test_activity.py
python window/test_titlebar.py
python window/test_desktop.py
```

The window tests draw transparent windows (`window/unseen_tk.py`), so running them never flashes on screen; they still need a desktop session.

`tsconfig.json` extends `.claude-plugin/types/tsconfig.json`, which the engine writes when it loads the mod; in a fresh clone, editors and `tsc` resolve the types only after that.

## License

MIT
