# 故障排查：dsh-bridge 自建隧道

## 原则

按链路自下而上逐层验证，不跳层猜测：

1. 服务器进程与端口（`systemctl is-active dsh-tunnel`、`ss -lntp | grep 3001`、`curl http://127.0.0.1:3001/healthz`）。
2. 服务端到本机客户端的 WebSocket 连接（`/healthz` 的 `clients`、`journalctl -u dsh-tunnel` 的 connect/disconnect）。
3. 本机插件状态（回环 RPC `getStatus`：`state.phase`、`customTunnel.running`、`rawUrl`）。
4. 本机 DSH 回环代理（`curl` 本机桥接端口）。
5. 公网 IP 入口（`http://<IP>:3001/<ACCESS_PATH>/` 期望 `401`）。
6. 域名链路（DNS CNAME → `cloudflared-api` active → 公网域名期望 `401`，带 `?auth=` 最终 `200` 且标题 `DSH Local Build`）。
7. 看门狗（`launchctl print`、日志最后几行）。

## 症状矩阵

### 1. 根地址 404 / 带 ACCESS_PATH 地址 503

- 含义：服务器 `dsh-tunnel` 正常运行，但当前没有可用的隧道客户端。
- 检查：`getStatus` 中 `customTunnel.running`、`state.phase`、`customTunnel.autoStart`。
- 常见原因：
  - 插件的重连次数用尽（`MAX_RECONNECT_ATTEMPTS=5`，约 2.5 分钟）后停在 `error`；
  - 用户或脚本调用过 `stopCustomTunnel`，其会把 `autoStart` 持久化为 `false`，重启后不再自动启动；
  - 看门狗未运行。
- 处理：先 `setTunnelAutoStart`（`autoStart:true`）或 `startCustomTunnel`；如果报「自建隧道已在运行」但状态是 `error`，先 `stopCustomTunnel` 再 `startCustomTunnel`；确认 LaunchAgent 在跑。

### 2. 重启客户端时报「自建隧道已在运行」

- 含义：插件内部残留半连接状态（上一次启动失败或超时后 `running` 标记未清）。
- 处理：`stopCustomTunnel` → `startCustomTunnel`。不要直接杀 DSH 进程，除非上述 RPC 无效。

### 3. 日志 `Opening handshake has timed out`

- 含义：本机到服务器 `ws://.../connect` 的 HTTP Upgrade 握手超时，通常是网络/代理瞬时抖动，叠加插件不重试导致永久 `error`。
- 检查：在 Mac 上 `nc -vz 47.252.18.69 3001`，并观察服务器 `journalctl -u dsh-tunnel` 是否记录到该客户端连接。
- 处理：恢复网络/代理后 `stopCustomTunnel` → `startCustomTunnel`；长期依赖看门狗每 30 秒自动拉起。

### 4. 页面 502 / 504，或 `clients` 数大于 1 / 插件加载失败

- 含义：多个 DSH 进程（desktop/web/dev）共享 `~/.dsh/dsh-bridge/config.json` 且 `customTunnel.autoStart=true`，都连同一个隧道；静态资源/HTML/API 被轮询到不同版本的实例，触发 `__ModuleLoader__` 未注册、`Failed to load plugins: web boot: N required entries did not activate`。
- 处理：服务器使用单活策略（新连接优先、旧连接终止）；只保留桌面端连接——从 `~/.dsh/profiles/web/package.json` 的 `dsh.profile.bundles` 移除 `@wenbin_wb/dsh-bridge`（升级或同步后复查）；必要时给 web profile 的插件 `customTunnel` 自动启动加 `isDesktopHost()` 条件。确认 `/healthz` 的 `clients=1`。
- 注意：不要用协议层 `ws.ping()` + 60 秒超时判死。客户端每 30 秒发应用层 `{type:'ping'}`，大响应（见第 8 条）在单条 WS 消息里传输时心跳会排队，协议 ping 结果不可靠，会把健康连接反复杀掉。服务端应基于收到任意消息更新 `lastClientActivity`，阈值 10 分钟；半死连接由新连接接管。

