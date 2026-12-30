import { createServer }    from 'node:http';
import { readFileSync, mkdirSync, readdirSync, writeFileSync, unlinkSync, existsSync } from 'node:fs';
import { createHash }      from 'node:crypto';
import { WebSocketServer } from 'ws';
import { fileURLToPath }   from 'node:url';
import { dirname, join }   from 'node:path';

const dir = dirname(fileURLToPath(import.meta.url));
const env = Object.fromEntries(
  readFileSync(join(dir, '.env'), 'utf8').split('\n')
    .filter(l => l.trim() && !l.startsWith('#') && l.includes('='))
    .map(l => { const i = l.indexOf('='); return [l.slice(0,i).trim(), l.slice(i+1).trim()]; })
);

const PORT        = parseInt(env.PORT || '3000', 10);
const TOKEN       = env.TOKEN || '';
const ACCESS_PATH = (env.ACCESS_PATH || '').replace(/^\/+|\/+$/g, '');
const PUBLIC_URL  = env.PUBLIC_URL || `http://localhost:${PORT}/${ACCESS_PATH}`;

if (!TOKEN)       { console.error('[dsh-tunnel] ERROR: TOKEN is not set');       process.exit(1); }
if (!ACCESS_PATH) { console.error('[dsh-tunnel] ERROR: ACCESS_PATH is not set'); process.exit(1); }

console.log(`[dsh-tunnel] starting  port=${PORT}  path=/${ACCESS_PATH}  url=${PUBLIC_URL}`);

const PATH_PREFIX = `/${ACCESS_PATH}`;
const tunnelClients = new Map();
const pending       = new Map();

// 静态资源缓存：插件合并包单次经 Mac 上行传输很慢（41MB 原始 / 12MB gzip），
// 每台新设备首次打开都要重传，链路抖动时会触发插件加载失败或 Cloudflare 524。
// 在服务器缓存成功的 200 响应后，后续设备与刷新都直接由服务器经 Cloudflare 返回。
const assetCache = new Map();
let assetCacheBytes = 0;
const ASSET_CACHE_MAX_BYTES = 128 * 1024 * 1024;
const ASSET_CACHE_MAX_ITEM = 32 * 1024 * 1024;
const ASSET_CACHE_DIR = join(dir, 'asset-cache');

function assetCachePaths(key) {
  const h = createHash('sha1').update(key).digest('hex');
  return { meta: join(ASSET_CACHE_DIR, `${h}.json`), body: join(ASSET_CACHE_DIR, `${h}.bin`) };
}

function deleteAssetCacheEntry(key, item) {
  assetCache.delete(key);
  assetCacheBytes -= item.body.length;
  try {
    const p = assetCachePaths(key);
    if (existsSync(p.meta)) unlinkSync(p.meta);
    if (existsSync(p.body)) unlinkSync(p.body);
  } catch {}
}

function isAssetPath(path) {
  return path.startsWith('/assets/') || path.startsWith('/plugins/');
}

function putAssetCache(key, statusCode, headers, body) {
  if (!key || statusCode !== 200 || body.length === 0 || body.length > ASSET_CACHE_MAX_ITEM) return;
  const prev = assetCache.get(key);
  if (prev) assetCacheBytes -= prev.body.length;
  const storedHeaders = Object.fromEntries(
    Object.entries(headers).filter(([k]) => !['set-cookie', 'x-dsh-cache', 'age'].includes(k.toLowerCase()))
  );
  const item = { statusCode, headers: storedHeaders, body, at: Date.now() };
  assetCache.set(key, item);
  assetCacheBytes += body.length;
  try {
    mkdirSync(ASSET_CACHE_DIR, { recursive: true });
    const p = assetCachePaths(key);
    writeFileSync(p.body, body);
    writeFileSync(p.meta, JSON.stringify({ key, statusCode, headers: storedHeaders, at: item.at }));
  } catch {}
  while (assetCacheBytes > ASSET_CACHE_MAX_BYTES && assetCache.size > 1) {
    const oldest = assetCache.keys().next().value;
    deleteAssetCacheEntry(oldest, assetCache.get(oldest));
  }
}

