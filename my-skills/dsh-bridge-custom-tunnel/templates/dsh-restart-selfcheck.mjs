#!/usr/bin/env node
// DSH 退出/重启/升级后的自动自检（macOS LaunchAgent，每 20 秒轮询一次）。
// 只有检测到 DSH 从不可达恢复、进程 PID 变化或插件 rev 变化时才执行完整自检，
// 正常运行时只做一次本地首页探测，不产生日志、不打扰使用。
//
// 自检内容：
// 1) 本机 3082 首页可取到、插件 URL 列表非空；
// 2) 隧道 customTunnel.running=true 且 phase=ready（等待最多 60 秒）；
// 3) 若隧道客户端补丁被插件升级覆盖，尝试用 patch-tunnel-client.py 重打并记录告警；
// 4) 预热当前 rev 的插件资源缓存（prewarm-assets.py），要求 fail=0；
// 5) 经代理验证公网入口未登录返回 401/302/200，/healthz 的 clients>=1。

import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
import { execFileSync, spawnSync } from 'node:child_process';

const HOME = os.homedir();
const DIR = path.join(HOME, '.dsh', 'dsh-bridge');
const STATE_PATH = path.join(DIR, 'selfcheck-state.json');
const LOCK_PATH = path.join(DIR, 'selfcheck.lock');
const LOG_PATH = path.join(DIR, 'selfcheck.log');
const MAX_LOG_BYTES = 256 * 1024;
const PORT = Number(process.env.DSH_BRIDGE_PORT || 3082);
const BASE = `http://127.0.0.1:${PORT}`;
const PROXY = process.env.DSH_PROXY || 'http://127.0.0.1:7890';
const PYTHON = process.env.DSH_PYTHON || '__PYTHON__';
const PREWARM_SCRIPT = process.env.DSH_PREWARM_SCRIPT || '__PREWARM_SCRIPT__';
const PATCH_SCRIPT = process.env.DSH_PATCH_SCRIPT || '__PATCH_SCRIPT__';
const TUNNEL_CLIENT = path.join(HOME, '.dsh', 'profiles', 'desktop', 'node_modules', '@wenbin_wb', 'dsh-bridge', 'lib', 'tunnel-client.mjs');

function log(msg) {
  try {
    if (fs.existsSync(LOG_PATH) && fs.statSync(LOG_PATH).size > MAX_LOG_BYTES) {
      fs.renameSync(LOG_PATH, LOG_PATH + '.1');
    }
    fs.appendFileSync(LOG_PATH, `${new Date().toISOString()} ${msg}\n`);
  } catch {}
}

function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

function readState() {
  try { return JSON.parse(fs.readFileSync(STATE_PATH, 'utf8')); } catch { return {}; }
}

function writeState(state) {
  try {
    fs.mkdirSync(DIR, { recursive: true });
    fs.writeFileSync(STATE_PATH, JSON.stringify(state, null, 2));
  } catch {}
}

function acquireLock() {
  try {
    const raw = fs.readFileSync(LOCK_PATH, 'utf8').trim();
    const pid = Number(raw);
    let alive = false;
    if (pid > 0) {
      try { process.kill(pid, 0); alive = true; } catch (e) { alive = e.code !== 'ESRCH'; }
    }
    if (alive) return false;
    // 进程已被 bootout/kickstart/崩溃杀掉但没来得及删锁：旧锁不能把自检封死 30 分钟。
    fs.unlinkSync(LOCK_PATH);
  } catch {}
  try {
    fs.writeFileSync(LOCK_PATH, String(process.pid), { flag: 'wx' });
    return true;
  } catch {
    return false;
  }
}

function releaseLock() {
  try { fs.unlinkSync(LOCK_PATH); } catch {}
}

function localPid() {
  try {
    return execFileSync('/usr/sbin/lsof', ['-nP', '-tiTCP:' + PORT, '-sTCP:LISTEN'], { encoding: 'utf8', timeout: 5000 })
      .trim().split('\n').filter(Boolean)[0] || '';
  } catch {
    return '';
  }
}

async function localIndex() {
  const res = await fetch(BASE + '/', { signal: AbortSignal.timeout(5000) });
  if (!res.ok) throw new Error(`local HTTP ${res.status}`);
  return await res.text();
}

