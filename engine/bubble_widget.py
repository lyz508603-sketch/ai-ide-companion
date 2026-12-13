"""头顶气泡组件：支持文字 + 表情包（图片/GIF/WebP 或 Emoji），点击可唤回反重力前台。"""

from __future__ import annotations

import ctypes
import math
import sys
from pathlib import Path
from typing import Optional

from PyQt6.QtCore import QPoint, QPointF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QLinearGradient,
    QMovie,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from slot_loader import StickerVisual


class BubbleWidget(QWidget):
    clicked = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))

        self._urgent = False
        self._twinkle_phase = 0.0
        self._movie: Optional[QMovie] = None
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide)

        self._twinkle_timer = QTimer(self)
        self._twinkle_timer.timeout.connect(self._tick_twinkle)
        self._twinkle_timer.start(80)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 20)
        layout.setSpacing(9)

        self._sticker_label = QLabel(self)
        self._sticker_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._sticker_label.setFixedSize(64, 64)
        self._sticker_label.hide()

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(3)

        self._title_label = QLabel(self)
        self._title_label.setWordWrap(True)
        self._title_label.setMaximumWidth(255)
        self._title_label.setFont(QFont("Microsoft YaHei UI", 8, QFont.Weight.Bold))
        self._title_label.setStyleSheet("color: #B9D0FF; background: transparent;")
        self._title_label.hide()

        self._text_label = QLabel(self)
        self._text_label.setWordWrap(True)
        self._text_label.setMaximumWidth(255)
        self._text_label.setFont(QFont("Microsoft YaHei UI", 9))
        self._text_label.setStyleSheet("color: #F4F6FF; background: transparent;")

        text_col.addWidget(self._title_label)
        text_col.addWidget(self._text_label)

        layout.addWidget(self._sticker_label, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(text_col)

        self.setMaximumWidth(332)
        self.hide()

    def _tick_twinkle(self) -> None:
        if not self.isVisible():
            return
        self._twinkle_phase = (self._twinkle_phase + 0.16) % math.tau
        self.update()

    def show_message(
        self,
        text: str,
        anchor_top_center: QPoint,
        sticker: Optional[StickerVisual] = None,
        urgent: bool = False,
        duration_ms: Optional[int] = None,
        title: Optional[str] = None,
    ) -> None:
        if not text and not sticker and not title:
            return

        self._urgent = urgent
        self._set_sticker(sticker)

        if title:
            self._title_label.setText(f"✦ {title}")
            self._title_label.setStyleSheet(
                "color: #FFE082; background: transparent; font-weight: 700;"
                if urgent
                else "color: #B9D0FF; background: transparent; font-weight: 700;"
            )
            self._title_label.show()
        else:
            self._title_label.hide()

        self._text_label.setText(text or "")
        self._text_label.setStyleSheet(
            "color: #FFFDF4; background: transparent; font-weight: 600;"
            if urgent
            else "color: #F3F6FF; background: transparent;"
        )

        self.adjustSize()
        self.reposition(anchor_top_center)
        self.show()
        self.raise_()
        if sys.platform == "win32":
            try:
                ctypes.windll.user32.SetWindowPos(
                    int(self.winId()), -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0040
                )
            except Exception:
                pass
        self.update()

        timeout = duration_ms if duration_ms is not None else (10500 if urgent else 7000)
        self._hide_timer.start(timeout)

    def reposition(self, anchor_top_center: QPoint) -> None:
        screen = self.screen()
        x = anchor_top_center.x() - self.width() // 2
        y = anchor_top_center.y() - self.height() - 4
        if screen:
            geo = screen.availableGeometry()
            x = max(geo.left() + 8, min(x, geo.right() - self.width() - 8))
            if y < geo.top() + 8:
                y = anchor_top_center.y() + 8
        self.move(x, y)

    def _set_sticker(self, sticker: Optional[StickerVisual]) -> None:
        if self._movie:
            self._movie.stop()
            self._movie = None
        self._sticker_label.clear()

        if not sticker:
            self._sticker_label.hide()
            return

        asset: Optional[Path] = sticker.asset_path
        if asset and asset.is_file():
            ext = asset.suffix.lower()
            if ext in (".gif", ".webp"):
                movie = QMovie(str(asset))
                movie.setScaledSize(QSize(64, 64))
                self._movie = movie
                self._sticker_label.setMovie(movie)
                movie.start()
            else:
                pix = QPixmap(str(asset)).scaled(
                    64,
                    64,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                self._sticker_label.setPixmap(pix)
            self._sticker_label.show()
            return

        if sticker.fallback_emoji:
            self._sticker_label.setFont(QFont("Segoe UI Emoji", 18))
            self._sticker_label.setText(sticker.fallback_emoji)
            self._sticker_label.show()
        else:
            self._sticker_label.hide()

    def enterEvent(self, event) -> None:
        self._hide_timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hide_timer.start(3500)
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            self.hide()
            event.accept()
            return
        super().mousePressEvent(event)

    @staticmethod
    def _draw_four_point_star(
        painter: QPainter,
        cx: float,
        cy: float,
        outer_r: float,
        color: QColor,
    ) -> None:
        inner_r = outer_r * 0.34
        path = QPainterPath()
        pts = [
            QPointF(cx, cy - outer_r),
            QPointF(cx + inner_r, cy - inner_r),
            QPointF(cx + outer_r, cy),
            QPointF(cx + inner_r, cy + inner_r),
            QPointF(cx, cy + outer_r),
            QPointF(cx - inner_r, cy + inner_r),
            QPointF(cx - outer_r, cy),
            QPointF(cx - inner_r, cy - inner_r),
        ]
        path.moveTo(pts[0])
        for pt in pts[1:]:
            path.lineTo(pt)
        path.closeSubpath()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawPath(path)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = self.rect().adjusted(3, 3, -3, -11)
        radius = 14.0

        path = QPainterPath()
        path.addRoundedRect(rect.toRectF(), radius, radius)

        # 底部指向桌宠的小尖角
        cx = self.width() / 2.0
        bottom = rect.bottom()
        path.moveTo(cx - 7, bottom)
        path.lineTo(cx, bottom + 8)
        path.lineTo(cx + 7, bottom)
        path.closeSubpath()

        # 星空深蓝紫渐变背景
        bg_grad = QLinearGradient(rect.left(), rect.top(), rect.right(), rect.bottom())
        if self._urgent:
            bg_grad.setColorAt(0.0, QColor(34, 28, 72, 245))
            bg_grad.setColorAt(0.55, QColor(54, 34, 96, 245))
            bg_grad.setColorAt(1.0, QColor(78, 36, 98, 245))
        else:
            bg_grad.setColorAt(0.0, QColor(22, 27, 58, 238))
            bg_grad.setColorAt(0.55, QColor(38, 35, 82, 238))
            bg_grad.setColorAt(1.0, QColor(52, 42, 98, 238))

        # 流光边框渐变
        border_grad = QLinearGradient(rect.left(), rect.top(), rect.right(), rect.bottom())
        if self._urgent:
            border_grad.setColorAt(0.0, QColor(255, 214, 102, 245))
            border_grad.setColorAt(0.5, QColor(255, 148, 194, 240))
            border_grad.setColorAt(1.0, QColor(166, 178, 255, 245))
        else:
            border_grad.setColorAt(0.0, QColor(142, 186, 255, 225))
            border_grad.setColorAt(0.5, QColor(196, 152, 255, 220))
            border_grad.setColorAt(1.0, QColor(255, 176, 226, 220))

        painter.setBrush(bg_grad)
        painter.setPen(QPen(border_grad, 1.8))
        painter.drawPath(path)

        # 裁切到气泡内部，绘制柔和星云光晕、星尘与闪烁四芒星
        painter.save()
        painter.setClipPath(path)

        # 右上角柔和星云高光
        nebula = QColor(186, 148, 255, 42 if not self._urgent else 62)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(nebula)
        painter.drawEllipse(QPointF(rect.right() - 22, rect.top() + 10), 34, 22)

        # 细碎星尘点
        dust_specs = [
            (0.14, 0.22, 1.2, 0.0),
            (0.32, 0.82, 1.1, 1.3),
            (0.68, 0.18, 1.3, 2.4),
            (0.84, 0.76, 1.2, 3.6),
            (0.92, 0.34, 1.0, 4.7),
            (0.52, 0.88, 1.0, 5.2),
        ]
        for rx, ry, r, offset in dust_specs:
            alpha = int(110 + 95 * (0.5 + 0.5 * math.sin(self._twinkle_phase + offset)))
            painter.setBrush(QColor(235, 242, 255, alpha))
            painter.drawEllipse(
                QPointF(rect.left() + rect.width() * rx, rect.top() + rect.height() * ry),
                r,
                r,
            )

        # Gemini 风格四芒星（随呼吸相位轻轻闪烁）
        star_specs = [
            (rect.right() - 15, rect.top() + 13, 5.2, 0.0),
            (rect.right() - 28, rect.top() + 21, 3.0, 1.8),
            (rect.left() + 15, rect.bottom() - 12, 3.6, 3.2),
        ]
        for sx, sy, sr, offset in star_specs:
            pulse = 0.5 + 0.5 * math.sin(self._twinkle_phase + offset)
            alpha = int(140 + 115 * pulse)
            star_color = (
                QColor(255, 224, 128, alpha)
                if self._urgent
                else QColor(208, 226, 255, alpha)
            )
            self._draw_four_point_star(painter, sx, sy, sr * (0.85 + 0.22 * pulse), star_color)

        painter.restore()
