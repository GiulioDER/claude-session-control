"""Check the repository's Markdown documents.

Run: python scripts/doc_check.py   (exit 1 on any problem)

- every Markdown file is classified live, record or evidence in the [documents] table of
  docs/features.toml, and every record carries its banner in its first five lines;
- no relative link points at a file that does not exist;
- no path in backticks names a file that does not exist, unless docs/doc-check-allowlist.toml
  lists it with a reason;
- no file's count of dashes used as punctuation differs from docs/style-baseline.json: a rise
  fails, and so does a fall until the baseline is lowered to keep the improvement.

Every problem ends with "; fix: " and the one change that removes it.
"""

from __future__ import annotations

import json
import posixpath
import re
import sys
import tomllib
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).parent))

from repo_files import expand, matches, repo_files  # noqa: E402 the path line above makes the sibling module importable

ROOT = Path(__file__).resolve().parent.parent
MAP = "docs/features.toml"
ALLOWLIST = "docs/doc-check-allowlist.toml"
BASELINE = "docs/style-baseline.json"
KINDS = {"live", "record", "evidence"}
BANNER = "This is a record, true as of"
FENCE = re.compile(r"^(```|~~~)")
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
CODE_SPAN = re.compile(r"`([^`\n]+)`")
PATH_LIKE = re.compile(r"^[\w.-]+\.(md|py|pyw|ts|tsx|json|toml|sh|yml|yaml|png)$")
DASH = re.compile(r"[—–]|(?<=\S) -{1,2} (?=\S)")


def prose_lines(text: str):
    """(line number, line) outside fenced code blocks."""
    fenced = False
    for n, line in enumerate(text.splitlines(), 1):
        if FENCE.match(line.lstrip()):
            fenced = not fenced
            continue
        if not fenced:
            yield n, line


def path_candidate(span: str) -> str | None:
    """The repository path a code span names, or None when it is not a repository path."""
    if re.search(r"\s", span) or span.startswith(("~", "$", "/", "-", "<", "http")):
        return None
    span = re.sub(r":\d+$", "", span.split("#")[0]).rstrip("/")
    if "/" in span or PATH_LIKE.match(span):
        return span
    return None


def dash_lines(text: str) -> list[int]:
    """The line number of each dash used as punctuation, once per dash."""
    return [n for n, line in prose_lines(text) for _ in DASH.findall(CODE_SPAN.sub("", line))]


def check(root: Path = ROOT) -> list[str]:
    files = repo_files(root)
    docs = [f for f in files if f.endswith(".md")]
    problems: list[str] = []

    kinds = tomllib.loads((root / MAP).read_text(encoding="utf-8")).get("documents", {})
    for pattern, kind in kinds.items():
        if kind not in KINDS:
            problems.append(f"{MAP} [documents]: {pattern} is {kind!r}, not one of {sorted(KINDS)}; "
                            f"fix: set it to live, record or evidence")
        if not expand(pattern, docs):
            problems.append(f"{MAP} [documents]: {pattern} names no Markdown file; fix: delete its line from [documents]")

    allow = tomllib.loads((root / ALLOWLIST).read_text(encoding="utf-8")).get("allow", [])
    allowed = {}
    for entry in allow:
        if not str(entry.get("reason", "")).strip():
            problems.append(f"{ALLOWLIST}: {entry.get('path')} has no reason; "
                            f"fix: add reason = \"<why the path is not in the repository>\" to its entry")
        allowed[entry.get("path")] = False

    baseline = json.loads((root / BASELINE).read_text(encoding="utf-8"))
    for name in sorted(baseline.keys() - set(docs)):
        problems.append(f"{BASELINE}: {name} is not a Markdown file of the repository; fix: delete \"{name}\" from it")

    for doc in docs:
        text = (root / doc).read_text(encoding="utf-8")
        kind = next((k for p, k in kinds.items() if matches(p, doc) or p == doc), None)
        if kind is None:
            problems.append(f"{doc}: not classified live, record or evidence in {MAP} [documents]; "
                            f"fix: add \"{doc}\" = \"live\" (or \"record\", \"evidence\") under [documents] in {MAP}")
        if kind == "record" and PurePosixPath(doc).name != "CHANGELOG.md" \
                and BANNER not in "\n".join(text.splitlines()[:5]):
            problems.append(f"{doc}: a record needs the banner '{BANNER} <date>' in its first five lines; "
                            f"fix: add '{BANNER} <date>; the code may have moved on.' as one of its first five lines")

        for n, line in prose_lines(text):
            for target in LINK.findall(line):
                if re.match(r"^[a-z]+:|^#", target):
                    continue
                path = posixpath.normpath(posixpath.join(posixpath.dirname(doc), target.split("#")[0]))
                if path.startswith("..") or not expand(path, files):
                    problems.append(f"{doc}:{n}: broken link to {target}; fix: point the link at a file that exists, or remove it")
            for span in CODE_SPAN.findall(line):
                path = path_candidate(span)
                if path is None:
                    continue
                if path in allowed:
                    allowed[path] = True
                elif not expand(path, files):
                    problems.append(f"{doc}:{n}: `{span}` names no file in the repository; "
                                     f"fix: correct the path, or add it with a reason to {ALLOWLIST}")

        lines = dash_lines(text)
        count, was = len(lines), baseline.get(doc, 0)
        if count > was:
            problems.append(f"{doc}: {count} dashes used as punctuation, more than the baseline {was}; fix: on line "
                            f"{', '.join(map(str, sorted(set(lines))))} use a comma, colon, semicolon, parentheses or full stop")
        elif count < was:
            problems.append(f"{doc}: {count} dashes used as punctuation, fewer than the baseline {was}; "
                            f"fix: set \"{doc}\": {count} in {BASELINE}")

    for path, used in allowed.items():
        if not used:
            problems.append(f"{ALLOWLIST}: {path} is no longer named by any document; fix: delete its entry")
    return problems


def main() -> int:
    problems = check()
    for p in problems:
        print(f"doc check: {p}")
    print("doc check: " + (f"{len(problems)} problems" if problems else "clean"))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
