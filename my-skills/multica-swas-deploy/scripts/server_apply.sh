#!/bin/bash
# 阶段 3：用新镜像重建容器（数据库迁移由容器启动脚本自动执行）
set -u
cd /opt/multica

echo "===== 重建容器 ====="
docker compose -f docker-compose.selfhost.yml -f build.override.yml up -d --force-recreate 2>&1 | tail -20

echo
echo "===== 等待健康检查 ====="
for i in $(seq 1 40); do
  sleep 5
  if curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8080/health 2>/dev/null | grep -q 200; then
    echo "后端 /health 200（第 ${i} 次探测）"
    break
  fi
  echo "  等待中... ($i)"
done

echo
echo "===== 容器状态 ====="
docker compose -f docker-compose.selfhost.yml -f build.override.yml ps

echo
echo "===== 数据库迁移校验（zcode 是否进入协议白名单） ====="
docker compose -f docker-compose.selfhost.yml exec -T postgres \
  psql -U "${POSTGRES_USER:-multica}" -d "${POSTGRES_DB:-multica}" -tAc \
  "select pg_get_constraintdef(oid) from pg_constraint where conname='runtime_profile_protocol_family_check';" 2>&1 | tr ',' '\n' | grep -i -E "zcode|workbuddy" || echo "（未检出 zcode/workbuddy —— 需要排查迁移）"

echo
echo "===== 后端日志（尾部） ====="
docker compose -f docker-compose.selfhost.yml logs --tail=15 backend 2>&1
