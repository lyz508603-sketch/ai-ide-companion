"""AI IDE Companion 底层进程守卫 (Antigravity Watchdog)

特性：
- 写入 Windows 用户登录启动项，运行在用户真实桌面会话中（零黑框、~8MB 内存、~0% CPU）。
- 每 3 秒检测本机是否正在运行 Antigravity.exe：
  * 检测到 Antigravity 启动 -> 自动拉起桌面宠物（受内核单实例锁保护，全电脑永远只出 1 只）。
  * 检测到 Antigravity 关闭/闪退 -> 自动通知桌宠优雅退出，零后台残留。
"""

from __future__ import annotations

import ctypes
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Optional

_ENGINE_DIR = Path(__file__).resolve().parent
if str(_ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(_ENGINE_DIR))

import config as companion_config  # noqa: E402

PORT = int(companion_config.DEFAULTS["port"])
DEFAULT_SKIN = str(companion_config.load_config().get("skin") or "default")
CHECK_INTERVAL_SEC = 3.0


def _acquire_watchdog_mutex() -> Optional[int]:
    if sys.platform != "win32":
        return 1
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.CreateMutexW(None, True, "Local\\AI_IDE_Companion_Watchdog_Mutex")
    if not handle:
        return None
    if kernel32.GetLastError() == 183:
        kernel32.CloseHandle(handle)
        return None
    return int(handle)


def _is_antigravity_running() -> bool:
    """用无窗口 tasklist 检测 Antigravity.exe 是否在运行。"""
    if sys.platform != "win32":
        return True
    try:
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0  # SW_HIDE
        out = subprocess.check_output(
            ["tasklist", "/FI", "IMAGENAME eq Antigravity.exe", "/NH"],
            startupinfo=si,
            creationflags=subprocess.CREATE_NO_WINDOW,
            timeout=3,
        ).decode("mbcs", errors="ignore")
        return "Antigravity.exe" in out
    except Exception:
        return False


def _is_hub_alive(port: int = PORT) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=0.6) as resp:
            return resp.status == 200
    except Exception:
        return False


def _send_unregister(port: int = PORT) -> None:
    try:
        data = json.dumps(
            {"type": "unregister", "source": "antigravity", "pet_id": "antigravity_main"}
        ).encode("utf-8")
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/event",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=1.0):
            pass
    except Exception:
        pass


def _load_default_skin(root: Path) -> str:
    prefs = companion_config.prefs_file()
    if prefs.is_file():
        try:
            s = json.loads(prefs.read_text(encoding="utf-8")).get("default_skin")
            if isinstance(s, str) and s.strip():
                return s.strip()
        except Exception:
            pass
    return DEFAULT_SKIN


def main() -> int:
    mutex = _acquire_watchdog_mutex()
    if mutex is None:
        return 0

    root = Path(__file__).resolve().parent.parent
    bridge_script = root / "adapters" / "antigravity" / "brain_bridge.py"
    pyw = Path(sys.executable)
    if pyw.name.lower() == "python.exe":
        cand = pyw.with_name("pythonw.exe")
        if cand.is_file():
            pyw = cand

    bridge_proc: Optional[subprocess.Popen] = None
    miss_count = 0

    while True:
        ide_up = _is_antigravity_running()
        if ide_up:
            miss_count = 0
            if not _is_hub_alive(PORT):
                if bridge_proc is None or bridge_proc.poll() is not None:
                    skin = _load_default_skin(root)
                    kwargs = {"cwd": str(root)}
                    if sys.platform == "win32":
                        si = subprocess.STARTUPINFO()
                        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                        si.wShowWindow = 5  # SW_SHOW
                        kwargs["startupinfo"] = si
                    try:
                        bridge_proc = subprocess.Popen(
                            [str(pyw), str(bridge_script), "--skin", skin, "--port", str(PORT)],
                            **kwargs,
                        )
                    except Exception:
                        bridge_proc = None
                    # 给引擎一点启动时间，避免重复拉起
                    time.sleep(4.0)
        else:
            miss_count += 1
            # 连续 2 次确认 Antigravity 已退出（防重启瞬间误杀）
            if miss_count >= 2:
                if bridge_proc is not None and bridge_proc.poll() is None:
                    try:
                        bridge_proc.terminate()
                    except Exception:
                        pass
                    bridge_proc = None
                if _is_hub_alive(PORT):
                    _send_unregister(PORT)

        time.sleep(CHECK_INTERVAL_SEC)


if __name__ == "__main__":
    raise SystemExit(main())
