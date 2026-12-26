#!/bin/bash
# 阶段 0：重启后体检（只读，不做任何修改）
# 回答三个问题：① 控制通道是否回来 ② 服务是否自愈 ③ 外网地址是否变更
echo "===== [A] 机器基本状态 ====="
uptime
echo "--- 负载（若 1 分钟负载 > CPU 核数，说明仍在忙）---"
nproc
cat /proc/loadavg
echo
echo "--- 内存 / 交换（单位 MB）---"
free -m | head -3

echo
echo "===== [B] 远程控制通道（阿里云助手）====="
systemctl is-active aliyun-service 2>&1 || true
ps aux | grep -i -E 'aliyun|assist' | grep -v grep | head -3 || echo "（未见助手进程）"

echo
echo "===== [C] 服务自愈情况 ====="
echo "--- Docker 守护 ---"
systemctl is-active docker 2>&1
echo "--- 容器状态 ---"
cd /opt/multica 2>/dev/null && docker compose -f docker-compose.selfhost.yml ps --format 'table {{.Service}}\t{{.Status}}\t{{.Ports}}' 2>&1
echo "--- 容器是否设为随机器自动启动 ---"
docker inspect -f '{{.Name}} restart={{.HostConfig.RestartPolicy.Name}}' $(docker ps -aq) 2>/dev/null | head

echo
echo "===== [D] 外网通道 ====="
for s in cloudflared caddy multica-url-sync.timer; do
  printf "%-26s 运行中=%s 开机自启=%s\n" "$s" "$(systemctl is-active $s 2>&1)" "$(systemctl is-enabled $s 2>&1)"
done
echo "--- 隧道当前地址（最近日志）---"
journalctl -u cloudflared --no-pager -n 100 2>/dev/null | grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' | tail -3 || echo "（日志中未取到地址）"
echo "--- .env 中记录的对旧地址 ---"
grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' /opt/multica/.env 2>/dev/null | head -3

echo
echo "===== [E] 本地链路自检 ====="
printf 'backend :8080 /health : '; curl -s -m 8 -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/health 2>&1
printf 'frontend :3000        : '; curl -s -m 8 -o /dev/null -w '%{http_code}\n' http://127.0.0.1:3000/ 2>&1
printf 'caddy :80             : '; curl -s -m 8 -o /dev/null -w '%{http_code}\n' http://127.0.0.1/health 2>&1

echo
echo "===== [F] 未完成的构建是否残留 ====="
if [ -f /var/log/multica-build.log ]; then
  if grep -q '^BUILD_EXIT=' /var/log/multica-build.log; then
    echo "构建已结束：$(grep '^BUILD_EXIT=' /var/log/multica-build.log | tail -1)"
  else
    echo "构建日志存在但未写结束标记 —— 构建被中断，需要重跑"
  fi
  echo "--- 日志尾部 ---"
  tail -8 /var/log/multica-build.log
else
  echo "无构建日志"
fi
echo "--- 源码状态 ---"
cd /opt/multica-src 2>/dev/null && echo "HEAD: $(git rev-parse --short HEAD) $(git log -1 --pretty=%s)" || echo "（源码目录不存在）"
echo "--- 新镜像是否已产出 ---"
docker images --format 'table {{.Repository}}:{{.Tag}}\t{{.CreatedSince}}' 2>/dev/null | grep -E 'multica-(backend|web)' || echo "（尚未产出新镜像）"
