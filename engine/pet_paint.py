"""桌宠的纯绘制函数：星星粒子、状态小特效、占位宠物、底部状态药丸。

这些函数不持有任何窗口状态，只接受参数、往 painter 上画。抽出来的理由：
它们是整个窗口里最「看图改效果」的部分，独立成文件后调整视觉不必再碰状态机。
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen

from slot_loader import StateVisual

TEXT_FONT = "Microsoft YaHei UI"


def draw_sparkle(painter: QPainter, x: float, y: float, r: float, color: QColor) -> None:
    """四芒星（星空粒子的基本形状）。"""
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


def paint_status_fx(
    painter: QPainter,
    fx_id: Optional[str],
    anim_time: float,
    width: int,
    canvas_pad: int,
) -> None:
    """在桌宠头顶/身侧绘制轻量漫画小特效，让用户扫一眼就知道 AI 在干啥。"""
    if not fx_id:
        return
    t = anim_time
    cx = width * 0.74
    cy = canvas_pad + 26.0 + math.sin(t * 3.5) * 3.5

    painter.save()
    if fx_id == "thinking_ring":
        pen = QPen(QColor(196, 178, 255, 235), 2.2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        start_deg = int((-t * 280.0) % 360) * 16
        painter.drawArc(QRectF(cx - 12, cy - 12, 24, 24), start_deg, 240 * 16)
        painter.setPen(QColor(235, 226, 255, 245))
        painter.setFont(QFont(TEXT_FONT, 10, QFont.Weight.Bold))
        painter.drawText(QRectF(cx - 12, cy - 12, 24, 24), Qt.AlignmentFlag.AlignCenter, "?")
    elif fx_id == "coding_sparks":
        painter.setPen(QColor(138, 214, 255, 240))
        painter.setFont(QFont("Consolas", 11, QFont.Weight.Bold))
        painter.drawText(QPointF(cx - 14, cy + 4), "</>")
        draw_sparkle(painter, cx + 14, cy - 6, 4.5 + math.sin(t * 7.0) * 1.2, QColor(255, 224, 130, 230))
    elif fx_id == "bell":
        painter.setPen(QColor(255, 214, 102, 250))
        painter.setFont(QFont(TEXT_FONT, 14, QFont.Weight.Bold))
        painter.drawText(QPointF(cx - 8, cy + 6), "!")
        draw_sparkle(painter, cx + 10, cy - 8, 5.2, QColor(255, 232, 148, 240))
    elif fx_id == "anger":
        # 漫画红色怒筋
        painter.setPen(QPen(QColor(255, 86, 108, 245), 2.6))
        s = 6.5 + math.sin(t * 14.0) * 1.2
        painter.drawArc(QRectF(cx - s * 2, cy - s * 2, s * 1.6, s * 1.6), -90 * 16, 90 * 16)
        painter.drawArc(QRectF(cx + s * 0.4, cy - s * 2, s * 1.6, s * 1.6), 180 * 16, 90 * 16)
        painter.drawArc(QRectF(cx - s * 2, cy + s * 0.4, s * 1.6, s * 1.6), 0 * 16, 90 * 16)
        painter.drawArc(QRectF(cx + s * 0.4, cy + s * 0.4, s * 1.6, s * 1.6), 90 * 16, 90 * 16)
    elif fx_id == "sweat_lines":
        # 漫画额头三条无语黑线 |||
        painter.setPen(QPen(QColor(156, 178, 235, 235), 2.2))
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
        painter.setFont(QFont(TEXT_FONT, 13, QFont.Weight.Bold))
        painter.drawText(QPointF(cx - 8, cy + 4), "♥")
        painter.setFont(QFont(TEXT_FONT, 9, QFont.Weight.Bold))
        painter.drawText(QPointF(cx + 8, cy - 8), "♥")
    elif fx_id == "question":
        painter.setPen(QColor(200, 186, 255, 245))
        painter.setFont(QFont(TEXT_FONT, 15, QFont.Weight.Bold))
        painter.drawText(QPointF(cx - 6, cy + 6), "?")
    elif fx_id == "storm":
        painter.setPen(QColor(255, 198, 92, 245))
        painter.setFont(QFont(TEXT_FONT, 14, QFont.Weight.Bold))
        painter.drawText(QPointF(cx - 8, cy + 6), "⚡")
    elif fx_id == "sparkles":
        draw_sparkle(painter, cx, cy - 4, 6.0, QColor(255, 230, 136, 245))
        draw_sparkle(painter, cx - 12, cy + 6, 4.2, QColor(186, 220, 255, 235))
    elif fx_id == "zzz":
        painter.setPen(QColor(186, 212, 255, 230))
        painter.setFont(QFont(TEXT_FONT, 11, QFont.Weight.Bold))
        painter.drawText(QPointF(cx - 6, cy + 4), "Zzz")
    painter.restore()


def paint_placeholder_pet(
    painter: QPainter,
    width: int,
    skin_height: int,
    st_visual: StateVisual,
    float_y: float,
) -> None:
    """没有图片/骨骼资源时的占位形象（渐变圆 + 颜文字），保证任何皮肤包都能启动。"""
    cx = width / 2.0
    cy = skin_height / 2.0 + float_y
    radius = min(width, skin_height) * 0.36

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
    painter.setFont(QFont(TEXT_FONT, 11, QFont.Weight.Bold))
    painter.drawText(
        QRectF(cx - radius, cy - 14, radius * 2, 28),
        Qt.AlignmentFlag.AlignCenter,
        st_visual.kaomoji,
    )


STATUS_PALETTE = {
    "thinking": ("思考中", "#A87BFF"),
    "working": ("执行中", "#2EC5FF"),
    "done": ("已响应", "#34D399"),
    "waiting_confirm": ("等确认", "#FFB84D"),
    "quota_low": ("告急", "#FF5E6C"),
    "error": ("报错", "#FF5E6C"),
    "sleep": ("打盹", "#7E8BC9"),
    "idle": ("待机", "#6E7BFF"),
}

_ACTIVE_STATUSES = ("thinking", "working", "done", "waiting_confirm", "quota_low", "error")


def paint_status_footer(
    painter: QPainter,
    *,
    width: int,
    height: int,
    status: str,
    phase_label: str,
    task_progress: Optional[Dict[str, Any]],
    token_usage: Optional[Dict[str, Any]],
    anim_time: float,
    st_visual: StateVisual,
) -> None:
    """底部状态药丸：颜色区分阶段，进度做底条，右侧挂本轮 Token 与缓存命中。"""
    pill_w = width - 24
    pill_h = 20
    pill_x = 12
    pill_y = height - pill_h - 2

    default_lbl, theme_hex = STATUS_PALETTE.get(status, (st_visual.label, st_visual.color))
    theme_col = QColor(theme_hex)

    bg_col = QColor(20, 24, 38, 222)
    border_col = QColor(theme_col)
    border_col.setAlpha(215 if status in _ACTIVE_STATUSES else 110)
    painter.setPen(QPen(border_col, 1.35))
    painter.setBrush(bg_col)
    painter.drawRoundedRect(QRectF(pill_x, pill_y, pill_w, pill_h), 10, 10)

    tint = QColor(theme_col)
    tint.setAlpha(52 if status in ("thinking", "working", "done", "waiting_confirm") else 24)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(tint)
    painter.drawRoundedRect(QRectF(pill_x + 1, pill_y + 1, pill_w - 2, pill_h - 2), 9, 9)

    base_label = phase_label or default_lbl
    if base_label in ("待机中",):
        base_label = "待机"
    if len(base_label) > 5:
        base_label = base_label[:5]
    suffix_parts: List[str] = []

    if task_progress and task_progress.get("total"):
        done = int(task_progress.get("done", 0))
        total = max(1, int(task_progress.get("total", 1)))
        ratio = max(0.0, min(1.0, done / total))
        bar_color = QColor(theme_col)
        bar_color.setAlpha(110)
        painter.setBrush(bar_color)
        painter.drawRoundedRect(QRectF(pill_x + 2, pill_y + 2, (pill_w - 4) * ratio, pill_h - 4), 8, 8)

    if token_usage:
        cur_k = token_usage.get("total_tokens", 0) / 1000.0
        c_hit = token_usage.get("conv_hit_rate", token_usage.get("cache_hit_rate", 0.0))
        if cur_k > 0:
            suffix_parts.append(f"{cur_k:.1f}k" if cur_k < 100 else f"{cur_k:.0f}k")
        if c_hit > 0:
            suffix_parts.append(f"命{int(round(c_hit))}%")

    label_text = f"{base_label} · {' · '.join(suffix_parts)}" if suffix_parts else base_label

    # 左侧强视觉标识：干活/思考=旋转星轨，其他=状态色小圆点
    text_left = pill_x + 16
    ind_cx = pill_x + 11.0
    ind_cy = pill_y + pill_h / 2.0
    if status in ("working", "thinking"):
        spin_r = 4.8
        pen = QPen(theme_col, 2.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        speed = 380.0 if status == "working" else 210.0
        start_deg = int((-anim_time * speed) % 360) * 16
        painter.drawArc(QRectF(ind_cx - spin_r, ind_cy - spin_r, spin_r * 2, spin_r * 2), start_deg, 220 * 16)
    else:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme_col)
        painter.drawEllipse(QPointF(ind_cx, ind_cy), 3.6, 3.6)

    painter.setPen(QColor("#F8FAFF"))
    font = QFont(TEXT_FONT)
    font.setPointSizeF(7.5)
    font.setWeight(QFont.Weight.DemiBold)
    painter.setFont(font)
    painter.drawText(
        QRectF(text_left, pill_y, pill_x + pill_w - text_left, pill_h),
        Qt.AlignmentFlag.AlignCenter,
        label_text,
    )
