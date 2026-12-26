#!/bin/bash
# 阶段 1：准备构建环境（加交换内存 + 拉源码 + 写构建覆盖文件 + 备份现状）
# 幂等：重复执行安全
set -u

SRC_DIR=/opt/multica-src
REPO=https://github.com/crystepj-max/multica-janeai.git
BRANCH=${BRANCH:-feat/workbuddy-zcode-runtimes}

echo "===== [1/4] 备份现状 ====="
mkdir -p /opt/multica/backups
TS=$(date +%Y%m%d%H%M%S)
cp -a /opt/multica/.env "/opt/multica/backups/.env.$TS" 2>/dev/null
cp -a /opt/multica/docker-compose.selfhost.yml "/opt/multica/backups/docker-compose.selfhost.yml.$TS" 2>/dev/null
docker inspect --format '{{.Image}}' multica-backend-1 > "/opt/multica/backups/images.$TS.txt" 2>/dev/null
docker inspect --format '{{.Image}}' multica-frontend-1 >> "/opt/multica/backups/images.$TS.txt" 2>/dev/null
echo "备份完成：$TS"
ls -la /opt/multica/backups | tail -5

echo
echo "===== [2/4] 交换内存（构建需要） ====="
if swapon --show | grep -q '^/swapfile'; then
  echo "已存在交换内存："
  swapon --show
else
  echo "创建 4G 交换文件..."
  fallocate -l 4G /swapfile || dd if=/dev/zero of=/swapfile bs=128M count=32
  chmod 600 /swapfile
  mkswap /swapfile >/dev/null
  swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
  echo "交换内存已启用"
fi
free -m | head -3

echo
echo "===== [3/4] 拉取源码 ====="
if [ -d "$SRC_DIR/.git" ]; then
  echo "源码目录已存在，更新："
  cd "$SRC_DIR" && git fetch --depth 1 origin "$BRANCH" && git checkout -f "$BRANCH" && git reset --hard "origin/$BRANCH"
else
  git clone --depth 1 -b "$BRANCH" "$REPO" "$SRC_DIR"
fi
cd "$SRC_DIR" && echo "HEAD: $(git rev-parse --short HEAD)  $(git log -1 --pretty=%s)"
ls "$SRC_DIR" | head -12

echo
echo "===== [4/4] 写构建覆盖文件 ====="
COMMIT=$(cd "$SRC_DIR" && git rev-parse --short HEAD)
cat > /opt/multica/build.override.yml <<EOF
# 从本地源码构建镜像（覆盖官方 GHCR 镜像）
services:
  backend:
    image: multica-backend:dev
    build:
      context: $SRC_DIR
      dockerfile: Dockerfile
      args:
        VERSION: dev
        COMMIT: $COMMIT
        DATE: $(date -u +%Y-%m-%dT%H:%M:%SZ)
  frontend:
    image: multica-web:dev
    build:
      context: $SRC_DIR
      dockerfile: Dockerfile.web
      args:
        NEXT_PUBLIC_APP_VERSION: dev
EOF
cat /opt/multica/build.override.yml
echo
echo "配置自检："
docker compose -f /opt/multica/docker-compose.selfhost.yml -f /opt/multica/build.override.yml config --quiet && echo "compose 配置 OK"
