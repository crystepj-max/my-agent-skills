#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""阿里云轻量应用服务器（SWAS）远程执行客户端。

零第三方依赖：直接对 swas-open OpenAPI 做 RPC 签名请求（HMAC-SHA1）。
用途：免 SSH 地定位实例、下发 shell 脚本、取回明文输出。

经验约束（来自部署复盘）：
  * RunCommand 的 CommandContent 传【明文】，不要 base64
  * 返回的 Output 也是【明文】，不要再解码
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import sys
import time
import urllib.parse
import urllib.request
import uuid

ALIYUN_CLI_CONFIG = os.path.expanduser("~/.aliyun/config.json")
DEFAULT_REGIONS = ["us-east-1", "cn-hangzhou", "cn-shanghai", "ap-southeast-1", "ap-northeast-1"]
API_VERSION = "2020-06-01"
# 正确的 OpenAPI 端点：swas.<region>.aliyuncs.com（不是 swas-open）
# 本机出网走 ClashX 7890；可用环境变量 ALIYUN_API_PROXY 覆盖。
API_PROXY = os.environ.get("ALIYUN_API_PROXY", "http://127.0.0.1:7890")


def percent_encode(s: str) -> str:
    return urllib.parse.quote(str(s), safe="~").replace("+", "%20")


def load_credentials():
    """从阿里云 CLI 配置读取 AK/SK 与默认地域；也支持环境变量覆盖。"""
    ak = os.environ.get("ALIBABA_CLOUD_ACCESS_KEY_ID")
    sk = os.environ.get("ALIBABA_CLOUD_ACCESS_KEY_SECRET")
    region = os.environ.get("ALIBABA_CLOUD_REGION_ID")
    if ak and sk:
        return ak, sk, region or DEFAULT_REGIONS[0]
    with open(ALIYUN_CLI_CONFIG, "r", encoding="utf-8") as f:
        cfg = json.load(f)
    cur = cfg.get("current", "default")
    for p in cfg.get("profiles", []):
        if p.get("name") == cur:
            return p["access_key_id"], p["access_key_secret"], p.get("region_id") or DEFAULT_REGIONS[0]
    raise RuntimeError("未找到阿里云凭据：~/.aliyun/config.json 里没有可用 profile")