### 5. 页面能打开、能看历史会话，但右下角一直「重新连接中…」/ WebSocket 403

- 现象：页面 HTML 与插件资源（经 CDN/本地缓存）都能加载，手机可切换会话、打开插件市场，但实时连接不建立；桌面控制台可见 `WebSocket ... failed`，服务日志有 `ws-open ... origin=...` 紧跟 `ws-accept status=403`。
- 含义：WebSocket 的 `Origin` 不在插件来源白名单。白名单包括 loopback、LAN、`customTunnel.publicUrl`（由服务端 `PUBLIC_URL` 下发，当前是 `https://dsh.janeai.dev`）以及 `customOrigins`。若浏览器页面来自旧域名 `https://dsh-bridge.janeai.dev`（旧标签页/旧书签），旧域名不在白名单，HTTP 资源可能因缓存仍能显示，但 `/api/remote.mux` 的 WS 升级固定被本机 `dsh-bridge` 返回 403。Cloudflare 层可能把它显示成 502。
- 定位：服务端对 403 加 `ws-open/ws-accept` 日志，看日志里的 `origin=` 与 `host=`；或在页面前端 Network → WS 看请求地址。`curl` 只能测 HTTP，WS 必须检查 `Upgrade` 响应是否 `101`。
- 处理：**首选让用户开新域名的完整认证链接**（面板「公网访问入口」）。若要兼容旧标签页/旧书签，把旧 origin 加入 `customOrigins`（立即生效、不需要重启 DSH）：`python3 scripts/add-custom-origin.py https://dsh-bridge.janeai.dev`（脚本自动读本机 loopback token，不打印密钥；只添加自己掌控且指向同一隧道的域名）。加完后再测 WS 应返回 `101`。
- 注意：旧域名历史上被 Cloudflare 缓存过空 JS，兼容 WS 只是止血，长期仍应迁移到干净的新域名。

### 6. 域名 404 / 522 / 1033

- 先看 DNS：`dig +short dsh-bridge.janeai.dev`（应为 Cloudflare 代理地址）；Cloudflare 端 CNAME 指向 `fdc971ac-02bb-43b7-b2be-e32e2ce181aa.cfargotunnel.com`。
- 再看服务器 `systemctl status cloudflared-api` 与 `/root/.cloudflared/config-api.yml` 是否含 `dsh-bridge.janeai.dev → http://127.0.0.1:3001`，且兜底 `http_status:404` 在其后。
- 不要混淆 `cloudflared.service`（主域名 `janeai.dev` 的 token 隧道，指向 Caddy）和 `cloudflared-api.service`（读 `config-api.yml` 的命名隧道）。

### 7. 手机浏览器显示「该站点暂无有效内容」/「该站点暂时无法提供有效的响应」

- 含义：访问的是根域名或 `rawUrl`（未带 `?auth=`），服务端返回 `401` 及认证页 HTML；部分手机浏览器（夸克/UC）不渲染 401 正文，显示占位页。
- 处理：必须打开 DSH 桥接面板「公网访问入口」里的完整带 `?auth=` 链接（302 写 Cookie 后进入），不要只访问根域名；不要把带 token 的链接写入报告或日志。

### 8. 页面长时间停在 Loading plugins / 首次打开很慢 / DSH 更新后「加载插件失败」