try {
  mkdirSync(ASSET_CACHE_DIR, { recursive: true });
  for (const f of readdirSync(ASSET_CACHE_DIR)) {
    if (!f.endsWith('.json')) continue;
    try {
      const meta = JSON.parse(readFileSync(join(ASSET_CACHE_DIR, f), 'utf8'));
      const bodyPath = join(ASSET_CACHE_DIR, f.replace(/\.json$/, '.bin'));
      if (!meta?.key || !isAssetPath(meta.key) || !existsSync(bodyPath)) continue;
      const body = readFileSync(bodyPath);
      if (!body.length || body.length > ASSET_CACHE_MAX_ITEM) continue;
      assetCache.set(meta.key, { statusCode: meta.statusCode ?? 200, headers: meta.headers ?? {}, body, at: meta.at ?? Date.now() });
      assetCacheBytes += body.length;
    } catch {}
  }
  while (assetCacheBytes > ASSET_CACHE_MAX_BYTES && assetCache.size > 1) {
    const oldest = assetCache.keys().next().value;
    deleteAssetCacheEntry(oldest, assetCache.get(oldest));
  }
  console.log(`[dsh-tunnel] asset cache loaded  entries=${assetCache.size}  bytes=${assetCacheBytes}`);
} catch {}

function pickTunnelClient() {
  const entries = [...tunnelClients.entries()];
  for (let i = entries.length - 1; i >= 0; i--) {
    const [id, ws] = entries[i];
    if (ws.readyState === 1) return [id, ws];
  }
  return [];
}

