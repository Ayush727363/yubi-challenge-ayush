#!/usr/bin/env bash
# Time a cold `make run` and write reports/timing.json.
# WARNING: runs `docker builder prune -af`, which clears ALL Docker build cache on this machine.
set -euo pipefail
cd "$(dirname "$0")/.."

LIMIT_S=180

echo "WARNING: this deletes ALL Docker build cache on this machine, for every project,"
echo "         plus the callguard image and its two base images."
if [ "${CONFIRM:-}" != yes ]; then
  if [ ! -t 0 ]; then
    echo "Not interactive. Set CONFIRM=yes to proceed." >&2
    exit 2
  fi
  read -r -p "Type 'yes' to continue: " answer
  [ "$answer" = yes ] || { echo "Aborted."; exit 2; }
fi

docker info >/dev/null # fail before deleting anything if Docker is not running
mkdir -p reports
rm -f reports/timing.json

# Base images left on disk would make the "cold" time look better than it is.
docker rm -f cg-run >/dev/null 2>&1 || true
for ref in callguard $(sed -n 's/^FROM \([^ ]*\).*/\1/p' Dockerfile); do
  if id=$(docker image inspect --format '{{.Id}}' "$ref" 2>/dev/null); then
    docker image rm -f "$id" >/dev/null
  fi
  if docker image inspect "$ref" >/dev/null 2>&1; then
    echo "Could not remove $ref; the run would not be cold." >&2
    exit 1
  fi
done
docker builder prune -af

started_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)
git_sha=$(git rev-parse HEAD 2>/dev/null || echo unknown)
if [ "$git_sha" != unknown ] && [ -n "$(git status --porcelain)" ]; then
  git_sha="$git_sha-dirty"
fi

SECONDS=0
make run 2>&1 | tee reports/timed_run.log
total_s=$SECONDS

phases=$(sed -n 's/^callguard-timing //p' reports/timed_run.log)
build_s=$(sed 's/.*build=\([0-9]*\).*/\1/' <<<"$phases")
run_s=$(sed 's/.*run=\([0-9]*\).*/\1/' <<<"$phases")
within_limit=$([ "$total_s" -le "$LIMIT_S" ] && echo true || echo false)

cat >reports/timing.json <<JSON
{
  "started_at": "$started_at",
  "git_sha": "$git_sha",
  "docker_version": "$(docker version --format '{{.Server.Version}}')",
  "docker_cpus": $(docker info --format '{{.NCPU}}'),
  "build_seconds": $build_s,
  "run_seconds": $run_s,
  "total_seconds": $total_s,
  "limit_seconds": $LIMIT_S,
  "within_limit": $within_limit
}
JSON
cat reports/timing.json
[ "$within_limit" = true ]
