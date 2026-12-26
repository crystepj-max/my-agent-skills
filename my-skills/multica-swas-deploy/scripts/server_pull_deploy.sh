#!/bin/bash
# 阶段 3（GHCR 版）：服务器只拉取云端构建好的镜像并重建容器，不在机上构建。
# 前置：GitHub Actions docker-build.yml 已成功，GHCR 包可见性已设为 public（或服务器已 docker login）。
set -u
cd /opt/multica

BACKEND_IMG=ghcr.io/crystepj-max/multica-janeai-backend:dev
FRONTEND_IMG=ghcr.io/crystepj-max/multica-janeai-web:dev

echo "===== [1/5] 停用机上构建覆盖，改用 GHCR 镜像 ====="
TS=$(date +%Y%m%d%H%M%S)
if [ -f build.override.yml ]; then
  mv build.override.yml "backups/build.override.yml.$TS"
  echo "已归档机上构建覆盖 → backups/build.override.yml.$TS"
fi
cat > image.override.yml <<EOF
# 云端构建镜像（GitHub Actions docker-build.yml 自动维护）
services:
  backend:
    image: $BACKEND_IMG
  frontend:
    image: $FRONTEND_IMG
EOF
cat image.override.yml

echo
echo "===== [2/5] 拉取镜像 ====="
docker compose -f docker-compose.selfhost.yml -f image.override.yml pull backend frontend 2>&1 | tail -6

echo
echo "===== [3/5] 重建容器（数据库迁移由启动脚本自动执行） ====="
docker compose -f docker-compose.selfhost.yml -f image.override.yml up -d --force-recreate 2>&1 | tail -10

echo
echo "===== [4/5] 等待健康检查 ====="
OK=0
for i in $(seq 1 40); do
  sleep 5
  if curl -s -m 5 -o /dev/null -w '%{http_code}' http://127.0.0.1:8080/health 2>/dev/null | grep -q 200; then
    echo "后端 /health 200（第 ${i} 次探测）"; OK=1; break
  fi
  echo "  等待中... ($i)"
done
[ "$OK" = "1" ] || echo "🔴 后端未在 200 秒内恢复，需要排查日志"

echo
echo "===== [5/5] 校验 ====="
echo "--- 容器 ---"
docker compose -f docker-compose.selfhost.yml -f image.override.yml ps --format 'table {{.Service}}\t{{.Image}}\t{{.Status}}'
echo "--- 数据库迁移校验（zcode/workbuddy 是否进入白名单） ---"
PGU=${POSTGRES_USER:-multica}; PGD=${POSTGRES_DB:-multica}
docker compose -f docker-compose.selfhost.yml exec -T postgres \
  psql -U "$PGU" -d "$PGD" -tAc \
  "select pg_get_constraintdef(oid) from pg_constraint where conname='runtime_profile_protocol_family_check';" 2>&1 \
  | tr ',' '\n' | grep -i -E 'zcode|workbuddy' || echo "🔴 未检出 zcode/workbuddy，需要排查迁移"
echo "--- 本地链路 ---"
printf 'backend :8080/health : '; curl -s -m 8 -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/health
printf 'frontend :3000       : '; curl -s -m 8 -o /dev/null -w '%{http_code}\n' http://127.0.0.1:3000/
echo "--- 资源 ---"
free -m | head -2
