#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
SKILL_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
REPO_DIR="$(cd "$SKILL_DIR/../.." && pwd)"
DIST_DIR="$REPO_DIR/dist"

mkdir -p "$DIST_DIR"
rm -f "$DIST_DIR/video.skill"

# The .skill bundle is a tar.gz of skills/video/ as the root
cd "$SKILL_DIR"
tar czf "$DIST_DIR/video.skill" \
  --exclude='__pycache__' \
  --exclude='*.pyc' \
  --exclude='.DS_Store' \
  .

echo "Built: $DIST_DIR/video.skill"
echo "Upload this file at claude.ai to install the /video skill."
ls -lh "$DIST_DIR/video.skill"
