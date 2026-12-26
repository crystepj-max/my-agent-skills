#!/bin/bash
# 阶段 4：端到端验证
set -u
cd /opt/multica

echo "===== 容器与镜像 ====="
docker compose -f docker-compose.selfhost.yml -f image.override.yml ps --format 'table {{.Service}}\t{{.Image}}\t{{.Status}}' 2>/dev/null \
  || docker compose -f docker-compose.selfhost.yml ps --format 'table {{.Service}}\t{{.Image}}\t{{.Status}}'

echo
echo "===== 本地链路 ====="
printf 'backend /health : '; curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/health
printf 'frontend /      : '; curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:3000/
printf 'caddy :80       : '; curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:80/health

echo
echo "===== 公网链路 ====="
TUNNEL=$(grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' /opt/multica/.env | head -1)
echo "当前对外地址（来自 .env）: $TUNNEL"
if [ -n "$TUNNEL" ]; then
  printf '公网 /health : '; curl -s -o /dev/null -w '%{http_code}\n' "$TUNNEL/health"
  printf '公网 首页    : '; curl -s -o /dev/null -w '%{http_code}\n' "$TUNNEL/"
  echo "--- 首页是否含新运行时标识 ---"
  curl -s "$TUNNEL/" | grep -o -i -E 'zcode|workbuddy' | sort | uniq -c | head
fi

echo
echo "===== 运行时能力（后端暴露的 agent 类型） ====="
docker compose -f docker-compose.selfhost.yml logs backend 2>&1 | grep -i -E 'zcode|workbuddy' | tail -5 || echo "（日志中未出现，属正常：仅在使用时才打印）"

echo
echo "===== 资源占用 ====="
free -m | head -2
df -h / | tail -1