- 现象：DSH 桌面端客户端插件很多，首屏实际引用约 115 个 `/plugins/??...&rev=...` 合并包（原始约 42MB，gzip 约 10MB，其中两个大合并包原始 7MB/14MB）。单条隧道慢速回源会拖到 100s+，触发 Cloudflare 524 或前端 `failed to activate` 错误。
- **首要检查（DSH 重启/更新后必做）**：插件 URL 带 `&rev=<12位hash>`，DSH 桌面端每次更新/重启都可能整体改变 rev，使服务器旧缓存全部失效（2026-12-23 实测一次重启后 93 条缓存仅 9 条仍匹配）。检查当前页面 HTML 里的 rev 与缓存键是否一致，然后运行 `python3 scripts/prewarm-assets.py`（在 skill 根目录，4 并发，经本机 Clash 代理访问公网认证入口，不打印 token，`--max-filesize 1` 只读响应头）。实测 116 条已缓存资源 26 秒全部 HIT（`fail=0`）；首次含大包 MISS 回源约 2–4 分钟。
- **服务器静态资源缓存（当前生产已部署）**：`/opt/dsh-tunnel/server.mjs` 对 `/assets/*`、`/plugins/*` 的 GET 200 响应写入内存 + 磁盘 `/opt/dsh-tunnel/asset-cache/`（上限 128MB，单条 32MB，请求需带 Cookie 且接受 gzip；响应头 `x-dsh-cache: HIT/MISS`；静态资源回源超时 600s）。服务重启会自动加载磁盘缓存（实测 199 条/17.6MB），不会清空；旧 rev 缓存会留在磁盘直到达到上限，可忽略。调试用的逐请求 `fwd/resp` 日志已移除。
- **验收口径**：新开无缓存浏览器访问完整认证链接，标题为 `DSH 本地构建`，控制台无报错；两个大合并包应为 `x-dsh-cache: HIT`（桌面实测 14–18s 就绪，手机 40–56s）。6 个 react chunk（约 520KB，`client.react*.js?rev=...`）不在 HTML 预列表里，首次会走隧道，属正常；它们可能被 Cloudflare 缓存，所以后续响应头仍显示 MISS 但实际很快。
- 服务器缓存不依赖 Cloudflare；不要把希望放在 Cloudflare Cache Rule 上（`/plugins/??` 路径无扩展名默认 DYNAMIC）。
- 注意：隧道客户端非流式响应会缓冲完整 body 后再回传；若未来单包 >600s 仍传不完，需要让客户端对大响应走流式协议或减少启用插件。

### 9. 本机 Chrome 打不开域名（超时/SSL_ERROR_SYSCALL），但服务器本机和云主机访问域名 401 正常

- 含义：域名与服务器链路健康，问题在本机代理。ClashX 等把 Cloudflare IP 段（104.16.0.0/13、172.64.0.0/13）路由到某个代理节点，节点入口超时（日志 `dial failed ... i/o timeout`）时所有 Cloudflare 域名都会 SSL 失败/超时；而 47.252.18.69 有单独 DIRECT 规则，所以直连 IP 正常。
- 处理：优先把 `🔰 选择节点` 切到实测最快的可用节点（如 `🇭🇰 香港S10 | IEPL`），并确认 `🌩️ Cloudflare` 指向 `🔰 选择节点`；实测 DIRECT 访问 Cloudflare 12s 超时，不作为长期方案。切完后 `stopCustomTunnel`→`startCustomTunnel` 让 WSS 经新节点重连。手机/Windows 同理检查各自的代理/VPN。用云主机 curl 域名可快速区分“服务器/Cloudflare 故障”还是“本机网络/代理故障”。
- Clash API 切换：`curl -X PUT -H 'Content-Type: application/json' -d '{"name":"🇭🇰 香港S10 | IEPL"}' http://127.0.0.1:9090/proxies/<urlencode(策略组名)>`；body 必须是 JSON 对象。该切换只在运行态生效，ClashX 重启/订阅更新后可能复原，需重新选择。
- **持久化兜底（2026-12-22 实测）**：在 `~/.config/clash/Chris_V2.yaml` 的 `proxy-groups` 增加 `DSH专用`（type: fallback，url: https://www.gstatic.com/generate_204，interval: 180，timeout: 5000，proxies 依次为 🇭🇰 香港S03/香港S04/香港S07/香港S10/🇯🇵 日本S03），并在 `rules` 第一条加 `DOMAIN-SUFFIX,janeai.dev,DSH专用`；热重载会遇到 ClashX 把 HTTP 端口置 0 的坑，需立刻 `PATCH /configs {"port":7890,"socks-port":7891}` 恢复系统代理。香港 S03 实测 Cloudflare 下载约 530KB/s，比韩国/日本/新加坡候选快。
- 注意：ClashX 日志里的 `connected ... proxy=...` 只表示建立了本地连接，节点实际拨号失败要看 `[warn] [TCP] dial failed`。
- 首屏慢的补充（2026-12-22 实测）：插件合并包路径 `/plugins/??...` 不含可识别扩展名，Cloudflare 默认不缓存（`cf-cache-status: DYNAMIC`），每个新设备首次都要经隧道重下约 5MB，香港节点约 30s+88s；后续可在 Cloudflare 控制台为 `dsh.janeai.dev` 的 `/plugins/*` 加 Cache Rule（Eligible for cache），首次加载完成后其余设备即可秒开。

