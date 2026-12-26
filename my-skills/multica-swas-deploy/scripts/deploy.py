#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一键把当前源码分支更新部署到阿里云轻量服务器上的 multica。

子命令：
  prepare       准备环境（交换内存 / 拉源码 / 写构建覆盖 / 备份）
  build         后台构建镜像
  build-status  查看构建进度（可反复执行）
  apply         用新镜像重建容器（自动跑数据库迁移）
  verify        端到端验证
  update        串起 prepare -> build -> (等待) -> apply -> verify
"""
from __future__ import annotations

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from swas_client import Swas  # noqa: E402


def run_remote_file(s: Swas, inst, filename: str, timeout: int = 600, extra_env: str = ""):
    path = os.path.join(HERE, filename)
    with open(path, "r", encoding="utf-8") as f:
        script = f.read()
    if extra_env:
        script = extra_env + "\n" + script
    print("\n" + "=" * 20 + " " + filename + " " + "=" * 20)
    code, out = s.run_command(inst["InstanceId"], script, region=inst["_region"], timeout=timeout)
    print(out)
    print("[exit] %s" % code, file=sys.stderr)
    return int(code) if str(code).lstrip("-").isdigit() else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["prepare", "build", "build-status", "apply", "verify", "update", "raw"])
    ap.add_argument("--branch", default="feat/workbuddy-zcode-runtimes")
    ap.add_argument("--ip", default=None)
    ap.add_argument("--instance", default=None)
    ap.add_argument("--script", default=None, help="raw 模式：直接执行的 shell")
    ap.add_argument("--scan-all", action="store_true", help="跨地域扫描实例")
    ap.add_argument("--wait", type=int, default=25, help="update 模式下构建轮询间隔（秒）")
    ap.add_argument("--max-wait", type=int, default=3600, help="构建最长等待（秒）")
    a = ap.parse_args()

    s = Swas("us-east-1")
    inst = s.find_instance(a.instance, a.ip, scan_all=a.scan_all)
    print("[target] %s @ %s (%s)" % (inst["InstanceId"], inst.get("PublicIpAddress"), inst["_region"]))

    if a.cmd == "raw":
        code, out = s.run_command(inst["InstanceId"], a.script or "", region=inst["_region"], timeout=600)
        print(out)
        return int(code) if str(code).lstrip("-").isdigit() else 0

    if a.cmd == "prepare":
        return run_remote_file(s, inst, "server_prepare.sh", timeout=900,
                               extra_env="BRANCH=%s" % a.branch)

    if a.cmd == "build":
        # 通过 set -- 给脚本传入 start 参数（远程执行只能传脚本文本）
        return run_remote_file(s, inst, "server_build.sh", timeout=300, extra_env="set -- start")

    if a.cmd == "build-status":
        return run_remote_file(s, inst, "server_build.sh", timeout=300)

    if a.cmd == "apply":
        return run_remote_file(s, inst, "server_apply.sh", timeout=900)

    if a.cmd == "verify":
        return run_remote_file(s, inst, "server_verify.sh", timeout=600)

    if a.cmd == "update":
        rc = run_remote_file(s, inst, "server_prepare.sh", timeout=900,
                             extra_env="BRANCH=%s" % a.branch)
        if rc != 0:
            print("准备阶段失败，已中止", file=sys.stderr)
            return rc
        run_remote_file(s, inst, "server_build.sh", timeout=300)
        deadline = time.time() + a.max_wait
        while time.time() < deadline:
            time.sleep(a.wait)
            code, out = s.run_command(inst["InstanceId"],
                                      open(os.path.join(HERE, "server_build.sh")).read() + "\n",
                                      region=inst["_region"], timeout=300)
            if "FINISHED BUILD_EXIT=0" in out:
                print("\n[build] 构建成功")
                break
            if "FINISHED" in out:
                print("\n[build] 构建失败，中止部署（线上仍为旧版本）")
                print(out[-2000:])
                return 1
            print("  [build] 进行中 ... %s" % time.strftime("%H:%M:%S"))
        else:
            print("构建超时", file=sys.stderr)
            return 1
        rc = run_remote_file(s, inst, "server_apply.sh", timeout=900)
        if rc != 0:
            return rc
        return run_remote_file(s, inst, "server_verify.sh", timeout=600)
    return 0


if __name__ == "__main__":
    sys.exit(main())
