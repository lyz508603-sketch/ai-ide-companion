"""AI IDE Companion 透明底层引擎入口（PyQt6 + 本地 HTTP/WS Hub）。"""

from __future__ import annotations

import argparse
import ctypes
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, Optional

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtGui import QSurfaceFormat
from PyQt6.QtWidgets import QApplication

import config as companion_config

from hub_server import HubServer
from pet_window import PetWindow
from slot_loader import SlotLoader
from window_focus import focus_target_window, is_target_window_foreground

IMPORTANT_STATUSES = {"waiting_confirm", "quota_low", "error", "done"}


class _SignalBridge(QObject):
    incoming_message = pyqtSignal(dict)
    shutdown_requested = pyqtSignal(str)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="AI IDE Companion 桌宠引擎")
    cfg = companion_config.load_config()
    parser.add_argument("--host", default=cfg["host"], help="Hub 监听地址")
    parser.add_argument("--port", type=int, default=int(cfg["port"]), help="Hub 监听端口")
    parser.add_argument("--skin", default=None, help="初始皮肤 ID（留空则读取用户偏好或默认皮肤）")
    parser.add_argument(
        "--standalone",
        action="store_true",
        help="独立调试模式（禁用无心跳自动退出）",
    )
    parser.add_argument(
        "--heartbeat-timeout",
        type=float,
        default=15.0,
        help="适配器心跳超时秒数（默认 15s）",
    )
    return parser.parse_args()


def _acquire_single_instance_mutex(name: str) -> Optional[int]:
    """Windows 内核级单实例互斥锁：保证全电脑永远只允许存在 1 个桌宠进程。"""
    if sys.platform != "win32":
        return 1
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.CreateMutexW(None, True, name)
    if not handle:
        return None
    # ERROR_ALREADY_EXISTS == 183
    if kernel32.GetLastError() == 183:
        kernel32.CloseHandle(handle)
        return None
    return int(handle)


def _release_single_instance_mutex(handle: Optional[int]) -> None:
    if sys.platform == "win32" and handle:
        try:
            ctypes.windll.kernel32.ReleaseMutex(handle)
            ctypes.windll.kernel32.CloseHandle(handle)
        except Exception:
            pass