function pluginRevision(html) {
  const urls = [...html.matchAll(/"(plugins\/\?\?[^"]+)"/g)].map((m) => m[1].replaceAll('&amp;', '&'));
  const revs = [...new Set(urls.map((u) => (u.match(/rev=([0-9a-f]+)/) || [])[1]).filter(Boolean))].sort();
  const rev = crypto.createHash('sha256').update(revs.join('|')).digest('hex').slice(0, 12);
  return { rev, count: urls.length, sampleRev: revs[revs.length - 1] || '' };
}

async function rpc(method, extra = {}) {
  const tokenRes = await fetch(`${BASE}/__dsh_bridge__/loopback-token`, { signal: AbortSignal.timeout(5000) });
  const { adminToken } = await tokenRes.json();
  if (!adminToken) throw new Error('no loopback adminToken');
  const res = await fetch(`${BASE}/dsh-bridge/${method}`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({
      type: 'client-request',
      rpcId: String(Date.now()),
      method,
      payload: { adminToken, ...extra },
    }),
    signal: AbortSignal.timeout(15000),
  });
  const json = await res.json();
  if (!json?.result?.ok) throw new Error(String(json?.result?.error?.message || `rpc ${method} failed`).slice(0, 160));
  return json.result.value || {};
}

async function waitTunnelReady(maxMs = 60000) {
  const deadline = Date.now() + maxMs;
  let last = '';
  while (Date.now() < deadline) {
    try {
      const status = await rpc('getStatus');
      const ct = status.customTunnel || {};
      last = `${Boolean(ct.running)}/${ct.state?.phase || 'unknown'}`;
      if (ct.running && ct.state?.phase === 'ready') return { ok: true, ct };
    } catch (e) {
      last = `rpc-error:${String(e.message || e).slice(0, 60)}`;
    }
    await sleep(3000);
  }
  return { ok: false, detail: last };
}

function verifyOrApplyClientPatch() {
  try {
    const src = fs.readFileSync(TUNNEL_CLIENT, 'utf8');
    const hasProxy = src.includes('class DshClashProxyAgent extends HttpsAgent');
    const hasHeartbeat = src.includes('HEARTBEAT_TIMEOUT') && src.includes('this.connect().catch(() => this._scheduleReconnect())');
    const hasUploadGuard = src.includes('pendingLargeSends');
    if (hasProxy && hasHeartbeat && hasUploadGuard) return { ok: true };
    const r = spawnSync(PYTHON, [PATCH_SCRIPT, TUNNEL_CLIENT], { encoding: 'utf8', timeout: 30000 });
    if (r.status === 0) {
      return { ok: false, applied: true, note: 'tunnel-client patch reapplied; restart DSH desktop once to activate' };
    }
    return { ok: false, applied: false, note: `patch failed: ${(r.stderr || r.stdout || '').trim().slice(0, 160)}` };
  } catch (e) {
    return { ok: false, applied: false, note: `patch check failed: ${String(e.message || e).slice(0, 120)}` };
  }
}

function runPrewarm() {
  const r = spawnSync(PYTHON, [PREWARM_SCRIPT], {
    encoding: 'utf8',
    timeout: 600000,
    maxBuffer: 4 * 1024 * 1024,
  });
  const text = `${r.stdout || ''}\n${r.stderr || ''}`;
  const done = [...text.matchAll(/done hit=(\d+) new=(\d+) fail=(\d+) bytes=(\d+) elapsed=([\d.]+)s/g)].pop();
  const summary = done ? `hit=${done[1]} new=${done[2]} fail=${done[3]} elapsed=${done[5]}s` : `exit=${r.status}`;
  const ok = r.status === 0 && done && Number(done[3]) === 0;
  return { ok, summary, detail: ok ? '' : text.trim().split('\n').slice(-2).join(' | ').slice(0, 200) };
}

function curl(url, extra = []) {
  try {
    const out = execFileSync('/usr/bin/curl', ['-sS', '-m', '20', '-x', PROXY, ...extra, url], {
      encoding: 'utf8',
      timeout: 25000,
    }).trim();
    return { ok: true, out };
  } catch (e) {
    return { ok: false, out: String(e.stdout || e.message || '').trim().slice(0, 120) };
  }
}

