# 环境事实（2026-12 核实，操作前请再次验证）

## 拓扑

```
浏览器
  ├─ http://47.252.18.69:3001/<ACCESS_PATH>/          （IP 直连，仍可用）
  └─ https://dsh.janeai.dev/<ACCESS_PATH>/           （Cloudflare 命名隧道；当前生产入口）
        → 服务器 127.0.0.1:3001  /opt/dsh-tunnel/server.mjs
        → WebSocket /connect
        → Mac 上 DSH 桌面端 dsh-bridge 插件（回环代理 127.0.0.1:3082）
```

## 阿里云轻量应用服务器（SWAS）

- 实例 ID：`3b7e14469e2d43d085d00be10bda8234`；公网 IP `47.252.18.69`；地域 `us-east-1`；2 vCPU / 1.8 GB。
- 免 SSH 操作方式（Mac）：`multica-swas-deploy` 技能，`$PY $K/swas_client.py run --file <脚本>` 或 `--script '<shell>'`。
  - `PY=~/.workbuddy/binaries/python/envs/default/bin/python`
  - `K=~/.workbuddy/skills/multica-swas-deploy/scripts`
  - 端点必须是 `https://swas.<region>.aliyuncs.com/`；`RunCommand` 需要 Name；结果用 InvokeId 查询。
  - `--file` / `--script` 内容按 shell 执行；要跑 Python 用 heredoc 包一层。
- 隧道服务：`/opt/dsh-tunnel/{server.mjs,.env}`，systemd 单元 `dsh-tunnel.service`。
- `.env` 字段：`PORT=3001`、`TOKEN`、`ACCESS_PATH`、`PUBLIC_URL`。
- 健康检查：仅本机 `curl -sS http://127.0.0.1:3001/healthz` → `{"ok":true,"clients":N,...}`。公网不暴露 healthz。
- 日志：`journalctl -u dsh-tunnel -n 100 --no-pager`。
- 加固版 `server.mjs`（本技能 `templates/server.mjs`）：单活（新连接优先接管并终止旧连接）；按客户端 30 秒应用层 ping 更新活动时间，10 分钟无活动才清理；pending 断连返回 502 + `no-store`，空 200 加 `no-store`；静态资源磁盘缓存 `/opt/dsh-tunnel/asset-cache/`（上限 128MB、单条 32MB、`x-dsh-cache: HIT/MISS`、静态回源 600s）。
- 所有手工改动前留 `.bak-*` 备份。

## Cloudflare

- 主域名 `janeai.dev`。
- `janeai.dev` 主站（multica）：token 托管隧道 `cloudflared.service` → Caddy `:80/:443` → multica 前端 3000 / 后端 8080。
- 子域名命名隧道：UUID `fdc971ac-02bb-43b7-b2be-e32e2ce181aa`，配置 `/root/.cloudflared/config-api.yml`，服务 `cloudflared-api.service`。
- 当前 ingress：
  - `dsh-relay.janeai.dev` → `http://127.0.0.1:8787`
  - `api.janeai.dev` → `http://127.0.0.1:8080`
  - `dsh.janeai.dev` → `http://127.0.0.1:3001`（当前入口）
  - `dsh-bridge.janeai.dev` → `http://127.0.0.1:3001`（旧入口，Cloudflare 可能缓存过空 JS，不再对外使用）
  - 兜底 `http_status:404`
- Mac 侧：`~/.cloudflared/cert.pem` 已登录；`/opt/homebrew/bin/cloudflared`；访问 Cloudflare API 时可加 `HTTPS_PROXY=http://127.0.0.1:7890`。

## 本机 DSH / 插件

- 插件 `@wenbin_wb/dsh-bridge@2.17.13`（npm 最新即 2.17.13）。
- 配置 `~/.dsh/dsh-bridge/config.json`，关键字段：`customTunnel.{serverUrl,accessToken,autoStart}`、`customTunnel.publicUrl`、`proxyPort`（默认 3082）。
- 插件源码：`~/.dsh/profiles/desktop/node_modules/@wenbin_wb/dsh-bridge/lib/tunnel-client.mjs`。
  - `MAX_RECONNECT_ATTEMPTS = 5`，退避 5/10/20/40/80 秒，总计约 2.5 分钟后停止重试并停在 `error`。
  - 启动失败会清空 `customTunnel` 配置。
  - `stopCustomTunnel` 会把 `customTunnel.autoStart` 写成 `false`；`startCustomTunnel` 默认置回 `true`。
  - 来源白名单依赖 `customTunnel.publicUrl`（由服务端 `ready.publicUrl` 下发），改域名必须同步服务器 `PUBLIC_URL` 或插件 customOrigins。
