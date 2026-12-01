"""Check docs/features.toml against the features the code enumerates.

Run: python scripts/map_check.py            (exit 1 on any problem)
     python scripts/map_check.py --write    (regenerate docs/features.md from the map)

The list of features comes from the code, never from the map:
- actions: the `Action` union in types/index.d.ts;
- commands, tools and panes: the `command.run`, `tool.call` and `ui.render` handlers in
  hooks/register.tsx;
- bar modules: the modules in window/ that are not tests;
- tooling: the .sh and .py scripts in .github/ and scripts/ that are not tests or shared helpers.

Every problem ends with "; fix: " and the one change that removes it.
"""

from __future__ import annotations

import re
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from repo_files import expand, repo_files  # noqa: E402 the path line above makes the sibling module importable

ROOT = Path(__file__).resolve().parent.parent
MAP = "docs/features.toml"
PAGE = "docs/features.md"
VERIFY_SECTIONS = ("## Reach it", "## Drive it", "## Evidence", "## Gotchas")
FIELDS = ("kind", "summary", "code", "tests", "docs", "change", "verify")
HELPERS = {"repo_files", "fixture"}
PLACEHOLDER = "FILL IN"
SOURCES = {
    "action": "the `Action` union in types/index.d.ts",
    "command": "a `command.run` handler in hooks/register.tsx",
    "tool": "a `tool.call` handler in hooks/register.tsx",
    "pane": "a `ui.render` handler in hooks/register.tsx",
    "bar-module": "a module window/<id>.py",
    "tooling": "a script .github/<id>.sh or scripts/<id>.py, with _ for each - of the id",
}
TEST_FILE = re.compile(r"(^|/)(test_[^/]*\.pyw?|[^/]*\.test\.tsx?)$")
VERIFY_BLOCK = re.compile(r"^```verify\s*$", re.MULTILINE)
ESCAPE_NOTE = re.compile(r"(#|//|/\*|^\s*\*)\s.*(\b(TODO|FIXME|XXX)\b|\bfor now\b)", re.IGNORECASE)
SUPPRESSION = re.compile(
    r"(#\s*noqa|#\s*type:\s*ignore|#\s*pragma:\s*no cover|eslint-disable|@ts-ignore|@ts-expect-error)(.*)$"
)


def code_features(root: Path, files: list[str]) -> tuple[dict[str, str], list[str]]:
    """{id: kind} read from the code, and a problem for each source that yielded nothing."""
    found: dict[str, str] = {}
    problems: list[str] = []

    def add(source: str, kind: str, ids: list[str]) -> None:
        if not ids:
            problems.append(f"{source}: no {kind} found; the map check cannot read this source any more; "
                            f"fix: make the {kind} pattern in code_features of scripts/map_check.py match the code")
        for fid in ids:
            found[fid] = kind

    types = (root / "types/index.d.ts").read_text(encoding="utf-8")
    union = re.search(r"^export type Action = (.+)$", types, re.MULTILINE)
    add("types/index.d.ts", "action", re.findall(r"'([\w-]+)'", union.group(1)) if union else [])

    mod = (root / "hooks/register.tsx").read_text(encoding="utf-8")
    consts = dict(re.findall(r"^const (\w+) = '([^']*)'", mod, re.MULTILINE))
    add("hooks/register.tsx", "command",
        [consts.get(n, n) for n in re.findall(r"on\('command\.run', \{ command: (\w+)", mod)])
    add("hooks/register.tsx", "tool",
        [consts.get(n, n) for n in re.findall(r"on\('tool\.call', \{ tool: `[^`]*\$\{(\w+)\}`", mod)])
    add("hooks/register.tsx", "pane",
        [c.lower() for c in re.findall(r"on\('ui\.render', \{ component: '(\w+)'", mod)])

    add("window/", "bar-module", [
        Path(f).stem for f in files
        if re.fullmatch(r"window/[^/]+\.pyw?", f) and not TEST_FILE.search(f)
    ])
    add(".github/ and scripts/", "tooling", [
        Path(f).stem.replace("_", "-") for f in files
        if re.fullmatch(r"(\.github|scripts)/[^/]+\.(sh|py)", f)
        and not TEST_FILE.search(f) and Path(f).stem not in HELPERS
    ])
    return found, problems


def split(entry: str) -> tuple[str, str | None]:
    path, _, anchor = entry.partition("#")
    return path, anchor or None


