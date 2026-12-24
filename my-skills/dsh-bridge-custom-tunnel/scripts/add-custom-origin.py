#!/usr/bin/env python3
"""给本机 dsh-bridge 增加允许来源（customOrigins），不输出任何 token。

用法：
    python3 scripts/add-custom-origin.py https://old.janeai.dev
    python3 scripts/add-custom-origin.py --url http://127.0.0.1:3082 https://a.example https://b.example

用于：页面能打开、但浏览器控制台 WebSocket 返回 403 / 右下角一直“重新连接中”，
且确认该页面的 Origin 是旧域名。只添加自己掌控、确实指向同一台隧道的域名。
"""
import argparse
import json
import sys
import urllib.request


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:3082", help="本机 DSH 桥接地址")
    parser.add_argument("origins", nargs="+", help="要允许的 origin，例如 https://old.example.com")
    args = parser.parse_args()
    base = args.url.rstrip("/")

    with urllib.request.urlopen(base + "/__dsh_bridge__/loopback-token", timeout=8) as resp:
        token = json.load(resp)["adminToken"]

    body = {
        "type": "client-request",
        "rpcId": "custom-origins",
        "method": "saveCustomOrigins",
        "payload": {"adminToken": token, "origins": args.origins},
    }
    req = urllib.request.Request(
        base + "/dsh-bridge/saveCustomOrigins",
        data=json.dumps(body).encode("utf-8"),
        headers={"content-type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.load(resp)
    if not data.get("result", {}).get("ok"):
        print("保存失败:", json.dumps(data, ensure_ascii=False)[:500], file=sys.stderr)
        return 1
    value = data["result"]["value"]
    # 该版本 RPC 返回的是完整状态快照，只打印白名单相关字段，避免输出任何密钥。
    print("已保存允许来源:", value.get("customOrigins"))
    if value.get("rejectedOrigins"):
        print("被拒绝（需 http/https 绝对地址）:", value.get("rejectedOrigins"), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())