- 当前 `customTunnel.serverUrl=wss://dsh.janeai.dev/connect`，`PUBLIC_URL=https://dsh.janeai.dev/<ACCESS_PATH>`。
- DSH 更新/重启后插件 rev 会变，旧静态缓存失效；运行 `scripts/prewarm-assets.py` 重新预热。
- 本机回环管理接口：`http://127.0.0.1:3082/__dsh_bridge__/loopback-token` 取 adminToken；`POST http://127.0.0.1:3082/dsh-bridge/<method>`（`getStatus`、`startCustomTunnel`、`stopCustomTunnel`、`setTunnelAutoStart`）带 JSON body `{"type":"client-request","rpcId":"...","method":"...","payload":{"adminToken":"..."}}`。
- 看门狗：`~/.dsh/dsh-bridge/tunnel-watchdog.mjs`，LaunchAgent `~/Library/LaunchAgents/io.github.chris.dsh-tunnel-watchdog.plist`，label `io.github.chris.dsh-tunnel-watchdog`，RunAtLoad + StartInterval 30 秒（平时 `state = not running` 正常，看 `runs` 和 `last exit code = 0`）；日志 `~/.dsh/dsh-bridge/tunnel-watchdog.log`。
- ClashX 持久化：`~/.config/clash/Chris_V2.yaml` 有 `DSH专用` fallback 组（香港 S03/04/07/10、日本 S03）和首条 `DOMAIN-SUFFIX,janeai.dev,DSH专用`；当前节点会随健康检查切换，API reload 后需确认 HTTP 端口仍为 7890/7891。

## 状态码语义

| 入口 | 条件 | 返回 |
| --- | --- | --- |
| 服务器根 `/` 或非 `/<ACCESS_PATH>/` | 任意 | `404` |
| `/<ACCESS_PATH>/` | 无隧道客户端 | `503` |
| `/<ACCESS_PATH>/` | 有客户端、未登录 | `401` 认证页 |
| `/<ACCESS_PATH>/?auth=...` | 有客户端、凭据有效 | `200`，标题 `<title>DSH Local Build</title>` |
| `/<ACCESS_PATH>/` | 客户端在线但链路失效 | `502` / `504` |

## 凭据位置（不要写入报告或日志）

- 服务器 `/opt/dsh-tunnel/.env`：`TOKEN`、`ACCESS_PATH`、`PUBLIC_URL`。
- 本机 `~/.dsh/dsh-bridge/config.json`：`customTunnel.accessToken`、`customTunnel.publicUrl`。
- 本机回环 token：`/__dsh_bridge__/loopback-token` 的 `adminToken`。
- DSH 桌面端当前代理端口/桥接状态可看 `lsof -iTCP -sTCP:LISTEN -P | grep node` 或运行 `scripts/check-health.sh`。

## 相关仓库与技能