def check_paths(root: Path, fid: str, field: str, entries: list, files: list[str]) -> tuple[list[str], list[tuple[str, str | None]]]:
    problems: list[str] = []
    claimed: list[tuple[str, str | None]] = []
    for entry in entries:
        if isinstance(entry, dict):
            if not entry.get("when"):
                problems.append(f"{fid}.{field}: {entry} needs a `when`; "
                                f"fix: add when = \"<the condition>\" to it in [features.{fid}] of {MAP}")
            entry = entry.get("path", "")
        if PLACEHOLDER in entry:
            continue
        path, anchor = split(entry)
        named = expand(path, files)
        if not named:
            problems.append(f"{fid}.{field}: `{path}` names no file in the repository; "
                            f"fix: correct the path in {field} of [features.{fid}], or create the file")
        for f in named:
            if anchor is not None and anchor not in (root / f).read_text(encoding="utf-8"):
                problems.append(f"{fid}.{field}: `{anchor}` does not appear in {f}; "
                                f"fix: change the text after # in {field} of [features.{fid}] to text that {f} holds")
            claimed.append((f, anchor))
    return problems, claimed


def unexcused(root: Path, path: str) -> list[str]:
    """Escape notes in comments and suppression markers without a reason, as `path:line` problems."""
    out = []
    for n, line in enumerate((root / path).read_text(encoding="utf-8").splitlines(), 1):
        if ESCAPE_NOTE.search(line):
            out.append(f"{path}:{n} holds an escape note; fix: do the work or open an issue, and delete the note")
        mark = SUPPRESSION.search(line)
        reason = re.sub(r"[A-Z]+\d+|[:,\[\]]", " ", mark.group(2)) if mark else ""
        if mark and not re.search(r"[a-z]{3,}", reason):
            out.append(f"{path}:{n} holds a suppression marker without a code and a reason; "
                       "fix: add the checker's code and one clause saying why it is wrong here, on that line")
    return out


def render(features: dict) -> str:
    lines = [
        "# Feature map",
        "",
        f"Generated from `{MAP}` by `scripts/check`. Edit the map, not this page.",
        "",
    ]
    for kind in sorted({f["kind"] for f in features.values()}):
        lines += [f"## {kind}", "", "| id | summary | starting example | verify |", "|---|---|---|---|"]
        for fid, f in sorted(features.items()):
            if f["kind"] == kind:
                mark = "yes" if f.get("exemplar") else ""
                lines.append(f"| `{fid}` | {f['summary']} | {mark} | [{f['verify']}](../{f['verify']}) |")
        lines.append("")
    return "\n".join(lines)