function verifyPublic(rawUrl) {
  if (!rawUrl) return { ok: false, note: 'rawUrl missing' };
  const root = curl(rawUrl.replace(/\/$/, '') + '/', ['-o', '/dev/null', '-w', '%{http_code}']);
  const status = Number(root.out);
  if (![200, 302, 401].includes(status)) {
    return { ok: false, note: `public root http=${root.out || 'ERR'}` };
  }
  let origin = '';
  try { origin = new URL(rawUrl).origin; } catch {}
  let clients = 0;
  if (origin) {
    const hz = curl(origin + '/healthz');
    try { clients = Number(JSON.parse(hz.out).clients || 0); } catch {}
  }
  if (clients < 1) return { ok: false, note: `healthz clients=${clients}` };
  return { ok: true, detail: `root=${status} clients=${clients}` };
}

async function main() {
  if (!acquireLock()) return;
  try {
    let state = readState();
    const pid = localPid();

    let html = '';
    try {
      html = await localIndex();
    } catch {
      if (state.dshUp !== false) log('dsh-down: local 3082 unreachable; waiting for restart');
      writeState({ ...state, dshUp: false, pendingRestart: true, lastDownAt: new Date().toISOString() });
      return;
    }

    const info = pluginRevision(html);
    const prevRev = state.rev || '';
    const prevPid = state.pid || '';
    const revChanged = Boolean(prevRev && prevRev !== info.rev);
    const pidChanged = Boolean(prevPid && pid && prevPid !== pid);
    const recovered = state.pendingRestart === true || state.dshUp === false;
    const firstRun = !prevRev && !prevPid;
    const needCheck = firstRun || recovered || revChanged || pidChanged;

    if (!needCheck) {
      writeState({ ...state, dshUp: true, pid, lastSeenAt: new Date().toISOString() });
      return;
    }

    const reasons = [];
    if (firstRun) reasons.push('first-run');
    if (recovered) reasons.push('dsh-restarted-after-down');
    if (pidChanged) reasons.push('pid-changed');
    if (revChanged) reasons.push('plugin-rev-changed');
    log(`start: reason=${reasons.join(',')} rev=${info.rev} urls=${info.count} pid=${pid || '?'}`);

    // 先检查/重打补丁：插件升级覆盖文件后，新启动的 DSH 会带着旧代码连不上隧道，
    // 若先等隧道 ready 会 60 秒超时后直接退出，永远走不到重打逻辑。
    const patch = verifyOrApplyClientPatch();
    if (!patch.ok) {
      log(`WARN ${patch.note}`);
      if (patch.applied) {
        // 文件已修好，但当前 DSH 进程加载的还是旧代码；等用户/升级流程下次重启 DSH 后生效。
        // 不设 pendingRestart，避免每 20 秒重复跑预检；PID 变化会自然触发下一次完整自检。
        writeState({ ...state, dshUp: true, pid, rev: info.rev, urls: info.count, repatchPendingRestart: true, lastResult: 'warn:patch-reapplied' });
        return;
      }
    }

    const tunnel = await waitTunnelReady(60000);
    if (!tunnel.ok) {
      log(`FAIL tunnel not ready (${tunnel.detail}); will retry next cycle`);
      writeState({ ...state, dshUp: true, pid, pendingRestart: true, lastResult: 'fail:tunnel' });
      return;
    }

    const prewarm = runPrewarm();
    if (!prewarm.ok) {
      log(`FAIL prewarm (${prewarm.summary}) ${prewarm.detail}`);
      writeState({ ...state, dshUp: true, pid, pendingRestart: true, lastResult: 'fail:prewarm', lastPrewarm: prewarm.summary });
      return;
    }

    const pub = verifyPublic(tunnel.ct.rawUrl);
    if (!pub.ok) {
      log(`FAIL public check (${pub.note})`);
      writeState({ ...state, dshUp: true, pid, pendingRestart: true, lastResult: 'fail:public', lastPrewarm: prewarm.summary });
      return;
    }

    log(`ok rev=${info.rev} urls=${info.count} tunnel=ready patch=${patch.ok ? 'ok' : 'warn'} prewarm=${prewarm.summary} public=${pub.detail}`);
    writeState({
      dshUp: true,
      pendingRestart: false,
      rev: info.rev,
      pid,
      urls: info.count,
      lastCheckAt: new Date().toISOString(),
      lastResult: 'ok',
      lastPrewarm: prewarm.summary,
      patchOk: patch.ok,
      repatchPendingRestart: false,
    });
  } finally {
    releaseLock();
  }
}

main().catch((e) => log(`fatal: ${String(e?.stack || e).slice(0, 300)}`));