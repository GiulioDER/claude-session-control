# Feature map

Generated from `docs/features.toml` by `scripts/check`. Edit the map, not this page.

## action

| id | summary | starting example | verify |
|---|---|---|---|
| `pause` | Interrupt every working session, have it write a handoff note at once and wait | yes | [verify/pause.md](../verify/pause.md) |
| `resume` | Restart every paused session from its handoff note, and those working when the app crashed |  | [verify/resume.md](../verify/resume.md) |
| `stop` | After a second press, interrupt every working session and tell it to stop its background work |  | [verify/stop.md](../verify/stop.md) |

## bar-module

| id | summary | starting example | verify |
|---|---|---|---|
| `activity` | The scanner: counts a session as working from its transcript, subagents and background tasks, and lists the ones waiting on the user | yes | [verify/activity.md](../verify/activity.md) |
| `desktop` | The Windows and macOS sides of the bar: the Claude window, its colour and the config numbers |  | [verify/desktop.md](../verify/desktop.md) |
| `titlebar` | The bar window docked in the title bar: keys, count, waiting timer, list and sound, confirm prompt and heartbeat |  | [verify/titlebar.md](../verify/titlebar.md) |
| `unseen_tk` | Test support: every Tk window the bar's tests open is fully transparent, so a test run never flashes on screen |  | [verify/unseen_tk.md](../verify/unseen_tk.md) |

## command

| id | summary | starting example | verify |
|---|---|---|---|
| `session-control` | /session-control makes this session the controller of the bar | yes | [verify/session-control.md](../verify/session-control.md) |

## pane

| id | summary | starting example | verify |
|---|---|---|---|
| `pane` | The mod's own pane: the count, the three buttons, the last error and the log | yes | [verify/pane.md](../verify/pane.md) |

## tool

| id | summary | starting example | verify |
|---|---|---|---|
| `status` | Diagnostics tool: polls the sessions at once and returns the bar state and last error | yes | [verify/status.md](../verify/status.md) |

## tooling

| id | summary | starting example | verify |
|---|---|---|---|
| `check-version` | CI: fails when shipped files changed but the plugin version did not |  | [verify/check-version.md](../verify/check-version.md) |
| `doc-check` | CI: fails on a broken link or path, a record without its banner, or a change in the dash count |  | [verify/doc-check.md](../verify/doc-check.md) |
| `map-check` | CI: fails when this map disagrees with the code; scripts/check runs every check, scripts/new starts a feature | yes | [verify/map-check.md](../verify/map-check.md) |
| `verify-walk` | Weekly CI: runs every verify block and opens an issue when one fails |  | [verify/verify-walk.md](../verify/verify-walk.md) |
