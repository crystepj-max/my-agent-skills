---
name: dsh-bridge-custom-tunnel
description: "搭建、配置、验证和维护 dsh-bridge 自建隧道（阿里云轻量服务器 + Cloudflare 二级域名 + 本机隧道客户端 + 自动看门狗 + DSH 重启/升级自检）。当用户要自建或迁移 dsh-bridge 隧道服务器、给 DSH 远程访问绑定自有域名、排查公网 404/502/503、Opening handshake has timed out、隧道反复掉线、DSH 重启后加载插件失败或自动预热缓存时使用。"
agent_created: true
---

# dsh-bridge 自建隧道：搭建、域名与维护

链路固定为：浏览器 → （可选）Cloudflare 二级域名 → 阿里云 SWAS 的 `dsh-tunnel`（3001）→ WebSocket `/connect` → 本机 DSH 桌面端 dsh-bridge 插件（回环代理默认 3082）→ DSH。

先读 `references/environment-facts.md` 确认当前已知的实例、路径、端口、隧道 ID 和配置位置；其中任何值都可能变化，操作前用命令核实。TOKEN、accessToken、loopback adminToken、带 `?auth=` 的链接都是凭据，不写入报告、日志或无关输出。

## 一、确认现状（每次先做）

在 Mac（运行 DSH 桌面端与 SWAS 工具的一侧）执行只读检查：

```bash
PY=~/.workbuddy/binaries/python/envs/default/bin/python
K=~/.workbuddy/skills/multica-swas-deploy/scripts
$PY $K/swas_client.py ls
$PY $K/swas_client.py run --script 'systemctl is-active dsh-tunnel; ss -lntp | grep 3001; curl -sS http://127.0.0.1:3001/healthz; echo'
```

同时用 `scripts/check-health.sh` 查看本机桥接状态与公网入口。

**完成标准**：已确认目标实例、服务器运行目录与服务名、本机桥接代理端口、现有 Cloudflare 隧道与域名、`dsh-tunnel` 是否 active 及 `/healthz` 的 `clients` 数。

## 二、部署服务器端（首次或重建）

服务器目录 `/opt/dsh-tunnel`，文件取自本技能 `templates/`：

1. 生成配置 `/opt/dsh-tunnel/.env`（参考 `templates/env.example`）：`PORT=3001`、随机 `TOKEN`、随机 `ACCESS_PATH`（如 `openssl rand -hex 12`）、`PUBLIC_URL=http://<公网IP>:3001/<ACCESS_PATH>`。
2. 写入 `templates/server.mjs` 为 `/opt/dsh-tunnel/server.mjs`。该版本已包含：单活策略（始终只保留一个隧道客户端，新连接优先接管并终止旧连接）、客户端每 15 秒应用层 ping + 服务端 10 分钟无任意消息兜底清理、WebSocket 升级等待 30 秒（大插件包经慢代理传输时避免 10 秒误超时）、客户端断开时对 pending 返回 502（绝不返回空 200，避免 Cloudflare 把空内容缓存 4 小时）、空 200 自动加 `no-store`、HTML 入口页自动加 `Cache-Control: no-store`（DSH 升级换 rev 后防止手机复用旧 HTML 加载旧插件）、以及对 `/assets/*`、`/plugins/*` 的磁盘持久化缓存（`/opt/dsh-tunnel/asset-cache/`，上限 128MB，单条 32MB，响应头 `x-dsh-cache: HIT/MISS`，静态资源超时 10 分钟，服务重启后自动加载）。不要退回旧版，也不要改回基于 ws 协议层 pong 的 60 秒心跳（实测会误杀健康连接）。服务端空闲清理不要调回 2 分钟以内：3.3MB 的 gzip 合并包经 Clash 慢代理上传可能耗时 2–4 分钟，期间客户端心跳排在大帧后面，2 分钟会中途杀掉连接并让该资源一直 MISS；半死连接由客户端 45 秒无回包强断重连 + 新连接优先接管，10 分钟只是兜底。
3. 安装依赖并自检：`cd /opt/dsh-tunnel && node --check server.mjs`；缺少 `ws` 时执行 `npm init -y && npm i ws`。
4. 写入 `templates/dsh-tunnel.service` 到 `/etc/systemd/system/dsh-tunnel.service`，执行 `systemctl daemon-reload && systemctl enable --now dsh-tunnel`。
5. 修改/更新任何服务器配置前先 `cp -a <文件> <文件>.bak-$(date +%Y%m%d-%H%M%S)`。