- 用户技能仓库：Mac `/Users/chris/workspace/my-agent-skills`，Windows `D:\workspace\my-agent-skills`（各有未提交改动，不要覆盖）。
- 技能入口目录：Mac `/Users/chris/.agents/skills/`，Windows `C:\Users\22487\.agents\skills\`。
- 服务器批量操作技能：`~/.workbuddy/skills/multica-swas-deploy/SKILL.md`（SWAS OpenAPI，免 SSH）。


### 2026-12-23 晚：静默半死自动重连补丁
- Clash 节点会每隔数分钟静默丢弃长连接：TCP 仍 ESTABLISHED、客户端发 ping 照发，但服务端收不到，导致手机 ws-open 每 10 秒超时。
- 客户端 `tunnel-client.mjs`：心跳 15 秒，收包静默超过 45 秒即 `ws.terminate()` 触发重连；超过 1MB 的大响应发送期间暂停超时判断（`pendingLargeSends`，完成回调后刷新时间戳）；重连失败会继续排下一次（最多 50 次、退避封顶 30 秒）。
- 服务端 `server.mjs`：客户端空闲阈值最终定为 600 秒（10 分钟）兜底——2026-12-24 实测降到 120 秒会在 3.3MB gzip 大包经 Clash 慢代理上传（2–4 分钟）时中途杀掉连接，使大包一直 MISS；半死连接由客户端 45 秒无回包强断重连 + 新连接优先接管处理。ws-open 等待从 10 秒放宽到 30 秒。
- 桌面插件目录改动需重启桌面应用后才加载；重启会改变插件 rev，手机旧页面会报 `Failed to load plugins`，重新开标签页即可。


### 2026-12-27：DSH 0.4.0-alpha.1 升级后核查
- DSH 升级到 0.4.0-alpha.1（PID 40318），0.13 小时后自检 rev 签名 4fc40f49248b 与当前页面一致，预检 hit=114 new=0 fail=0；公网认证 200、WebSocket `/api/remote.mux` 101、无头 Chrome 手机视口可完整渲染工作区。
- 服务端 `server.mjs` 新增：`content-type: text/html` 且无 `cache-control` 时补 `cache-control: no-store`，避免升级换 rev 后手机缓存旧入口 HTML 继续请求旧插件包；备份 `.bak-before-html-nostore-20261227`，重启后客户端自动重连 clients=1。
- 手机若仍打不开，优先排查旧标签/旧 HTML 缓存与认证 Cookie：新开标签或无痕窗口打开桥接面板中最新完整 `?auth=` 链接。

### 2026-12-24：DSH 退出/重启/升级自检与预热改造
- 新增 LaunchAgent `io.github.chris.dsh-restart-selfcheck`（每 20 秒轮询，安装脚本 `scripts/install-selfcheck-macos.sh`，脚本 `~/.dsh/dsh-bridge/dsh-restart-selfcheck.mjs`）。只有 DSH 3082 从不可达恢复、监听 PID 变化或插件 rev 签名变化时触发完整自检：等隧道 ready → 检查/重打 tunnel-client 补丁 → 预热当前 rev → 经代理验证公网入口 401/302/200 与 `/healthz clients>=1`。
- 自检状态/日志：`~/.dsh/dsh-bridge/selfcheck-state.json`、`selfcheck.log`、`selfcheck.stderr.log`。首次失败会保留 `pendingRestart=true` 并在后续 20 秒周期重试；成功后写入 rev/PID。自检先重打补丁再等隧道（避免升级覆盖补丁后一直等不到 ready 而死循环）；`repatchPendingRestart=true` 表示文件已修好、等下次 DSH 重启加载；锁文件按 PID 存活判断，自动清理 kickstart/bootout 留下的死锁。实测 `pendingRestart=true` 触发成功：`ok rev=4ee93efb98d1 urls=119 tunnel=ready patch=ok prewarm=hit=116 new=0 fail=0 elapsed=25.3s public=root=401 clients=1`。
- `scripts/prewarm-assets.py` 已改为通过公网认证入口 + 本机 Clash 代理（`--proxy http://127.0.0.1:7890`）取 Cookie 并请求插件包，不再直连 47.252.18.69:3001（那条链路会随机 502/超时）；请求带 `--max-filesize 1`，只读响应头里的 `HTTP 200` + `x-dsh-cache: HIT/MISS`，不下载整包 body。实测全部 116 条命中 26 秒完成、`fail=0`；旧版下载 body 会耗时 240 秒并把隧道拖死。
- `scripts/patch-tunnel-client.py` 可幂等重打 `tunnel-client.mjs` 的 Clash 代理 + 心跳超时补丁；插件升级覆盖后自检会检测标记并自动重打，重打后需重启桌面端生效。
- 安装脚本优先使用 `/opt/homebrew/bin/node` 与 `/opt/homebrew/opt/python@3.14/bin/python3.14`，不要用豆包沙箱里的临时 Node 路径写 LaunchAgent。
- 2026-12-23 晚的故障链：Clash 订阅覆盖导致节点不可达 + `DSH专用` 丢失 → 修好后控制隧道经 Clash 代理但每几分钟静默半死（clients=1 但 ws-open timeout）→ 心跳超时补丁 45 秒强制重连生效，日志可见 21:34/21:44 自动重连 code=1006 后恢复。