### 10. 为什么不用 `janeai.dev/dsh-bridge` 路径

- `janeai.dev` 由 multica 前端/Caddy 占用，页面包含 `/assets`、`/api` 等绝对路径，挂在子路径下会与主站冲突；且 dsh-bridge 本身期望独立 origin。因此使用二级域名 `dsh-bridge.janeai.dev`。

## 真实案例（2026-12-21 ~ 23）

1. **首次 404/502**：服务器与隧道服务正常，本机插件 `phase=error`、`running=false`，错误 `Opening handshake has timed out`。原因是插件 5 次重试耗尽后停止，叠加 `stopCustomTunnel` 留下 `autoStart=false`；旧 `server.mjs` 无心跳且 `pickTunnelClient` 总取第一条连接，客户端半死时持续 502。修复：给服务端加心跳和最新 OPEN 连接选择；RPC stop→start；安装看门狗。
2. **绑定域名**：用 `cloudflared tunnel route dns` 建 CNAME；`config-api.yml` 加规则并重启 `cloudflared-api`；`.env` 的 `PUBLIC_URL` 改为 `https://dsh-bridge.janeai.dev/<ACCESS_PATH>` 并重启 `dsh-tunnel`；客户端自动重连，白名单生效。验证：未登录 401，带 `?auth=` 最终 200 且标题 `DSH Local Build`，旧 IP 入口仍 401。
3. **看门狗验证**：通过 RPC 制造「autoStart=true 但未运行」，一个周期后自动恢复，公网 503→401；`launchctl print` 显示 `runs` 递增。
4. **多客户端混用导致插件加载失败（2026-12-22）**：Mac 上 4 个进程（DeepSeek 桌面端、dsh-go host、dev 3080/9527）同时连 3001；服务器无单活限制，请求被分到不同 DSH 实例，出现 `__ModuleLoader__.load` 未注册与 `Failed to load plugins`。修复：web profile 移除 bridge bundle、插件 customTunnel 自动启动仅桌面端、服务端改为单活新连接优先；`healthz clients=1`。
5. **服务端心跳误杀（2026-12-22）**：给服务端加 `ws.ping()`+60s 超时后，日志每 60s `heartbeat timeout`，看门狗在 `connecting` 时重启造成重复连接；大插件包传输中连接被杀导致页面空白。修复：改为基于客户端应用层 ping 的活动时间（10 分钟阈值），新连接优先接管，旧连接关闭时不误清新连接的 pending；看门狗跳过 `connecting/reconnecting`。
6. **手机打不开**：用户访问根域名得到 401 认证页，手机浏览器显示「该站点暂无有效内容」；改用完整 `?auth=` 链接即可完成 302→Cookie→200。
7. **Mac 域名超时**：ClashX 将 Cloudflare 段路由到故障节点 `🇺🇲 美国S01 | IEPL`（delay FAIL，日志 `dial failed ... i/o timeout`），而服务器本机与云主机访问域名均为 401；DIRECT 实测 12s 超时。将 `🔰 选择节点` 切为 `🇭🇰 香港S10 | IEPL` 并重启隧道后，域名 2s 内返回 401、隧道 ready。
8. **Cloudflare 缓存空 JS 导致插件加载失败（2026-12-22）**：`client.react-jsx-runtime.js` 等块经域名返回 `200 Content-Length: 0`、`cf-cache-status: HIT`、`Cache-Control: max-age=14400`（此前隧道客户端断连时服务端 `res.end()` 生成空 200 被 Cloudflare 缓存）；本机 3082 返回 1564 字节正常。修复：服务端 pending 清理改为返回 502 + `no-store`，空 200 加 `no-store`；清除 Cloudflare 缓存，或新建干净子域名 `dsh.janeai.dev` 并同步 ingress / `PUBLIC_URL` / 客户端 `serverUrl`。
9. **Cloudflare 524 / 一直 Loading plugins**：两个大插件合并包经直连隧道要 105–200s，浏览器请求被 Cloudflare 100s 超时截断返回 524。把客户端 `serverUrl` 改为 `wss://dsh-bridge.janeai.dev/connect` 后每个包降到 32s/58s，首屏可完成加载；同时确认服务端心跳不会再中途杀连接。