用 SWAS `swas_client.py run --file <脚本>` 下发脚本；脚本本身是 shell，写 Python 需要 heredoc 包一层。

**完成标准**：`systemctl is-active dsh-tunnel` 为 `active`，`curl http://127.0.0.1:3001/healthz` 返回 `{"ok":true,...,"clients":0}`，`ss -lntp` 显示 3001 监听。

## 三、配置本机 DSH 桥接插件

在 DSH 桌面端桥接面板的「自建隧道」填写：`serverUrl=ws://<服务器IP>:<端口>/connect`、`accessToken=<TOKEN>`，保存并开启。

**绑定域名后（推荐）**：把 `serverUrl` 改为 `wss://dsh.<主域名>/connect`（当前生产用 `wss://dsh.janeai.dev/connect`；旧 `dsh-bridge.janeai.dev` 曾缓存过空 JS，不要再用），让客户端隧道本身也走 Cloudflare 域名。实测在中国家庭宽带直连阿里云美国 IP 仅 16–30KB/s，首屏两个插件合并包（约 7MB + 14MB 原始 JS）要 105–200s，超过 Cloudflare 100s 源站超时直接 524；改走 WSS 后约 32s + 58s，可正常完成。要求本机代理/网络能访问该域名；若域名链路不可用，再临时退回 `ws://<IP>:3001/connect`。

需要自动化时，用本机回环管理接口（仅在本机使用，不打印 adminToken）：

```bash
TOK=$(curl -sS http://127.0.0.1:3082/__dsh_bridge__/loopback-token | python3 -c 'import sys,json;print(json.load(sys.stdin)["adminToken"])')
# method 取 getStatus / startCustomTunnel / stopCustomTunnel / setTunnelAutoStart
curl -sS -X POST http://127.0.0.1:3082/dsh-bridge/<method> -H 'content-type: application/json' \
  -d "{\"type\":\"client-request\",\"rpcId\":\"1\",\"method\":\"<method>\",\"payload\":{\"adminToken\":\"$TOK\"}}"
```

插件 2.17.x 的坑：

- `stopCustomTunnel` 会把 `customTunnel.autoStart` 持久化为 `false`；自动恢复后需 `startCustomTunnel`（默认把 autoStart 置回 true），或调用 `setTunnelAutoStart`（`{"tunnel":"customTunnel","autoStart":true}`）。
- 修改 `serverUrl` 用 `saveCustomTunnelConfig`（payload 传 `{serverUrl}` 即可，省略 `accessToken` 会保留原值），然后 `stopCustomTunnel` → `startCustomTunnel` 使其生效。
- 状态显示 `phase=error` 但开启时报「自建隧道已在运行」：先 `stopCustomTunnel`，再 `startCustomTunnel`。
- 启动失败会清空 `customTunnel` 并停在 `error`，不会后台重试；因此必须安装看门狗（第五节）和重启自检（第五之三节）。
- **本机已对桌面 profile 的 `tunnel-client.mjs` 打补丁（2.17.13 实测）**：`dsh.janeai.dev` 控制隧道经本机 Clash `127.0.0.1:7890` 的 HTTP CONNECT 代理；应用层心跳 15 秒、45 秒收不到服务端任何消息就 `ws.terminate()` 强制重连；超过 1MB 的大响应发送期间暂停 45 秒超时判断（`pendingLargeSends`，发送完成回调再刷新时间戳，避免慢代理上传 3MB 包时误杀自己，服务端 10 分钟兜底）；重连最多 50 次、退避封顶 30 秒，且单次连接失败会继续排下一次。Clash 节点会静默丢长连接（TCP 仍 ESTABLISHED 但消息不转发），没有这个超时检测就会出现 `running=true / ready` 但手机 `ws-open timeout` 的假在线。
- 该补丁在 `node_modules` 内，**插件升级/重装会覆盖**；用 `scripts/patch-tunnel-client.py` 幂等重打，自检脚本会检测关键标记并在缺失时自动重打并记录告警，重打后需重启桌面端一次才加载新代码。
- 修改补丁或 `serverUrl` 后必须重启桌面端（或至少 RPC `stopCustomTunnel` → `startCustomTunnel`）；重启会改变插件 rev，旧标签页会报 `Failed to load plugins`，手机端关掉所有旧标签页重新打开完整链接即可。

