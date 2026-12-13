"""精细 2.5D 分层骨骼活模型渲染引擎 (RiggedPetRenderer)

专为原画拆层皮肤（如 slots/pet/zipzippipe-gemini/rig/）设计：
- 严格物理层级绘制：脚底投影 -> 背后独立猫尾 -> 主体 -> 左右独立猫耳（含偶发单耳抖动/飞机耳）
  -> 头顶物理弹簧呆毛 -> 异色瞳眼眶内追随鼠标 -> 采样肤色真眼睑眨眼/弯弯笑眼/半眯眼
  -> 说话实时张嘴 -> 害羞径向腮红。
- 100% 忠于原画美感，零白缝、零硬涂块、极低内存占用。
"""

from __future__ import annotations

import json
import math
import random
import time
from pathlib import Path
from typing import Any, Dict, Optional

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QColor,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)

from live2d_canvas import MEME_ACTIONS
from rig_layout import part_rect


class RiggedPetRenderer:
    """加载并驱动 slots/pet/<skin>/rig/ 下的 2.5D 精细分层骨骼资产。"""

    def __init__(self) -> None:
        self._rig_dir: Optional[Path] = None
        self._meta: Dict[str, Any] = {}
        self._loaded: bool = False

        self._body: Optional[QPixmap] = None
        self._tail: Optional[QPixmap] = None
        self._ahoge: Optional[QPixmap] = None
        self._ear_l: Optional[QPixmap] = None
        self._ear_r: Optional[QPixmap] = None
        self._iris_l: Optional[QPixmap] = None
        self._iris_r: Optional[QPixmap] = None

        # 实时动画状态（60fps 平滑驱动）
        self._t: float = 0.0
        self._look_x: float = 0.0   # -1.0 ~ 1.0
        self._look_y: float = 0.0   # -1.0 ~ 1.0
        self._target_look_x: float = 0.0
        self._target_look_y: float = 0.0

        # 自然眨眼状态机（含偶尔可爱的双眨眼）
        self._blink_val: float = 0.0  # 0=全睁, 1=全闭
        self._blink_phase: float = 0.0
        self._blinking: bool = False
        self._double_blink: bool = False
        self._next_blink_t: float = random.uniform(2.2, 4.5)

        # 真猫般的随机单耳轻抖状态机
        self._ear_l_twitch: float = 0.0
        self._ear_r_twitch: float = 0.0
        self._next_twitch_t: float = random.uniform(3.0, 6.5)
        self._twitch_side: int = 0
        self._twitch_timer: float = 0.0

        # 腮红 & 说话唇动（仅在新消息刚弹出时轻说 1.6 秒，绝不一直叨叨）& 表情包状态
        self._blush_alpha: float = 0.0
        self._speaking: bool = False
        self._was_bubble_visible: bool = False
        self._speak_until: float = 0.0
        self._active_meme: Optional[str] = None
        self._meme_until: float = 0.0

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    @property
    def active_fx(self) -> Optional[str]:
        if self._active_meme and time.monotonic() < self._meme_until:
            return MEME_ACTIONS.get(self._active_meme, {}).get("fx")
        return None

    def load(self, rig_dir: Optional[Path]) -> bool:
        if rig_dir is None or not (rig_dir / "rig.json").is_file():
            self._loaded = False
            self._rig_dir = None
            return False
        if self._rig_dir == rig_dir and self._loaded:
            return True
        try:
            self._meta = json.loads((rig_dir / "rig.json").read_text(encoding="utf-8"))
            self._body = QPixmap(str(rig_dir / "body_base.png"))
            self._tail = QPixmap(str(rig_dir / "tail.png"))
            self._ahoge = QPixmap(str(rig_dir / "ahoge.png"))
            self._ear_l = QPixmap(str(rig_dir / "ear_left.png"))
            self._ear_r = QPixmap(str(rig_dir / "ear_right.png"))
            self._iris_l = QPixmap(str(rig_dir / "iris_left.png"))
            self._iris_r = QPixmap(str(rig_dir / "iris_right.png"))
            self._rig_dir = rig_dir
            self._loaded = not self._body.isNull()
            return self._loaded
        except Exception:
            self._loaded = False
            return False

    def play_meme_action(self, meme_id: str) -> Optional[Dict[str, Any]]:
        spec = MEME_ACTIONS.get(meme_id)
        if not spec:
            return None
        self._active_meme = meme_id
        self._meme_until = time.monotonic() + float(spec.get("duration", 4.0))
        return spec

    def tick(self, dt: float, look_x: float, look_y: float, speaking: bool) -> None:
        if not self._loaded:
            return
        self._t += dt
        now_m = time.monotonic()
        if speaking and not self._was_bubble_visible:
            self._speak_until = now_m + 1.6
        self._was_bubble_visible = speaking
        self._speaking = speaking and (now_m < self._speak_until)
        self._target_look_x = max(-1.0, min(1.0, look_x))
        self._target_look_y = max(-1.0, min(1.0, look_y))

        # 视线平滑阻尼追随
        self._look_x += (self._target_look_x - self._look_x) * min(1.0, dt * 8.5)
        self._look_y += (self._target_look_y - self._look_y) * min(1.0, dt * 8.5)

        if self._active_meme and time.monotonic() >= self._meme_until:
            self._active_meme = None

        # 自然眨眼曲线（快速闭合、舒缓睁开）
        if not self._blinking and self._t >= self._next_blink_t:
            self._blinking = True
            self._blink_phase = 0.0
            self._double_blink = random.random() < 0.22
        if self._blinking:
            self._blink_phase += dt * 7.2
            if self._blink_phase >= math.pi:
                if self._double_blink:
                    self._double_blink = False
                    self._blink_phase = 0.0
                else:
                    self._blinking = False
                    self._blink_val = 0.0
                    self._next_blink_t = self._t + random.uniform(2.6, 5.4)
            else:
                self._blink_val = math.sin(self._blink_phase) ** 1.3

        # 真实猫耳偶发单耳抖动
        if self._twitch_timer <= 0.0 and self._t >= self._next_twitch_t:
            self._twitch_side = random.choice([-1, 1])
            self._twitch_timer = 0.36
            self._next_twitch_t = self._t + random.uniform(3.5, 8.0)
        if self._twitch_timer > 0.0:
            self._twitch_timer = max(0.0, self._twitch_timer - dt)
            wave = math.sin((0.36 - self._twitch_timer) / 0.36 * math.pi * 2.0) * 5.2
            self._ear_l_twitch = wave if self._twitch_side < 0 else 0.0
            self._ear_r_twitch = -wave if self._twitch_side > 0 else 0.0
        else:
            self._ear_l_twitch *= 0.8
            self._ear_r_twitch *= 0.8

        # 腮红平滑过渡
        target_blush = (
            0.9
            if self._active_meme in ("love", "shy", "cheer", "wink", "milktea", "proud")
            else (0.45 if self._active_meme in ("hiss", "beg", "dizzy") else 0.0)
        )
        self._blush_alpha += (target_blush - self._blush_alpha) * min(1.0, dt * 6.0)

    def paint(
        self,
        painter: QPainter,
        pivot_x: float,
        pivot_y: float,
        target_h: float,
        extra_angle: float = 0.0,
        extra_sx: float = 1.0,
        extra_sy: float = 1.0,
        facing_left: bool = False,
    ) -> None:
        if not self._loaded or not self._body or self._body.isNull():
            return

        # 画布尺寸以 rig.json 为准：部件被裁剪后，单张图的像素尺寸不再等于画布
        canvas_meta = self._meta.get("canvas_size") or []
        if len(canvas_meta) == 2 and canvas_meta[0] and canvas_meta[1]:
            cw, ch = float(canvas_meta[0]), float(canvas_meta[1])
        else:
            cw, ch = float(self._body.width()), float(self._body.height())
        aspect = cw / max(1.0, float(ch))
        draw_h = target_h
        draw_w = draw_h * aspect

        t = self._t
        meme = self._active_meme if (self._active_meme and time.monotonic() < self._meme_until) else None

        # 平时身体稳稳站立（不再整身随鼠标左右歪转），灵动感交给眼球追鼠、呆毛、猫耳与尾巴
        breath = math.sin(t * 2.3)
        head_tilt = extra_angle
        if meme == "question":
            head_tilt += 10.5 + math.sin(t * 2.5) * 1.8
        elif meme == "stare":
            head_tilt -= 4.5
        elif meme in ("love", "milktea"):
            head_tilt += math.sin(t * 5.2) * 5.5
        elif meme == "wink":
            head_tilt += 8.5 + math.sin(t * 4.0) * 2.0
        elif meme == "peek":
            head_tilt += 11.0
        elif meme == "proud":
            head_tilt -= 6.0 + math.sin(t * 3.5) * 1.5
        elif meme == "dizzy":
            head_tilt += math.sin(t * 11.0) * 11.0
        elif meme == "beg":
            head_tilt += 9.5 + math.sin(t * 14.0) * 1.5
        elif meme == "shy":
            head_tilt -= 7.5
        elif meme == "hiss":
            head_tilt += math.sin(t * 36.0) * 2.5

        sx = extra_sx * (1.0 - breath * 0.009) * (-1.0 if facing_left else 1.0)
        sy = extra_sy * (1.0 + breath * 0.013)
        bob_y = -breath * 1.4
        if meme in ("cheer", "proud"):
            bob_y -= abs(math.sin(t * 6.5)) * (7.5 if meme == "cheer" else 4.0)
        elif meme == "milktea":
            bob_y -= abs(math.sin(t * 4.5)) * 3.0

        anchors = self._meta.get("anchors") or {}

        def norm_pt(key: str, default: tuple[float, float]) -> QPointF:
            xy = anchors.get(key) or default
            return QPointF(-draw_w / 2.0 + xy[0] * draw_w, -draw_h + xy[1] * draw_h)

        dest_rect = QRectF(-draw_w / 2.0, -draw_h, draw_w, draw_h)

        canvas = self._meta.get("canvas_size") or [draw_w, draw_h]
        part_boxes = self._meta.get("parts") or {}

        def draw_part(name: str, pix: Optional[QPixmap]) -> None:
            """部件可能是整张画布，也可能只裁剩一块（parts.<name>.box），都要画回原位。"""
            if not pix or pix.isNull():
                return
            box = (part_boxes.get(name) or {}).get("box")
            x, y, w, h = part_rect(dest_rect.x(), dest_rect.y(), draw_w, draw_h, canvas, box)
            painter.drawPixmap(QRectF(x, y, w, h), pix, QRectF(pix.rect()))

        painter.save()
        painter.translate(pivot_x, pivot_y + bob_y)

        # 1. 脚底淡淡柔和投影
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(24, 22, 54, 46))
        painter.drawEllipse(QPointF(0, 2), draw_w * 0.29, 5.2)

        painter.rotate(head_tilt)
        painter.scale(sx, sy)

        # 2. 背后独立猫尾巴（挂在主体后方，物理弹性摇摆，根部被裙摆自然遮挡零白缝！）
        if self._tail and not self._tail.isNull():
            tail_anchor = norm_pt("tail", (0.34, 0.78))
            tail_speed = 6.2 if meme in ("love", "cheer") else (1.5 if meme == "sleepy" else 2.6)
            tail_amp = 11.5 if meme in ("love", "cheer") else (3.5 if meme == "sleepy" else 6.8)
            tail_angle = math.sin(t * tail_speed) * tail_amp
            if meme == "hiss":
                tail_angle = -14.0 + math.sin(t * 32.0) * 2.2
            painter.save()
            painter.translate(tail_anchor)
            painter.rotate(tail_angle)
            painter.translate(-tail_anchor)
            draw_part("tail", self._tail)
            painter.restore()

        # 3. 高清主体（已无痕分离尾巴、呆毛与双耳尖）
        draw_part("body_base", self._body)

        # 4. 左右独立猫耳（偶发单耳抖动 + 开心软耳 + 哈气飞机耳）
        ear_mood_l = 0.0
        ear_mood_r = 0.0
        if meme in ("love", "shy", "beg"):
            ear_mood_l, ear_mood_r = -6.0, 6.0
        elif meme == "hiss":
            ear_mood_l, ear_mood_r = -9.5, 9.5
        elif meme in ("question", "peek", "wink"):
            ear_mood_l, ear_mood_r = 5.0, -3.0
        elif meme in ("proud", "cheer", "milktea"):
            ear_mood_l, ear_mood_r = 3.5, -3.5

        if self._ear_l and not self._ear_l.isNull():
            el_anchor = norm_pt("ear_left", (0.28, 0.16))
            el_angle = math.sin(t * 2.1) * 1.6 + self._ear_l_twitch + ear_mood_l
            painter.save()
            painter.translate(el_anchor)
            painter.rotate(el_angle)
            painter.translate(-el_anchor)
            draw_part("ear_left", self._ear_l)
            painter.restore()

        if self._ear_r and not self._ear_r.isNull():
            er_anchor = norm_pt("ear_right", (0.62, 0.14))
            er_angle = -math.sin(t * 2.1 + 0.5) * 1.6 + self._ear_r_twitch + ear_mood_r
            painter.save()
            painter.translate(er_anchor)
            painter.rotate(er_angle)
            painter.translate(-er_anchor)
            draw_part("ear_right", self._ear_r)
            painter.restore()

        # 5. 头顶独立物理呆毛（弹簧微颤，超级灵动！）
        if self._ahoge and not self._ahoge.isNull():
            ah_anchor = norm_pt("ahoge", (0.45, 0.11))
            ah_angle = math.sin(t * 3.4) * 5.0 - self._look_x * 4.5
            if meme in ("love", "cheer"):
                ah_angle = math.sin(t * 9.0) * 11.0
            painter.save()
            painter.translate(ah_anchor)
            painter.rotate(ah_angle)
            painter.translate(-ah_anchor)
            draw_part("ahoge", self._ahoge)
            painter.restore()

        # 6. 精细异色瞳追随鼠标 + 真实原画奶油肤色眼睑眨眼/笑眼/半眯眼
        self._paint_eyes(painter, draw_w, draw_h, meme)

        # 7. 害羞淡粉径向腮红 & 播报时真实唇形微动
        self._paint_cheeks_and_mouth(painter, draw_w, draw_h, meme)

        painter.restore()

    def _paint_eyes(self, painter: QPainter, draw_w: float, draw_h: float, meme: Optional[str]) -> None:
        eyes_cfg = self._meta.get("eyes") or {}
        skin_rgb = self._meta.get("skin_rgb") or [254, 234, 225]
        lash_rgb = self._meta.get("lash_rgb") or [76, 44, 72]
        skin_col = QColor(skin_rgb[0], skin_rgb[1], skin_rgb[2], 252)
        lash_col = QColor(lash_rgb[0], lash_rgb[1], lash_rgb[2], 240)

        # 确定眼睛闭合度与表情样式
        smile_eyes = meme in ("love", "cheer", "milktea", "proud")
        closed_eyes = meme == "sleepy"
        half_lid = 0.44 if meme == "stare" else (0.38 if meme == "crash" else 0.0)
        base_blink = 1.0 if (smile_eyes or closed_eyes) else max(self._blink_val, half_lid)

        # 视线偏移（避开极端越界，保持原画神韵）
        lx_off = self._look_x
        ly_off = self._look_y
        if meme == "shy":
            lx_off, ly_off = -0.85, 0.15
        elif meme == "question":
            lx_off, ly_off = 0.65, -0.65
        elif meme == "stare":
            lx_off, ly_off = 0.45, 0.0
        elif meme == "peek":
            lx_off, ly_off = -0.75, -0.15
        elif meme == "beg":
            lx_off, ly_off = 0.0, -0.75
        elif meme == "dizzy":
            lx_off = math.cos(self._t * 10.0) * 0.8
            ly_off = math.sin(self._t * 10.0) * 0.8

        move_mag = math.hypot(lx_off, ly_off)

        for side, iris_pix in (("left", self._iris_l), ("right", self._iris_r)):
            ecfg = eyes_cfg.get(side)
            if not ecfg:
                continue
            # 单眼 Wink：左眼变温柔弯弯笑眼，右眼保持亮晶晶大眼
            is_this_smile = smile_eyes or (meme == "wink" and side == "left")
            blink = 1.0 if is_this_smile else base_blink
            cx = -draw_w / 2.0 + ecfg["center"][0] * draw_w
            cy = -draw_h + ecfg["center"][1] * draw_h
            rx = ecfg["rx"] * draw_w
            ry = ecfg["ry"] * draw_h
            eye_rect = QRectF(cx - rx, cy - ry, rx * 2.0, ry * 2.0)

            # A. 眼球微位移追随鼠标（仅在睁眼且鼠标偏离中心时轻柔启用，居中时保持100%原画）
            if blink < 0.85 and move_mag > 0.12 and iris_pix and not iris_pix.isNull():
                painter.save()
                clip = QPainterPath()
                clip.addEllipse(eye_rect.adjusted(rx * 0.08, ry * 0.08, -rx * 0.08, -ry * 0.08))
                painter.setClipPath(clip)
                # 用极柔和暖眼白填底，防止位移露出底图重影
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(253, 248, 250, 235))
                painter.drawEllipse(eye_rect)
                shift_x = lx_off * rx * 0.24
                shift_y = ly_off * ry * 0.20
                shifted = eye_rect.translated(shift_x, shift_y)
                painter.drawPixmap(shifted, iris_pix, QRectF(iris_pix.rect()))
                painter.restore()

            # B. 真实原画奶油肤色上眼睑遮罩 + 优雅深紫弧形睫毛
            if blink > 0.03:
                painter.save()
                clip = QPainterPath()
                clip.addEllipse(eye_rect.adjusted(-rx * 0.18, -ry * 0.18, rx * 0.18, ry * 0.18))
                painter.setClipPath(clip)

                lid_h = eye_rect.height() * 1.18 * blink
                lid_rect = QRectF(eye_rect.left() - rx * 0.2, eye_rect.top() - ry * 0.18, eye_rect.width() + rx * 0.4, lid_h)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(skin_col)
                painter.drawRect(lid_rect)

                # 睫毛线：弯弯笑眼向上拱，普通眨眼/打盹向下柔和弯曲
                pen = QPen(lash_col, max(1.6, rx * 0.14))
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)

                lash_y = lid_rect.bottom() - (ry * 0.12 if blink > 0.9 else 0.0)
                lash_path = QPainterPath()
                if is_this_smile:
                    # 温柔弯弯笑眼 ^ ^
                    cy_mid = cy + ry * 0.08
                    lash_path.moveTo(cx - rx * 0.78, cy_mid + ry * 0.15)
                    lash_path.quadTo(cx, cy_mid - ry * 0.55, cx + rx * 0.78, cy_mid + ry * 0.15)
                else:
                    curve = ry * 0.28 * blink
                    lash_path.moveTo(cx - rx * 0.82, lash_y - curve * 0.35)
                    lash_path.quadTo(cx, lash_y + curve, cx + rx * 0.82, lash_y - curve * 0.35)
                painter.drawPath(lash_path)
                painter.restore()

    def _paint_cheeks_and_mouth(self, painter: QPainter, draw_w: float, draw_h: float, meme: Optional[str]) -> None:
        # 1. 害羞/开心淡粉径向渐变腮红
        if self._blush_alpha > 0.02:
            cheeks = self._meta.get("cheeks") or {}
            rx = cheeks.get("rx", 0.04) * draw_w
            ry = cheeks.get("ry", 0.016) * draw_h
            for side in ("left", "right"):
                pt = cheeks.get(side)
                if not pt:
                    continue
                cx = -draw_w / 2.0 + pt[0] * draw_w
                cy = -draw_h + pt[1] * draw_h
                grad = QRadialGradient(QPointF(cx, cy), rx)
                grad.setColorAt(0.0, QColor(255, 130, 165, int(135 * self._blush_alpha)))
                grad.setColorAt(1.0, QColor(255, 130, 165, 0))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(grad)
                painter.drawEllipse(QRectF(cx - rx, cy - ry, rx * 2.0, ry * 2.0))

        # 2. 说话时真实唇形开合（平时静默保持 100% 原画甜甜微笑）
        if self._speaking or meme in ("hiss", "stare"):
            mcfg = self._meta.get("mouth") or {}
            mc = mcfg.get("center") or [0.47, 0.40]
            mx = -draw_w / 2.0 + mc[0] * draw_w
            my = -draw_h + mc[1] * draw_h
            mrx = mcfg.get("rx", 0.036) * draw_w
            mry = mcfg.get("ry", 0.02) * draw_h

            skin_rgb = self._meta.get("skin_rgb") or [254, 234, 225]
            lash_rgb = self._meta.get("lash_rgb") or [76, 44, 72]

            # 先用原画奶油肤色柔和覆盖原静态嘴，再绘制动态嘴型
            painter.save()
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(skin_rgb[0], skin_rgb[1], skin_rgb[2], 248))
            painter.drawEllipse(QRectF(mx - mrx * 1.15, my - mry * 1.05, mrx * 2.3, mry * 2.1))

            if meme == "stare":
                pen = QPen(QColor(lash_rgb[0], lash_rgb[1], lash_rgb[2], 220), 1.5)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(pen)
                painter.drawLine(QPointF(mx - mrx * 0.55, my), QPointF(mx + mrx * 0.55, my))
            else:
                open_ratio = 0.85 if meme == "hiss" else (0.28 + 0.62 * abs(math.sin(self._t * 11.5)))
                mh = max(1.6, mry * 1.25 * open_ratio)
                mw = mrx * (0.95 if meme == "hiss" else (0.62 + 0.22 * open_ratio))
                painter.setPen(QPen(QColor(lash_rgb[0], lash_rgb[1], lash_rgb[2], 210), 1.2))
                painter.setBrush(QColor(236, 134, 146, 235))
                painter.drawRoundedRect(QRectF(mx - mw, my - mh * 0.45, mw * 2.0, mh), mh * 0.45, mh * 0.45)
            painter.restore()