10. **DSH 重启后缓存全部失效（2026-12-23）**：DSH 桌面端 09:19 重启后插件 rev 变化，服务器原有 93 条缓存仅 9 条仍匹配，新设备加载重新走慢速回源，桌面/手机都出现「加载插件失败」或长时间空白。服务端此前还留有逐请求调试日志。处理：移除 `server.mjs` 临时 `fwd/resp` 日志并备份部署（缓存重启后保留 199 条/17.6MB）；用 4 并发预热当前 106 个缺失包（9.94MB，169s，0 失败）；新开 Chrome（桌面/手机视口）验证标题、无失败请求、无控制台错误。新增 `scripts/prewarm-assets.py` 与自动 LaunchAgent `io.github.chris.dsh-tunnel-prewarm`（每 300 秒校验/补齐），并在 SKILL 中把「DSH 更新/重启后预热」列为必须步骤。
11. **手机能打开、能切会话但右下角一直「重新连接中…」（2026-12-23）**：手机截图显示页面已渲染、插件市场可见但仍重连。服务端补 WS 生命周期日志后看到 `ws-open origin=https://dsh-bridge.janeai.dev host=dsh-bridge.janeai.dev cookie=1` → `ws-accept status=403 ct=text/plain`，即旧域名页面的 WS Origin 被本机插件来源白名单拒绝；同时间新域名 `https://dsh.janeai.dev` 带有效 Cookie 的 WS 握手为 `101`。处理：先确认新域名链路本身正常；为兼容手机上残留的旧标签页/书签，调用本机 RPC `saveCustomOrigins` 把 `https://dsh-bridge.janeai.dev` 写入顶层 `customOrigins`（`scripts/add-custom-origin.py`，即时生效），随后服务端日志出现旧域名 `ws-accept status=101`。同时保留「优先改用新域名完整链接」的提示。期间还修复了服务端 `ws-close` 到达时未清理 pending upgrade 的小问题。
## 命令速查

```bash
# 服务器（经 SWAS）
$PY $K/swas_client.py run --script 'systemctl is-active dsh-tunnel; curl -sS http://127.0.0.1:3001/healthz; echo; journalctl -u dsh-tunnel -n 30 --no-pager'
$PY $K/swas_client.py run --script 'systemctl status cloudflared-api --no-pager; cat /root/.cloudflared/config-api.yml'

# 公网状态码（不打印 body 中凭据）
curl -sS -o /dev/null -w '%{http_code}\n' 'http://47.252.18.69:3001/<ACCESS_PATH>/'
curl -sS -o /dev/null -w '%{http_code}\n' 'https://dsh.janeai.dev/<ACCESS_PATH>/'

# 看门狗
launchctl print gui/$(id -u)/io.github.chris.dsh-tunnel-watchdog | grep -E 'state|runs|last exit'
tail -n 20 ~/.dsh/dsh-bridge/tunnel-watchdog.log
```


## 本机 Clash 代理未生效（手机页面重新连接中、服务端 ws-open timeout）
- 现象：3082 本机正常、`/healthz clients=0` 或服务端反复 `ws-open timeout`；Clash 日志出现 `dial failed ...: i/o timeout`。
- 先查 Clash：`curl -x http://127.0.0.1:7890 -m 10 -o /dev/null -w '%{http_code}' https://dsh.janeai.dev/healthz`。若失败，检查 `Chris_V2.yaml` 的 `DSH专用` 分组、规则和节点域名是否被订阅覆盖。
- 确认 `tunnel-client.mjs` 的 `DshClashProxyAgent` 继承 `https.Agent`，否则报 `Protocol "https:" not supported. Expected "http:"`。
- 改完 patch 必须重启桌面应用，再核对服务端 `client connected`、手机 `ws-accept status=101`，至少观察 2 分钟无 timeout。