**完成标准**：`getStatus` 返回 `customTunnel.running=true`、`state.phase=ready`；本机进程与服务器 3001 有 `ESTABLISHED` 连接；服务器 `/healthz` 的 `clients=1`；未登录访问 `<rawUrl>/` 返回 `401`。

## 四、绑定二级域名（推荐）

使用二级域名 `dsh.<主域名>`（当前为 `dsh.janeai.dev`；早期 `dsh-bridge.<主域名>` 因 Cloudflare 缓存过空 JS 已弃用），不要把隧道挂到已有站点（如 `janeai.dev/dsh-bridge`）的路径下：`janeai.dev` 承载 multica，`/assets`、`/api` 等绝对路径会与隧道页面冲突。

1. **DNS**：优先用本机已有 Cloudflare 登录凭据创建 CNAME（命令需能访问 Cloudflare，可加 `HTTPS_PROXY=http://127.0.0.1:7890`）：
   ```bash
   cloudflared tunnel route dns <tunnel-uuid> dsh.<主域名>
   ```
   或在 Cloudflare 控制台新增 CNAME 指向 `<tunnel-uuid>.cfargotunnel.com`。
2. **服务器 ingress**：编辑对应 cloudflared 的配置文件（当前为 `/root/.cloudflared/config-api.yml`），在末尾 `- service: http_status:404` 之前加入：
   ```yaml
     - hostname: dsh.<主域名>
       service: http://127.0.0.1:3001
   ```
   备份后 `systemctl restart cloudflared-api`，确认 `active`。
3. **更新 PUBLIC_URL**：把 `/opt/dsh-tunnel/.env` 的 `PUBLIC_URL` 改为 `https://dsh.<主域名>/<ACCESS_PATH>`，重启 `dsh-tunnel`；本机客户端重连后会拿到新 `publicUrl`，插件来源白名单会自动放行该域名（未更新 `PUBLIC_URL` 时，需要在插件里把新域名加入 customOrigins，否则页面能开但 WebSocket 被来源校验拒绝）。

**完成标准**：`https://dsh.<主域名>/<ACCESS_PATH>/` 未登录返回 `401` 认证页；带 `?auth=` 的完整链接最终返回 `200` 且页面标题为 `DSH Local Build`；`getStatus` 的 `rawUrl` 已是新域名。

## 五、安装断线自动看门狗（防复发）

在 Mac 上执行 `scripts/install-watchdog-macos.sh`。它会安装 `templates/tunnel-watchdog.mjs` 到 `~/.dsh/dsh-bridge/`，并注册 LaunchAgent `io.github.chris.dsh-tunnel-watchdog`：

- 每 30 秒检查：`autoStart=true && configured` 且 `running=false`（但 `phase` 为 `connecting`/`reconnecting` 时跳过，避免与客户端自动重连抢跑形成重复连接），或公网 `rawUrl` 探测返回 `404/502/503` → 自动 `stopCustomTunnel` + `startCustomTunnel`；
- 本机断网导致探测异常时不乱重启；用户在面板主动停止（`autoStart=false`）时尊重该状态；
- 日志在 `~/.dsh/dsh-bridge/tunnel-watchdog.log`。
- 该 LaunchAgent 用 `RunAtLoad` + `StartInterval=30` 周期拉起脚本，平时 `launchctl print` 显示 `state = not running` 是正常的，看 `runs` 和 `last exit code = 0` 即可。

