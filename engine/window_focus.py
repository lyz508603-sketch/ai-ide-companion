"""Windows 原生窗口焦点检测与前台唤回工具（仅依赖标准库 ctypes）。"""

from __future__ import annotations

import sys
from typing import Iterable, Optional

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.windll.user32
    _kernel32 = ctypes.windll.kernel32

    SW_RESTORE = 9

    _WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _get_window_title(hwnd: int) -> str:
        length = _user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        _user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value

    def _get_window_pid(hwnd: int) -> int:
        pid = wintypes.DWORD(0)
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return int(pid.value)

    def get_foreground_window_info() -> Optional[dict]:
        """获取当前前台窗口的句柄、标题与屏幕矩形，用于桌宠吸附窗口边缘与页面互动。"""
        try:
            hwnd = _user32.GetForegroundWindow()
            if not hwnd or not _user32.IsWindowVisible(hwnd):
                return None
            title = _get_window_title(hwnd)
            if not title:
                return None
            rect = wintypes.RECT()
            if not _user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                return None
            return {
                "hwnd": int(hwnd),
                "title": title,
                "left": int(rect.left),
                "top": int(rect.top),
                "right": int(rect.right),
                "bottom": int(rect.bottom),
            }
        except Exception:
            return None

    def is_target_window_foreground(
        title_keywords: Iterable[str] = ("Antigravity",),
        pid: Optional[int] = None,
    ) -> bool:
        """判断目标 IDE 窗口当前是否位于前台焦点。"""
        try:
            hwnd = _user32.GetForegroundWindow()
            if not hwnd:
                return False
            if pid and _get_window_pid(hwnd) == pid:
                return True
            title = _get_window_title(hwnd).lower()
            for kw in title_keywords:
                if kw and kw.lower() in title:
                    return True
            return False
        except Exception:
            return False

    def _find_target_hwnd(
        title_keywords: Iterable[str],
        pid: Optional[int] = None,
    ) -> Optional[int]:
        keywords = [k.lower() for k in title_keywords if k]
        matched_pid: list[int] = []
        matched_title: list[int] = []

        def callback(hwnd: int, _lparam: int) -> bool:
            if not _user32.IsWindowVisible(hwnd):
                return True
            title = _get_window_title(hwnd)
            if not title:
                return True
            if pid and _get_window_pid(hwnd) == pid:
                matched_pid.append(hwnd)
                return True
            lower_title = title.lower()
            for kw in keywords:
                if kw in lower_title:
                    matched_title.append(hwnd)
                    break
            return True

        _user32.EnumWindows(_WNDENUMPROC(callback), 0)
        if matched_pid:
            return matched_pid[0]
        if matched_title:
            return matched_title[0]
        return None

    def focus_target_window(
        title_keywords: Iterable[str] = ("Antigravity",),
        pid: Optional[int] = None,
    ) -> bool:
        """将目标 IDE 窗口恢复并唤回前台。"""
        try:
            hwnd = _find_target_hwnd(title_keywords, pid=pid)
            if not hwnd:
                return False

            if _user32.IsIconic(hwnd):
                _user32.ShowWindow(hwnd, SW_RESTORE)

            fg_hwnd = _user32.GetForegroundWindow()
            cur_tid = _kernel32.GetCurrentThreadId()
            fg_tid = _user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0
            target_tid = _user32.GetWindowThreadProcessId(hwnd, None)

            attached_fg = False
            attached_target = False
            try:
                if fg_tid and fg_tid != cur_tid:
                    attached_fg = bool(_user32.AttachThreadInput(cur_tid, fg_tid, True))
                if target_tid and target_tid != cur_tid:
                    attached_target = bool(_user32.AttachThreadInput(cur_tid, target_tid, True))
                _user32.BringWindowToTop(hwnd)
                _user32.SetForegroundWindow(hwnd)
            finally:
                if attached_target:
                    _user32.AttachThreadInput(cur_tid, target_tid, False)
                if attached_fg:
                    _user32.AttachThreadInput(cur_tid, fg_tid, False)
            return True
        except Exception:
            return False
else:
    def get_foreground_window_info() -> Optional[dict]:
        return None

    def is_target_window_foreground(
        title_keywords: Iterable[str] = ("Antigravity",),
        pid: Optional[int] = None,
    ) -> bool:
        return False

    def focus_target_window(
        title_keywords: Iterable[str] = ("Antigravity",),
        pid: Optional[int] = None,
    ) -> bool:
        return False
