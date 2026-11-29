#!/usr/bin/env bash
# Fails when hooks/, window/, types/ or .claude-plugin/ changed since $1 but the version in
# .claude-plugin/plugin.json did not. Usage: check-version.sh <base-ref>
set -euo pipefail
base=$(git merge-base "$1" HEAD)
version() { git show "$1:.claude-plugin/plugin.json" | python3 -c 'import json,sys; print(json.load(sys.stdin)["version"])'; }
shipped=$(git diff --name-only "$base" HEAD -- hooks window types .claude-plugin)
if [ -z "$shipped" ]; then
  echo "No shipped files changed."
  exit 0
fi
before=$(version "$base")
after=$(version HEAD)
if [ "$before" = "$after" ]; then
  echo "Shipped files changed but the version is still $after. Raise \"version\" in .claude-plugin/plugin.json:"
  echo "$shipped"
  exit 1
fi
echo "Version $before -> $after."
