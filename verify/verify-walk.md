# Verify: verify-walk

## Reach it

The `verify` workflow (`.github/workflows/verify.yml`): weekly, by hand from the Actions tab, and
on pull requests that touch `verify/` or the walk. On a scheduled run that fails it opens an issue.

## Drive it

```verify
python scripts/test_verify_walk.py
```

It works when the tests print `OK`. To walk every file: `python scripts/verify_walk.py`; to walk
one: `python scripts/verify_walk.py pause`.

## Evidence

The `OK` line; for a full walk, one "ok" line per block and "0 verify blocks failed."

## Gotchas

- Only fenced blocks tagged `verify` run; steps that need the desktop app are prose and never run.
- This file's own block runs the walk's tests, not the walk, so the walk does not run itself.
- On Windows the blocks run in the `bash` found on the PATH; it must be Git Bash, not WSL.
- The walk runs on `windows-latest`, the platform the plugin is tested on. On Linux the bar
  refuses to start, and 20 of the 38 mod tests failed in a Linux run (2026-11-30). Those are the
  tests that read or write a bridge file, and their fixtures use a Windows home folder, the likely
  cause; it is not yet confirmed on Linux.
