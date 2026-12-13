"""透明置顶桌宠主窗口：支持插槽皮肤渲染、拖拽、戳一戳、呼吸微动效与右键调试菜单。"""

from __future__ import annotations

import ctypes
import json
import math
import random
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from PyQt6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QAction,
    QColor,
    QCursor,
    QFont,
    QLinearGradient,
    QMovie,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRegion,
)
from PyQt6.QtOpenGLWidgets import QOpenGLWidget
from PyQt6.QtWidgets import QMenu

from bubble_widget import BubbleWidget
from live2d_canvas import (
    Live2DRenderer,
    MEME_ACTIONS,
    clear_transparent_gl,
    is_live2d_available,
)
from rigged_pet import RiggedPetRenderer
from slot_loader import PetSkin, SlotLoader, StateVisual
from window_focus import get_foreground_window_info


class PetWindow(QOpenGLWidget):
    """单只桌面宠物窗口（支持通过 pet_id 扩展多宠同屏）。"""

    bubble_clicked = pyqtSignal(dict)
    state_changed = pyqtSignal(dict)
    quit_requested = pyqtSignal()

    def __init__(
        self,
        slot_loader: SlotLoader,
        skin_id: str = "default",
        pet_id: str = "antigravity_main",
        source: str = "antigravity",
    ):
        super().__init__()
        self.slot_loader = slot_loader
        self.pet_id = pet_id
        self.source = source
        self.skin: PetSkin = self.slot_loader.load_skin(skin_id)

        self._status = "idle"
        self._prev_status = "idle"
        self._phase_label: Optional[str] = None
        self._quota_percent: Optional[float] = None
        self._quota_reset_in: Optional[str] = None
        self._quota_groups: Optional[List[Dict[str, Any]]] = None
        self._token_usage: Optional[Dict[str, Any]] = None
        self._task_progress: Optional[Dict[str, Any]] = None
        self._active_conv_id: Optional[str] = None
        self._recent_messages: List[Dict[str, str]] = []
        self._window_hint: Dict[str, Any] = {"pid": None, "title_keywords": ["Antigravity"]}
        self._always_on_top = True
        self._user_scale = 1.0

        self._dragging = False
        self._drag_start_global = QPoint()
        self._last_drag_global = QPoint()
        self._win_start_pos = QPoint()
        self._moved_distance = 0
        self._hovered = False

        # 60fps 弹性物理与粒子状态
        self._anim_time = 0.0
        self._tilt_angle = 0.0
        self._tilt_vel = 0.0
        self._squash = 0.0        # >0 拉伸，<0 压扁
        self._squash_vel = 0.0
        self._hover_scale = 1.0
        self._particles: List[Dict[str, float]] = []

        # 默认稳稳站立陪伴（不自己突然左右转身乱跑；右键菜单随时可开启自主散步）
        self._allow_wander = False
        self._allow_page_interact = True
        self._facing_left = False
        self._walking = False
        self._walk_target_x: Optional[int] = None
        self._last_active_ts = time.time()
        self._next_wander_ts = time.time() + random.uniform(16.0, 26.0)
        self._zzz_particles: List[Dict[str, float]] = []
        self._last_fg_category: Optional[str] = None
        self._last_page_comment_ts = 0.0
        self._last_fg_poll_ts = 0.0
        self._next_auto_sticker_ts = time.time() + random.uniform(50.0, 95.0)
        self._poke_combo = 0
        self._last_poke_ts = 0.0
        self._late_night_reminded = False
        # 躲猫猫彩蛋状态（遇到遮挡/靠边时半藏到屏幕边缘，只探出半个小脑袋偷看）
        self._peek_mode = False
        self._peek_home_x: Optional[int] = None
        self._peek_side: str = "right"
        self._last_peek_auto_ts = 0.0
        # 待机表情包轮播动作（把 20 个动态表情包里最可爱的直接拿来当待机本体动作，静默不打扰）
        self._allow_idle_sticker_actions = True
        self._idle_sticker_movie: Optional[QMovie] = None
        self._idle_sticker_until: float = 0.0
        self._next_idle_sticker_ts: float = time.time() + random.uniform(16.0, 28.0)

        self._current_pixmap: Optional[QPixmap] = None
        self._current_movie: Optional[QMovie] = None
        self._live2d = Live2DRenderer()
        self._rigged = RiggedPetRenderer()
        self._live2d_tick_div = 0

        # 快捷点击分流：单击1次=任务进度、双击2次=额度卡片、三连戳=分部位彩蛋表情包
        self._click_count = 0
        self._last_click_pos = QPoint()
        self._click_timer = QTimer(self)
        self._click_timer.setSingleShot(True)
        self._click_timer.timeout.connect(self._flush_click_action)

        self._poke_reset_timer = QTimer(self)
        self._poke_reset_timer.setSingleShot(True)
        self._poke_reset_timer.timeout.connect(self._restore_after_poke)

        self._anim_timer = QTimer(self)
        self._anim_timer.timeout.connect(self._tick_animation)
        self._anim_timer.start(16)  # ~60fps 丝滑动画

        self._setup_window_flags()
        # 紧凑画布边距（不调用 setMask，避免 Windows 下透明 QOpenGLWidget 被系统裁切）
        self._canvas_pad = 10
        self.resize(self.skin.width + self._canvas_pad * 2, self.skin.height + 24 + self._canvas_pad)
        self._move_to_bottom_right()

        self.bubble = BubbleWidget()
        self.bubble.clicked.connect(self._on_bubble_clicked)

        self._sync_live2d_canvas()
        self._load_state_media()

    def _setup_window_flags(self) -> None:
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
        if self._always_on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setCursor(QCursor(Qt.CursorShape.OpenHandCursor))

    def ensure_topmost(self) -> None:
        """在 Windows 下强制显示并应用 HWND_TOPMOST，避免被 SW_HIDE 继承或全屏窗口遮挡。"""
        if sys.platform == "win32":
            try:
                hwnd = int(self.winId())
                ctypes.windll.user32.ShowWindow(hwnd, 5)  # SW_SHOW
                if self._always_on_top:
                    # HWND_TOPMOST = -1, SWP_NOSIZE|SWP_NOMOVE|SWP_NOACTIVATE|SWP_SHOWWINDOW
                    ctypes.windll.user32.SetWindowPos(
                        hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0040
                    )
            except Exception:
                pass

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.ensure_topmost()

    def _move_to_bottom_right(self) -> None:
        screen = self.screen()
        if screen:
            geo = screen.availableGeometry()
            x = geo.right() - self.width() - 80
            y = geo.bottom() - self.height() - 90
            self.move(x, y)

    def _spawn_particles(self, count: int = 5, golden: bool = False) -> None:
        cx = self.width() / 2.0
        cy = self._canvas_pad + self.skin.height * 0.42
        for _ in range(count):
            angle = random.uniform(-math.pi, 0.2)
            speed = random.uniform(0.9, 2.4)
            self._particles.append(
                {
                    "x": cx + random.uniform(-34, 34),
                    "y": cy + random.uniform(-28, 16),
                    "vx": math.cos(angle) * speed * 0.7,
                    "vy": -abs(math.sin(angle) * speed) - 0.6,
                    "size": random.uniform(3.2, 6.2),
                    "life": 1.0,
                    "golden": 1.0 if golden else 0.0,
                }
            )

    def _tick_animation(self) -> None:
        dt = 0.016
        self._anim_time += dt

        # 若当前是 Live2D 骨骼皮肤，按 30fps 更新鼠标全局视线追随
        if self.skin.is_live2d and self._live2d.is_loaded:
            self._live2d_tick_div = (self._live2d_tick_div + 1) % 2
            if self._live2d_tick_div == 0:
                lp = self.mapFromGlobal(QCursor.pos())
                self._live2d.update_look(lp.x(), lp.y())
        elif self._rigged.is_loaded:
            gp = QCursor.pos()
            cx = self.x() + self.width() / 2.0
            cy = self.y() + self._canvas_pad + (self.skin.height * self._user_scale) * 0.38
            look_x = max(-1.0, min(1.0, (gp.x() - cx) / 360.0))
            look_y = max(-1.0, min(1.0, (gp.y() - cy) / 280.0))
            if self._facing_left:
                look_x = -look_x
            self._rigged.tick(dt, look_x, look_y, speaking=self.bubble.isVisible())

        # 弹簧阻尼：回正倾斜角与果冻形变
        stiffness = 140.0
        damping = 11.5
        self._tilt_vel += (-stiffness * self._tilt_angle - damping * self._tilt_vel) * dt
        self._tilt_angle += self._tilt_vel * dt

        self._squash_vel += (-180.0 * self._squash - 10.5 * self._squash_vel) * dt
        self._squash += self._squash_vel * dt

        # 鼠标悬停平滑放大
        target_hover = 1.055 if (self._hovered and not self._dragging) else 1.0
        self._hover_scale += (target_hover - self._hover_scale) * 0.16

        # 按状态偶尔飘起星光粒子
        if self._status in ("working", "waiting_confirm", "done") and random.random() < 0.055:
            self._spawn_particles(1, golden=(self._status in ("waiting_confirm", "done")))

        # 大肥鱼同款：待机偶尔沿屏幕下沿散步 + 久坐打瞌睡冒 Zzz
        now = time.time()
        if self._status == "idle" and (not self._dragging) and (not self._hovered):
            idle_sec = now - self._last_active_ts
            # 1. 正在散步：平滑移动并在到达后停下
            if self._walking and self._walk_target_x is not None:
                dx = self._walk_target_x - self.x()
                if abs(dx) <= 2:
                    self._walking = False
                    self._walk_target_x = None
                    self._next_wander_ts = now + random.uniform(18.0, 32.0)
                else:
                    step = 1 if dx > 0 else -1
                    self._facing_left = dx < 0
                    self.move(self.x() + step, self.y())
                    if self.bubble.isVisible():
                        self.bubble.reposition(QPoint(self.x() + self.width() // 2, self.y() + self._canvas_pad))
            # 2. 闲置超过 60s 自动切入抱尾巴熟睡动作 (sleep.gif) 并冒出 Zzz
            elif idle_sec >= 60.0:
                if self._status != "sleep" and "sleep" in self.skin.states:
                    self._status = "sleep"
                    self._load_state_media()
                if random.random() < 0.015:
                    self._zzz_particles.append(
                        {
                            "x": self.width() * 0.62,
                            "y": self._canvas_pad + 18.0,
                            "vy": -0.45,
                            "vx": 0.22,
                            "life": 1.0,
                        }
                    )
            # 2.5 待机自动轮播可爱动态表情包作为本体小动作（喝奶茶/摸鱼/略略略/盯/比心/充电）
            if self._idle_sticker_movie is not None and now >= self._idle_sticker_until:
                self._stop_idle_sticker_action()
            elif (
                self._allow_idle_sticker_actions
                and self._idle_sticker_movie is None
                and (not self._walking)
                and (not self.skin.is_live2d)
                and idle_sec < 55.0
                and now >= self._next_idle_sticker_ts
            ):
                self._start_idle_sticker_action()
            # 3. 定时触发一次短距离散步
            elif self._allow_wander and now >= self._next_wander_ts:
                screen = self.screen()
                if screen:
                    geo = screen.availableGeometry()
                    delta_x = random.choice([-1, 1]) * random.randint(70, 190)
                    target = max(geo.left() + 24, min(geo.right() - self.width() - 24, self.x() + delta_x))
                    if abs(target - self.x()) > 30:
                        self._walk_target_x = target
                        self._walking = True
                    else:
                        self._next_wander_ts = now + 15.0
        else:
            self._walking = False
            self._walk_target_x = None
            if self._idle_sticker_movie is not None:
                self._stop_idle_sticker_action()

        # 更新粒子与 Zzz
        alive: List[Dict[str, float]] = []
        for p in self._particles:
            p["x"] += p["vx"]
            p["y"] += p["vy"]
            p["vy"] -= 0.015
            p["life"] -= 0.024
            if p["life"] > 0:
                alive.append(p)
        self._particles = alive

        alive_z: List[Dict[str, float]] = []
        for z in self._zzz_particles:
            z["x"] += z["vx"]
            z["y"] += z["vy"]
            z["life"] -= 0.012
            if z["life"] > 0:
                alive_z.append(z)
        self._zzz_particles = alive_z

        # 感知当前前台桌面页面（每 3 秒检查一次，3 分钟冷却防打扰）
        if self._allow_page_interact and (now - self._last_fg_poll_ts) >= 3.0:
            self._last_fg_poll_ts = now
            self._check_foreground_page_interaction(now)
            # 深夜关怀（00:00 ~ 05:00 提醒一次）
            hour = time.localtime(now).tm_hour
            if (not self._late_night_reminded) and (0 <= hour < 5) and (not self.bubble.isVisible()):
                self._late_night_reminded = True
                self.show_bubble(
                    "都这么晚还在肝代码呀…注意护眼，早点休息喵~",
                    sticker=self.skin.get_sticker("goodnight"),
                    urgent=False,
                    title="深夜星光提醒",
                )

        # 待机时偶尔自己冒一个动态表情包跟你贴贴互动（不吵人）
        if (
            self._status == "idle"
            and (not self._dragging)
            and (not self.bubble.isVisible())
            and now >= self._next_auto_sticker_ts
        ):
            self._next_auto_sticker_ts = now + random.uniform(110.0, 200.0)
            self._send_random_sticker_bubble()

        self.update()

    def _format_steps_checklist(self, steps: List[Dict[str, Any]]) -> str:
        lines: List[str] = []
        icon_map = {
            "done": "✓",
            "in_progress": "▶",
            "pending": "○",
            "failed": "✕",
            "skipped": "–",
        }
        for s in steps[:8]:
            st = str(s.get("status") or "pending")
            title = str(s.get("title") or "").strip()
            if title:
                lines.append(f"{icon_map.get(st, '○')} {title}")
        return "\n".join(lines)

    def _format_quota_card_lines(self) -> List[str]:
        lines: List[str] = []
        if not self._quota_groups:
            return lines
        for grp in self._quota_groups:
            gname = str(grp.get("name") or "模型")
            if "gemini" in gname.lower():
                gname = "Gemini 模型"
            elif "claude" in gname.lower() or "gpt" in gname.lower():
                gname = "Claude 和 GPT 模型"
            lines.append(f"【{gname}】")
            for b in grp.get("buckets") or []:
                win_label = "周限额" if b.get("window") == "weekly" else "5小时限额"
                pct = round(float(b.get("percent", 0)), 1)
                rst = b.get("reset_in")
                rst_str = f" · {rst}后重置" if rst else ""
                lines.append(f"  {win_label}：剩余 {pct:g}%{rst_str}")
        return lines

    def _show_quota_card_bubble(self) -> None:
        lines = self._format_quota_card_lines()
        if lines:
            self.show_bubble(
                "\n".join(lines),
                sticker=self.skin.get_sticker("panic" if (self._quota_percent or 100) <= 20 else "sparkle"),
                urgent=(self._quota_percent is not None and self._quota_percent <= 20),
                title="反重力官方实时用量",
            )
            return
        pct = int(self._quota_percent) if self._quota_percent is not None else 100
        self.show_bubble(
            f"5小时窗口剩余 {pct}%（回血 {self._quota_reset_in or '计算中'}）",
            sticker=self.skin.get_sticker("sparkle"),
            urgent=False,
            title="当前额度状态",
        )

    def _show_steps_checklist_bubble(self) -> None:
        if not self._task_progress or not self._task_progress.get("steps"):
            self.show_bubble(
                "当前还没有进行中的步骤清单哦~",
                sticker=self.skin.get_sticker("sparkle"),
                urgent=False,
                title="任务步骤清单",
            )
            return
        d = self._task_progress.get("done", 0)
        t = self._task_progress.get("total", 0)
        body = self._format_steps_checklist(self._task_progress["steps"])
        self.show_bubble(
            body,
            sticker=self.skin.get_sticker("done" if d == t and t > 0 else "working"),
            urgent=False,
            title=f"任务步骤清单 ({d}/{t})",
        )

    def _start_idle_sticker_action(self) -> None:
        """待机时随机把全部 20 个动态表情包直接拿来当猫娘本体动作轮流表演（静默不弹气泡）。"""
        pool = [
            "milktea", "slacking", "blep", "stare", "charge", "cuddle", "heart", "like",
            "sparkle", "thinking", "working", "plan", "poke", "sleepy", "goodnight",
            "done", "hiss", "panic", "crash", "error",
        ]
        random.shuffle(pool)
        dpr = max(1.0, float(self.devicePixelRatioF()))
        for stk_id in pool:
            stk = self.skin.get_sticker(stk_id)
            if stk and stk.asset_path and stk.asset_path.is_file():
                tw = max(96, int((self.skin.width - 10) * self._user_scale * dpr))
                th = max(96, int((self.skin.height - 16) * self._user_scale * dpr))
                mov = QMovie(str(stk.asset_path))
                mov.setScaledSize(QSize(tw, th))
                mov.frameChanged.connect(self.update)
                mov.start()
                self._idle_sticker_movie = mov
                self._idle_sticker_until = time.time() + random.uniform(5.5, 7.5)
                self._next_idle_sticker_ts = self._idle_sticker_until + random.uniform(20.0, 36.0)
                return
        self._next_idle_sticker_ts = time.time() + 30.0

    def _stop_idle_sticker_action(self) -> None:
        if self._idle_sticker_movie is not None:
            self._idle_sticker_movie.stop()
            self._idle_sticker_movie = None
        self._idle_sticker_until = 0.0

    def _send_random_sticker_bubble(self) -> None:
        """随机彩蛋：表情包 + 猫娘本体同步做对应的骨骼动作与微表情！"""
        egg_memes = ["wink", "milktea", "proud", "stare", "love", "question", "beg", "cheer", "dizzy"]
        meme_id = random.choice(egg_memes)
        self.play_meme_action(meme_id)

    def _toggle_peekaboo(self, auto: bool = False) -> None:
        """躲猫猫彩蛋：遇到遮挡时悄悄缩到屏幕边缘半藏起身子偷看你，点一下或鼠标靠过去再探出来！"""
        screen = self.screen()
        if not screen:
            return
        geo = screen.availableGeometry()
        if not self._peek_mode:
            self._peek_mode = True
            self._peek_home_x = self.x()
            # 自动选离得更近的那一边藏身
            dist_left = abs(self.x() - geo.left())
            dist_right = abs((self.x() + self.width()) - geo.right())
            self._peek_side = "left" if dist_left < dist_right else "right"
            if self._peek_side == "right":
                target_x = geo.right() - int(self.width() * 0.44)
                self._facing_left = True
            else:
                target_x = geo.left() - int(self.width() * 0.56)
                self._facing_left = False
            self.move(target_x, self.y())
            self._last_peek_auto_ts = time.time()
            self.play_meme_action("peek")
        else:
            self._peek_mode = False
            restore_x = self._peek_home_x if self._peek_home_x is not None else (geo.right() - self.width() - 60)
            restore_x = max(geo.left() + 8, min(geo.right() - self.width() - 8, restore_x))
            self.move(restore_x, self.y())
            self._facing_left = False
            self.play_meme_action("wink" if not auto else "cheer")

    def _check_foreground_page_interaction(self, now: float) -> None:
        if self._dragging or self.bubble.isVisible():
            return
        info = get_foreground_window_info()
        if not info:
            return

        # 遮挡检测躲猫猫彩蛋：如果前台窗口覆盖到了猫娘所在区域（且不是反重力自身、非隐藏态）
        pet_cx = self.x() + self.width() // 2
        pet_cy = self.y() + self.height() // 2
        title_l = info["title"].lower()
        is_ide = "antigravity" in title_l
        overlaps_pet = (
            (info["left"] + 40 < pet_cx < info["right"] - 40)
            and (info["top"] + 40 < pet_cy < info["bottom"] - 40)
        )
        if (
            overlaps_pet
            and (not is_ide)
            and (not self._peek_mode)
            and self._status == "idle"
            and (now - self._last_peek_auto_ts) >= 90.0
        ):
            self._toggle_peekaboo(auto=True)
            return

        title = title_l
        cat = None
        msg = None
        if any(k in title for k in ("bilibili", "哔哩哔哩", "youtube", "抖音", "douyin", "爱奇艺", "腾讯视频")):
            cat = "video"
            msg = "抓到你在看视频摸鱼啦~ 反重力干完活我会叫你的！"
        elif any(k in title for k in ("微信", "wechat", "qq", "telegram", "discord", "飞书", "钉钉")):
            cat = "chat"
            msg = "专心聊天吧，这边进度我帮你盯着呢~"
        elif any(k in title for k in ("gemini", "chatgpt", "deepseek", "claude")):
            cat = "ai_web"
            msg = "哇，你在逛网页端 AI 呀？是在帮我画新动作吗~"
        elif any(k in title for k in ("github", "stackoverflow", "csdn", "掘金", "知乎")):
            cat = "docs"
            msg = "查资料辛苦啦，需要我的时候随时戳我哦！"

        if cat and cat != self._last_fg_category and (now - self._last_page_comment_ts) >= 180.0:
            self._last_fg_category = cat
            self._last_page_comment_ts = now
            self.show_bubble(
                msg,
                sticker=self.skin.get_sticker("sparkle"),
                urgent=False,
                title="偷看你的当前页面",
            )

    def _try_snap_to_foreground_window(self) -> None:
        """松手时若靠近当前前台窗口上边缘，像小猫一样自动磁吸落脚在窗口顶边上。"""
        info = get_foreground_window_info()
        if not info:
            return
        pet_cx = self.x() + self.width() // 2
        pet_foot_y = self.y() + self._canvas_pad + int(self.skin.height * self._user_scale) - 6
        if info["left"] - 20 <= pet_cx <= info["right"] + 20:
            if abs(pet_foot_y - info["top"]) <= 48 and info["top"] >= 80:
                snapped_y = info["top"] - (self._canvas_pad + int(self.skin.height * self._user_scale) - 6)
                self.move(self.x(), max(0, snapped_y))
                self._spawn_particles(4, golden=False)

    def get_snapshot(self) -> Dict[str, Any]:
        return {
            "source": self.source,
            "pet_id": self.pet_id,
            "pos": {"x": self.x(), "y": self.y()},
            "quota_percent": self._quota_percent,
            "quota_reset_in": self._quota_reset_in,
            "status": self._status,
            "skin": self.skin.skin_id,
            "timestamp": time.time(),
        }

    def initializeGL(self) -> None:
        self._live2d.init_gl()
        self._live2d.resize(self.width(), self.height())

    def resizeGL(self, w: int, h: int) -> None:
        self._live2d.resize(w, h)

    def _sync_live2d_canvas(self) -> None:
        """按当前皮肤类型同步顶级 OpenGL Live2D 与 2.5D 分层骨骼渲染器。"""
        self._rigged.load(self.skin.rig_dir)
        if self.skin.is_live2d and is_live2d_available():
            if self.isValid():
                self.makeCurrent()
            self._live2d.set_model(
                self.skin.live2d_model_path,
                version=self.skin.live2d_version,
                config=self.skin.live2d_config,
            )
            self._live2d.resize(self.width(), self.height())
            self._live2d.set_status(self._status)
            if self.isValid():
                self.doneCurrent()
        else:
            self._live2d.set_model(None)

    def set_skin(self, skin_id: str) -> None:
        old_center_x = self.x() + self.width() // 2
        old_bottom_y = self.y() + self.height()
        self.skin = self.slot_loader.load_skin(skin_id)
        new_w = int(self.skin.width * self._user_scale) + self._canvas_pad * 2
        new_h = int(self.skin.height * self._user_scale) + 28 + self._canvas_pad
        self.resize(new_w, new_h)
        self.move(old_center_x - new_w // 2, old_bottom_y - new_h)
        self._sync_live2d_canvas()
        self._load_state_media()
        self.update()

    def apply_state(
        self,
        status: str,
        message: Optional[str] = None,
        sticker_id: Optional[str] = None,
        quota_percent: Optional[float] = None,
        quota_reset_in: Optional[str] = None,
        window_hint: Optional[Dict[str, Any]] = None,
        show_bubble: bool = False,
        urgent: bool = False,
        title: Optional[str] = None,
        task_progress: Optional[Dict[str, Any]] = None,
        phase_label: Optional[str] = None,
        token_usage: Optional[Dict[str, Any]] = None,
        quota_groups: Optional[List[Dict[str, Any]]] = None,
        conv_id: Optional[str] = None,
    ) -> None:
        if conv_id and conv_id != self._active_conv_id:
            self._active_conv_id = conv_id
            self._task_progress = None
            self._recent_messages.clear()
        if status != "poke":
            self._prev_status = status
        self._status = status
        if status != "idle":
            self._last_active_ts = time.time()
            self._walking = False
            self._zzz_particles.clear()

        if phase_label is not None:
            self._phase_label = phase_label
        elif status in ("idle", "poke", "quota_low", "waiting_confirm", "done", "error"):
            self._phase_label = None

        if quota_percent is not None:
            self._quota_percent = max(0.0, min(100.0, float(quota_percent)))
        if quota_reset_in is not None:
            self._quota_reset_in = quota_reset_in
        if quota_groups is not None:
            self._quota_groups = quota_groups
        if token_usage is not None:
            self._token_usage = token_usage
        if window_hint:
            self._window_hint = window_hint
        if task_progress is not None:
            self._task_progress = task_progress

        self._load_state_media()
        if self.skin.is_live2d and self._live2d.is_loaded:
            self._live2d.set_status(self._status)
        self.update()

        if show_bubble:
            st_visual = self.skin.get_state(status)
            final_msg = message if message else st_visual.default_bubble
            if final_msg:
                self._recent_messages.insert(
                    0,
                    {
                        "title": title or st_visual.label,
                        "message": final_msg,
                        "time": time.strftime("%H:%M"),
                    },
                )
                self._recent_messages = self._recent_messages[:6]
            default_sticker_map = {
                "idle": "sparkle",
                "working": "working",
                "thinking": "thinking",
                "quota_low": "panic",
                "waiting_confirm": "plan",
                "poke": "poke",
                "hiss": "hiss",
                "done": "done",
                "error": "error",
                "sleep": "sleepy",
            }
            stk = self.skin.get_sticker(sticker_id or default_sticker_map.get(status))
            self.show_bubble(final_msg, sticker=stk, urgent=urgent, title=title)

        self.state_changed.emit(self.get_snapshot())

    def show_bubble(
        self,
        text: str,
        sticker=None,
        urgent: bool = False,
        title: Optional[str] = None,
    ) -> None:
        anchor = QPoint(self.x() + self.width() // 2, self.y() + self._canvas_pad)
        self.bubble.show_message(
            text=text,
            anchor_top_center=anchor,
            sticker=sticker,
            urgent=urgent,
            title=title,
        )

    def _load_state_media(self) -> None:
        if self._current_movie:
            self._current_movie.stop()
            self._current_movie = None
        self._current_pixmap = None

        st_visual: StateVisual = self.skin.get_state(self._status)
        asset = st_visual.asset_path
        if not asset or not asset.is_file():
            return

        ext = asset.suffix.lower()
        dpr = max(1.0, float(self.devicePixelRatioF()))
        target_w = int((self.skin.width - 10) * self._user_scale * dpr)
        target_h = int((self.skin.height - 10) * self._user_scale * dpr)
        target_size = QSize(max(96, target_w), max(96, target_h))
        if ext in (".gif", ".webp"):
            movie = QMovie(str(asset))
            movie.setScaledSize(target_size)
            movie.frameChanged.connect(self.update)
            movie.start()
            self._current_movie = movie
        else:
            pix = QPixmap(str(asset))
            if not pix.isNull():
                self._current_pixmap = pix.scaled(
                    target_size,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )

    def _flush_click_action(self) -> None:
        """统一分流快捷点击：1次=任务进度清单，2次=额度详情，3次及以上=分部位彩蛋互动。"""
        count = self._click_count
        pos = self._last_click_pos
        self._click_count = 0
        if count <= 0:
            return
        if count == 1:
            self._show_steps_checklist_bubble()
        elif count == 2:
            self._announce_quota_now()
        else:
            self._trigger_easter_egg(pos)

    def _trigger_easter_egg(self, local_pos: QPoint) -> None:
        """三连戳触发分部位彩蛋 + 随机惊喜动作（摸头贴贴/Wink、戳脸害羞/求投喂、戳身子哈气/转圈圈）。"""
        rel_y = (local_pos.y() - self._canvas_pad) / max(1.0, float(self.skin.height * self._user_scale))
        if rel_y < 0.36:
            meme_id = random.choice(["love", "wink", "proud"])
        elif rel_y < 0.62:
            meme_id = random.choice(["shy", "beg", "milktea"])
        else:
            meme_id = random.choice(["hiss", "dizzy", "stare"])
        self.play_meme_action(meme_id)

    def play_meme_action(self, meme_id: str) -> None:
        """让桌宠现场表演指定的表情包动作（Live2D/2.5D骨骼直接演动作 + 同步联动对应动态表情包）。"""
        spec = MEME_ACTIONS.get(meme_id)
        if not spec:
            return
        stk_name = str(spec.get("sticker") or (meme_id if meme_id in ("stare", "hiss", "crash", "sleepy") else "sparkle"))
        self._squash = -0.22
        self._squash_vel = 2.6
        self._spawn_particles(10, golden=(meme_id in ("love", "cheer", "hiss", "wink", "proud")))
        if self.skin.is_live2d and self._live2d.is_loaded:
            self._live2d.play_meme_action(meme_id)
            self.show_bubble(
                spec["bubble"],
                sticker=self.skin.get_sticker(stk_name),
                urgent=(meme_id == "hiss"),
                title=f"表情包 · {spec['label']}",
            )
            self.update()
            return
        if self._rigged.is_loaded and meme_id != "hiss":
            self._rigged.play_meme_action(meme_id)
            self.show_bubble(
                spec["bubble"],
                sticker=self.skin.get_sticker(stk_name),
                urgent=False,
                title=f"表情包 · {spec['label']}",
            )
            self.update()
            return
        # GIF 皮肤兜底：切对应状态并弹动态表情包
        gif_state = "hiss" if meme_id == "hiss" else ("sleep" if meme_id == "sleepy" else "poke")
        self.apply_state(
            status=gif_state,
            message=spec["bubble"],
            sticker_id=stk_name,
            show_bubble=True,
            urgent=(meme_id == "hiss"),
            title=f"表情包 · {spec['label']}",
        )
        self._poke_reset_timer.start(3000)

    def _trigger_poke(self) -> None:
        now = time.time()
        if now - self._last_poke_ts <= 4.0:
            self._poke_combo += 1
        else:
            self._poke_combo = 1
        self._last_poke_ts = now

        # 连续戳 3 下以上 -> 傲娇炸毛触发「哈气 (hiss)」！
        if self._poke_combo >= 3:
            self._poke_combo = 0
            self._squash = -0.28
            self._squash_vel = 3.6
            self._tilt_vel += random.choice([-160.0, 160.0])
            self._spawn_particles(12, golden=True)
            hiss_lines = [
                "哈——！！不许再戳本喵的耳朵啦，要咬人了哦！",
                "哈——！毛都被你戳炸了！快去写代码啦！",
                "哈——！（炸毛警告）再戳一下我就不帮你盯进度了哼！",
            ]
            self.apply_state(
                status="hiss",
                message=random.choice(hiss_lines),
                sticker_id="hiss",
                show_bubble=True,
                urgent=True,
                title="猫猫炸毛哈气!",
            )
            self._poke_reset_timer.start(3200)
            return

        # 1~2 下：可爱害羞吐槽（随机台词不重样）
        self._squash = -0.22
        self._squash_vel = 2.6
        self._tilt_vel += random.choice([-110.0, 110.0])
        self._spawn_particles(8, golden=True)
        poke_lines = [
            "喵？！别老戳我啦，痒痒的~",
            "诶嘿，干嘛突然戳本喵？想摸鱼了吗？",
            "唔…再戳下去我就要哈气了哦！",
            "我在认真帮你看着反重力呢，别捣乱嘛~",
            "双击我可以直接切回反重力窗口哦，别光顾着戳我啦！",
        ]
        self.apply_state(
            status="poke",
            message=random.choice(poke_lines),
            sticker_id="poke",
            show_bubble=True,
            urgent=False,
        )
        self._poke_reset_timer.start(2400)

    def _restore_after_poke(self) -> None:
        if self._status in ("poke", "hiss"):
            self.apply_state(status=self._prev_status, show_bubble=False)

    def _on_bubble_clicked(self) -> None:
        self.bubble_clicked.emit(
            {
                "type": "focus_window",
                "source": self.source,
                "pet_id": self.pet_id,
                "window_hint": self._window_hint,
                "timestamp": time.time(),
            }
        )

    def wheelEvent(self, event) -> None:
        """滚轮随时缩放桌宠大小 (0.6x ~ 1.8x)。"""
        delta = event.angleDelta().y()
        if delta == 0:
            return
        old_center_x = self.x() + self.width() // 2
        old_bottom_y = self.y() + self.height()

        step = 0.08 if delta > 0 else -0.08
        self._user_scale = max(0.6, min(1.8, round(self._user_scale + step, 2)))
        new_w = int(self.skin.width * self._user_scale) + self._canvas_pad * 2
        new_h = int(self.skin.height * self._user_scale) + 28 + self._canvas_pad
        self.resize(new_w, new_h)
        self.move(old_center_x - new_w // 2, old_bottom_y - new_h)
        self._sync_live2d_canvas()
        self._load_state_media()
        self.update()
        event.accept()

    def enterEvent(self, event) -> None:
        self._hovered = True
        # 如果正躲在屏幕边缘玩躲猫猫，鼠标一凑近就探出来一点跟你打招呼！
        if self._peek_mode:
            self._toggle_peekaboo(auto=False)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        super().leaveEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        """把 Qt 的双击按下事件转发给 mousePressEvent，保证第 2 次点击能正常计数触发双击查额度。"""
        if event.button() == Qt.MouseButton.LeftButton:
            self.mousePressEvent(event)
            return
        super().mouseDoubleClickEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._last_active_ts = time.time()
            self._walking = False
            self._zzz_particles.clear()
            if self._status == "sleep":
                self._status = "idle"
                self._load_state_media()
            self._dragging = True
            self._moved_distance = 0
            self._drag_start_global = event.globalPosition().toPoint()
            self._last_drag_global = self._drag_start_global
            self._win_start_pos = self.pos()
            self._squash = 0.08  # 拎起来微微拉长
            self.setCursor(QCursor(Qt.CursorShape.ClosedHandCursor))
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._dragging:
            cur_global = event.globalPosition().toPoint()
            step_dx = cur_global.x() - self._last_drag_global.x()
            self._last_drag_global = cur_global

            # 物理惯性倾斜：往左拖身体右甩、往右拖身体左甩
            self._tilt_angle = max(-24.0, min(24.0, self._tilt_angle - step_dx * 0.55))

            delta = cur_global - self._drag_start_global
            self._moved_distance = max(self._moved_distance, abs(delta.x()) + abs(delta.y()))
            self.move(self._win_start_pos + delta)
            if self.bubble.isVisible():
                self.bubble.reposition(QPoint(self.x() + self.width() // 2, self.y() + self._canvas_pad))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            self.setCursor(QCursor(Qt.CursorShape.OpenHandCursor))
            if self._moved_distance < 6:
                self._click_count += 1
                self._last_click_pos = event.position().toPoint()
                if self._click_count >= 3:
                    self._click_timer.stop()
                    self._flush_click_action()
                else:
                    self._click_timer.start(260)
            else:
                # 放下时落地 Q 弹一下，若靠近窗口顶边则自动磁吸蹲守
                self._try_snap_to_foreground_window()
                self._squash = -0.14
                self._squash_vel = 1.8
                self.state_changed.emit(self.get_snapshot())
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _get_quota_report_interval_min(self) -> int:
        prefs_path = Path(__file__).resolve().parent / ".companion_prefs.json"
        try:
            if prefs_path.is_file():
                data = json.loads(prefs_path.read_text(encoding="utf-8"))
                val = int(data.get("quota_report_interval_min", 30))
                if val >= 0:
                    return val
        except Exception:
            pass
        return 30

    def _set_quota_report_interval_min(self, minutes: int) -> None:
        prefs_path = Path(__file__).resolve().parent / ".companion_prefs.json"
        data: Dict[str, Any] = {}
        try:
            if prefs_path.is_file():
                data = json.loads(prefs_path.read_text(encoding="utf-8"))
        except Exception:
            data = {}
        data["quota_report_interval_min"] = int(minutes)
        try:
            prefs_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass
        if minutes <= 0:
            msg = "已关闭定时额度播报（但额度告急时我还是会提醒你喵~）"
        else:
            msg = f"好哒！以后每 {minutes} 分钟我都会准时给你播报一次额度~"
        self.show_bubble(
            msg,
            sticker=self.skin.get_sticker("sparkle"),
            urgent=False,
            title="定时播报已设置",
        )

    def _announce_quota_now(self) -> None:
        now_str = time.strftime("%H:%M")
        u = self._token_usage or {}
        w5 = u.get("window_5h_tokens", 0) / 1000.0
        w5_in = u.get("window_5h_in", 0) / 1000.0
        w5_out = u.get("window_5h_out", 0) / 1000.0
        td = u.get("today_tokens", 0) / 1000.0
        cur_k = u.get("total_tokens", 0) / 1000.0
        hit = u.get("cache_hit_rate", 0.0)

        lines = [
            f"5小时有效消耗：{w5:.1f}k tok（入 {w5_in:.1f}k / 出 {w5_out:.1f}k）",
            f"缓存命中率：{hit:.1f}% · 今日累计：{td:.1f}k · 本轮：{cur_k:.1f}k",
        ]
        if self._quota_groups:
            lines.extend(self._format_quota_card_lines())
        elif self._quota_percent is not None:
            rst = f"（{self._quota_reset_in}后重置）" if self._quota_reset_in else ""
            lines.append(f"官方额度剩余：{int(self._quota_percent)}%{rst}")

        urgent = (self._quota_percent is not None) and (self._quota_percent <= 20.0)
        self.show_bubble(
            "\n".join(lines),
            sticker=self.skin.get_sticker("panic" if urgent else "sparkle"),
            urgent=urgent,
            title=f"真实用量账单 · {now_str}",
        )

    def _set_budget_5h(self, tokens: int) -> None:
        prefs_path = Path(__file__).resolve().parent / ".companion_prefs.json"
        data: Dict[str, Any] = {}
        try:
            if prefs_path.is_file():
                data = json.loads(prefs_path.read_text(encoding="utf-8"))
        except Exception:
            data = {}
        data["budget_5h_tokens"] = int(tokens)
        try:
            prefs_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass
        if self._token_usage is not None:
            self._token_usage["budget_5h_tokens"] = int(tokens)
            used_5h = int(self._token_usage.get("window_5h_tokens", 0))
            self._quota_percent = max(0.0, min(100.0, round((1.0 - used_5h / max(1, tokens)) * 100.0, 1)))
        self.update()
        self.show_bubble(
            f"5 小时窗口预算已切换为 {tokens // 1000}k Token，当前剩余 {int(self._quota_percent or 100)}%！",
            sticker=self.skin.get_sticker("sparkle"),
            urgent=False,
            title="额度预算已更新",
        )

    def _open_skin_folder(self) -> None:
        if sys.platform == "win32":
            try:
                import os
                os.startfile(str(self.skin.root_dir))
            except Exception:
                pass

    def _set_scale_preset(self, scale: float) -> None:
        old_center_x = self.x() + self.width() // 2
        old_bottom_y = self.y() + self.height()
        self._user_scale = max(0.6, min(1.8, scale))
        new_w = int(self.skin.width * self._user_scale) + self._canvas_pad * 2
        new_h = int(self.skin.height * self._user_scale) + 28 + self._canvas_pad
        self.resize(new_w, new_h)
        self.move(old_center_x - new_w // 2, old_bottom_y - new_h)
        self._sync_live2d_canvas()
        self._load_state_media()
        self.update()

    def contextMenuEvent(self, event) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(
            """
            QMenu {
                background-color: #1C2142;
                color: #F4F6FF;
                border: 1.5px solid #8EA8FF;
                border-radius: 10px;
                padding: 6px 4px;
                font-family: "Microsoft YaHei UI";
                font-size: 9pt;
            }
            QMenu::item {
                padding: 6px 20px 6px 14px;
                border-radius: 6px;
                margin: 1px 4px;
            }
            QMenu::item:selected {
                background-color: #3B468A;
                color: #FFE699;
            }
            QMenu::item:disabled {
                color: #9FB2E8;
                background: transparent;
            }
            QMenu::separator {
                height: 1px;
                background: rgba(154, 178, 255, 0.25);
                margin: 5px 10px;
            }
            """
        )

        # 1. 一键切回反重力窗口
        focus_act = QAction("✦ 立即切回反重力窗口（或点气泡）", menu)
        focus_act.triggered.connect(self._on_bubble_clicked)
        menu.addAction(focus_act)
        tip_act = QAction("💡 快捷：单击=进度 · 双击=额度 · 三连戳=彩蛋", menu)
        tip_act.setEnabled(False)
        menu.addAction(tip_act)
        menu.addSeparator()

        # 2. 实时状态速查（任务进度清单 + 额度/Token）
        phase_str = self._phase_label or self.skin.get_state(self._status).label
        status_line = f"📌 当前状态：{phase_str}"
        if self._task_progress and self._task_progress.get("total"):
            d = self._task_progress.get("done", 0)
            t = self._task_progress.get("total", 1)
            status_line += f" ({d}/{t})"
        st_act = QAction(status_line, menu)
        st_act.setEnabled(False)
        menu.addAction(st_act)

        steps_act = QAction("📋 弹出完整任务步骤清单", menu)
        steps_act.triggered.connect(self._show_steps_checklist_bubble)
        menu.addAction(steps_act)

        if self._token_usage:
            w5 = self._token_usage.get("window_5h_tokens", 0) / 1000.0
            hit = self._token_usage.get("cache_hit_rate", 0.0)
            cur_k = self._token_usage.get("total_tokens", 0) / 1000.0
            td_k = self._token_usage.get("today_tokens", 0) / 1000.0
            detail_act = QAction(f"📊 5h耗 {w5:.1f}k · 命中 {hit:.1f}% · 今日 {td_k:.1f}k · 本轮 {cur_k:.1f}k", menu)
            detail_act.setEnabled(False)
            menu.addAction(detail_act)

        if self._quota_groups:
            for line in self._format_quota_card_lines():
                q_act = QAction(line, menu)
                q_act.setEnabled(False)
                menu.addAction(q_act)
        elif self._quota_percent is not None:
            quota_text = f"⚡ 官方额度剩余：{int(self._quota_percent)}%"
            if self._quota_reset_in:
                quota_text += f"（{self._quota_reset_in}后重置）"
            info_act = QAction(quota_text, menu)
            info_act.setEnabled(False)
            menu.addAction(info_act)

        report_menu = menu.addMenu("⏰ 定时播报用量")
        now_rep_act = QAction("📢 立即播报一次额度", report_menu)
        now_rep_act.triggered.connect(self._announce_quota_now)
        report_menu.addAction(now_rep_act)
        report_menu.addSeparator()
        cur_interval = self._get_quota_report_interval_min()
        for r_label, r_val in [
            ("每 15 分钟播报", 15),
            ("每 30 分钟播报（默认）", 30),
            ("每 1 小时播报", 60),
            ("每 2 小时播报", 120),
            ("关闭定时播报（仅告急提醒）", 0),
        ]:
            r_act = QAction(r_label, report_menu)
            r_act.setCheckable(True)
            r_act.setChecked(cur_interval == r_val)
            r_act.triggered.connect(lambda _c=False, v=r_val: self._set_quota_report_interval_min(v))
            report_menu.addAction(r_act)

        # 3. 最近消息速查
        hist_menu = menu.addMenu("💬 最近消息速查（点哪条重看）")
        if self._recent_messages:
            for item in self._recent_messages:
                short = item["message"][:22] + ("…" if len(item["message"]) > 22 else "")
                h_act = QAction(f"[{item['time']}] {item['title']}：{short}", hist_menu)
                h_act.triggered.connect(
                    lambda _c=False, it=item: self.show_bubble(
                        it["message"],
                        sticker=self.skin.get_sticker("sparkle"),
                        urgent=False,
                        title=f"回看 · {it['title']}",
                    )
                )
                hist_menu.addAction(h_act)
        else:
            empty_act = QAction("（暂无历史消息）", hist_menu)
            empty_act.setEnabled(False)
            hist_menu.addAction(empty_act)

        menu.addSeparator()

        # 4. 互动与动作表演
        peek_label = "🫣 从躲猫猫里出来" if self._peek_mode else "🫣 玩躲猫猫（藏到屏幕边缘不挡路）"
        peek_act = QAction(peek_label, menu)
        peek_act.triggered.connect(lambda: self._toggle_peekaboo(auto=False))
        menu.addAction(peek_act)

        meme_menu = menu.addMenu(f"🎭 表情包动作表演（{len(MEME_ACTIONS)}套）")
        for m_id, m_spec in MEME_ACTIONS.items():
            m_act = QAction(m_spec["label"], meme_menu)
            m_act.triggered.connect(lambda _c=False, mid=m_id: self.play_meme_action(mid))
            meme_menu.addAction(m_act)

        act_menu = menu.addMenu("🐾 互动与动作表演")
        rnd_stk_act = QAction("🎁 随机发一个动态表情包", act_menu)
        rnd_stk_act.triggered.connect(self._send_random_sticker_bubble)
        act_menu.addAction(rnd_stk_act)
        act_menu.addSeparator()
        action_items = [
            ("poke", "戳一戳（害羞捂脸）", False),
            ("hiss", "逗她炸毛哈气！", True),
            ("working", "趴键盘疯狂干活", False),
            ("thinking", "浮空托腮思考", False),
            ("waiting_confirm", "举牌催看计划", True),
            ("quota_low", "抱空钱包哭哭（额度告急）", True),
            ("done", "撒星欢呼起飞（完成）", True),
            ("error", "蚊香眼瘫倒（报错）", True),
            ("sleep", "抱尾巴打瞌睡", False),
            ("idle", "恢复灵动待机", False),
        ]
        for st_id, title, is_urgent in action_items:
            act = QAction(title, act_menu)
            act.triggered.connect(
                lambda _checked=False, s=st_id, u=is_urgent: self.apply_state(
                    status=s,
                    quota_percent=15 if s == "quota_low" else self._quota_percent,
                    show_bubble=True,
                    urgent=u,
                )
            )
            act_menu.addAction(act)

        # 5. 皮肤与插槽管理
        skin_menu = menu.addMenu("🎨 换皮插槽（slots/pet）")
        for sid in self.slot_loader.list_skins():
            s_act = QAction(sid, skin_menu)
            s_act.setCheckable(True)
            s_act.setChecked(sid == self.skin.skin_id)
            s_act.triggered.connect(lambda _checked=False, target=sid: self.set_skin(target))
            skin_menu.addAction(s_act)
        skin_menu.addSeparator()
        open_skin_act = QAction("📂 打开当前皮肤文件夹", skin_menu)
        open_skin_act.triggered.connect(self._open_skin_folder)
        skin_menu.addAction(open_skin_act)

        # 6. 桌宠偏好设置
        pref_menu = menu.addMenu("⚙️ 桌宠设置（大小/行为）")
        for label, sc in [("小号 (0.75x)", 0.75), ("标准 (1.0x)", 1.0), ("大号 (1.3x)", 1.3), ("超大 (1.6x)", 1.6)]:
            sz_act = QAction(label, pref_menu)
            sz_act.triggered.connect(lambda _c=False, v=sc: self._set_scale_preset(v))
            pref_menu.addAction(sz_act)
        pref_menu.addSeparator()

        top_act = QAction("窗口始终置顶", pref_menu)
        top_act.setCheckable(True)
        top_act.setChecked(self._always_on_top)
        top_act.triggered.connect(self._toggle_always_on_top)
        pref_menu.addAction(top_act)

        wander_act = QAction("空闲时偶尔散步", pref_menu)
        wander_act.setCheckable(True)
        wander_act.setChecked(self._allow_wander)
        wander_act.triggered.connect(lambda checked: setattr(self, "_allow_wander", checked))
        pref_menu.addAction(wander_act)

        page_act = QAction("感知当前桌面页面互动", pref_menu)
        page_act.setCheckable(True)
        page_act.setChecked(self._allow_page_interact)
        page_act.triggered.connect(lambda checked: setattr(self, "_allow_page_interact", checked))
        pref_menu.addAction(page_act)

        reset_pos_act = QAction("归位到屏幕右下角", pref_menu)
        reset_pos_act.triggered.connect(self._move_to_bottom_right)
        pref_menu.addAction(reset_pos_act)

        menu.addSeparator()

        quit_act = QAction("👋 退出桌宠", menu)
        quit_act.triggered.connect(self.quit_requested.emit)
        menu.addAction(quit_act)

        menu.exec(event.globalPos())

    def _toggle_always_on_top(self, checked: bool) -> None:
        self._always_on_top = checked
        pos = self.pos()
        self._setup_window_flags()
        self.move(pos)
        self.show()

    @staticmethod
    def _draw_sparkle(painter: QPainter, x: float, y: float, r: float, color: QColor) -> None:
        ir = r * 0.34
        path = QPainterPath()
        pts = [
            QPointF(x, y - r),
            QPointF(x + ir, y - ir),
            QPointF(x + r, y),
            QPointF(x + ir, y + ir),
            QPointF(x, y + r),
            QPointF(x - ir, y + ir),
            QPointF(x - r, y),
            QPointF(x - ir, y - ir),
        ]
        path.moveTo(pts[0])
        for pt in pts[1:]:
            path.lineTo(pt)
        path.closeSubpath()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawPath(path)

    def paintGL(self) -> None:
        use_live2d = self.skin.is_live2d and self._live2d.is_loaded
        painter = QPainter(self)
        if use_live2d:
            painter.beginNativePainting()
            clear_transparent_gl()
            self._live2d.draw_gl()
            painter.endNativePainting()
        else:
            # 非 Live2D 皮肤完全走纯 QPainter 透明合成，避免 Windows 显卡驱动下 beginNativePainting 导致 QPixmap 隐身
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            painter.fillRect(self.rect(), Qt.GlobalColor.transparent)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)

        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        t = self._anim_time
        st_visual = self.skin.get_state(self._status)

        # 平时待机稳稳站着（不左右乱晃），只保留极轻呼吸；仅在提醒/干活/互动时给适度动效
        breath = math.sin(t * 2.2)
        sway = 0.0
        offset_x = 0.0
        offset_y = -breath * 1.1
        scale_x = 1.0 - breath * 0.012
        scale_y = 1.0 + breath * 0.016

        if self._walking:
            # 散步时轻快小碎步微弹
            step_hop = abs(math.sin(t * 9.0))
            offset_y = -step_hop * 4.2
        elif self._status == "working":
            # 干活时稳重轻节奏微弹，不再大幅左右晃
            hop = abs(math.sin(t * 4.2))
            offset_y = -hop * 3.8
            scale_y = 1.0 + hop * 0.028
            scale_x = 1.0 - hop * 0.018
        elif self._status == "waiting_confirm":
            # 等你确认时轻快小跳催促
            cycle = (t * 2.0) % 2.6
            hop = math.sin(cycle * math.pi) if cycle < 1.0 else 0.0
            offset_y = -abs(hop) * 8.5
            scale_y = 1.0 + abs(hop) * 0.05
            scale_x = 1.0 - abs(hop) * 0.03
        elif self._status in ("quota_low", "error", "hiss"):
            offset_x = math.sin(t * 38.0) * (2.6 if self._status == "hiss" else 1.8)
        elif self._status == "done":
            hop = abs(math.sin(t * 5.2))
            offset_y = -hop * 5.5

        final_sx = scale_x * self._hover_scale * (1.0 - self._squash * 0.65)
        final_sy = scale_y * self._hover_scale * (1.0 + self._squash)
        final_angle = sway + self._tilt_angle

        pivot_x = self.width() / 2.0
        pivot_y = self._canvas_pad + int(self.skin.height * self._user_scale) - 6.0

        # 1. 若当前是 Live2D 骨骼渲染模式，主体已由 OpenGL 绘制，此处只叠加漫画状态特效
        #    若当前是 2.5D 分层骨骼混合皮肤（如专属 Gemini 猫娘），平时待机/互动/表演用分层骨骼，
        #    AI 进入干活/思考/等确认/告急/报错/睡觉/哈气时无缝切专属大动作 GIF！
        use_idle_sticker = (
            (not use_live2d)
            and self._status == "idle"
            and (self._idle_sticker_movie is not None)
            and (self._rigged.active_fx is None)
        )
        use_rigged = (
            (not use_live2d)
            and (not use_idle_sticker)
            and self._rigged.is_loaded
            and (
                (self._rigged.active_fx is not None)
                or (self._status in ("idle", "poke", "done") and not self._walking)
            )
        )
        if use_live2d:
            self._paint_live2d_status_fx(painter, self._live2d.active_fx)
        elif use_idle_sticker and self._idle_sticker_movie is not None:
            spix = self._idle_sticker_movie.currentPixmap()
            if not spix.isNull():
                dpr = max(1.0, float(self.devicePixelRatioF()))
                spix.setDevicePixelRatio(dpr)
                lw = spix.width() / dpr
                lh = spix.height() / dpr
                painter.save()
                painter.translate(pivot_x + offset_x, pivot_y + offset_y)
                painter.rotate(final_angle)
                flip_x = -1.0 if self._facing_left else 1.0
                painter.scale(final_sx * flip_x, final_sy)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(24, 22, 54, 42))
                painter.drawEllipse(QPointF(0, 2), lw * 0.28, 5.2)
                painter.drawPixmap(QPointF(-lw / 2.0, -lh), spix)
                painter.restore()
        elif use_rigged:
            rig_h = max(96.0, float(self.skin.height - 6) * self._user_scale)
            self._rigged.paint(
                painter,
                pivot_x=pivot_x + offset_x,
                pivot_y=pivot_y + offset_y,
                target_h=rig_h,
                extra_angle=final_angle,
                extra_sx=self._hover_scale * (1.0 - self._squash * 0.65),
                extra_sy=self._hover_scale * (1.0 + self._squash),
                facing_left=self._facing_left,
            )
            self._paint_live2d_status_fx(painter, self._rigged.active_fx)
        else:
            # 若皮肤包有真实图片或动图，以脚底为支点施加灵动变换绘制
            frame_pix: Optional[QPixmap] = None
            if self._current_movie:
                frame_pix = self._current_movie.currentPixmap()
            elif self._current_pixmap:
                frame_pix = self._current_pixmap

            painter.save()
            painter.translate(pivot_x + offset_x, pivot_y + offset_y)
            painter.rotate(final_angle)
            flip_x = -1.0 if self._facing_left else 1.0
            painter.scale(final_sx * flip_x, final_sy)

            if frame_pix and not frame_pix.isNull():
                dpr = max(1.0, float(self.devicePixelRatioF()))
                frame_pix.setDevicePixelRatio(dpr)
                lw = frame_pix.width() / dpr
                lh = frame_pix.height() / dpr
                # 脚底淡淡柔和投影（接地感，更像活在桌面上）
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(24, 22, 54, 48))
                painter.drawEllipse(QPointF(0, 2), lw * 0.28, 5.5)

                px = -lw / 2.0
                py = -lh
                painter.drawPixmap(QPointF(px, py), frame_pix)
            else:
                painter.translate(-pivot_x, -pivot_y)
                self._paint_placeholder_pet(painter, st_visual, offset_y)

            painter.restore()

        # 2. 绘制飘散的星空四芒星粒子与打瞌睡 Zzz
        for p in self._particles:
            alpha = max(0, min(255, int(p["life"] * 245)))
            col = (
                QColor(255, 224, 128, alpha)
                if p["golden"] > 0.5
                else QColor(198, 222, 255, alpha)
            )
            self._draw_sparkle(painter, p["x"], p["y"], p["size"] * (0.6 + 0.4 * p["life"]), col)

        for z in self._zzz_particles:
            alpha = max(0, min(255, int(z["life"] * 220)))
            painter.setPen(QColor(186, 212, 255, alpha))
            painter.setFont(QFont("Microsoft YaHei UI", 10, QFont.Weight.Bold))
            painter.drawText(QPointF(z["x"], z["y"]), "Zzz")

        # 3. 底部迷你状态标签 & 进度条
        self._paint_status_footer(painter, st_visual)
        painter.end()

    def _paint_live2d_status_fx(self, painter: QPainter, fx_id: Optional[str]) -> None:
        """在 Live2D 桌宠头顶/身侧绘制轻量漫画小特效，让用户扫一眼就知道 AI 在干啥。"""
        if not fx_id:
            return
        t = self._anim_time
        cx = self.width() * 0.74
        cy = self._canvas_pad + 26.0 + math.sin(t * 3.5) * 3.5

        painter.save()
        if fx_id == "thinking_ring":
            pen = QPen(QColor(196, 178, 255, 235), 2.2)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            start_deg = int((-t * 280.0) % 360) * 16
            painter.drawArc(QRectF(cx - 12, cy - 12, 24, 24), start_deg, 240 * 16)
            painter.setPen(QColor(235, 226, 255, 245))
            painter.setFont(QFont("Microsoft YaHei UI", 10, QFont.Weight.Bold))
            painter.drawText(QRectF(cx - 12, cy - 12, 24, 24), Qt.AlignmentFlag.AlignCenter, "?")
        elif fx_id == "coding_sparks":
            painter.setPen(QColor(138, 214, 255, 240))
            painter.setFont(QFont("Consolas", 11, QFont.Weight.Bold))
            painter.drawText(QPointF(cx - 14, cy + 4), "</>")
            self._draw_sparkle(painter, cx + 14, cy - 6, 4.5 + math.sin(t * 7.0) * 1.2, QColor(255, 224, 130, 230))
        elif fx_id == "bell":
            painter.setPen(QColor(255, 214, 102, 250))
            painter.setFont(QFont("Microsoft YaHei UI", 14, QFont.Weight.Bold))
            painter.drawText(QPointF(cx - 8, cy + 6), "!")
            self._draw_sparkle(painter, cx + 10, cy - 8, 5.2, QColor(255, 232, 148, 240))
        elif fx_id == "anger":
            # 漫画红色怒筋
            pen = QPen(QColor(255, 86, 108, 245), 2.6)
            painter.setPen(pen)
            s = 6.5 + math.sin(t * 14.0) * 1.2
            painter.drawArc(QRectF(cx - s * 2, cy - s * 2, s * 1.6, s * 1.6), -90 * 16, 90 * 16)
            painter.drawArc(QRectF(cx + s * 0.4, cy - s * 2, s * 1.6, s * 1.6), 180 * 16, 90 * 16)
            painter.drawArc(QRectF(cx - s * 2, cy + s * 0.4, s * 1.6, s * 1.6), 0 * 16, 90 * 16)
            painter.drawArc(QRectF(cx + s * 0.4, cy + s * 0.4, s * 1.6, s * 1.6), 90 * 16, 90 * 16)
        elif fx_id == "sweat_lines":
            # 漫画额头三条无语黑线 |||
            pen = QPen(QColor(156, 178, 235, 235), 2.2)
            painter.setPen(pen)
            for idx, dx in enumerate((-6, 0, 6)):
                h = 14 + (idx % 2) * 5
                painter.drawLine(QPointF(cx + dx, cy - 8), QPointF(cx + dx, cy - 8 + h))
        elif fx_id == "sweat_drop":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(120, 200, 255, 235))
            drop = QPainterPath()
            drop.moveTo(cx, cy - 10)
            drop.cubicTo(cx + 8, cy, cx + 7, cy + 10, cx, cy + 10)
            drop.cubicTo(cx - 7, cy + 10, cx - 8, cy, cx, cy - 10)
            painter.drawPath(drop)
        elif fx_id == "hearts":
            painter.setPen(QColor(255, 130, 185, 245))
            painter.setFont(QFont("Microsoft YaHei UI", 13, QFont.Weight.Bold))
            painter.drawText(QPointF(cx - 8, cy + 4), "♥")
            painter.setFont(QFont("Microsoft YaHei UI", 9, QFont.Weight.Bold))
            painter.drawText(QPointF(cx + 8, cy - 8), "♥")
        elif fx_id == "question":
            painter.setPen(QColor(200, 186, 255, 245))
            painter.setFont(QFont("Microsoft YaHei UI", 15, QFont.Weight.Bold))
            painter.drawText(QPointF(cx - 6, cy + 6), "?")
        elif fx_id == "storm":
            painter.setPen(QColor(255, 198, 92, 245))
            painter.setFont(QFont("Microsoft YaHei UI", 14, QFont.Weight.Bold))
            painter.drawText(QPointF(cx - 8, cy + 6), "⚡")
        elif fx_id == "sparkles":
            self._draw_sparkle(painter, cx, cy - 4, 6.0, QColor(255, 230, 136, 245))
            self._draw_sparkle(painter, cx - 12, cy + 6, 4.2, QColor(186, 220, 255, 235))
        elif fx_id == "zzz":
            painter.setPen(QColor(186, 212, 255, 230))
            painter.setFont(QFont("Microsoft YaHei UI", 11, QFont.Weight.Bold))
            painter.drawText(QPointF(cx - 6, cy + 4), "Zzz")
        painter.restore()

    def _paint_placeholder_pet(
        self,
        painter: QPainter,
        st_visual: StateVisual,
        float_y: float,
    ) -> None:
        cx = self.width() / 2.0
        cy = self.skin.height / 2.0 + float_y
        radius = min(self.skin.width, self.skin.height) * 0.36

        base_color = QColor(st_visual.color)
        accent_color = QColor(st_visual.accent)

        # 柔和外圈光环
        glow = QColor(base_color)
        glow.setAlpha(60)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(QRectF(cx - radius - 7, cy - radius - 7, (radius + 7) * 2, (radius + 7) * 2))

        # 渐变圆润主体
        grad = QLinearGradient(cx - radius, cy - radius, cx + radius, cy + radius)
        grad.setColorAt(0.0, accent_color)
        grad.setColorAt(1.0, base_color)
        painter.setBrush(grad)
        painter.setPen(QPen(QColor(255, 255, 255, 220), 2.5))
        painter.drawEllipse(QRectF(cx - radius, cy - radius, radius * 2, radius * 2))

        # 左上高光气泡点
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 110))
        painter.drawEllipse(QRectF(cx - radius * 0.52, cy - radius * 0.58, radius * 0.34, radius * 0.2))

        # 颜文字表情
        painter.setPen(QColor("#FFFFFF"))
        painter.setFont(QFont("Microsoft YaHei UI", 11, QFont.Weight.Bold))
        painter.drawText(
            QRectF(cx - radius, cy - 14, radius * 2, 28),
            Qt.AlignmentFlag.AlignCenter,
            st_visual.kaomoji,
        )

    def _paint_status_footer(self, painter: QPainter, st_visual: StateVisual) -> None:
        pill_w = self.width() - 24
        pill_h = 20
        pill_x = 12
        pill_y = self.height() - pill_h - 2

        # 底部状态徽章：按状态强区分视觉色（思考=星紫 / 执行=科技蓝 / 响应=翡翠绿 / 等确认=暖金 / 告急报错=警示红）
        status_palette = {
            "thinking": ("思考中", QColor("#A87BFF")),
            "working": ("执行中", QColor("#2EC5FF")),
            "done": ("已响应", QColor("#34D399")),
            "waiting_confirm": ("等确认", QColor("#FFB84D")),
            "quota_low": ("告急", QColor("#FF5E6C")),
            "error": ("报错", QColor("#FF5E6C")),
            "sleep": ("打盹", QColor("#7E8BC9")),
            "idle": ("待机", QColor("#6E7BFF")),
        }
        default_lbl, theme_col = status_palette.get(self._status, (st_visual.label, QColor(st_visual.color)))

        # 药丸背景叠加对应状态的淡主题色底晕 + 清晰高亮边框，扫一眼颜色就知道处于哪个阶段
        bg_col = QColor(20, 24, 38, 222)
        border_col = QColor(theme_col)
        border_col.setAlpha(215 if self._status in ("thinking", "working", "done", "waiting_confirm", "quota_low", "error") else 110)
        painter.setPen(QPen(border_col, 1.35))
        painter.setBrush(bg_col)
        painter.drawRoundedRect(QRectF(pill_x, pill_y, pill_w, pill_h), 10, 10)

        tint = QColor(theme_col)
        tint.setAlpha(52 if self._status in ("thinking", "working", "done", "waiting_confirm") else 24)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(tint)
        painter.drawRoundedRect(QRectF(pill_x + 1, pill_y + 1, pill_w - 2, pill_h - 2), 9, 9)

        base_label = self._phase_label or default_lbl
        if base_label in ("待机中",):
            base_label = "待机"
        if len(base_label) > 5:
            base_label = base_label[:5]
        suffix_parts: List[str] = []

        if self._task_progress and self._task_progress.get("total"):
            done = int(self._task_progress.get("done", 0))
            total = max(1, int(self._task_progress.get("total", 1)))
            ratio = max(0.0, min(1.0, done / total))
            bar_color = QColor(theme_col)
            bar_color.setAlpha(110)
            painter.setBrush(bar_color)
            painter.drawRoundedRect(QRectF(pill_x + 2, pill_y + 2, (pill_w - 4) * ratio, pill_h - 4), 8, 8)

        if self._token_usage:
            cur_k = self._token_usage.get("total_tokens", 0) / 1000.0
            c_hit = self._token_usage.get("conv_hit_rate", self._token_usage.get("cache_hit_rate", 0.0))
            if cur_k > 0:
                suffix_parts.append(f"{cur_k:.1f}k" if cur_k < 100 else f"{cur_k:.0f}k")
            if c_hit > 0:
                suffix_parts.append(f"命{int(round(c_hit))}%")

        label_text = f"{base_label} · {' · '.join(suffix_parts)}" if suffix_parts else base_label

        # 左侧强视觉标识：思考=紫星轨旋转、执行=蓝星轨旋转、响应=亮绿实心灯、其他=状态色小圆点
        text_left = pill_x + 16
        ind_cx = pill_x + 11.0
        ind_cy = pill_y + pill_h / 2.0
        if self._status in ("working", "thinking"):
            spin_r = 4.8
            pen = QPen(theme_col, 2.0)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            speed = 380.0 if self._status == "working" else 210.0
            start_deg = int((-self._anim_time * speed) % 360) * 16
            painter.drawArc(
                QRectF(ind_cx - spin_r, ind_cy - spin_r, spin_r * 2, spin_r * 2),
                start_deg,
                220 * 16,
            )
        else:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme_col)
            painter.drawEllipse(QPointF(ind_cx, ind_cy), 3.6, 3.6)

        painter.setPen(QColor("#F8FAFF"))
        font = QFont("Microsoft YaHei UI")
        font.setPointSizeF(7.5)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.drawText(
            QRectF(text_left, pill_y, pill_x + pill_w - text_left, pill_h),
            Qt.AlignmentFlag.AlignCenter,
            label_text,
        )
