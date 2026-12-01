# Verify: map-check

## Reach it

The `map-check` job of every pull request (`.github/workflows/docs.yml`), or `scripts/check`
from the repository root, which runs it. `scripts/new` and `scripts/check` belong to this feature.

## Drive it

```verify
python scripts/test_map_check.py
python scripts/test_commands.py
python scripts/map_check.py
```

It works when the tests print `OK` and the check exits 0, printing the feature and kind counts
and the test files and documents in no feature.

## Evidence

The printed counts.

## Gotchas

- It reads the list of features from the code with patterns over `types/index.d.ts`,
  `hooks/register.tsx` and the file names in `window/`, `.github/` and `scripts/`. If one of those
  patterns finds nothing, it fails and says so, rather than passing over an empty list.
- A stale `docs/features.md` fails it in CI; `scripts/check` rewrites the page before checking.
