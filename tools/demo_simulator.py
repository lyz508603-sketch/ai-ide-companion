"""一键模拟调试脚本：模拟反重力适配器接入桌宠 Hub，按顺序演示全链路状态与心跳自动退出。

用法：
    python tools/demo_simulator.py
    python tools/demo_simulator.py --skin zipzippipe-gemini
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path


def post_event(port: int, payload: dict) -> bool:
    url = f"http://127.0.0.1:{port}/event"
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


def check_health(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1.0) as resp:
            return resp.status == 200
    except Exception:
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="反重力桌宠一键模拟调试器")
    parser.add_argument("--port", type=int, default=18765)
    parser.add_argument("--skin", default="default", help="皮肤 ID（default 或 zipzippipe-gemini）")
    parser.add_argument("--heartbeat-timeout", type=float, default=8.0, help="演示自动退出的超时秒数")
    args = parser.parse_args()

    root = Path(__file__).resolve().parent.parent
    engine_script = root / "engine" / "main.py"

    if not check_health(args.port):
        print(f"[Simulator] 正在拉起桌宠引擎 (skin={args.skin}, port={args.port})...")
        subprocess.Popen(
            [
                sys.executable,
                str(engine_script),
                "--port",
                str(args.port),
                "--skin",
                args.skin,
                "--heartbeat-timeout",
                str(args.heartbeat_timeout),
            ],
            cwd=str(root),
        )
        for _ in range(20):
            time.sleep(0.4)
            if check_health(args.port):
                break
        else:
            print("[Simulator] 启动失败：请确认已安装 PyQt6 (pip install -r requirements.txt)")
            return 1

    base = {
        "source": "antigravity",
        "pet_id": "antigravity_main",
        "window_hint": {"pid": None, "title_keywords": ["Antigravity"]},
    }

    steps = [
        (
            "1/6 注册并待机",
            {
                **base,
                "type": "register",
                "status": "idle",
                "quota_percent": 76,
                "quota_reset_in": "02:15:00",
                "message": "反重力已连接！可以拖我或者戳一戳我~",
                "sticker": "sparkle",
                "notify": True,
            },
            3.5,
        ),
        (
            "2/6 后台干活中",
            {
                **base,
                "type": "bubble",
                "status": "working",
                "quota_percent": 68,
                "quota_reset_in": "02:12:00",
                "message": "反重力正在后台写代码，你可以先干别的~",
                "sticker": "working",
                "notify": True,
            },
            3.5,
        ),
        (
            "3/6 计划写完等你确认",
            {
                **base,
                "type": "bubble",
                "status": "waiting_confirm",
                "quota_percent": 62,
                "quota_reset_in": "02:09:00",
                "message": "计划写好啦！点击这个气泡可直接把反重力唤回前台~",
                "sticker": "plan",
                "notify": True,
            },
            4.5,
        ),
        (
            "4/6 额度告急",
            {
                **base,
                "type": "bubble",
                "status": "quota_low",
                "quota_percent": 15,
                "quota_reset_in": "01:40:00",
                "message": "额度告急！只剩 15%（预计 01:40:00 后刷新）",
                "sticker": "panic",
                "notify": True,
            },
            4.0,
        ),
        (
            "5/6 任务完成",
            {
                **base,
                "type": "bubble",
                "status": "done",
                "quota_percent": 14,
                "quota_reset_in": "01:38:00",
                "message": "任务全部完成啦，快来验收吧！",
                "sticker": "done",
                "notify": True,
            },
            3.5,
        ),
        (
            "6/6 模拟反重力关闭（即将演示心跳超时自动退出）",
            {
                **base,
                "type": "bubble",
                "status": "idle",
                "quota_percent": 14,
                "message": f"模拟反重力已关闭，{int(args.heartbeat_timeout)} 秒无心跳后我将自动退出~",
                "sticker": "sparkle",
                "notify": True,
            },
            1.0,
        ),
    ]

    for title, payload, wait_sec in steps:
        print(f"[Simulator] {title}")
        post_event(args.port, payload)
        time.sleep(wait_sec)

    print("[Simulator] 停止发送心跳，等待桌宠自动防残留退出...")
    return 0


if __name__ == "__main__":
    sys.exit(main())
