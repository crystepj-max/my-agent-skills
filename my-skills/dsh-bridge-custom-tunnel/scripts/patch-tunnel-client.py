#!/usr/bin/env python3
"""给 dsh-bridge 的 tunnel-client.mjs 重打本机补丁（幂等，可升级旧补丁）。

补丁内容：
1. `dsh.janeai.dev` 的控制隧道走本机 Clash HTTP CONNECT 代理（127.0.0.1:7890）；
2. 应用层心跳 15 秒；45 秒收不到服务端任何消息则强制断开重连；
3. 超过 1MB 的大响应发送期间暂停心跳超时判断（慢代理上传 3MB 可能耗时数分钟，
   期间事件循环/回包排队，不能把正在上传的连接误判为死连接；服务端 10 分钟兜底）；
4. 断线重连最多 50 次、退避封顶 30 秒，且单次重连失败后会继续排下一次。

插件升级/重装会覆盖 node_modules 里的文件，自检脚本发现标记缺失时会调用本脚本重打。
用法：python3 patch-tunnel-client.py [path/to/tunnel-client.mjs]
"""
import pathlib
import sys

DEFAULT = pathlib.Path.home() / ".dsh/profiles/desktop/node_modules/@wenbin_wb/dsh-bridge/lib/tunnel-client.mjs"
p = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT
orig = s = p.read_text()

# 1) 代理类与 import
if "class DshClashProxyAgent" not in s:
    s = s.replace(
        "import { WebSocket } from 'ws';\n",
        "import { WebSocket } from 'ws';\n"
        "import { request as coreHttpRequest } from 'node:http';\n"
        "import { Agent as HttpsAgent } from 'node:https';\n"
        "import { connect as tlsConnect } from 'node:tls';\n",
        1,
    )
    marker = "const gzipAsync = promisify(gzipCallback);\n"
    proxy = """// 2026-12-23: 本机直连 Cloudflare 抖动严重，控制隧道改走本机 Clash 的 HTTP CONNECT 代理
// （Clash 规则把 janeai.dev 路由到可用的香港节点）。TLS 仍在本地校验域名证书。
class DshClashProxyAgent extends HttpsAgent {
  createConnection(options, callback) {
    const host = options.host || options.hostname;
    const port = options.port || 443;
    const req = coreHttpRequest({
      host: '127.0.0.1', port: 7890, method: 'CONNECT', path: `${host}:${port}`,
      headers: { Host: `${host}:${port}` },
    });
    req.once('connect', (res, socket, head) => {
      if (res.statusCode !== 200) { socket.destroy(); callback(new Error(`Clash CONNECT failed: ${res.statusCode}`)); return; }
      const tlsSocket = tlsConnect({ socket, servername: host, rejectUnauthorized: true });
      tlsSocket.once('secureConnect', () => callback(null, tlsSocket));
      tlsSocket.once('error', (err) => callback(err));
    });
    req.once('error', (err) => callback(err));
    req.end();
  }
}

"""
    if marker not in s:
        raise SystemExit("patch failed: gzipAsync marker not found")
    s = s.replace(marker, proxy + marker, 1)

# 2) 心跳与重试常量（兼容已打旧补丁的文件）
s = s.replace(
    "const HEARTBEAT_INTERVAL = 30000;\nconst RECONNECT_DELAY = 5000;\nconst MAX_RECONNECT_ATTEMPTS = 5;",
    "const HEARTBEAT_INTERVAL = 15000;\nconst HEARTBEAT_TIMEOUT = 45000;\nconst RECONNECT_DELAY = 5000;\nconst MAX_RECONNECT_ATTEMPTS = 50;",
    1,
)
if "this.lastMessageAt = 0;" not in s:
    s = s.replace(
        "    this.heartbeatTimer = null;\n",
        "    this.heartbeatTimer = null;\n    this.lastMessageAt = 0;\n",
        1,
    )
if ("    this.heartbeatTimer = null;\n    this.pendingLargeSends = 0;" not in s
        and "    this.heartbeatTimer = null;\n    this.lastMessageAt = 0;\n    this.pendingLargeSends = 0;" not in s):
    s = s.replace(
        "    this.heartbeatTimer = null;\n",
        "    this.heartbeatTimer = null;\n    this.pendingLargeSends = 0;\n",
        1,
    )

# 3) WS 选项使用代理（只对生产域名）
s = s.replace(
    "      this.ws = new WebSocket(url.toString(), {\n        handshakeTimeout: 10000,",
    "      this.ws = new WebSocket(url.toString(), {\n        agent: url.hostname === 'dsh.janeai.dev' ? new DshClashProxyAgent({ keepAlive: false }) : undefined,\n        handshakeTimeout: 10000,",
    1,
)

