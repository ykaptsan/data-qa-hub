#!/usr/bin/env bash
# The daily refresh as a cloud agent runs it (fresh container, cloned repo, secrets as env vars, nothing else persists).
#   restore   copy the hub's state (data/hub2/live.sqlite, data/live/) out of the single-commit orphan branch hub-state
#   refresh   scripts/refresh_hub2.sh (pull Snowflake, run the checks, build data/hub2/share.html)
#   publish   snapshot the store with SQLite's backup API, check it, and rewrite hub-state as a new single commit,
#             pushed with --force-with-lease against the commit we started from (a concurrent run makes the push fail
#             instead of overwriting it). History never accumulates: the branch is always one commit.
# Usage: scripts/cloud_refresh.sh [full] [edits-dir]   full cycle (restore, pull live-hub edits from edits-dir if given, refresh, publish)
#        scripts/cloud_refresh.sh seed       publish the local state as the first hub-state commit (run once, from the laptop)
#        scripts/cloud_refresh.sh restore    only restore (for working on the state locally)
# The claude.ai artifact itself is published by the agent after this script, from data/hub2/share.html.
set -euo pipefail
cd "$(dirname "$0")/.."
BR=hub-state
MODE=${1:-full}
EDITS=${2:-}
GITID=(-c user.name="QA Hub refresh" -c user.email="qa-hub@users.noreply.github.com")

restore() {
  git fetch -q origin "refs/heads/$BR" || { echo "no $BR branch on origin yet; run 'scripts/cloud_refresh.sh seed' from a machine that has the state"; exit 3; }
  START=$(git rev-parse FETCH_HEAD)
  mkdir -p data/hub2 data/live
  git archive FETCH_HEAD | tar -x -C .
  echo "restored state from $BR @ ${START:0:10}: $(du -sh data/hub2/live.sqlite | cut -f1) store, $(ls data/live/*.json | wc -l | tr -d ' ') pulled files"
}

publish() {
  local start=${1:-}
  python_bin=.venv/bin/python; [ -x "$python_bin" ] || python_bin=python3
  $python_bin - <<'PY'
import sqlite3, sys
src = sqlite3.connect("data/hub2/live.sqlite"); dst = sqlite3.connect("data/hub2/state-snapshot.sqlite")
src.backup(dst); src.close()
ok = dst.execute("pragma integrity_check").fetchone()[0]; dst.close()
sys.exit(0 if ok == "ok" else (print("snapshot integrity check failed:", ok) or 1))
PY
  export GIT_INDEX_FILE=$(mktemp); rm -f "$GIT_INDEX_FILE"   # git wants a path that does not exist yet, not an empty file
  git add -f data/live
  git rm -q --cached -r --ignore-unmatch 'data/live/*.tmp' 2>/dev/null || true
  git update-index --add --cacheinfo "100644,$(git hash-object -w data/hub2/state-snapshot.sqlite),data/hub2/live.sqlite"
  TREE=$(git write-tree); unset GIT_INDEX_FILE
  rm -f data/hub2/state-snapshot.sqlite
  COMMIT=$(git "${GITID[@]}" commit-tree "$TREE" -m "hub state $(date -u +%Y-%m-%dT%H:%MZ)")
  if [ -n "$start" ]; then
    git push -q --force-with-lease="refs/heads/$BR:$start" origin "$COMMIT:refs/heads/$BR"
  else
    git push -q --force origin "$COMMIT:refs/heads/$BR"
  fi
  echo "published state to $BR @ ${COMMIT:0:10}"
}

case "$MODE" in
  seed)    publish "" ;;
  restore) restore ;;
  full)
    restore
    if [ -n "$EDITS" ]; then
      pyb=.venv/bin/python; [ -x "$pyb" ] || { python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt; }
      .venv/bin/python scripts/pull_hub_edits.py "$EDITS"
    fi
    ./scripts/refresh_hub2.sh
    publish "$START" ;;
  sync)
    # Laptop side of the split (the cloud session has no artifact tools): take the state the cloud run left, apply the
    # live hub's edits, build share.html for the desktop task to publish, and push the state back so the edits persist.
    restore
    pyb=.venv/bin/python; [ -x "$pyb" ] || { python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt; }
    if [ -n "$EDITS" ]; then .venv/bin/python scripts/pull_hub_edits.py "$EDITS"; fi
    if [ -f .env ]; then set -a; source .env; set +a; fi
    .venv/bin/python scripts/share_hub2.py 2>&1 | grep -v -e FutureWarning -e "options = self" -e TestClient | tail -1
    publish "$START" ;;
  *) echo "usage: $0 [full|seed|restore|sync [edits-dir]]"; exit 2 ;;
esac
