"""A small repository, fixed here, that every map, doc and verify rule can be broken in.

The checkers' tests write it to a temporary folder and break it there, so an edit to this
repository's own map, code or documents never changes what those tests see.
"""

from __future__ import annotations

from pathlib import Path

import map_check

VERIFY = """# Verify: {id}

## Reach it

How a user gets to {id}.

## Drive it

```verify
true
```

## Evidence

The exit code.

## Gotchas

None.
"""

MAP = """[features.pause]
kind     = "action"
summary  = "Pauses the sessions"
code     = ["hooks/register.tsx#function pauseText"]
tests    = ["hooks/register.test.tsx"]
docs     = ["README.md#How it works"]
change   = ["README.md", { path = "types/index.d.ts", when = "the Action union changes" }]
exemplar = true
verify   = "verify/pause.md"

[features.resume]
kind     = "action"
summary  = "Resumes the sessions"
code     = ["hooks/register.tsx#function resumeText", "hooks/register.tsx#async function doResume"]
tests    = []
docs     = []
change   = []
verify   = "verify/resume.md"

[features.stop]
kind     = "action"
summary  = "Stops the sessions"
code     = ["hooks/register.tsx#function stopText"]
tests    = []
docs     = []
change   = []
verify   = "verify/stop.md"

[features.session-control]
kind     = "command"
summary  = "The slash command"
code     = ["hooks/register.tsx#on('command.run'"]
tests    = ["hooks/register.test.tsx"]
docs     = ["README.md#How it works"]
change   = ["README.md"]
exemplar = true
verify   = "verify/session-control.md"

[features.status]
kind     = "tool"
summary  = "The status tool"
code     = ["hooks/register.tsx#on('tool.call'"]
tests    = ["hooks/register.test.tsx"]
docs     = ["README.md#How it works"]
change   = ["README.md"]
exemplar = true
verify   = "verify/status.md"

[features.pane]
kind     = "pane"
summary  = "The pane"
code     = ["hooks/register.tsx#on('ui.render'"]
tests    = ["hooks/register.test.tsx"]
docs     = ["README.md#How it works"]
change   = ["README.md"]
exemplar = true
verify   = "verify/pane.md"

[features.activity]
kind     = "bar-module"
summary  = "Finds the working sessions"
code     = ["window/activity.py"]
tests    = ["window/test_activity.py"]
docs     = ["README.md#How it works"]
change   = ["README.md"]
exemplar = true
verify   = "verify/activity.md"

[features.desktop]
kind     = "bar-module"
summary  = "The desktop side of the bar"
code     = ["window/desktop.py"]
tests    = ["window/test_desktop.py"]
docs     = []
change   = []
verify   = "verify/desktop.md"

[features.lint]
kind     = "tooling"
summary  = "Lints the repository"
code     = ["scripts/lint.py"]
tests    = ["scripts/test_lint.py"]
docs     = ["README.md#How it works"]
change   = ["README.md"]
exemplar = true
verify   = "verify/lint.md"

[documents]
"README.md"        = "live"
"docs/features.md" = "live"
"verify/*.md"      = "live"
"""

FILES = {
    "README.md": "# The fixture\n\n## How it works\n\nIt pauses, resumes and stops the sessions.\n",
    "types/index.d.ts": "export type Action = 'pause' | 'resume' | 'stop'\n",
    "hooks/register.tsx": (
        "const COMMAND = 'session-control'\n"
        "const TOOL = 'status'\n"
        "function pauseText() {}\n"
        "function resumeText() {}\n"
        "async function doResume() {}\n"
        "function stopText() {}\n"
        "on('command.run', { command: COMMAND }, () => {})\n"
        "on('tool.call', { tool: `mcp__${TOOL}` }, () => {})\n"
        "on('ui.render', { component: 'Pane' }, () => {})\n"
    ),
    "hooks/register.test.tsx": "",
    "window/activity.py": '"""Finds the working sessions."""\n',
    "window/test_activity.py": "",
    "window/desktop.py": '"""The desktop side of the bar."""\n',
    "window/test_desktop.py": "",
    "scripts/lint.py": '"""Lints the repository."""\n',
    "scripts/test_lint.py": "",
    "scripts/check": "",
    "docs/features.toml": MAP,
    "docs/doc-check-allowlist.toml": "",
    "docs/style-baseline.json": "{}\n",
}


def write(root: Path) -> None:
    """Write the fixture repository into root, its feature page included."""
    files = dict(FILES)
    for line in MAP.splitlines():
        if line.startswith("verify   = "):
            fid = line.split('"')[1].removeprefix("verify/").removesuffix(".md")
            files[f"verify/{fid}.md"] = VERIFY.format(id=fid)
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8", newline="\n")
    map_check.write_page(root)