def check(root: Path = ROOT) -> tuple[list[str], dict]:
    files = repo_files(root)
    data = tomllib.loads((root / MAP).read_text(encoding="utf-8"))
    features: dict = data.get("features", {})
    problems: list[str] = []

    found, source_problems = code_features(root, files)
    problems += source_problems
    for fid in sorted(found.keys() - features.keys()):
        problems.append(f"{fid}: the code has this {found[fid]} but the map has no entry; "
                        f"fix: run scripts/new {found[fid]} {fid}")
    for fid in sorted(features.keys() - found.keys()):
        source = SOURCES.get(features[fid].get("kind"), "the code")
        problems.append(f"{fid}: the map has this entry but the code has no such feature; "
                        f"fix: add {fid} to {source}, or delete [features.{fid}] and verify/{fid}.md")

    owners: dict[tuple[str, str | None], str] = {}
    exemplars: dict[str, list[str]] = {}
    for fid, f in sorted(features.items()):
        missing = [k for k in FIELDS if k not in f]
        if missing:
            problems.append(f"{fid}: missing {', '.join(missing)}; "
                            f"fix: add {', '.join(missing)} to [features.{fid}] in {MAP}")
            continue
        for field in FIELDS:
            if PLACEHOLDER in str(f[field]):
                problems.append(f"{fid}.{field}: still holds the placeholder {PLACEHOLDER}; "
                                f"fix: replace it in [features.{fid}] of {MAP} with the real value")
        if fid in found and f["kind"] != found[fid]:
            problems.append(f"{fid}: kind is {f['kind']!r} but the code makes it a {found[fid]}; "
                            f"fix: set kind = \"{found[fid]}\" in [features.{fid}]")
        if not f["summary"].strip() or "\n" in f["summary"]:
            problems.append(f"{fid}: the summary must be one line; fix: write one line in summary of [features.{fid}]")
        if not f["code"]:
            problems.append(f"{fid}: code is empty; fix: list its code files in code of [features.{fid}]")
        for field in ("code", "tests", "docs", "change"):
            p, claimed = check_paths(root, fid, field, f[field], files)
            problems += p
            if field == "code":
                for key in claimed:
                    rivals = [o for k, o in owners.items()
                              if k[0] == key[0] and (k[1] is None or key[1] is None or k[1] == key[1]) and o != fid]
                    if rivals:
                        problems.append(f"{fid}: {key[0]}{'#' + key[1] if key[1] else ''} is also claimed by {rivals[0]}; "
                                        f"fix: claim a part of the file no other entry claims, as path#anchor, "
                                        f"in code of [features.{fid}] or of [features.{rivals[0]}]")
                    owners[key] = fid
        if f["verify"] != f"verify/{fid}.md":
            problems.append(f"{fid}: verify must be verify/{fid}.md; fix: set verify = \"verify/{fid}.md\" in [features.{fid}]")
        verify = root / f["verify"]
        text = verify.read_text(encoding="utf-8") if verify.is_file() else None
        if text is None:
            problems.append(f"{fid}: {f['verify']} does not exist; "
                            f"fix: write it with the sections {', '.join(VERIFY_SECTIONS)}")
        else:
            for section in VERIFY_SECTIONS:
                if not re.search(rf"^{re.escape(section)}\s*$", text, re.MULTILINE):
                    problems.append(f"{fid}: {f['verify']} has no '{section}' section; "
                                    f"fix: add a line '{section}' and its text to {f['verify']}")
            held = [str(n) for n, line in enumerate(text.splitlines(), 1) if PLACEHOLDER in line]
            if held:
                problems.append(f"{fid}: {f['verify']} still holds the placeholder {PLACEHOLDER} on line "
                                f"{', '.join(held)}; fix: replace each with the real text, and real commands in ```verify")
        if f.get("exemplar"):
            exemplars.setdefault(f["kind"], []).append(fid)
            if not f["tests"]:
                problems.append(f"{fid}: a starting example needs tests; fix: list its tests in tests of [features.{fid}]")
            if not f["docs"]:
                problems.append(f"{fid}: a starting example needs a document; fix: list it in docs of [features.{fid}]")
            if not f["change"]:
                problems.append(f"{fid}: a starting example needs a change recipe; "
                                f"fix: list every place a change to it touches in change of [features.{fid}]")
            if text is not None and not VERIFY_BLOCK.search(text):
                problems.append(f"{fid}: a starting example's verify file needs a runnable ```verify block; "
                                f"fix: add one under '## Drive it' in {f['verify']}")
            for path in sorted({split(c)[0] for c in f["code"]}):
                for named in expand(path, files):
                    problems += [f"{fid} (starting example): {p}" for p in unexcused(root, named)]
        elif "exemplar" in f:
            problems.append(f"{fid}: write `exemplar = true` or leave the key out; fix: do so in [features.{fid}]")

    for kind in sorted({f.get("kind") for f in features.values() if "kind" in f}):
        marked = exemplars.get(kind, [])
        if not marked:
            problems.append(f"kind {kind}: 0 entries are marked exemplar; exactly one must be; "
                            f"fix: add exemplar = true to the {kind} entry that best meets the standard in AGENTS.md")
        elif len(marked) > 1:
            problems.append(f"kind {kind}: {len(marked)} entries are marked exemplar; exactly one must be; "
                            f"fix: keep exemplar = true on one of {', '.join(marked)} and delete it from the others")

    page = root / PAGE
    if not page.is_file() or page.read_text(encoding="utf-8") != render(features):
        problems.append(f"{PAGE} is stale; fix: run scripts/check, which rewrites it")

    listed_tests = {f for fe in features.values() for e in fe.get("tests", []) for f in expand(split(e)[0], files)}
    listed_docs = {f for fe in features.values() for e in fe.get("docs", []) for f in expand(split(e)[0], files)}
    report = {
        "features": len(features),
        "kinds": len({f.get("kind") for f in features.values()}),
        "tests_in_no_feature": sorted(f for f in files if TEST_FILE.search(f) and f not in listed_tests),
        "documents_in_no_feature": sorted(
            f for f in files if f.endswith(".md") and f not in listed_docs and not f.startswith("verify/")
        ),
    }
    return problems, report


def write_page(root: Path = ROOT) -> None:
    """Rewrite the page only when its text changed, so a current page keeps its line endings."""
    text = render(tomllib.loads((root / MAP).read_text(encoding="utf-8")).get("features", {}))
    page = root / PAGE
    if not page.is_file() or page.read_text(encoding="utf-8") != text:
        page.write_text(text, encoding="utf-8", newline="\n")


def main(argv: list[str]) -> int:
    if "--write" in argv:
        write_page()
        print(f"wrote {PAGE}")
    problems, report = check()
    for p in problems:
        print(f"map check: {p}")
    print(f"{report['features']} features in {report['kinds']} kinds.")
    print(f"Test files in no feature ({len(report['tests_in_no_feature'])}): {', '.join(report['tests_in_no_feature']) or 'none'}")
    print(f"Documents in no feature ({len(report['documents_in_no_feature'])}): {', '.join(report['documents_in_no_feature']) or 'none'}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
