#!/usr/bin/env bash
# dsh-bridge 自建隧道全链路只读体检（Mac 侧）。不输出 TOKEN / adminToken / 完整带凭据 URL。
set -u
CONFIG="${HOME}/.dsh/dsh-bridge/config.json"
PORT="${DSH_BRIDGE_PORT:-3082}"
if [ -f "$CONFIG" ]; then
  P=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1])).get("proxyPort") or 3082)' "$CONFIG" 2>/dev/null || echo 3082)
  [ -n "$P" ] && PORT="$P"
fi
echo "== 1. 本机 DSH 桥接端口 $PORT =="
if curl -sS --max-time 3 "http://127.0.0.1:$PORT/__dsh_bridge__/loopback-token" -o /tmp/.dsh_lt.$$ -w 'loopback-token HTTP %{http_code}\n' 2>/dev/null; then
  TOK=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1])).get("adminToken",""))' /tmp/.dsh_lt.$$ 2>/dev/null)
  rm -f /tmp/.dsh_lt.$$
  if [ -z "$TOK" ]; then
    echo "FAIL: 未取到 adminToken"
  else
    curl -sS --max-time 8 -X POST "http://127.0.0.1:$PORT/dsh-bridge/getStatus" \
      -H 'content-type: application/json' \
      -d "{\"type\":\"client-request\",\"rpcId\":\"health\",\"method\":\"getStatus\",\"payload\":{\"adminToken\":\"$TOK\"}}" \
      -o /tmp/.dsh_st.$$ 2>/dev/null || echo "FAIL: getStatus 请求失败"
    if [ -f /tmp/.dsh_st.$$ ]; then
      PUBFILE="/tmp/.dsh_pub.$$"; export PUBFILE
      python3 - /tmp/.dsh_st.$$ <<'PY'
import json,sys,os,urllib.parse
try:
    d=json.load(open(sys.argv[1]))
    s=((d.get("result") or {}).get("value")) or d.get("result") or d
except Exception as e:
    print("FAIL: 解析 getStatus 失败:", e); raise SystemExit
ct=s.get("customTunnel") or {}
st=ct.get("state") or {}
print("phase=%s running=%s autoStart=%s configured=%s" % (st.get("phase"), ct.get("running"), ct.get("autoStart"), ct.get("configured")))
raw=ct.get("rawUrl") or ct.get("url") or ""
if raw:
    u=urllib.parse.urlsplit(raw)
    print("rawUrl_host=%s path_set=%s" % (u.netloc, bool(u.path.strip("/"))))
    open(os.environ["PUBFILE"],"w").write(raw.rstrip("/")+"/")
PY
      if [ -f "$PUBFILE" ]; then
        PUB=$(cat "$PUBFILE"); rm -f "$PUBFILE"
        echo "== 2. 公网入口状态码 =="
PROXY="${DSH_PROXY:-http://127.0.0.1:7890}"
curl -sS --max-time 15 -x "$PROXY" -o /dev/null -w 'public_url(proxy) HTTP %{http_code} (期望 401)\n' "$PUB" || echo "FAIL: 经代理公网不可达"
curl -sS --max-time 10 -x "$PROXY" -o /dev/null -w 'healthz(proxy) HTTP %{http_code} (期望 200)\n' "https://$(echo "$PUB" | sed -E 's|https?://([^/]+).*|\1|')/healthz" || true
      fi
      rm -f /tmp/.dsh_st.$$
    fi
  fi
else
  echo "FAIL: 本机桥接端口 $PORT 未响应"; rm -f /tmp/.dsh_lt.$$
fi
echo "== 3. 看门狗与重启自检 =="
launchctl print "gui/$(id -u)/io.github.chris.dsh-tunnel-watchdog" 2>/dev/null | grep -E 'state =|runs =|last exit code' || echo "FAIL: watchdog LaunchAgent 未加载"
launchctl print "gui/$(id -u)/io.github.chris.dsh-restart-selfcheck" 2>/dev/null | grep -E 'state =|runs =|last exit code' || echo "WARN: selfcheck LaunchAgent 未加载"
echo "== 4. 最近日志 =="
tail -n 5 "${HOME}/.dsh/dsh-bridge/tunnel-watchdog.log" 2>/dev/null || echo "(watchdog 无日志)"
echo "-- selfcheck --"
tail -n 5 "${HOME}/.dsh/dsh-bridge/selfcheck.log" 2>/dev/null || echo "(selfcheck 暂无日志/未触发)"
[ -f "${HOME}/.dsh/dsh-bridge/selfcheck-state.json" ] && python3 -c 'import json,os; d=json.load(open(os.path.expanduser("~/.dsh/dsh-bridge/selfcheck-state.json"))); print("selfcheck_state:", {k:d.get(k) for k in ("lastResult","rev","pid","pendingRestart","lastPrewarm","lastCheckAt")})' 2>/dev/null || true