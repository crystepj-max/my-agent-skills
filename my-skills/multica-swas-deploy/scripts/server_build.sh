#!/bin/bash
# 阶段 2：构建镜像。用法：server_build.sh start|status
# start 会放到后台跑并写日志，避免远程命令超时
LOG=/var/log/multica-build.log
set -u

case "${1:-status}" in
start)
  rm -f "$LOG"
  nohup bash -c '
    docker compose -f /opt/multica/docker-compose.selfhost.yml \
                   -f /opt/multica/build.override.yml build \
      > /var/log/multica-build.log 2>&1
    echo "BUILD_EXIT=$?" >> /var/log/multica-build.log
  ' >/dev/null 2>&1 &
  sleep 5
  echo "构建已在后台启动，日志： $LOG"
  tail -5 "$LOG" 2>/dev/null
  ;;
status)
  if [ ! -f "$LOG" ]; then echo "NOT_STARTED"; exit 0; fi
  if grep -q '^BUILD_EXIT=' "$LOG"; then
    echo "FINISHED $(grep '^BUILD_EXIT=' "$LOG" | tail -1)"
  else
    echo "RUNNING"
  fi
  echo "--- 日志尾部 ---"
  tail -12 "$LOG"
  ;;
*)
  echo "用法: $0 start|status" ;;
esac
