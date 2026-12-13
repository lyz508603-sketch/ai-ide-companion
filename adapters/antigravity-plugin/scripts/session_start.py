"""Antigravity 2.0 SessionStart 钩子：打开反重力会话时自动检测并拉起桌面宠物（零阻塞）。"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

PORT = 18765


def is_hub_running(port: int = PORT) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=0.45) as resp:
            return resp.status == 200
    except Exception:
        return False


def find_repo_root() -> Path | None:
    cfg_file = Path(__file__).resolve().parent.parent / "companion_paths.json"
    if cfg_file.is_file():
        try:
            data = json.loads(cfg_file.read_text(encoding="utf-8"))
            p = Path(data.get("repo_root", ""))
            if (p / "adapters" / "antigravity" / "brain_bridge.py").is_file():
                return p
        except Exception:
            pass
    # 兜底：若直接从源码仓库运行
    candidate = Path(__file__).resolve().parent.parent.parent.parent
    if (candidate / "adapters" / "antigravity" / "brain_bridge.py").is_file():
        return candidate
    return None


def find_pythonw() -> str:
    """按「安装记录 → 环境变量 → 仓库自带 → PATH → 常见位置 → 当前解释器」找 Python。"""
    cfg_file = Path(__file__).resolve().parent.parent / "companion_paths.json"
    if cfg_file.is_file():
        try:
            data = json.loads(cfg_file.read_text(encoding="utf-8"))
            py = data.get("pythonw", "")
            if py and Path(py).is_file():
                return py
        except Exception:
            pass
    env_py = os.environ.get("AI_IDE_COMPANION_PYTHON", "")
    if env_py and Path(env_py).is_file():
        return env_py
    repo = find_repo_root()
    candidates: list[str] = []
    if repo is not None:
        candidates.append(str(repo / "runtime" / "python" / "pythonw.exe"))
        candidates.append(str(repo / "runtime" / "python" / "python.exe"))
    for name in ("pythonw", "python"):
        found = shutil.which(name)
        if found:
            candidates.append(found)
    candidates.extend(
        [
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\Python\Python313\pythonw.exe"),
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\Python\Python312\pythonw.exe"),
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\Python\Python311\pythonw.exe"),
            r"C:\ProgramData\Miniconda3\pythonw.exe",
            r"C:\ProgramData\Anaconda3\pythonw.exe",
        ]
    )
    for c in candidates:
        if c and Path(c).is_file():
            return c
    return sys.executable


def main() -> None:
    try:
        if not is_hub_running(PORT):
            repo = find_repo_root()
            if repo is not None:
                bridge = repo / "adapters" / "antigravity" / "brain_bridge.py"
                py = find_pythonw()
                cfg_file = Path(__file__).resolve().parent.parent / "companion_paths.json"
                default_skin = "live2d-mao"
                if cfg_file.is_file():
                    try:
                        default_skin = json.loads(cfg_file.read_text(encoding="utf-8")).get("default_skin", "live2d-mao")
                    except Exception:
                        pass

                kwargs: dict = {
                    "cwd": str(repo),
                    "stdin": subprocess.DEVNULL,
                    "stdout": subprocess.DEVNULL,
                    "stderr": subprocess.DEVNULL,
                }
                if sys.platform == "win32":
                    si = subprocess.STARTUPINFO()
                    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                    si.wShowWindow = 5  # SW_SHOW
                    kwargs["startupinfo"] = si
                    base_flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
                    CREATE_BREAKAWAY_FROM_JOB = 0x01000000
                    try:
                        kwargs["creationflags"] = base_flags | CREATE_BREAKAWAY_FROM_JOB
                        subprocess.Popen(
                            [py, str(bridge), "--skin", default_skin, "--port", str(PORT)],
                            **kwargs,
                        )
                    except OSError:
                        kwargs["creationflags"] = base_flags
                        subprocess.Popen(
                            [py, str(bridge), "--skin", default_skin, "--port", str(PORT)],
                            **kwargs,
                        )
                else:
                    kwargs["start_new_session"] = True
                    subprocess.Popen(
                        [py, str(bridge), "--skin", default_skin, "--port", str(PORT)],
                        **kwargs,
                    )
    except Exception:
        pass
    # Antigravity SessionStart 钩子必须快速输出合法 JSON
    sys.stdout.write("{}")


if __name__ == "__main__":
    main()
