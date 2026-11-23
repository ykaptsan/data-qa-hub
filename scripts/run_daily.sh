#!/usr/bin/env bash
# Daily run: refresh the snapshot after the 12:00 UTC sheet loader has finished.
set -euo pipefail
cd "$(dirname "$0")/.."
python -m hub.snapshot