**验证**：用 RPC `stopCustomTunnel` 后再 `setTunnelAutoStart(autoStart=true)` 制造“已启用但未运行”，等待一个周期（或手动 `node ~/.dsh/dsh-bridge/tunnel-watchdog.mjs`），公网应从 `503` 恢复 `401`，日志出现 `restart result: running=true`。`launchctl print gui/$(id -u)/io.github.chris.dsh-tunnel-watchdog` 应显示 `runs` 递增且 `last exit code = 0`。

## 五之二、DSH 更新/重启后预热静态资源缓存（必须）

DSH 桌面端每次更新或重启会重新生成插件包 rev，`/plugins/??...&rev=xxxx` 会整体变化，旧缓存全部失效；如果不预热，远程设备又要经隧道慢速回源约 10MB gzip，容易再次出现「加载插件失败」。在 DSH 启动稳定、隧道 `phase=ready` 后执行：

```bash
python3 scripts/prewarm-assets.py            # 默认 4 并发预热当前全部插件 URL
```

脚本从本机桥接 RPC 取认证 URL（不打印 token），**经本机 Clash 代理访问公网认证入口**（与手机浏览器同路线），先拿 Cookie，再逐条请求当前页面引用的 `/plugins/??...` 合并包；已命中的会快速跳过，缺失的自动写入服务器磁盘缓存。旧版直连 `47.252.18.69:3001` 会因本机到阿里云链路抖动随机报 `authentication did not return a cookie (HTTP 502)`，已废弃。请求带 `--max-filesize 1`，curl 读完响应头看到 `HTTP 200` + `x-dsh-cache: HIT/MISS` 就因 Content-Length 超限立刻退出，**不要下载整包 body**；否则预热自己会把 3MB+ 大包经慢代理拖几分钟，既耗时又可能拖死隧道。全部命中后跑一遍约 30 秒；首次全量补齐（含大包 MISS）约 2–4 分钟。

当前 Mac 已安装两层自动任务：
- `~/Library/LaunchAgents/io.github.chris.dsh-tunnel-prewarm.plist`（label `io.github.chris.dsh-tunnel-prewarm`，RunAtLoad + 每 300 秒跑一次脚本），负责常规缓存巡检；
- `~/Library/LaunchAgents/io.github.chris.dsh-restart-selfcheck.plist`（见下一节），负责在 DSH 退出恢复或升级更换 rev 后立刻自检并预热，不等 5 分钟周期。

**完成标准**：脚本输出 `fail=0`；新开无缓存浏览器访问完整认证链接，标题为 `DSH 本地构建`，控制台无 `Failed to load plugins` 错误，两个大合并包响应头为 `x-dsh-cache: HIT`（桌面约 14–18s 就绪，手机约 40–56s）。

## 五之三、DSH 退出/重启/升级后的自动自检（新增，必须）

DSH 桌面端升级、主动退出重启或异常重启时，插件进程会换 PID、插件 rev 会变化、缓存全部失效，且 `tunnel-client.mjs` 补丁可能被插件升级覆盖。安装独立于 DSH 的 LaunchAgent 自检器，每 20 秒轮询，平时静默，只在需要时跑完整自检：

```bash
scripts/install-selfcheck-macos.sh
```

- Label：`io.github.chris.dsh-restart-selfcheck`；脚本：`~/.dsh/dsh-bridge/dsh-restart-selfcheck.mjs`；模板：`templates/dsh-restart-selfcheck.mjs`。
- 触发条件（任一）：本机 3082 从不可达恢复、监听进程 PID 变化、插件 rev 签名变化、首次运行。单纯正常运行不写日志、不重复预热。
- 自检步骤：1）本机首页 200 且插件 URL 列表非空；2）先检查/重打 `tunnel-client.mjs` 补丁（Clash 代理 + 心跳超时 + `pendingLargeSends` 上传保护）；若刚重打成功会写 `repatchPendingRestart=true` 并等待下次 DSH 重启自然加载，避免带着旧代码等隧道超时；3）等待 `customTunnel.running=true && phase=ready` 最多 60 秒（隧道重启交看门狗）；4）运行 `scripts/prewarm-assets.py` 预热当前 rev，要求 `fail=0`；5）经代理检查公网 `rawUrl/` 返回 401/302/200 且 `/healthz` `clients>=1`。
- 任一步失败会保留 `pendingRestart=true` 并在下一周期重试；成功才写入新 rev/PID。
- 并发锁 `selfcheck.lock` 会先检查持有 PID 是否存活：被 `launchctl kickstart -k`/`bootout` 或崩溃留下的死锁自动清理，不会把自检封死 30 分钟；只有确认为存活进程占用或锁内容异常且未过期时才跳过本轮。
- 落盘：`~/.dsh/dsh-bridge/selfcheck.log`（最多 256KB 自动轮转）、`selfcheck-state.json`（无凭据），错误输出 `selfcheck.stderr.log`。
- 安装脚本会优先使用 `/opt/homebrew/bin/node` 和 `/opt/homebrew/opt/python@3.14/bin/python3.14`，避免把豆包沙箱临时 Node 路径写进 LaunchAgent。

