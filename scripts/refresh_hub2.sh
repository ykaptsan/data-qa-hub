#!/usr/bin/env bash
# Daily hub2 refresh, the part that needs no Claude session:
#   1. back up data/hub2/live.sqlite (keeps the last 7)
#   2. pull the Snowflake datasets into data/live with the service user (scripts/pull_live.py)
#   3. run the checks (python -m hub2.jobs run); Violet asks run per config/hub2.yaml unless HUB2_VIOLET_ON_RUN=0
#   4. build data/hub2/share.html (scripts/share_hub2.py)
# Publishing share.html to the claude.ai artifact is done by the Claude scheduled task that calls this script.
# Prints one summary line per step; exits non-zero on the first failure. Never prints credentials.
set -euo pipefail
cd "$(dirname "$0")/.."
if [ ! -x .venv/bin/python ]; then   # fresh container: make the venv (about a minute)
  python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt
fi
PY=.venv/bin/python
LOGDIR=data/hub2/logs; mkdir -p "$LOGDIR" data/hub2/backups
STAMP=$(date +%Y-%m-%d-%H%M)
LOG="$LOGDIR/refresh-$STAMP.log"
exec > >(tee -a "$LOG") 2>&1
echo "== hub2 refresh $STAMP"
if [ -f .env ]; then set -a; source .env; set +a; fi   # laptop; a container gets the same names as env vars
if [ -f data/hub2/live.sqlite ]; then
  cp data/hub2/live.sqlite "data/hub2/backups/live-$STAMP-before-refresh.sqlite"
  ls -t data/hub2/backups/live-*-before-refresh.sqlite | tail -n +8 | xargs -I{} rm -f {}
  echo "backup: data/hub2/backups/live-$STAMP-before-refresh.sqlite"
fi
echo "== pull"
$PY scripts/pull_live.py 2>&1 | grep -v -e FutureWarning -e "options = self"
echo "== run"
$PY -m hub2.jobs run --mode from_dir --path data/live 2>&1 | grep -v -e FutureWarning -e "options = self" | grep -E '^\{|^   (LP|SP|PF|CR|PL|NM|DL|NK|FR):' | grep -E '^\{' 
echo "== build"
$PY scripts/share_hub2.py 2>&1 | grep -v -e FutureWarning -e "options = self" -e TestClient | tail -1
echo "== done $(date +%H:%M)"
