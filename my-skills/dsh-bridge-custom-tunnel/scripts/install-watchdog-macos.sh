#!/usr/bin/env bash
# 安装/更新 dsh-bridge 自建隧道看门狗（macOS LaunchAgent）。
set -euo pipefail
SKILL_DIR="$(cd "$(dirname "$0")/.." && pwd)"
DEST="${HOME}/.dsh/dsh-bridge/tunnel-watchdog.mjs"
PLIST="${HOME}/Library/LaunchAgents/io.github.chris.dsh-tunnel-watchdog.plist"
LABEL="io.github.chris.dsh-tunnel-watchdog"
NODE="/opt/homebrew/bin/node"
[ -x "$NODE" ] || NODE="/opt/homebrew/bin/node"
[ -x "$NODE" ] || NODE="$(command -v node || true)"
[ -n "$NODE" ] || { echo "未找到 node，请先安装 Node.js"; exit 1; }
mkdir -p "${HOME}/.dsh/dsh-bridge" "${HOME}/Library/LaunchAgents"
cp "$SKILL_DIR/templates/tunnel-watchdog.mjs" "$DEST"
chmod 755 "$DEST"
sed -e "s|__NODE__|$NODE|g" -e "s|__HOME__|$HOME|g" "$SKILL_DIR/templates/tunnel-watchdog.plist.template" > "$PLIST"
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
launchctl enable "gui/$(id -u)/$LABEL" 2>/dev/null || true
echo "已安装: $DEST"
echo "已加载: $PLIST (node=$NODE)"
