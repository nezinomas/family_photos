#!/usr/bin/env bash
# A Stage's checks before review (plan photos-v1, How to run 3), one line per step.
APPS="photos users"
cd "$(git rev-parse --show-toplevel)" || exit 1
tests="project/config"
for app in $APPS; do tests="$tests project/$app"; done
fail=0
step() {
  name=$1; shift
  if out=$("$@" 2>&1); then echo "ok    $name"; else
    echo "FAIL  $name"; echo "$out" | tail -20; fail=1; fi
}
step "ruff check" uv run ruff check project .claude
step "ruff format" uv run ruff format --check project .claude
step "ruff PLC0415" uv run ruff check --select PLC0415 project
step "pytest" uv run pytest -n auto -q $tests
step "hook tests" uv run pytest .claude/hooks -q -p no:django -o addopts=""
# every file in the tree, tracked or new, as numstat rows for the hook's check
tree_files() {
  git -c core.quotePath=false diff --numstat --no-renames "$(git hash-object -t tree /dev/null)"
  git -c core.quotePath=false ls-files -o --exclude-standard | sed 's/^/0	0	/'
}
family_data() { tree_files | sh .githooks/family-data.sh; }
step "family data" family_data
exit $fail
