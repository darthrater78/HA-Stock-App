#!/usr/bin/env bash
# Prints code=false only if every file changed since $1 is documentation that
# no CI job builds, tests or lints; anything unsure prints code=true, so a
# failure here runs everything (fail closed). Runs locally the same way:
#   bash scripts/ci-changes.sh origin/master
set -euo pipefail
base="${1:-}"
all() { echo "ci-changes: $1, running everything" >&2; echo code=true; exit 0; }
[ -n "$base" ] && [ "$base" != 0000000000000000000000000000000000000000 ] || all "no base"
git cat-file -e "$base^{commit}" 2>/dev/null || all "base $base not in clone"
changed=$(git diff --name-only "$base" HEAD)
[ -n "$changed" ] || all "empty diff"
while IFS= read -r f; do
  case "$f" in
    # Only what no job reads. hacs.json, manifest.json, strings.json and
    # translations/ are validated by hacs/hassfest and must never be listed.
    *.md | LICENSE | .gitignore | examples/* | *.png | *.jpg | *.jpeg | *.gif | *.webp) ;;
    *) all "$f is not docs" ;;
  esac
done <<< "$changed"
echo code=false
