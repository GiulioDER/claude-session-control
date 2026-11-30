# AGENTS.md

**To build a feature:** run `scripts/new <kind> <id>` and copy the example it names; touch every
place it lists; run `scripts/check` until it passes.
**To fix a defect:** fix it, then run `scripts/check`. Read the rest of this file only when one
of these commands sends you here.

How this repository is laid out and what a change must meet. `CLAUDE.md` imports this file.
Every feature has an entry in [docs/features.toml](docs/features.toml) (readable as
[docs/features.md](docs/features.md)) that says where its code, tests and document are, what a
change to it must also touch, and how to prove it works.

## Where things live

| Path | What it is |
|---|---|
| `hooks/register.tsx` | The mod: runs in every session, holds the controller lease, the three actions, `/session-control`, the status tool and the pane |
| `hooks/register.test.tsx` | The mod's tests, run by `claude plugin test .` against a faked engine |
| `types/index.d.ts` | The `Action` union and the shape of `status.json` (`Bridge`) shared by the mod and the bar |
| `window/titlebar.pyw` | The bar: a Tk window docked in the Claude title bar, started by the mod |
| `window/activity.py` | The scanner the bar runs: which sessions are working |
| `window/desktop.py` | The Windows and macOS sides of the bar |
| `window/test_*.py` | The bar's tests (standard library `unittest`) |
| `.claude-plugin/plugin.json` | The plugin manifest and its version |
| `.github/` | CI workflows, `.github/check-version.sh` and the pull request template |
| `scripts/` | The repository checks (the map check, the doc check and the verify walk), `scripts/check`, which runs them, and `scripts/new`, which starts a feature |
| `docs/features.toml` | The feature map and the kind of every document |
| `verify/` | One file per feature: how to reach it, drive it and prove it works |

## Three kinds of document

- **Live** documents describe the code as it is now: `README.md`, this file, `docs/features.md`
  and the `verify/` files. CI keeps their links and paths true; keeping their content true is the
  job of each feature's `change` recipe and of review.
- **Records** (dated plans, design specs, articles) are true as of their date. Each carries a
  banner in its first five lines: "This is a record, true as of <date>; the code may have moved
  on." The repository has none today.
- **Evidence** (benchmark results, reports, pre-registered predictions, fixtures) is frozen: add to
  it, never edit a number in it. The repository has none today.

Every Markdown file is listed with its kind in the `[documents]` table of `docs/features.toml`.

## The feature map

- One entry per feature the code enumerates. `scripts/map_check.py` reads the list from the code
  (the `Action` union, the `command.run`, `tool.call` and `ui.render` handlers, the modules in
  `window/`, the `.sh` and `.py` scripts in `.github/` and `scripts/`) and fails when the map disagrees.
- `kind` is required; one entry of each kind carries `exemplar = true`, the starting example.
- `change` is the recipe: every place a change to the feature must also touch.
- A path may end in `#anchor`, text that must appear in the file. Several features share
  `hooks/register.tsx`, so they claim its parts by anchor; no part is claimed twice.
- Once anything cites an id, it does not change.
- After editing the map, run `python scripts/map_check.py --write` to regenerate the page.

## The standard a change must meet

1. **A change to shipped files raises the version.** Anything under `hooks/`, `window/`, `types/`
   or `.claude-plugin/` ships to users, and `claude plugin update` skips a copy whose version did
   not change. CI (`.github/check-version.sh`) fails otherwise. Example:
   `.claude-plugin/plugin.json`.
2. **Every behaviour change has a test, shown failing first.** Write the invariant and the red
   proof above the test. Record only a failure you actually saw. If you could not run the test
   against the unfixed code, say so in the pull request. Example: `hooks/register.test.tsx`.
3. **Tests fake the outside world.** The mod's tests drive a faked engine; the bar's tests use a
   temporary bridge folder and a recorded desktop. No test touches the real
   `~/.claude/session-control/` folder or messages a real session. Example: `window/test_activity.py`.
4. **Python is standard library only, Python 3.11 or newer.** Example: `window/desktop.py`.
5. **A suppression marker names its code and its reason** on the same line. Example:
   `window/titlebar.pyw` (its `noqa: BLE001`).
6. **No escape notes.** No `TODO`, `FIXME`, `XXX` or "for now": do the work or open an issue. The
   map check enforces rules 5 and 6 on every starting example.
7. **The mod and the bar agree through typed files.** A change to `status.json` changes the
   `Bridge` type and its reader in the bar together. Example: `types/index.d.ts`.
8. **No dash as punctuation in prose.** Use a comma, a colon, a semicolon, parentheses or a full
   stop. The doc check counts them per Markdown file against `docs/style-baseline.json`. Example:
   `README.md`.
9. **A change touches its whole recipe.** Every path in the feature's `change` list, and its
   `verify` file when the way to reach or drive it changed. Example: `docs/features.toml`.

## How to build a new feature

**How to build a new feature.** Decide its `kind` and run `scripts/new <kind> <id>`. It names the
starting example of that kind, lists every place the change must touch, and writes the stub map
entry and `verify` file. Copy the example's structure: its files, its tests, its document and its
`verify` file. Touch every listed place, fill every stub, and run `scripts/check` until it passes.

## When you fix a defect

**When you fix a defect.** If the defect also exists in the example the feature was copied from, or
the example's recipe would have let it through, remove its cause in the same pull request, in the
strongest place that stops it for good, in this order: the structure, a type, a lint rule or check,
the recipe, and only last the example's own code. A feature that meets more of the standard than
its kind's example may replace it: move the `exemplar` mark in the same pull request.

## Checks

Run `scripts/check` (or `python scripts/check`) before a pull request. It runs the map check, the
doc check and, for the `verify/` files that differ from the main branch, the walk. Each failure ends
with `fix:` and the one change that removes it: make that change and run it again. The checkers'
source is not needed.

| CI job | Runs on | Locally |
|---|---|---|
| `version` (`.github/check-version.sh`) | every pull request | `bash .github/check-version.sh origin/main` after committing |
| `map-check` (`scripts/map_check.py`) | every pull request | `python scripts/map_check.py` and `python scripts/test_map_check.py`; `python scripts/test_commands.py` tests `scripts/check` and `scripts/new` |
| `doc-check` (`scripts/doc_check.py`) | every pull request | `python scripts/doc_check.py` and `python scripts/test_doc_check.py` |
| `verify` (`scripts/verify_walk.py`) | weekly, by hand, and on pull requests that touch `verify/` or the walk | `python scripts/verify_walk.py [id ...]`, then `python scripts/test_verify_walk.py` |
| `mod-tests` (`.github/workflows/mod-tests.yml`) | every pull request, on Linux, macOS and Windows | `claude plugin test .` |

The bar's tests are not in CI, because they need a desktop session. Run all the feature tests
before a pull request:

```
claude plugin test .
python window/test_activity.py
python window/test_titlebar.py
python window/test_desktop.py
```

To take a before and after test, check out the unfixed commit in a separate worktree
(`git worktree add`); never `git stash`, whose stack every worktree of this clone shares.
