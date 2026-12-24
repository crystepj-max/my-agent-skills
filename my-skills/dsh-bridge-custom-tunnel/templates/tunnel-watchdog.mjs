#!/usr/bin/env node
// 自建隧道看门狗：DSH 桌面端桥接插件的隧道客户端在断网/休眠后重试上限只有 5 次，
// 超时会永久停在 error 状态。本脚本由 LaunchAgent 每 30 秒运行一次：
// 1) 本地状态显示未运行 → 停止并重新开启自建隧道；
// 2) 本地显示运行中，但公网入口返回 502/503/404 → 判定隧道已失效并重连；
// 3) 公网探测网络异常（本机可能断网）时不做重启，避免无意义抖动。

import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const HOME = os.homedir();
const CONFIG_PATH = path.join(HOME, '.dsh', 'dsh-bridge', 'config.json');
const LOG_PATH = path.join(HOME, '.dsh', 'dsh-bridge', 'tunnel-watchdog.log');
const MAX_LOG_BYTES = 200 * 1024;

function log(msg) {
  const line = `${new Date().toISOString()} ${msg}\n`;
  try {
    if (fs.existsSync(LOG_PATH) && fs.statSync(LOG_PATH).size > MAX_LOG_BYTES) {
      fs.renameSync(LOG_PATH, LOG_PATH + '.1');
    }
    fs.appendFileSync(LOG_PATH, line);
  } catch {}
}

async function fetchJson(url, options = {}, timeoutMs = 5000) {
  const res = await fetch(url, { ...options, signal: AbortSignal.timeout(timeoutMs) });
  const text = await res.text();
  let json = null;
  try { json = JSON.parse(text); } catch {}
  return { res, json, text };
}

async function main() {
  let cfg = {};
  try { cfg = JSON.parse(fs.readFileSync(CONFIG_PATH, 'utf8')); } catch { return; }
  const ctCfg = cfg.customTunnel || {};
  if (!ctCfg.autoStart || !ctCfg.serverUrl || !ctCfg.accessToken) return;

  const port = cfg.proxyPort || 3082;
  const base = `http://127.0.0.1:${port}`;

  // 1) 取本机回环 adminToken（仅内存使用，不落盘）
  let adminToken = '';
  try {
    const r = await fetchJson(`${base}/__dsh_bridge__/loopback-token`);
    adminToken = r.json?.adminToken || '';
  } catch { return; } // DSH 桌面端没运行，交给其自身启动流程
  if (!adminToken) return;

  async function rpc(method) {
    const r = await fetchJson(`${base}/dsh-bridge/${method}`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({
        type: 'client-request',
        rpcId: String(Date.now()),
        method,
        payload: { adminToken },
      }),
    }, 15000);
    const result = r.json?.result;
    if (!result?.ok) throw new Error(r.text.slice(0, 200));
    return result.value || {};
  }

  let ct;
  try {
    const status = await rpc('getStatus');
    ct = status.customTunnel || {};
  } catch (e) {
    log(`getStatus failed: ${String(e.message || e)}`);
    return;
  }
  if (!ct.configured || !ct.autoStart) return;

  let needRestart = false;
  let reason = '';
  const phase = ct.state?.phase || 'unknown';
  if (!ct.running) {
    // 客户端正在自动重连时不要抢跑重启（否则会和重连竞争，产生重复连接被服务端拒绝）
    if (phase === 'connecting' || phase === 'reconnecting') return;
    needRestart = true;
    reason = `not running (${phase}: ${ct.state?.detail || ''})`;
  } else if (ct.rawUrl) {
    try {
      const res = await fetch(ct.rawUrl + '/', {
        redirect: 'manual',
        signal: AbortSignal.timeout(8000),
      });
      if ([404, 502, 503].includes(res.status)) {
        needRestart = true;
        reason = `public probe returned ${res.status}`;
      }
    } catch {
      // 本机网络暂时不可用：不动隧道，下一轮再探测
    }
  }

  if (!needRestart) return;
  log(`restarting tunnel: ${reason}`);
  try { await rpc('stopCustomTunnel'); } catch {}
  try {
    const v = await rpc('startCustomTunnel');
    const c = v.customTunnel || {};
    log(`restart result: running=${c.running} phase=${c.state?.phase || ''} detail=${c.state?.detail || ''}`);
  } catch (e) {
    log(`restart failed: ${String(e.message || e)}`);
  }
}

main().catch((e) => log(`fatal: ${String(e?.message || e)}`));