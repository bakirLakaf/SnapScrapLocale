#!/usr/bin/env bash
# Get today's snaps from the Telegram run (artifact "snaps-raw") so the YouTube run
# does not ask Snapchat again (one Snapchat visit per night instead of two).
# If there is no Telegram run, or it did not share snaps, we exit normally and
# auto_dari.py downloads by itself.
# Needs: GH_TOKEN (github.token) and "actions: read" permission.
set -uo pipefail

REPO="${GITHUB_REPOSITORY:?}"
WAIT_MIN="${SNAP_SHARE_WAIT_MIN:-20}"
SINCE=$(date -u -d '3 hours ago' +%Y-%m-%dT%H:%M:%SZ)
DEADLINE=$(( $(date +%s) + WAIT_MIN * 60 ))
found=false

while :; do
  run=$(gh api "repos/$REPO/actions/workflows/daily_telegram.yml/runs?per_page=5" \
    --jq "[.workflow_runs[] | select(.created_at >= \"$SINCE\")][0] | select(. != null) | \"\(.id) \(.status)\"" \
    2>/dev/null || true)
  if [ -z "$run" ]; then
    echo "No Telegram run in the last 3 hours -> YouTube downloads by itself."
    break
  fi
  read -r run_id run_status <<<"$run"

  art=$(gh api "repos/$REPO/actions/runs/$run_id/artifacts" \
    --jq '.artifacts[] | select(.name == "snaps-raw" and .expired == false) | .id' 2>/dev/null | head -n 1 || true)
  if [ -n "$art" ]; then
    echo "Telegram run $run_id shared its snaps (artifact $art) -> downloading."
    mkdir -p stories
    if curl -sSfL -H "Authorization: Bearer $GH_TOKEN" -H "Accept: application/vnd.github+json" \
         -o "$RUNNER_TEMP/snaps-raw.zip" "https://api.github.com/repos/$REPO/actions/artifacts/$art/zip" \
       && unzip -q -o "$RUNNER_TEMP/snaps-raw.zip" -d stories; then
      found=true
      rm -f "$RUNNER_TEMP/snaps-raw.zip"
      cat stories/download_status.json 2>/dev/null && echo
      find stories/"not merged" -name '*.mp4' 2>/dev/null | wc -l | xargs echo "snaps received:"
    else
      echo "Could not download the shared snaps -> YouTube downloads by itself."
    fi
    break
  fi

  if [ "$run_status" = "completed" ]; then
    echo "Telegram run $run_id finished without sharing snaps -> YouTube downloads by itself."
    break
  fi
  if [ "$(date +%s)" -ge "$DEADLINE" ]; then
    echo "Waited $WAIT_MIN min and no snaps yet -> YouTube downloads by itself."
    break
  fi
  echo "Telegram run $run_id is $run_status, waiting for its snaps..."
  sleep 30
done

echo "found=$found" >> "${GITHUB_OUTPUT:-/dev/null}"
exit 0
