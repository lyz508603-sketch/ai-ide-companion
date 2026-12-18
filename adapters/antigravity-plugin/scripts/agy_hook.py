"""Antigravity 2.0 统一生命周期钩子处理器（毫秒级联动 + 零阻塞自动拉起）。

接入事件：
- SessionStart  ：会话开启时自动拉起专属猫娘桌宠并同步会话上下文
- PreInvocation ：收到用户指令/模型开始思考时即时切到思考态（桌宠未启动则无阻塞补拉）
- PreToolUse    ：工具调用前即时更新脚底状态标签（如 读代码中/改代码中/跑命令中）；ask_question 弹气泡提醒
- PostToolUse   ：仅在工具报错时同步报错态（正常完成零额外开销）
- Stop          ：回合结束时毫秒级落到完成/异常/中断态

严格遵循 Antigravity Hooks 契约：
- 同步执行路径必须在极短时间内返回，绝不阻塞 agent loop；
- stdout 永远输出严格合法的 protojson（{}）。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional

PORT = 18765
DEFAULT_SKIN = "zipzippipe-gemini"
LOCKED_SKIN = DEFAULT_SKIN
HTTP_TIMEOUT_SEC = 0.25

# 工具名 → 桌宠脚底状态药丸短标签（<=5字）
TOOL_PHASE_LABELS: Dict[str, str] = {
    "read_file": "读代码中",
    "mcp_agy-fast_fast_read_slices": "读代码中",
    "mcp_agy-fast_fast_quick_outline": "看结构中",
    "edit_file": "改代码中",
    "write_file": "写文件中",
    "mcp_agy-fast_fast_apply_edits": "改代码中",
    "run_command": "跑命令中",
    "mcp_agy-fast_fast_run_checks": "跑测试中",
    "mcp_agy-fast_fast_batch_search": "搜代码中",
    "search_web": "查资料中",
    "search_marketplace": "逛插件中",
    "invoke_subagent": "派发任务",
    "manage_subagents": "管分身中",
    "send_message": "发消息中",
    "swarm": "协同群聊",
    "run_workflow": "跑工作流",
    "schedule": "设闹钟中",
    "manage_task": "看任务中",
    "call_mcp_tool": "调扩展中",
    "list_resources": "查资源中",
    "read_resource": "读资源中",
    "ask_question": "等你回答",
    "ask_custom_permission": "等你授权",
}


def resolve_tool_label(tool_name: str) -> str:
    """根据工具名返回不超过 5 字的状态药丸短标签，支持 MCP/上下文工具前缀智能识别。"""
    if not tool_name:
        return "执行中"
    if tool_name in TOOL_PHASE_LABELS:
        return TOOL_PHASE_LABELS[tool_name]
    lower = tool_name.lower()
    if lower.startswith("ctx_") or "_ctx_" in lower:
        return "查上下文"
    if "gemini_search_docs" in lower or "gemini_get_doc" in lower or "docs" in lower:
        return "查文档中"
    if "browser" in lower or "devtools" in lower:
        return "控浏览器"
    if "powerpoint" in lower or "slide" in lower:
        return "做PPT中"
    if "netlify" in lower or "deploy" in lower:
        return "操作部署"
    if lower.startswith("mcp_"):
        return "调扩展中"
    return "执行中"

# 由 brain_bridge 负责推详细清单的工具，Hook 侧跳过避免重复打扰
SILENT_TOOLS = {"update_steps", "update_focus"}


def _plugin_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _user_data_dir() -> Path:
    override = os.environ.get("AI_IDE_COMPANION_USER_DIR")
    if override:
        return Path(override).expanduser()
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / "ai-ide-companion"
    xdg = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(xdg) / "ai-ide-companion"


def find_repo_root() -> Optional[Path]:
    cfg_file = _plugin_root() / "companion_paths.json"
    if cfg_file.is_file():
        try:
            data = json.loads(cfg_file.read_text(encoding="utf-8"))
            p = Path(data.get("repo_root", ""))
            if (p / "adapters" / "antigravity" / "brain_bridge.py").is_file():
                return p
        except Exception:
            pass
    candidate = _plugin_root().parent.parent
    if (candidate / "adapters" / "antigravity" / "brain_bridge.py").is_file():
        return candidate
    return None


def find_pythonw() -> str:
    cfg_file = _plugin_root() / "companion_paths.json"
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


def post_event(payload: Dict[str, Any], port: int = PORT) -> bool:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/event",
        data=data,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_SEC) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


def _configured_locked_skin() -> Optional[str]:
    cfg_file = _plugin_root() / "companion_paths.json"
    if cfg_file.is_file():
        try:
            data = json.loads(cfg_file.read_text(encoding="utf-8"))
            val = str(data.get("locked_skin") or "").strip()
            return val or None
        except Exception:
            pass
    return None


def spawn_bridge_detached(port: int = PORT) -> bool:
    """零阻塞在独立进程组拉起 brain_bridge（内置 Mutex，多触发不重复）。"""
    repo = find_repo_root()
    if repo is None:
        return False
    bridge = repo / "adapters" / "antigravity" / "brain_bridge.py"
    if not bridge.is_file():
        return False
    py = find_pythonw()
    cmd = [py, str(bridge), "--port", str(port)]
    locked = _configured_locked_skin()
    if locked:
        cmd.extend(["--skin", locked])
    kwargs: Dict[str, Any] = {
        "cwd": str(repo),
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    try:
        if sys.platform == "win32":
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = 5  # SW_SHOW
            kwargs["startupinfo"] = si
            base_flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
            CREATE_BREAKAWAY_FROM_JOB = 0x01000000
            try:
                kwargs["creationflags"] = base_flags | CREATE_BREAKAWAY_FROM_JOB
                subprocess.Popen(cmd, **kwargs)
            except OSError:
                kwargs["creationflags"] = base_flags
                subprocess.Popen(cmd, **kwargs)
        else:
            kwargs["start_new_session"] = True
            subprocess.Popen(cmd, **kwargs)
        return True
    except Exception:
        return False


def persist_active_session(hook_input: Dict[str, Any]) -> None:
    """把当前 Antigravity 会话坐标原子写入用户目录，让 brain_bridge 精准锁定本对话。"""
    conv_id = str(hook_input.get("conversationId") or "").strip()
    transcript_path = str(hook_input.get("transcriptPath") or "").strip()
    if not conv_id and not transcript_path:
        return
    record = {
        "conversation_id": conv_id,
        "transcript_path": transcript_path,
        "model_name": str(hook_input.get("modelName") or ""),
        "updated_at": time.time(),
    }
    try:
        target = _user_data_dir() / "active_session.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, target)
    except OSError:
        pass


def _short_text(raw: Any, limit: int = 80) -> str:
    txt = " ".join(str(raw or "").split())
    if len(txt) <= limit:
        return txt
    return txt[: max(1, limit - 1)] + "…"


def _extract_question_text(tool_args: Any) -> str:
    if isinstance(tool_args, str):
        try:
            tool_args = json.loads(tool_args)
        except Exception:
            return _short_text(tool_args, 90)
    if not isinstance(tool_args, dict):
        return "我在反重力里问了你一个问题，点我回去看看~"
    questions = tool_args.get("questions")
    if isinstance(questions, str):
        try:
            questions = json.loads(questions)
        except Exception:
            questions = None
    if isinstance(questions, list) and questions:
        first = questions[0]
        if isinstance(first, dict) and first.get("question"):
            return _short_text(first["question"], 96)
        if isinstance(first, str):
            return _short_text(first, 96)
    return "我在反重力里问了你一个问题，点我回去看看~"


def build_event_payload(hook_input: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """把 Antigravity Hook stdin JSON 翻译为桌宠 Hub 标准事件（无须推送时返回 None）。"""
    event_name = str(hook_input.get("hookEventName") or "SessionStart")
    conv_id = str(hook_input.get("conversationId") or "").strip() or None
    base: Dict[str, Any] = {
        "source": "antigravity",
        "pet_id": "antigravity_main",
        "conv_id": conv_id,
        "window_hint": {"pid": None, "title_keywords": ["Antigravity"]},
        "timestamp": time.time(),
    }

    if event_name == "SessionStart":
        base.update(
            {
                "type": "register",
                "status": "idle",
                "phase_label": "已连接",
                "notify": False,
            }
        )
        return base

    if event_name == "PreInvocation":
        inv_num = int(hook_input.get("invocationNum") or 0)
        if inv_num == 0:
            user_msg = _short_text(hook_input.get("lastUserInput"), 60)
            base.update(
                {
                    "type": "pet_state",
                    "status": "thinking",
                    "phase_label": "思考中",
                    "title": "收到指令",
                    "message": user_msg or "正在思考你的请求...",
                    "sticker": "thinking",
                    "notify": False,
                }
            )
        else:
            base.update(
                {
                    "type": "pet_state",
                    "status": "thinking",
                    "phase_label": "分析中",
                    "notify": False,
                }
            )
        return base

    if event_name == "PreToolUse":
        tool_call = hook_input.get("toolCall") if isinstance(hook_input.get("toolCall"), dict) else {}
        tool_name = str(tool_call.get("name") or "").strip()
        if tool_name in SILENT_TOOLS:
            return None
        if tool_name == "ask_question":
            base.update(
                {
                    "type": "bubble",
                    "status": "waiting_confirm",
                    "phase_label": "等你回答",
                    "title": "反重力在问你问题",
                    "message": _extract_question_text(tool_call.get("args")),
                    "sticker": "plan",
                    "notify": True,
                }
            )
            return base
        label = resolve_tool_label(tool_name)
        base.update(
            {
                "type": "pet_state",
                "status": "working",
                "phase_label": label,
                "notify": False,
            }
        )
        return base

    if event_name == "PostToolUse":
        err = str(hook_input.get("error") or "").strip()
        if not err:
            return None
        base.update(
            {
                "type": "pet_state",
                "status": "error",
                "phase_label": "工具报错",
                "title": "工具执行出错",
                "message": _short_text(err, 90),
                "sticker": "error",
                "notify": False,
            }
        )
        return base

    if event_name == "Stop":
        reason = str(hook_input.get("terminationReason") or "NO_TOOL_CALL").upper()
        err = str(hook_input.get("error") or "").strip()
        if reason == "NO_TOOL_CALL":
            base.update(
                {
                    "type": "pet_state",
                    "status": "done",
                    "phase_label": "已完成",
                    "sticker": "done",
                    "notify": False,
                }
            )
            return base
        if reason == "USER_CANCELED":
            base.update(
                {
                    "type": "pet_state",
                    "status": "idle",
                    "phase_label": "已中断",
                    "notify": False,
                }
            )
            return base
        base.update(
            {
                "type": "bubble",
                "status": "error",
                "phase_label": "出错了",
                "title": f"反重力执行异常 · {reason}",
                "message": _short_text(err, 96) or "点我切回反重力看一眼发生了什么~",
                "sticker": "error",
                "notify": True,
            }
        )
        return base

    return None


def _read_stdin_json() -> Dict[str, Any]:
    try:
        if sys.stdin is None or sys.stdin.isatty():
            return {}
        raw = sys.stdin.read()
        if not raw or not raw.strip():
            return {}
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def process_hook(hook_input: Dict[str, Any], port: int = PORT) -> None:
    persist_active_session(hook_input)
    event_name = str(hook_input.get("hookEventName") or "SessionStart")
    payload = build_event_payload(hook_input)
    delivered = post_event(payload, port=port) if payload is not None else True

    # Hub 未运行时，仅在 SessionStart 或每轮首次 PreInvocation 无阻塞拉起，避免工具循环里反复尝试
    if not delivered and (
        event_name == "SessionStart"
        or (event_name == "PreInvocation" and int(hook_input.get("invocationNum") or 0) == 0)
    ):
        spawn_bridge_detached(port=port)


def main() -> None:
    try:
        hook_input = _read_stdin_json()
        process_hook(hook_input, port=PORT)
    except Exception:
        pass
    # Antigravity Hooks 契约：stdout 必须输出严格合法的 protojson
    sys.stdout.write("{}")


if __name__ == "__main__":
    main()