## 隧道每隔几分钟静默失联（手机 ws-open timeout，但 clients=1）
- 现象：服务端 `clients=1`、`/healthz` 正常，但手机 WS 反复 `ws-open timeout`；本地客户端 `running=True / ready`。通常是 Clash 节点静默丢掉长连接，TCP 未 FIN。
- 已通过客户端 45 秒无回包强制重连 + 服务端 10 分钟空闲兜底解决（2 分钟会在 3.3MB 大包上传时误杀，见案例 13）；日志可见客户端自动重连（code=1006）后恢复。
- 若修改了 `tunnel-client.mjs` 的 patch，必须重启桌面应用；重启后插件 rev 变化，手机需关闭旧标签页重新打开新域名入口。


## 一次「清缓存仍报加载插件失败」的完整故障链（2026-12-23 晚，真实案例 12）
- 表面：手机按指导清缓存/换无痕后仍报 `HARNESS Failed to load plugins / web boot: 7 required entries did not activate`，错误指向 `plugins/??...&rev=bb7d8f11876d`。
- 第一层：确认本机 3082 正常、当前 rev 的单个/合并插件包本机 200（14MB 合并包 0.05s）；旧 rev 404 只会影响旧页面，因此不是单纯缓存问题。
- 第二层（真正原因）：服务端 `/healthz` 显示 `clients=1`、客户端 `running=true/ready`，但手机 `ws-open` 每 10 秒 timeout，随后重连。Clash 节点会静默丢长连接，TCP 不 FIN；客户端只在发 ping，不检查回包，服务端 10 分钟才清理，导致假在线持续 5–10 分钟。
- 第三层：修好心跳后，服务端重启时又暴露重连 bug：`connect().catch(()=>{})` 首次重连超时后不再排下一次，状态停在 `error: Connection timeout`。修复为 `.catch(() => this._scheduleReconnect())`，重试上限 50、退避封顶 30 秒。
- 最终修复：客户端 15 秒心跳 + 45 秒无回包强断；服务端 10 分钟空闲兜底 + ws-open 等待 30 秒；重启桌面端后日志可见自动重连成功。之后新增自检覆盖 DSH 退出/重启/升级。
- 关键教训：不要只凭 `running=true` / `clients=1` 判断隧道健康；必须看新的 `ws-open` 是否在数秒内 `ws-accept status=101`。

## 案例 13：大插件包预热把隧道拖死（2026-12-24）
- 现象：自检首次执行预热失败（`authentication did not return a cookie (HTTP 502)`，旧版直连 3001）；改成代理后仍 `fail=1`，且云端日志反复出现 `client idle timeout` → 重连 → 多次 `ws-open timeout`，耗时数分钟。
- 根因一：预热旧版会下载完整 body（最大 3.3MB gzip），经 Clash 慢代理要 2–4 分钟；服务端当时 120 秒无消息就杀连接，正好把正在上传大帧的客户端半路切断，服务器缓存一直写不成，curl 也超时。
- 根因二：客户端 45 秒心跳超时判断没有考虑正在发送的大响应，慢代理上传期间可能误杀自己。
- 修复：服务端空闲兜底改回 10 分钟（`> 600000`）；客户端补丁加入 `pendingLargeSends`，>1MB 响应发送期间暂停心跳超时、发送完成回调刷新时间戳；预热脚本加 `--max-filesize 1`，只读响应头（`HTTP 200` + `x-dsh-cache`），不下载 body。实测 116 条 26 秒全 HIT；大包缓存命中响应头 1.5 秒返回。
- 验收：服务端重启后本机客户端 6 秒自动重连；`/healthz clients=1` 且新 `ws-open` 立即 `ws-accept status=101`。