# 4) 收包时间戳
if "  _handleMessage(data) {\n    this.lastMessageAt = Date.now();" not in s:
    s = s.replace("  _handleMessage(data) {\n    try {", "  _handleMessage(data) {\n    this.lastMessageAt = Date.now();\n    try {", 1)

# 5) 大响应发送期间暂停心跳超时；发送完成再刷新 lastMessageAt
send_old = """  _sendMessage(msg) {
    if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify(msg));
  }"""
send_new = """  _sendMessage(msg) {
    if (this.ws?.readyState !== WebSocket.OPEN) return;
    const data = JSON.stringify(msg);
    // 慢代理上传大响应（>1MB）可能要数分钟；发送完成前不能用心跳超时误杀自己。
    if (data.length > 1048576) {
      this.pendingLargeSends = (this.pendingLargeSends || 0) + 1;
      let done = false;
      const finish = () => {
        if (done) return;
        done = true;
        this.pendingLargeSends = Math.max(0, (this.pendingLargeSends || 1) - 1);
        this.lastMessageAt = Date.now();
      };
      this.ws.send(data, finish);
      return;
    }
    this.ws.send(data);
  }"""
if send_new not in s:
    if send_old not in s:
        raise SystemExit("patch failed: _sendMessage block changed upstream")
    s = s.replace(send_old, send_new, 1)

# 6) 心跳超时判断避开大响应发送中
old_hb_v1 = """  _startHeartbeat() {
    this._stopHeartbeat();
    this.lastMessageAt = Date.now();
    this.heartbeatTimer = setInterval(() => {
      if (!this.connected) return;
      const silentFor = Date.now() - this.lastMessageAt;
      if (silentFor > HEARTBEAT_TIMEOUT) {
        this.logger?.warn('Tunnel heartbeat timeout after %dms, forcing reconnect', silentFor);
        this.connected = false;
        this._stopHeartbeat();
        try { this.ws?.terminate(); } catch {}
        return;
      }
      this._sendMessage({ type: 'ping' });
    }, HEARTBEAT_INTERVAL);
  }"""
old_hb_orig = """  _startHeartbeat() {
    this._stopHeartbeat();
    this.heartbeatTimer = setInterval(() => {
      if (this.connected) this._sendMessage({ type: 'ping' });
    }, HEARTBEAT_INTERVAL);
  }"""
new_hb = """  _startHeartbeat() {
    this._stopHeartbeat();
    this.lastMessageAt = Date.now();
    this.heartbeatTimer = setInterval(() => {
      if (!this.connected) return;
      // 正在上传大响应时事件循环可能被压缩/发送占住，服务端心跳回包也会排队；
      // 此时交给服务端 10 分钟兜底，不做 45 秒误杀。
      const busySending = (this.pendingLargeSends || 0) > 0;
      const silentFor = Date.now() - this.lastMessageAt;
      if (silentFor > HEARTBEAT_TIMEOUT && !busySending) {
        this.logger?.warn('Tunnel heartbeat timeout after %dms, forcing reconnect', silentFor);
        this.connected = false;
        this._stopHeartbeat();
        try { this.ws?.terminate(); } catch {}
        return;
      }
      this._sendMessage({ type: 'ping' });
    }, HEARTBEAT_INTERVAL);
  }"""
if new_hb not in s:
    if old_hb_v1 in s:
        s = s.replace(old_hb_v1, new_hb, 1)
    elif old_hb_orig in s:
        s = s.replace(old_hb_orig, new_hb, 1)
    else:
        raise SystemExit("patch failed: heartbeat block changed upstream")

# 7) 断线时清空大响应发送计数
if "this.pendingLargeSends = 0;\n        this._stopHeartbeat();" not in s:
    s = s.replace(
        "        this.connected = false;\n        this._stopHeartbeat();",
        "        this.connected = false;\n        this.pendingLargeSends = 0;\n        this._stopHeartbeat();",
        1,
    )

# 8) 退避封顶与重连链路
s = s.replace(
    "    const delay = RECONNECT_DELAY * Math.pow(2, this.reconnectAttempts - 1);",
    "    const delay = Math.min(30000, RECONNECT_DELAY * Math.pow(2, this.reconnectAttempts - 1));",
    1,
)
s = s.replace(
    "      this.connect().catch(() => {});\n",
    "      this.connect().catch(() => this._scheduleReconnect());\n",
    1,
)

required = ["DshClashProxyAgent", "HEARTBEAT_TIMEOUT", "pendingLargeSends", "this._scheduleReconnect()"]
missing = [k for k in required if k not in s]
if missing:
    raise SystemExit("patch failed: missing markers " + ", ".join(missing))

if s == orig:
    print("already patched")
else:
    if not orig:
        raise SystemExit("patch failed: empty file")
    p.write_text(s)
    print("patched", p)