def main() -> int:
    args = parse_args()
    mutex_handle = _acquire_single_instance_mutex(f"Local\\AI_IDE_Companion_Pet_Engine_{args.port}")
    if mutex_handle is None:
        return 0

    slots_root = companion_config.skins_dir()

    fmt = QSurfaceFormat()
    fmt.setAlphaBufferSize(8)
    fmt.setSamples(4)
    QSurfaceFormat.setDefaultFormat(fmt)

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(True)

    locked_skin = companion_config.get_locked_skin()
    slot_loader = SlotLoader(
        slots_root,
        extra_roots=[companion_config.user_skins_dir()],
        locked_skin=locked_skin,
    )
    initial_skin = companion_config.load_preferred_skin(
        cli_skin=args.skin,
        available=slot_loader.list_skins(),
    )
    pet = PetWindow(slot_loader=slot_loader, skin_id=initial_skin, locked_skin=locked_skin)
    bridge = _SignalBridge()

    def handle_incoming(payload: Dict[str, Any]) -> None:
        msg_type = str(payload.get("type") or "pet_state")
        if msg_type == "reload":
            hub.stop()
            pet.bubble.hide()
            pet.close()
            _release_single_instance_mutex(mutex_handle)
            os.execv(sys.executable, [sys.executable] + sys.argv)
            return
        if msg_type == "meme":
            meme_id = str(payload.get("meme_id") or payload.get("meme") or "hiss")
            pet.play_meme_action(meme_id)
            return
        if msg_type == "announce_quota":
            pet._announce_quota_now()
            return
        if msg_type == "show_steps":
            pet._show_steps_checklist_bubble()
            return
        if msg_type == "set_skin":
            target_skin = str(payload.get("skin") or payload.get("skin_id") or "").strip()
            if target_skin:
                pet.set_skin(target_skin, announce=bool(payload.get("notify", True)))
            return
        if msg_type in ("heartbeat", "register", "unregister", "ack"):
            # 注册时可附带窗口定位信息
            hint = payload.get("window_hint")
            if isinstance(hint, dict):
                pet._window_hint = hint
            return

        status = str(payload.get("status") or pet._status)
        message = payload.get("message")
        title = payload.get("title")
        phase_label = payload.get("phase_label")
        sticker = payload.get("sticker")
        quota_percent = payload.get("quota_percent")
        quota_reset_in = payload.get("quota_reset_in")
        quota_groups = payload.get("quota_groups") if isinstance(payload.get("quota_groups"), list) else None
        token_usage = payload.get("token_usage") if isinstance(payload.get("token_usage"), dict) else None
        task_progress = payload.get("task_progress") if isinstance(payload.get("task_progress"), dict) else None
        conv_id = str(payload.get("conv_id")) if payload.get("conv_id") else None
        window_hint = payload.get("window_hint") if isinstance(payload.get("window_hint"), dict) else None
        notify = bool(payload.get("notify", False))

        # 只要是 bubble / 明确 notify / 重要节点，都由桌宠头顶星空对话框接管播报；
        # 当目标反重力窗口在后台时自动升级为星金色强提醒，点气泡一键唤回前台。
        hint_for_check = window_hint or pet._window_hint
        keywords = hint_for_check.get("title_keywords") or ["Antigravity"]
        target_pid = hint_for_check.get("pid")
        in_foreground = is_target_window_foreground(title_keywords=keywords, pid=target_pid)

        is_important = notify or (status in IMPORTANT_STATUSES)
        if msg_type == "bubble" or (notify and (message or title)):
            show_bubble = True
            urgent = (status in IMPORTANT_STATUSES) or (not in_foreground and is_important)
        elif not in_foreground and is_important:
            show_bubble = True
            urgent = True
        elif in_foreground and message and status in ("quota_low", "error"):
            show_bubble = True
            urgent = False
        else:
            show_bubble = False
            urgent = False

        pet.apply_state(
            status=status,
            message=message,
            sticker_id=sticker,
            quota_percent=quota_percent,
            quota_reset_in=quota_reset_in,
            window_hint=window_hint,
            show_bubble=show_bubble,
            urgent=urgent,
            title=title,
            task_progress=task_progress,
            phase_label=phase_label,
            token_usage=token_usage,
            quota_groups=quota_groups,
            conv_id=conv_id,
        )

    hub = HubServer(
        host=args.host,
        port=args.port,
        heartbeat_timeout=args.heartbeat_timeout,
        auto_exit=not args.standalone,
        on_message=lambda msg: bridge.incoming_message.emit(msg),
        on_all_disconnected=lambda reason: bridge.shutdown_requested.emit(reason),
        state_provider=pet.get_snapshot,
    )

    def handle_bubble_click(event_payload: Dict[str, Any]) -> None:
        hint = event_payload.get("window_hint") or {}
        keywords = hint.get("title_keywords") or ["Antigravity"]
        pid = hint.get("pid")
        focus_target_window(title_keywords=keywords, pid=pid)
        hub.broadcast_sync(event_payload)

    def handle_shutdown(reason: str) -> None:
        print(f"[AI-IDE-Companion] {reason}", flush=True)
        hub.stop()
        pet.bubble.hide()
        pet.close()
        app.quit()

    bridge.incoming_message.connect(handle_incoming)
    bridge.shutdown_requested.connect(handle_shutdown)
    pet.bubble_clicked.connect(handle_bubble_click)
    pet.quit_requested.connect(lambda: handle_shutdown("用户手动退出"))

    hub.start()
    pet.show()
    pet.ensure_topmost()
    pet.raise_()

    if args.standalone:
        pet.show_bubble(
            "独立调试模式已启动！右键我可以切换 5 种状态或换皮~",
            sticker=pet.skin.get_sticker("sparkle"),
            urgent=False,
        )

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
