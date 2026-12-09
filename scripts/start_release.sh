#!/usr/bin/env bash
# Starts a release: creates the branch release/<version> from develop
# and sets <version> in pyproject.toml and uv.lock. Staging and
# committing are left to you.
#
# Usage: scripts/start_release.sh <new version>
#        make start-release VERSION=<new version>
#
# All checks run before anything changes, so a failed check leaves the
# repository as it was.
set -euo pipefail

readonly TRUNK_BRANCH="develop"
readonly RELEASE_BRANCH_PREFIX="release/"

# Prints a message to standard error and stops the script.
fail() {
  local message="$1"
  echo "start_release: ${message}" >&2
  exit 1
}

# Stops unless the version is given and valid; uv's dry run parses it
# and prints why an invalid one is rejected.
check_version() {
  local new_version="$1"
  if [[ -z "${new_version}" ]]; then
    fail "usage: make start-release VERSION=<new version>"
  fi
  uv version --dry-run "${new_version}" >/dev/null
}

# Stops unless the given branch is checked out.
check_branch() {
  local expected_branch="$1"
  local current_branch
  current_branch="$(git branch --show-current)"
  if [[ "${current_branch}" != "${expected_branch}" ]]; then
    fail "runs on ${expected_branch}, not on ${current_branch}"
  fi
}

# Stops if a tracked file has uncommitted changes; untracked files are
# left alone, as the release touches none of them.
check_no_uncommitted_changes() {
  if [[ -n "$(git status --porcelain --untracked-files=no)" ]]; then
    fail "commit or stash your changes first"
  fi
}

new_version="${1:-}"
check_version "${new_version}"
check_branch "${TRUNK_BRANCH}"
check_no_uncommitted_changes

git switch --create "${RELEASE_BRANCH_PREFIX}${new_version}"
# --no-sync: re-lock only; the next `uv run` syncs .venv.
uv version --no-sync "${new_version}"
echo "Next: git add pyproject.toml uv.lock" \
  "&& git commit -m \"Release ${new_version}\""