**验证**：
1. `launchctl print gui/$(id -u)/io.github.chris.dsh-restart-selfcheck` 显示 `runs` 递增、`last exit code = 0`；
2. `cat ~/.dsh/dsh-bridge/selfcheck-state.json` 出现 `lastResult: ok`、`rev`、`pid`、`lastPrewarm: hit=... new=... fail=0`；
3. `tail ~/.dsh/dsh-bridge/selfcheck.log` 有 `ok rev=... tunnel=ready patch=ok prewarm=... public=root=401 clients=1`；
4. 模拟重启触发：把 `selfcheck-state.json` 的 `pendingRestart` 改为 `true`（或 `dshUp=false`），等 20 秒后日志应出现 `start: reason=dsh-restarted-after-down` 并再次 `ok`。

## 六、故障排查

先读 `references/troubleshooting.md`。速查：

| 症状 | 首要判断 | 处理 |
| --- | --- | --- |
| 根地址 404、带 ACCESS_PATH 的地址 503 | 服务器正常但无隧道客户端 | 查 `getStatus`；`autoStart=false` 先恢复 true；`stopCustomTunnel` → `startCustomTunnel`；确认看门狗在跑 |
| DSH 更新/重启后首屏慢或「加载插件失败」 | 插件 rev 变化导致缓存失效；但若清缓存/换无痕仍报错，要区分两类：旧 rev 404 是旧页面；新 rev 大合并包请求失败多是隧道半死或 Clash 节点丢连接 | 先看 `selfcheck.log` 与 `selfcheck-state.json`；运行 `python3 scripts/prewarm-assets.py` 确认 `fail=0`；确认客户端心跳补丁（含 `pendingLargeSends`）与服务端 10 分钟空闲兜底已生效；手机端关掉所有旧标签后重新打开新域名链接 |
| 隧道显示 `clients=1/ready`，手机仍反复重连、`ws-open timeout` | Clash 节点静默丢弃长连接，TCP 未关闭，控制消息不再转发 | 确认 `tunnel-client.mjs` 有 `HEARTBEAT_TIMEOUT` 与 `this._scheduleReconnect()` 标记（缺失运行 `scripts/patch-tunnel-client.py` 并重启桌面端）；服务端空闲兜底阈值应为 10 分钟（`> 600000`）、ws-open 超时应为 30 秒 |
| 插件升级/重装后隧道报 `Protocol "https:" not supported. Expected "http:"` 或直连抖动 | 升级覆盖了 `node_modules` 里的 `tunnel-client.mjs` 补丁（代理 Agent 应继承 `https.Agent` + 心跳重连） | 运行 `scripts/patch-tunnel-client.py` 幂等重打 → `node --check` → 重启桌面端；自检日志出现 `patch reapplied` 时也需再重启一次 |
| Clash 订阅更新后全部节点不可用/代理超时 | 订阅把节点 server 改成不可达 IP，并删掉 `DSH专用` 分组与 `DOMAIN-SUFFIX,janeai.dev,DSH专用` 规则 | 从旧备份恢复节点域名并补回分组/规则；用 `curl -x http://127.0.0.1:7890 https://dsh.janeai.dev/healthz` 验证 6/6 200；订阅再次更新可能覆盖，需重查 |
| 连接建立后页面 502/504 或空白/插件加载失败 | 多个 DSH 进程混用同一隧道，或心跳误杀正在传输的大响应 | 看服务器日志是否有多个 IP 连接；确认 server 模板为单活+新连接优先+应用层 ping；web/dev profile 移除 `@wenbin_wb/dsh-bridge`，只让桌面端连隧道 |
| 手机浏览器显示「该站点暂无有效内容」 | 打开的是根域名（服务端返回 401 认证页），手机浏览器不渲染 401 正文 | 必须使用带 `?auth=` 的完整链接；首次会 302 写 Cookie 后进入 |
| 本机 Chrome 一直转圈/HTTPS 超时，但源站 IP 正常 | 本机代理（ClashX 等）把 Cloudflare 域名路由到故障节点 | 看代理日志是否 `dial failed`；临时切换可用节点或给 `janeai.dev` 加 DIRECT；用云主机等干净网络复核域名 |
| `Opening handshake has timed out` | 本机到 3001 握手失败（网络/代理瞬时抖动）或残留状态 | 先验证本机可直连 WS 握手；再 `stopCustomTunnel` → `startCustomTunnel` |
| 页面能开但右下角一直「重新连接中…」/ WS 403/502 | 页面来自旧域名或不在来源白名单，WS 被本机插件拒绝 | 首选改用 `PUBLIC_URL` 对应的新域名完整链接；旧标签页兼容用 `python3 scripts/add-custom-origin.py https://旧域名` 写入 `customOrigins`，再用日志确认 `ws-accept status=101` |
| 新域名 404/522 | Cloudflare DNS 或 ingress 未生效 | 查 CNAME 与 `config-api.yml` 规则；`systemctl status cloudflared-api`；注意 `janeai.dev` 主站走 token 隧道 `cloudflared.service`，子域名走 `config-api.yml` |

