#!/usr/bin/env bash
# 安装/更新 DSH 退出、重启或升级后的自动自检（macOS LaunchAgent）。
set -euo pipefail
SKILL_DIR="$(cd "$(dirname "$0")/.." && pwd)"
DEST="${HOME}/.dsh/dsh-bridge/dsh-restart-selfcheck.mjs"
PLIST="${HOME}/Library/LaunchAgents/io.github.chris.dsh-restart-selfcheck.plist"
LABEL="io.github.chris.dsh-restart-selfcheck"
NODE="/opt/homebrew/bin/node"
[ -x "$NODE" ] || NODE="/opt/homebrew/bin/node"
[ -x "$NODE" ] || NODE="$(command -v node || true)"
[ -n "$NODE" ] || { echo "未找到 node，请先安装 Node.js"; exit 1; }
PYTHON="/opt/homebrew/opt/python@3.14/bin/python3.14"
[ -x "$PYTHON" ] || PYTHON="$(command -v python3 || true)"
[ -n "$PYTHON" ] || { echo "未找到 python3"; exit 1; }
PREWARM="${SKILL_DIR}/scripts/prewarm-assets.py"
PATCH="${SKILL_DIR}/scripts/patch-tunnel-client.py"
mkdir -p "${HOME}/.dsh/dsh-bridge" "${HOME}/Library/LaunchAgents"
sed -e "s|__PYTHON__|$PYTHON|g" -e "s|__PREWARM_SCRIPT__|$PREWARM|g" -e "s|__PATCH_SCRIPT__|$PATCH|g" \
  "$SKILL_DIR/templates/dsh-restart-selfcheck.mjs" > "$DEST"
chmod 755 "$DEST"
sed -e "s|__NODE__|$NODE|g" -e "s|__HOME__|$HOME|g" \
  "$SKILL_DIR/templates/dsh-restart-selfcheck.plist.template" > "$PLIST"
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
launchctl enable "gui/$(id -u)/$LABEL" 2>/dev/null || true
echo "已安装: $DEST"
echo "已加载: $PLIST (node=$NODE python=$PYTHON)"