function forwardRequest(ws, req, res, forwardPath, cacheKey = null) {
  const chunks = [];
  req.on('data', c => chunks.push(c));
  req.on('end', () => {
    const requestId = `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
    ws.send(JSON.stringify({
      type: 'request', requestId,
      method: req.method, path: forwardPath,
      headers: req.headers,
      body: Buffer.concat(chunks).toString('base64'),
    }));
    // API 请求（历史记录等大响应）用更长超时；静态资源首次回源（大插件包）留足 10 分钟
    const timeoutMs = cacheKey ? 600000 : 180000;
    const timer = setTimeout(() => {
      if (!pending.has(requestId)) return;
      pending.delete(requestId);
      res.writeHead(504, { 'content-type': 'text/plain; charset=utf-8' });
      res.end('Gateway Timeout');
    }, timeoutMs);
    pending.set(requestId, { res, timer, cacheKey });
  });
  req.on('error', () => res.destroy());
}

const httpServer = createServer((req, res) => {
  const url = req.url ?? '/';

  // 健康检查：仅允许本机访问
  if (url === '/healthz') {
    const ip = req.socket.remoteAddress ?? '';
    if (ip === '127.0.0.1' || ip === '::1' || ip === '::ffff:127.0.0.1') {
      res.writeHead(200, { 'content-type': 'application/json' });
      res.end(JSON.stringify({ ok: true, clients: tunnelClients.size, uptime: process.uptime() | 0 }));
    } else {
      res.writeHead(404); res.end();
    }
    return;
  }

  const isAssetRequest = req.method === 'GET' && isAssetPath(url);
  if (isAssetRequest && req.headers.cookie) {
    const hit = assetCache.get(url);
    const enc = (hit?.headers['content-encoding'] || '').toLowerCase();
    const acceptGzip = /\bgzip\b/i.test(req.headers['accept-encoding'] || '');
    if (hit && (enc !== 'gzip' || acceptGzip)) {
      res.writeHead(hit.statusCode, { ...hit.headers, 'x-dsh-cache': 'HIT' });
      res.end(hit.body);
      return;
    }
  }

  const [, ws] = pickTunnelClient();

  // 带前缀的请求：剥离前缀再转发（主页面入口）
  if (url === PATH_PREFIX || url.startsWith(PATH_PREFIX + '/') || url.startsWith(PATH_PREFIX + '?')) {
    if (!ws) {
      res.writeHead(503, { 'content-type': 'text/plain; charset=utf-8' });
      res.end('No tunnel client connected. Please enable the custom tunnel in dsh-bridge.');
      return;
    }
    // 剥离前缀。注意：/PATH?auth=x 这种「无尾斜杠 + query」形态 slice 后会得到 ?auth=x
    // （以 ? 开头、缺 /），http 客户端会把它作为请求行 GET ?auth=x HTTP/1.1 → 上游 400。
    // 以 ? 开头时补回 /，保证转发路径永远是合法的 origin-form。
    let stripped = url.slice(PATH_PREFIX.length);
    if (stripped.startsWith('?')) stripped = '/' + stripped;
    if (stripped === '') stripped = '/';
    forwardRequest(ws, req, res, stripped);
    return;
  }

  // 不带前缀的请求（/assets/xxx.js、/api/xxx 等）：
  // 仅在已有 tunnel client 时透传——浏览器加载页面资源必须走这条路
  // 无 client 时返回 404，不泄露服务存在
  if (!ws) {
    if (isAssetRequest) {
      res.writeHead(503, { 'content-type': 'text/plain; charset=utf-8', 'cache-control': 'no-store' });
      res.end('Tunnel client not connected');
      return;
    }
    res.writeHead(404); res.end();
    return;
  }
  forwardRequest(ws, req, res, url, isAssetRequest ? url : null);
});

// 控制通道 WebSocket（tunnel client 连进来的）
const wss = new WebSocketServer({ noServer: true });

// 浏览器 WebSocket 代理（/api/events.host 等）— 等待 tunnel client 的 ws-accept
const pendingWsUpgrades = new Map(); // wsId -> { socket, head, req }
const browserWsSockets  = new Map(); // wsId -> net.Socket (已升级)

httpServer.on('upgrade', (req, socket, head) => {
  const url = req.url ?? '/';

  // tunnel client 自己的控制通道
  if (url.startsWith('/connect')) {
    wss.handleUpgrade(req, socket, head, (ws) => wss.emit('connection', ws, req));
    return;
  }

  // 浏览器发来的 WebSocket 升级（如 /api/events.host）
  const [, tunnelWs] = pickTunnelClient();
  if (!tunnelWs) { socket.destroy(); return; }

  // 剥前缀（与 HTTP 分支相同处理：/PATH?query 无尾斜杠时补回 /，避免非法 origin-form）
  let forwardPath = url;
  if (url === PATH_PREFIX || url.startsWith(PATH_PREFIX + '/') || url.startsWith(PATH_PREFIX + '?')) {
    forwardPath = url.slice(PATH_PREFIX.length);
    if (forwardPath.startsWith('?')) forwardPath = '/' + forwardPath;
    if (forwardPath === '') forwardPath = '/';
  }

  const wsId = `ws-${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
  pendingWsUpgrades.set(wsId, { socket, head, req: { url: forwardPath, headers: req.headers } });
  console.log(`[dsh-tunnel] ws-open id=${wsId} path=${String(forwardPath).split('?')[0]} origin=${req.headers.origin || '-'} host=${req.headers.host || '-'} proto=${req.headers['sec-websocket-protocol'] || '-'} cookie=${req.headers.cookie ? '1' : '0'}`);

  tunnelWs.send(JSON.stringify({
    type: 'ws-open', wsId,
    path: forwardPath,
    headers: req.headers,
  }));

  // 超时清理
  setTimeout(() => {
    if (pendingWsUpgrades.has(wsId)) {
      console.log(`[dsh-tunnel] ws-open timeout id=${wsId}`);
      pendingWsUpgrades.get(wsId).socket.destroy();
      pendingWsUpgrades.delete(wsId);
    }
  }, 30000);
});

wss.on('connection', (ws, req) => {
  const params = new URL(req.url, 'http://x').searchParams;
  if (params.get('token') !== TOKEN) { ws.close(4001, 'Unauthorized'); return; }

  const id = Math.random().toString(36).slice(2);
  // 单活策略：多个 DSH 进程（desktop/web/dev）共享 ~/.dsh/dsh-bridge/config.json 时，
  // 若允许多条控制连接并存，HTTP 请求会被路由到不同实例，导致静态资源跨版本混用和请求挂起。
  const [existingId, existing] = pickTunnelClient();
  if (existing) {
    // 单活但“新连接优先”：旧连接可能已半死/被 NAT 掐断但服务端尚未感知，
    // 拒绝新连接会让隧道长时间不可用；这里直接终止旧连接、让新连接接管。
    console.log(`[dsh-tunnel] replacing previous client  old=${existingId}  ip=${req.socket.remoteAddress}`);
    tunnelClients.delete(existingId);
    try { existing.terminate(); } catch {}
  }
  ws.clientId = id;
  tunnelClients.set(id, ws);
  console.log(`[dsh-tunnel] client connected  id=${id}  ip=${req.socket.remoteAddress}  total=${tunnelClients.size}`);
  ws.send(JSON.stringify({ type: 'ready', publicUrl: PUBLIC_URL }));

  let lastClientActivity = Date.now();
  ws.on('message', raw => {
    lastClientActivity = Date.now();
    try {
      const msg = JSON.parse(raw.toString());

      // HTTP 响应（非流式：一次性返回完整 body）
      if (msg.type === 'response') {
        const p = pending.get(msg.requestId);
        if (!p) return;
        clearTimeout(p.timer);
        pending.delete(msg.requestId);
        const HOP_BY_HOP = new Set(['transfer-encoding', 'connection', 'keep-alive', 'te', 'trailer', 'upgrade']);
        const headers = Object.fromEntries(
          Object.entries(msg.headers ?? {}).filter(([k]) => !HOP_BY_HOP.has(k.toLowerCase()))
        );
        const bodyBuf = Buffer.from(msg.body || '', 'base64');
        const statusCode = msg.statusCode ?? 502;
        // HTML 入口页禁止浏览器/代理缓存：DSH 升级后 rev 会变，手机缓存旧 HTML 会加载旧 rev 导致打不开。
        const respContentType = String(headers['content-type'] ?? '').toLowerCase();
        if (respContentType.includes('text/html') && !headers['cache-control']) {
          headers['cache-control'] = 'no-store';
        }
        // 空 200 多为上游异常/连接中断产物，加 no-store 防止 Cloudflare 缓存毒化
        if (statusCode === 200 && bodyBuf.length === 0) {
          headers['cache-control'] = 'no-store';
        }
        if (p.cacheKey) {
          if (statusCode === 200 && bodyBuf.length > 0) {
            putAssetCache(p.cacheKey, statusCode, headers, bodyBuf);
            headers['x-dsh-cache'] = 'MISS';
          } else {
            headers['cache-control'] = 'no-store';
          }
        }
        p.res.writeHead(statusCode, headers);
        p.res.end(bodyBuf);
        return;
      }

      // ── SSE 流式响应（response-start / response-chunk / response-end）──
      // 向后兼容：老客户端不发这三类消息，走上面的 response 路径不受影响.

      // 流式响应开始：写头，清除超时（SSE 长连接不设超时）
      if (msg.type === 'response-start') {
        const p = pending.get(msg.requestId);
        if (!p) return;
        clearTimeout(p.timer);
        p.timer = null;
        const HOP_BY_HOP = new Set(['transfer-encoding', 'connection', 'keep-alive', 'te', 'trailer', 'upgrade']);
        const headers = Object.fromEntries(
          Object.entries(msg.headers ?? {}).filter(([k]) => !HOP_BY_HOP.has(k.toLowerCase()))
        );
        p.res.writeHead(msg.statusCode ?? 200, headers);
        return;
      }

      // 流式响应 chunk：逐块写入
      if (msg.type === 'response-chunk') {
        const p = pending.get(msg.requestId);
        if (!p) return;
        p.res.write(Buffer.from(msg.body || '', 'base64'));
        return;
      }

      // 流式响应结束：end 并清理
      if (msg.type === 'response-end') {
        const p = pending.get(msg.requestId);
        if (!p) return;
        if (p.timer) clearTimeout(p.timer);
        pending.delete(msg.requestId);
        try { p.res.end(); } catch {}
        return;
      }

      // WebSocket 握手成功，完成升级并接管 socket
      if (msg.type === 'ws-accept') {
        const { wsId, replyHeaders, statusCode, statusMessage } = msg;
        const upgrade = pendingWsUpgrades.get(wsId);
        console.log(`[dsh-tunnel] ws-accept id=${wsId} status=${statusCode || 101} pending=${!!upgrade} ct=${replyHeaders?.['content-type'] || '-'} server=${replyHeaders?.server || '-'}`);
        if (!upgrade) return;
        pendingWsUpgrades.delete(wsId);

        const { socket } = upgrade;
        // 使用隧道客户端传来的实际状态码（非 101 时浏览器能看到真实错误）
        const code = statusCode || 101;
        const reason = statusMessage || (code === 101 ? 'Switching Protocols' : '');
        const lines = [`HTTP/1.1 ${code} ${reason}`.trim()];
        for (const [k, v] of Object.entries(replyHeaders ?? {})) lines.push(`${k}: ${v}`);
        lines.push('', '');
        socket.write(lines.join('\r\n'));

        // 仅 101 时才接管为 WebSocket 隧道
        if (code === 101) {
          browserWsSockets.set(wsId, socket);
          socket.on('data', chunk => {
            if (ws.readyState === ws.OPEN) {
              ws.send(JSON.stringify({ type: 'ws-frame', wsId, data: chunk.toString('base64') }));
            }
          });
          socket.on('close', () => {
            if (ws.readyState === ws.OPEN) ws.send(JSON.stringify({ type: 'ws-close', wsId }));
            browserWsSockets.delete(wsId);
          });
          socket.on('error', () => socket.destroy());
        } else {
          // 非 101：结束连接，不接管为 WebSocket
          socket.end();
        }
        return;
      }

      // WebSocket 数据帧（来自本地 DSH，转给浏览器）
      if (msg.type === 'ws-frame') {
        const sock = browserWsSockets.get(msg.wsId);
        if (sock && !sock.destroyed) sock.write(Buffer.from(msg.data, 'base64'));
        return;
      }

      // WebSocket 关闭
      if (msg.type === 'ws-close') {
        const pendingUpgrade = pendingWsUpgrades.get(msg.wsId);
        if (pendingUpgrade) {
          pendingWsUpgrades.delete(msg.wsId);
          pendingUpgrade.socket.destroy();
          console.log(`[dsh-tunnel] ws-close before accept id=${msg.wsId}`);
          return;
        }
        const sock = browserWsSockets.get(msg.wsId);
        if (sock) { sock.destroy(); browserWsSockets.delete(msg.wsId); }
        return;
      }

      if (msg.type === 'ping') ws.send(JSON.stringify({ type: 'pong' }));
    } catch (err) {
      console.error(`[dsh-tunnel] message error: ${err.message}`);
    }
  });

  ws.on('close', code => {
    tunnelClients.delete(id);
    // 清理所有挂在这个 client 上的 browser socket
    for (const [wsId, sock] of browserWsSockets) { sock.destroy(); browserWsSockets.delete(wsId); }
    // 仅当没有新的活动客户端时才清理 pending，避免旧连接关闭时误伤新连接正在处理的请求
    if (tunnelClients.size === 0) {
      for (const [requestId, p] of pending) {
        if (p.timer) clearTimeout(p.timer);
        try {
          if (!p.res.headersSent) p.res.writeHead(502, { 'content-type': 'text/plain; charset=utf-8', 'cache-control': 'no-store' });
          p.res.end('Tunnel client disconnected');
        } catch {}
      }
      pending.clear();
    }
    console.log(`[dsh-tunnel] client disconnected  id=${id}  code=${code}  remaining=${tunnelClients.size}`);
  });
  ws.on('error', err => console.error(`[dsh-tunnel] client error id=${id}: ${err.message}`));
  // 客户端每 30s 主动发送应用层 ping；以“收到任意消息”作为存活依据，
  // 不再依赖 ws 协议层 pong（实测会被链路/代理丢帧，导致健康连接被误杀）。
  const hbTimer = setInterval(() => {
    if (ws.readyState !== 1) return;
    // 大响应（如 1.6MB 插件合并包，gzip 后 3.3MB 经慢代理上传可能 2–4 分钟）在一条 WebSocket
    // 消息里传输时，客户端心跳会排在这条大消息后面；阈值放宽到 10 分钟做兜底，
    // 半死连接主要由客户端 45 秒无回包强断 + 新连接优先接管处理，不再靠服务端心跳抢杀。
    if (Date.now() - lastClientActivity > 600000) {
      console.log(`[dsh-tunnel] client idle timeout  id=${id}`);
      ws.terminate();
    }
  }, 30000);
  ws.on('close', () => clearInterval(hbTimer));
});

httpServer.on('error', err => { console.error('[dsh-tunnel] server error:', err.message); process.exit(1); });
httpServer.listen(PORT, '0.0.0.0', () => console.log('[dsh-tunnel] ready'));
['SIGTERM', 'SIGINT'].forEach(s => process.on(s, () => { httpServer.close(); process.exit(0); }));
