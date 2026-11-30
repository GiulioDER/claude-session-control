# Verify: check-version

## Reach it

The `version` job of every pull request to `main` (`.github/workflows/version.yml`).

## Drive it

```verify
bash .github/check-version.sh HEAD
```

It works when this exits 0 and prints "No shipped files changed." (HEAD against itself). To see
it fail, commit a change under `window/` on a scratch branch without raising the version and run
`bash .github/check-version.sh origin/main`.

## Evidence

The printed line.

## Gotchas

- It compares commits, not the working tree: an uncommitted change is invisible to it.
- It has no tests of its own.
