#!/bin/bash
# 服务器现状摸底：只读，不做任何修改
echo "===== OS / 内核 ====="
cat /etc/os-release 2>/dev/null | head -3
uname -r
echo
echo "===== 资源 ====="
free -m | head -2
df -h / /opt 2>/dev/null | grep -v tmpfs
nproc
echo
echo "===== Docker ====="
docker --version 2>&1
docker compose version 2>&1
echo
echo "===== 容器 ====="
docker ps -a --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Ports}}' 2>&1
echo
echo "===== 镜像 ====="
docker images --format 'table {{.Repository}}:{{.Tag}}\t{{.Size}}\t{{.CreatedSince}}' 2>&1 | head -20
echo
echo "===== /opt/multica ====="
ls -la /opt/multica 2>&1 | head -25
echo "--- .env(脱敏) ---"
sed -E 's/(SECRET|KEY|TOKEN|PASSWORD)=.*/\1=***/' /opt/multica/.env 2>/dev/null | head -40
echo
echo "===== 常驻服务 ====="
systemctl is-active caddy cloudflared multica-url-sync.timer 2>&1
echo
echo "===== 端口监听 ====="
ss -ltnp 2>/dev/null | head -15
echo
echo "===== 隧道当前域名 ====="
journalctl -u cloudflared --no-pager -n 200 2>/dev/null | grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' | tail -3
echo
echo "===== 工具链 ====="
for c in git curl jq openssl; do printf "%s: " "$c"; command -v $c || echo MISSING; done
echo
echo "===== 出网测试 ====="
curl -s -m 10 -o /dev/null -w "github:%{http_code}\n" https://github.com 2>&1
curl -s -m 10 -o /dev/null -w "ghcr:%{http_code}\n" https://ghcr.io/v2/ 2>&1
