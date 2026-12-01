# Verify: doc-check

## Reach it

The `doc-check` job of every pull request (`.github/workflows/docs.yml`), or `scripts/check`
from the repository root, which runs it.

## Drive it

```verify
python scripts/test_doc_check.py
python scripts/doc_check.py
```

It works when the tests print `OK` and the check prints "doc check: clean".

## Evidence

The printed line.

## Gotchas

- A path in backticks that starts with `~` or `/` is outside the repository and not checked.
- A bare file name such as `status.json` counts as a path; the bridge files are allowlisted in
  `docs/doc-check-allowlist.toml` because they live in the user's home folder.
- A fall in the dash count fails too, until `docs/style-baseline.json` is lowered.
