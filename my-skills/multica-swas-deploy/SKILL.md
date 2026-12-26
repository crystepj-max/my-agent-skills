---
name: multica-swas-deploy
description: 把 multica（或任意源码变更）私有化部署 / 更新部署到已有的阿里云轻量应用服务器（SWAS）。免 SSH，走阿里云 OpenAPI 远程执行。当需要「部署到阿里云轻量服务器」「更新服务器上的 multica」「在 47.252.18.69 上重新构建镜像/发版」，或需要摸底服务器状态、排查线上服务健康时使用。
agent_created: true
---

# multica 私有化部署（阿里云轻量应用服务器）

把本地源码分支构建成镜像并更新到已有的阿里云轻量应用服务器。全程免 SSH：
通过阿里云 `swas` OpenAPI 的 `RunCommand` 下发脚本文本、回读明文输出。

## 环境事实（已实测，别再踩）

| 项 | 值 |
| --- | --- |
| 实例 | `3b7e14469e2d43d085d00be10bda8234`，公网 IP `47.252.18.69`，地域 `us-east-1` |
| 规格 | 2 vCPU / 1.8 GB 内存 / 40 GB 盘（约 32 GB 可用） |
| 系统 | Alibaba Cloud Linux 3（al8 内核），Docker 26.1.3 + Compose v2.27.0 |
| 凭据 | `~/.aliyun/config.json`（profile `default`，地域 `us-east-1`） |
| 出网 | 本机必须走 ClashX 代理 `http://127.0.0.1:7890`（沙箱自带代理不放行阿里云域名） |

## 三个必须记住的坑

1. **端点不是 `swas-open`。** 正确端点是 `https://swas.<region>.aliyuncs.com/`。`swas-open.*` 域名不存在，TLS 直接被重置。
2. **`RunCommand` 必须带 `Name`**（命令标签），否则报 `MissingName`。`CommandContent` 与返回的 `Output` 都是**明文**，不要 base64。
3. **取输出要用 `InvokeId` 过滤**：`DescribeCommandInvocations` 传 `InvokeId`（不是 `InvocationId`）。列表视图的 `Output` 恒为空，只有按 `InvokeId` 查详情才带明文输出。

## 常用命令

```bash
PY=/Users/chris/.workbuddy/binaries/python/envs/default/bin/python
K=~/.workbuddy/skills/multica-swas-deploy/scripts

# 列出实例（默认只查配置地域；--scan-all 跨地域）
$PY $K/swas_client.py ls

# 执行任意 shell（明文输出）
$PY $K/swas_client.py run --script 'docker ps --format "table {{.Names}}\t{{.Status}}"'
$PY $K/swas_client.py run --file ./myscript.sh --timeout 600

```bash
# 重启后体检（回答：控制通道/服务自愈/域名是否变更/构建残留）
$PY $K/swas_client.py run --file $K/reboot_after.sh --timeout 180

# 标准四阶段部署（⚠️ deploy.py build 走机上构建，见上方红线，优先改用外部构建）
$PY $K/deploy.py prepare --branch <分支>     # 加交换内存 / 拉源码 / 写构建覆盖 / 备份
$PY $K/deploy.py build                        # 后台构建镜像
$PY $K/deploy.py build-status                 # 反复查进度
$PY $K/deploy.py apply                        # 重建容器（自动跑数据库迁移）
$PY $K/deploy.py verify                       # 端到端验证
$PY $K/deploy.py update --branch <分支>       # 串起以上全流程
```

## 部署形态

- 运行目录 `/opt/multica`：`docker-compose.selfhost.yml`（官方）+ `.env` + `build.override.yml`
- 源码目录 `/opt/multica-src`（`git clone --depth 1`），**不**混入 `/opt/multica`
- 构建覆盖 `build.override.yml` 用绝对路径 context 指向 `/opt/multica-src`，镜像名为 `multica-backend:dev` / `multica-web:dev`
- 对外：`cloudflared` 快速隧道 → Caddy(:80) → 后端 8080 / 前端 3000；`multica-url-sync.timer` 负责隧道域名漂移后自动改 `.env`
- 数据库迁移由镜像 `entrypoint.sh` 在容器启动时自动执行（`./migrate up`）

## 🔴 硬红线：不要在这台机器上构建镜像

**2 vCPU / 1.8 GB 的机器跑不了 Go + Next.js 的完整构建。** 2026-10-01 实测：构建进行到
`backend builder 7/12`（`go build ./cmd/server`）时 CPU 打满，导致：

1. 云助手进程被挤掉 → `RunCommand` 全部 `Aborted: The aliyun service is not running on the instance`，**失去远程操控能力**；
2. `cloudflared` 隧道断 → 公网域名 000，**用户访问中断**；
3. 控制台 Workbench 登录也超时（`SocketTimeoutException` on `InnerInstanceLogin`）——**连阿里云自己的后台都进不去**。

恢复手段只有一条：控制台重启实例。重启后自愈良好（约 5 分钟）。

**因此：镜像必须在服务器之外构建，服务器只负责拉取。** 首选 GitHub Actions 构建并推送到 GHCR，
`docker-compose.selfhost.yml` 只改镜像 tag；次选在本地有 Docker 的机器上构建后 `docker save | ssh load`。
若万不得已要在机上构建，必须先停业务容器、`-p 1` 限 Go 并行度、逐 stage 串行推进，并做好再次失联的心理准备。

## 重启会发生什么（2026-10-01 实测）

| 检查项 | 实测结果 |
| --- | --- |
| 远程控制通道 | 恢复，但需 3–5 分钟；期间 `echo` 探测连续失败属正常 |
| 业务容器 | 自动起来（三个容器均为 `restart=unless-stopped`） |
| Caddy / cloudflared / url-sync | 三者均 `enabled`，自动恢复 |
| 🔴 **公网域名** | **会变！** `gaming-quoted-*` → `brands-debate-*`。`multica-url-sync.timer` 会在约 30 秒内自动改 `.env` 并重建容器，无需人工干预 |
| 机上构建进度 | 全部丢失，需重跑 |

取新域名：`journalctl -u cloudflared -n 300 | grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' | tail -1`
（或看 `multica-url-sync` 日志里的地址变化行）。**每次重启后都要重新告知用户新地址。**

## 服务器是 2 GB 内存，构建要注意

- **先加 4G 交换内存**（`prepare` 已做，落 `/swapfile` 并写入 `/etc/fstab`）
- 构建放到**后台**跑（日志 `/var/log/multica-build.log`），不要塞进一次 `RunCommand`——会超时
- 构建期间 CPU 打满，云助手响应会变慢，远程命令可能要等 1–3 分钟才有回执，属正常

## 回滚

`prepare` 会在 `/opt/multica/backups/` 留下 `.env.<时间戳>`、`docker-compose.selfhost.yml.<时间戳>`、`images.<时间戳>.txt`（旧镜像 ID）。回滚：

```bash
cd /opt/multica
docker compose -f docker-compose.selfhost.yml up -d --force-recreate   # 去掉 build.override.yml 即回到官方镜像
```

## 验收标准

1. `docker compose ... ps` 三容器 Up（postgres healthy）
2. `curl 127.0.0.1:8080/health` 与公网 `<隧道域名>/health` 均 200
3. 数据库约束里能查到本次新增的运行时（例如 `zcode`）
4. 公网首页 200，且页面里能检索到新加入的运行时名称
