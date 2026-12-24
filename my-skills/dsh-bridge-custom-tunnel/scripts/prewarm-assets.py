#!/usr/bin/env python3
"""Warm the self-hosted tunnel server's asset cache for the current DSH build.

Run on the Mac that hosts DSH after DSH / plugin restarts. Plugin bundle revs change
with each DSH build, so old cache entries no longer match and the browser would
otherwise pull ~10MB gzip through the slow relay again.

Usage: python3 prewarm-assets.py [--workers 4] [--proxy http://127.0.0.1:7890]
Requests go through the public auth endpoint and local Clash proxy (the same route
the phone browser uses), so direct Mac -> Aliyun network jitter no longer causes
random `authentication did not return a cookie (HTTP 502)` failures.
Never prints tokens.
"""
import argparse
import concurrent.futures
import html
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.parse as up
import urllib.request

LOCAL = "http://127.0.0.1:3082"


def local_tunnel():
    lt = json.load(urllib.request.urlopen(LOCAL + "/__dsh_bridge__/loopback-token", timeout=10))["adminToken"]
    body = json.dumps({
        "type": "client-request", "rpcId": "prewarm", "method": "getStatus",
        "payload": {"adminToken": lt},
    }).encode()
    req = urllib.request.Request(LOCAL + "/dsh-bridge/getStatus", data=body,
                                 headers={"content-type": "application/json"})
    ct = json.load(urllib.request.urlopen(req, timeout=15))["result"]["value"]["customTunnel"]
    if not ct.get("running") or ct.get("state", {}).get("phase") != "ready":
        raise SystemExit("tunnel is not ready: %s" % ct.get("state"))
    if not ct.get("url"):
        raise SystemExit("customTunnel.url missing")
    return ct


def cookie_for(proxy, auth_url, tmpdir):
    """Use the full ?auth= URL to get the auth cookie into a private curl jar."""
    cookie_jar = os.path.join(tmpdir, "cookies.txt")
    cfg = os.path.join(tmpdir, "auth.curl")
    with open(cfg, "w") as f:
        f.write('url = "%s"\n' % auth_url.replace("\\", "\\\\").replace('"', '\\"'))
    os.chmod(cfg, 0o600)
    try:
        p = subprocess.run(
            ["/usr/bin/curl", "-sS", "-m", "30", "-x", proxy, "-c", cookie_jar,
             "-o", "/dev/null", "-w", "%{http_code}", "-K", cfg],
            capture_output=True, text=True, timeout=35,
        )
    finally:
        try:
            os.unlink(cfg)
        except OSError:
            pass
    if not os.path.exists(cookie_jar) or os.path.getsize(cookie_jar) < 40:
        raise SystemExit("authentication did not return a cookie (HTTP %s, err=%s)" % (
            p.stdout.strip()[:10], p.stderr.strip()[:80]))
    return cookie_jar


def plugin_paths():
    page = urllib.request.urlopen(LOCAL + "/", timeout=15).read().decode()
    found = re.findall(r'"(plugins/\?\?[^"]+)"', page)
    return sorted({"/" + html.unescape(p) for p in found})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--proxy", default=os.environ.get("DSH_PROXY", "http://127.0.0.1:7890"))
    args = ap.parse_args()

    ct = local_tunnel()
    origin = "{0.scheme}://{0.netloc}".format(up.urlsplit(ct["url"]))
    tmpdir = tempfile.mkdtemp(prefix="dsh-prewarm-")
    os.chmod(tmpdir, 0o700)
    try:
        cookie_jar = cookie_for(args.proxy, ct["url"], tmpdir)
        paths = plugin_paths()
        print("phase=%s urls=%d workers=%d" % (ct["state"]["phase"], len(paths), args.workers), flush=True)

        lock = threading.Lock()
        stats = {"hit": 0, "miss": 0, "fail": 0, "bytes": 0}
        t0 = time.time()

        def fetch(path):
            url = origin + path
            for attempt, max_time in enumerate(("6", "420")):
                try:
                    # 只需要确认服务端已写入缓存：MISS 时服务端会先完成回源并写盘，再发响应头。
                    # 首次 6 秒快速探测；若大包 MISS 还没回源完，再用长超时等它写盘。
                    # --max-filesize 1 让 curl 在读完响应头后立刻因 Content-Length 超限退出，
                    # 不再通过慢代理下载 3MB+ 的整包（否则预热自己就会把隧道拖死）。
                    p = subprocess.run(
                        ["/usr/bin/curl", "-sS", "-m", max_time, "--max-filesize", "1",
                         "--compressed", "-x", args.proxy,
                         "-b", cookie_jar, "-D", "-", "-o", "/dev/null", url],
                        capture_output=True, text=True, timeout=int(max_time) + 15,
                    )
                    code = ""
                    cache = ""
                    length = "0"
                    for line in p.stdout.splitlines():
                        if line.startswith("HTTP/"):
                            bits = line.split()
                            code = bits[1] if len(bits) > 1 else ""
                            cache = ""
                            length = "0"
                        elif line.lower().startswith("x-dsh-cache:"):
                            cache = line.split(":", 1)[1].strip().upper()
                        elif line.lower().startswith("content-length:"):
                            length = line.split(":", 1)[1].strip()
                    if code == "200" and cache in ("HIT", "MISS"):
                        with lock:
                            if cache == "HIT":
                                stats["hit"] += 1
                            else:
                                stats["miss"] += 1
                                print("cached", length, path[:70], flush=True)
                            try:
                                stats["bytes"] += int(length)
                            except ValueError:
                                pass
                        return
                except Exception:
                    pass
                time.sleep(1)
            with lock:
                stats["fail"] += 1
                print("FAIL", path[:70], flush=True)

        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
            list(pool.map(fetch, paths))
        print("done hit=%d new=%d fail=%d bytes=%d elapsed=%.1fs" % (
            stats["hit"], stats["miss"], stats["fail"], stats["bytes"], time.time() - t0), flush=True)
        raise SystemExit(1 if stats["fail"] else 0)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    main()