**维护完成标准**：全链路检查（`scripts/check-health.sh`）通过，且看门狗验证通过；不要只看本地状态或只看网页表象。

## 七、回滚

- 恢复服务器/Cloudflare 配置：用对应 `.bak-*` 覆盖后重启 `dsh-tunnel` / `cloudflared-api`。
- 卸载看门狗：`launchctl bootout gui/$(id -u)/io.github.chris.dsh-tunnel-watchdog`，按需删除 `~/Library/LaunchAgents/io.github.chris.dsh-tunnel-watchdog.plist` 与 `~/.dsh/dsh-bridge/tunnel-watchdog.mjs`。
- 卸载重启自检：`launchctl bootout gui/$(id -u)/io.github.chris.dsh-restart-selfcheck`，按需删除 `~/Library/LaunchAgents/io.github.chris.dsh-restart-selfcheck.plist`、`~/.dsh/dsh-bridge/dsh-restart-selfcheck.mjs`、`selfcheck-state.json` 与 `selfcheck.log`。
- 回滚客户端补丁：用 `~/.dsh/profiles/desktop/node_modules/@wenbin_wb/dsh-bridge/lib/tunnel-client.mjs.bak-before-patch` 或 `.bak-20261223` 覆盖后 `node --check` 并重启桌面端。

## 参考文件

- `references/environment-facts.md`：当前拓扑、路径、已知坑与凭据位置
- `references/troubleshooting.md`：全链路检查、症状矩阵与真实故障案例（含多客户端混用、心跳误杀、大插件包慢加载、手机 401、代理节点故障、静默半死与 DSH 重启后自检）
- `templates/server.mjs`、`templates/dsh-tunnel.service`、`templates/env.example`、`templates/config-api.example.yml`
- `templates/tunnel-watchdog.mjs`、`templates/tunnel-watchdog.plist.template`
- `templates/dsh-restart-selfcheck.mjs`、`templates/dsh-restart-selfcheck.plist.template`（DSH 退出/重启/升级自检）
- `scripts/check-health.sh`、`scripts/install-watchdog-macos.sh`、`scripts/install-selfcheck-macos.sh`
- `scripts/prewarm-assets.py`（经公网代理预热当前 rev 插件缓存）、`scripts/patch-tunnel-client.py`（幂等重打 Clash 代理 + 心跳超时补丁）、`scripts/add-custom-origin.py`（把旧域名加入 `customOrigins`，兼容旧标签页 WS 403）