def call(action: str, params: dict, region: str, ak: str, sk: str, timeout: int = 60) -> dict:
    """发起一次签名的 OpenAPI 调用，返回解析后的 JSON。"""
    base = {
        "Action": action,
        "Version": API_VERSION,
        "AccessKeyId": ak,
        "Timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "SignatureMethod": "HMAC-SHA1",
        "SignatureVersion": "1.0",
        "SignatureNonce": uuid.uuid4().hex,
        "Format": "JSON",
        "RegionId": region,
    }
    base.update({k: v for k, v in params.items() if v is not None})
    canonical = "&".join(
        "%s=%s" % (percent_encode(k), percent_encode(base[k])) for k in sorted(base)
    )
    to_sign = "GET&%2F&" + percent_encode(canonical)
    sig = base64.b64encode(
        hmac.new((sk + "&").encode("utf-8"), to_sign.encode("utf-8"), hashlib.sha1).digest()
    ).decode()
    base["Signature"] = sig
    url = "https://swas.%s.aliyuncs.com/?%s" % (region, urllib.parse.urlencode(base))
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({"https": API_PROXY, "http": API_PROXY}))
    try:
        with opener.open(url, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        raise RuntimeError("OpenAPI %s 返回 %s：%s" % (action, e.code, body[:600]))


class Swas:
    def __init__(self, region: str | None = None):
        self.ak, self.sk, default_region = load_credentials()
        self.region = region or default_region

    def _call(self, action, params=None, region=None, timeout=60, _retries=4):
        last = None
        for i in range(_retries):
            try:
                return call(action, params or {}, region or self.region, self.ak, self.sk, timeout)
            except Exception as e:  # 代理链路偶发 SSL 中断，重试即可
                last = e
                time.sleep(2 * (i + 1))
        raise last

    # ---------- 实例 ----------
    def list_instances(self, regions=None, page_size=50, retries=1):
        """列出轻量实例。regions 省略时跨地域扫描（仅用于发现）。"""
        found = []
        for r in (regions or [self.region] + [x for x in DEFAULT_REGIONS if x != self.region]):
            try:
                data = self._call(
                    "ListInstances", {"PageNumber": 1, "PageSize": page_size}, region=r,
                    _retries=retries,
                )
            except Exception as e:  # 该地域无实例或无权限时跳过
                print("[warn] 地域 %s 查询失败：%s" % (r, e), file=sys.stderr)
                continue
            for it in (data.get("Instances") or []):
                it["_region"] = r
                found.append(it)
        return found

    def find_instance(self, instance_id: str | None = None, public_ip: str | None = None,
                      scan_all: bool = False):
        """定位实例。默认只在配置地域查（快）；scan_all=True 才跨地域扫描。"""
        if not scan_all:
            try:
                insts = self.list_instances(regions=[self.region])
            except Exception as e:
                print("[warn] 配置地域查询失败（%s），改为跨地域扫描" % e, file=sys.stderr)
                insts = self.list_instances()
        else:
            insts = self.list_instances()
        if not insts:
            raise RuntimeError("账号下没有查到任何轻量应用服务器实例")
        if instance_id:
            for i in insts:
                if i.get("InstanceId") == instance_id:
                    return i
            raise RuntimeError("未找到实例 %s" % instance_id)
        if public_ip:
            for i in insts:
                if i.get("PublicIpAddress") == public_ip:
                    return i
            raise RuntimeError("未找到公网 IP 为 %s 的实例" % public_ip)
        return insts[0]

    # ---------- 远程执行 ----------
    def run_command(self, instance_id: str, script: str, region: str | None = None,
                    timeout: int = 600, poll_interval: float = 3.0, quiet: bool = False,
                    name: str | None = None):
        """在目标机上执行 shell 脚本，返回 (exit_code, output)。

        script 以明文下发；Output 以明文返回。Name 为必填的命令标签。
        """
        r = region or self.region
        data = self._call(
            "RunCommand",
            {
                "InstanceId": instance_id,
                "Name": name or ("multica-deploy-%s" % time.strftime("%m%d%H%M%S")),
                "Type": "RunShellScript",
                "CommandContent": script,
                "Timeout": timeout,
            },
            region=r,
        )
        inv_id = data.get("InvocationId") or data.get("InvokeId")
        if not inv_id:
            raise RuntimeError("RunCommand 未返回执行 ID：%s" % json.dumps(data, ensure_ascii=False)[:400])
        if not quiet:
            print("[run] invocation=%s" % inv_id, file=sys.stderr)
        deadline = time.time() + timeout + 120
        while time.time() < deadline:
            time.sleep(poll_interval)
            res = self._describe_invocation(inv_id, instance_id, r)
            if res is None:
                continue
            status, output, exit_code = res
            if status in ("Success", "Failed", "Cancelled", "Timeout", "Stopped",
                          "Terminated", "PartialFailed", "PartialSuccess"):
                return exit_code, output
        raise RuntimeError("命令执行超时（invocation=%s）" % inv_id)

    def _describe_invocation(self, inv_id, instance_id, region):
        """按 InvokeId 查询执行详情。

        关键：必须用 InvokeId（不是 InvocationId）过滤，列表视图的 Output 恒为空，
        只有详情视图才带明文输出。
        """
        data = self._call(
            "DescribeCommandInvocations", {"InvokeId": inv_id, "InstanceId": instance_id},
            region=region,
        )
        for node in data.get("CommandInvocations") or []:
            if node.get("InvokeId") != inv_id:
                continue
            insts = node.get("InvokeInstances") or []
            it = insts[0] if insts else {}
            status = it.get("InvocationStatus") or node.get("InvocationStatus")
            if not status:
                return None
            return status, it.get("Output") or "", it.get("ExitCode", 0)
        return None


def describe_instance(i: dict) -> str:
    return "  %s  区域=%s  公网IP=%s  状态=%s  系统=%s" % (
        i.get("InstanceId"), i.get("_region"), i.get("PublicIpAddress"),
        i.get("Status") or i.get("InstanceStatus"),
        (i.get("OsType") or i.get("ImageId") or "?"),
    )


def main():
    import argparse

    ap = argparse.ArgumentParser(description="阿里云轻量应用服务器远程执行客户端")
    ap.add_argument("cmd", choices=["ls", "run", "file"])
    ap.add_argument("--region", default=None)
    ap.add_argument("--instance", default=None, help="实例 ID；省略则取第一个")
    ap.add_argument("--ip", default=None, help="按公网 IP 选实例")
    ap.add_argument("--script", default=None, help="要执行的 shell 明文；- 表示读 stdin")
    ap.add_argument("--file", default=None, help="本地脚本文件路径（明文下发）")
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--scan-all", action="store_true", help="跨地域扫描实例（默认只查配置地域）")
    a = ap.parse_args()

    s = Swas(a.region)
    if a.cmd == "ls":
        insts = s.list_instances(regions=None if a.scan_all else [s.region])
        print("共 %d 个轻量实例：" % len(insts))
        for i in insts:
            print(describe_instance(i))
        return

    inst = s.find_instance(a.instance, a.ip)
    print("[target] %s @ %s (%s)" % (inst["InstanceId"], inst.get("PublicIpAddress"), inst["_region"]))
    if a.cmd == "run":
        if a.script == "-":
            script = sys.stdin.read()
        elif a.file:
            with open(a.file, "r", encoding="utf-8") as f:
                script = f.read()
        else:
            script = a.script or ""
        # 避免脚本末尾回车：整体下发
        code, out = s.run_command(inst["InstanceId"], script, region=inst["_region"], timeout=a.timeout)
        print(out, end="" if out.endswith("\n") else "\n")
        print("[exit] %s" % code, file=sys.stderr)
        sys.exit(int(code) if str(code).lstrip("-").isdigit() else 0)


if __name__ == "__main__":
    main()
