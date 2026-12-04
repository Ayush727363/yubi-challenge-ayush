#!/usr/bin/env bash
# Build the image, run the pipeline offline and copy its reports to reports/.
# Uses `docker cp` instead of a bind mount, which breaks on Windows paths with spaces.
set -euo pipefail
cd "$(dirname "$0")/.."
export MSYS_NO_PATHCONV=1 # stop Git Bash rewriting container paths; ignored on Linux

IMAGE=callguard
CONTAINER=cg-run

remove_container() { docker rm -f "$CONTAINER" >/dev/null 2>&1 || true; }
trap remove_container EXIT
remove_container

# A failed run must never leave an older report looking current.
mkdir -p reports
rm -f reports/report.json reports/report.md

# .git is not in the image, so the report gets the commit from here.
git_sha=$(git rev-parse HEAD 2>/dev/null || echo unknown)
if [ "$git_sha" != unknown ] && [ -n "$(git status --porcelain)" ]; then
  git_sha="$git_sha-dirty"
fi

SECONDS=0
docker build -t "$IMAGE" .
build_s=$SECONDS

status=0
docker run --name "$CONTAINER" --network none -e "CALLGUARD_GIT_SHA=$git_sha" "$IMAGE" || status=$?
total_s=$SECONDS

# Copy reports even after a failed run, for diagnosis, but keep that run's exit code.
if ! docker cp "$CONTAINER:/app/reports/." reports/ && [ "$status" -eq 0 ]; then
  status=1
fi

echo "callguard-timing build=$build_s run=$((total_s - build_s)) total=$total_s"
exit "$status"
