"""Transparent, click-through annotation layer.

Gubby draws arrows, highlight boxes, circles and floating captions directly on
top of the user's screen without ever stealing a click. The window is
transparent for input at the Qt level and additionally flagged at the OS level
(Windows ``WS_EX_TRANSPARENT``, macOS ``ignoresMouseEvents``), which is what
makes the layer safe to leave visible while the agent works.

Coordinates come from the captured frame; they are converted to screen space
using the geometry of the monitor that is being streamed.
"""

from __future__ import annotations

import math
import sys
import time
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import QWidget

from ui import theme


# --------------------------------------------------------------------------
# Annotation model
# --------------------------------------------------------------------------
@dataclass
class Annotation:
    kind: str  # arrow | box | circle | label
    points: Tuple[float, ...] = ()
    text: str = ""
    created_at: float = field(default_factory=time.time)
    ttl: float = 7.0
    color: str = theme.SKY

    def age(self) -> float:
        return time.time() - self.created_at

    def alive(self) -> bool:
        return self.age() < self.ttl

    def progress(self) -> float:
        """Draw-on progress (0..1) during the first 220 ms."""
        return min(1.0, self.age() / 0.22)

    def opacity(self) -> float:
        age = self.age()
        if age > self.ttl - 0.8:
            return max(0.0, (self.ttl - age) / 0.8)
        return 1.0


class AnnotationOverlay(QWidget):
    """Full-screen click-through canvas for the agent's visual guidance."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        # macOS hides Tool windows when the app loses focus, which would make
        # annotations vanish exactly while the user works elsewhere.
        base = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        base |= Qt.WindowType.Window if sys.platform == "darwin" else Qt.WindowType.Tool
        self.setWindowFlags(base)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setWindowTitle("Gubby Dive Overlay")

        self._annotations: List[Annotation] = []
        self._frame_size: Tuple[int, int] = (0, 0)
        self._screen_rect: Tuple[int, int, int, int] = (0, 0, 0, 0)
        self._pinned = False
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)
        self._visible = False
        self._enable_click_through()
        self._sync_geometry()

    # ---------------------------------------------------------------- flags
    def _enable_click_through(self) -> None:
        if sys.platform.startswith("win"):
            try:
                import ctypes

                hwnd = int(self.winId())
                user32 = ctypes.windll.user32  # type: ignore[attr-defined]
                ex_style = user32.GetWindowLongW(hwnd, -20)
                ws_ex_transparent = 0x00000020
                ws_ex_layered = 0x00080000
                ws_ex_noactivate = 0x08000000
                ws_ex_toolwindow = 0x00000080
                user32.SetWindowLongW(
                    hwnd, -20, ex_style | ws_ex_transparent | ws_ex_layered
                    | ws_ex_noactivate | ws_ex_toolwindow
                )
            except Exception:
                pass
        elif sys.platform == "darwin":
            try:
                import objc  # type: ignore
                from AppKit import NSWindow  # type: ignore

                ns_view = objc.objc_object(c_void_p=int(self.winId()))
                ns_window = ns_view.window()
                if isinstance(ns_window, NSWindow):
                    ns_window.setIgnoresMouseEvents_(True)
                    ns_window.setLevel_(1025)
            except Exception:
                pass

    # ------------------------------------------------------------- geometry
    def _sync_geometry(self) -> None:
        if self._pinned:
            return
        screens = QGuiApplication.screens()
        if not screens:
            return
        union = screens[0].geometry()
        for screen in screens[1:]:
            union = union.united(screen.geometry())
        self.setGeometry(union)
        self._screen_rect = (union.x(), union.y(), union.width(), union.height())

    def set_monitor_geometry(self, left: int, top: int, width: int, height: int) -> None:
        """Map annotations onto one specific monitor."""
        self._pinned = True
        self._screen_rect = (int(left), int(top), max(1, int(width)), max(1, int(height)))
        self.setGeometry(int(left), int(top), max(1, int(width)), max(1, int(height)))

    def reset_pinned_geometry(self) -> None:
        self._pinned = False
        self._sync_geometry()

    def set_frame_size(self, width: int, height: int) -> None:
        """Frame the coordinates refer to; non-positive sizes keep the previous one."""
        width, height = int(width), int(height)
        if width <= 0 or height <= 0:
            return
        self._frame_size = (width, height)

    def _to_screen(self, x: float, y: float) -> QPointF:
        if not self._frame_size[0] or not self._frame_size[1]:
            return QPointF(x, y)
        sx = self.width() / self._frame_size[0]
        sy = self.height() / self._frame_size[1]
        return QPointF(x * sx, y * sy)

    # ------------------------------------------------------------- drawing
    def show_arrow(self, x1: float, y1: float, x2: float, y2: float,
                   label: str = "", ttl: float = 7.0) -> None:
        self._add(Annotation("arrow", (x1, y1, x2, y2), label, ttl=ttl))

    def show_box(self, x: float, y: float, width: float, height: float,
                 label: str = "", ttl: float = 7.0) -> None:
        self._add(Annotation("box", (x, y, width, height), label, ttl=ttl, color=theme.ORANGE))

    def show_circle(self, cx: float, cy: float, radius: float,
                    label: str = "", ttl: float = 7.0) -> None:
        self._add(Annotation("circle", (cx, cy, radius), label, ttl=ttl))

    def show_label(self, text: str, x: float, y: float, ttl: float = 6.0) -> None:
        self._add(Annotation("label", (x, y), text, ttl=ttl))

    def draw_annotations(self, items: Iterable[Dict[str, Any]]) -> None:
        """Accept the loose JSON schema produced by the model."""
        for item in items:
            if not isinstance(item, dict):
                continue
            kind = str(item.get("type", item.get("kind", ""))).lower()
            label = str(item.get("label") or item.get("text") or "")
            try:
                if kind in ("arrow", "seta"):
                    self.show_arrow(
                        float(item.get("x1", item.get("from_x", 0))),
                        float(item.get("y1", item.get("from_y", 0))),
                        float(item.get("x2", item.get("to_x", 0))),
                        float(item.get("y2", item.get("to_y", 0))),
                        label,
                    )
                elif kind in ("box", "retangulo", "caixa", "highlight"):
                    self.show_box(
                        float(item.get("x", 0)),
                        float(item.get("y", 0)),
                        float(item.get("width", item.get("w", 160))),
                        float(item.get("height", item.get("h", 90))),
                        label,
                    )
                elif kind in ("circle", "circulo"):
                    self.show_circle(
                        float(item.get("x", item.get("cx", 0))),
                        float(item.get("y", item.get("cy", 0))),
                        float(item.get("radius", item.get("r", 70))),
                        label,
                    )
                elif kind in ("label", "legenda", "caption"):
                    self.show_label(
                        label,
                        float(item.get("x", 40)),
                        float(item.get("y", 40)),
                    )
            except (TypeError, ValueError):
                continue

    def clear(self) -> None:
        self._annotations.clear()
        self.hide()
        self._timer.stop()

    def clear_annotations(self) -> None:
        self._annotations.clear()
        self.update()
        if not self._annotations:
            self.hide()
            self._timer.stop()

    def reveal(self) -> None:
        self._sync_geometry()
        self.show()
        self.raise_()
        self._timer.start()

    # -------------------------------------------------------------- internal
    def _add(self, annotation: Annotation) -> None:
        self._annotations = [item for item in self._annotations if item.alive()]
        self._annotations.append(annotation)
        if len(self._annotations) > 12:
            self._annotations = self._annotations[-12:]
        self.reveal()

    def _tick(self) -> None:
        self._annotations = [item for item in self._annotations if item.alive()]
        if not self._annotations:
            self._timer.stop()
            self.hide()
            return
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        if not self._annotations:
            return
        painter = QPainter(self)
        painter.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
            | QPainter.RenderHint.TextAntialiasing
        )
        for annotation in self._annotations:
            painter.setOpacity(annotation.opacity())
            if annotation.kind == "arrow":
                self._paint_arrow(painter, annotation)
            elif annotation.kind == "box":
                self._paint_box(painter, annotation)
            elif annotation.kind == "circle":
                self._paint_circle(painter, annotation)
            else:
                self._paint_label(painter, annotation)
        painter.end()

    # ------------------------------------------------------------- painters
    def _paint_arrow(self, painter: QPainter, annotation: Annotation) -> None:
        x1, y1, x2, y2 = annotation.points
        start = self._to_screen(x1, y1)
        end = self._to_screen(x2, y2)
        progress = annotation.progress()
        tip = QPointF(
            start.x() + (end.x() - start.x()) * progress,
            start.y() + (end.y() - start.y()) * progress,
        )

        shadow = QPen(QColor(0, 0, 0, 62), 8.0)
        shadow.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(shadow)
        painter.drawLine(start, tip)

        pen = QPen(QColor(annotation.color), 4.4)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawLine(start, tip)

        angle = math.atan2(end.y() - start.y(), end.x() - start.x())
        head = 21.0 * min(1.0, progress + 0.15)
        left = QPointF(
            tip.x() - head * math.cos(angle - math.pi / 7),
            tip.y() - head * math.sin(angle - math.pi / 7),
        )
        right = QPointF(
            tip.x() - head * math.cos(angle + math.pi / 7),
            tip.y() - head * math.sin(angle + math.pi / 7),
        )
        head_path = QPainterPath(tip)
        head_path.lineTo(left)
        head_path.lineTo(right)
        head_path.closeSubpath()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(annotation.color))
        painter.drawPath(head_path)

        if annotation.text:
            self._paint_chip(painter, annotation.text, tip + QPointF(12, -14), annotation.color)

    def _paint_box(self, painter: QPainter, annotation: Annotation) -> None:
        x, y, width, height = annotation.points
        top_left = self._to_screen(x, y)
        bottom_right = self._to_screen(x + width, y + height)
        rect = QRectF(top_left, bottom_right)
        progress = annotation.progress()
        animated = QRectF(
            rect.x() + rect.width() * (1 - progress) / 2,
            rect.y() + rect.height() * (1 - progress) / 2,
            rect.width() * progress,
            rect.height() * progress,
        )

        fill = QColor(annotation.color)
        fill.setAlpha(26)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawRoundedRect(animated, 12, 12)

        pen = QPen(QColor(annotation.color), 2.6)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(animated, 12, 12)

        if annotation.text:
            self._paint_chip(painter, annotation.text, animated.topLeft() + QPointF(6, -30),
                             annotation.color)

    def _paint_circle(self, painter: QPainter, annotation: Annotation) -> None:
        cx, cy, radius = annotation.points
        center = self._to_screen(cx, cy)
        scaled = radius * (self.width() / max(1, self._frame_size[0]) or 1.0)
        progress = annotation.progress()
        pulse = 1.0 + 0.06 * math.sin(annotation.age() * 6.0)

        for factor, alpha in ((1.28, 40), (1.0, 230)):
            color = QColor(annotation.color)
            color.setAlpha(alpha)
            pen = QPen(color, 2.6 if factor == 1.0 else 1.4)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            r = scaled * factor * progress * pulse
            painter.drawEllipse(center, r, r)

        if annotation.text:
            self._paint_chip(painter, annotation.text,
                             center + QPointF(0, -scaled * pulse - 34), annotation.color)

    def _paint_label(self, painter: QPainter, annotation: Annotation) -> None:
        x, y = annotation.points
        anchor = self._to_screen(x, y)
        self._paint_chip(painter, annotation.text, anchor, annotation.color)

    def _paint_chip(self, painter: QPainter, text: str, anchor: QPointF, color: str) -> None:
        font = QFont(theme.app_font(13, QFont.Weight.DemiBold))
        painter.setFont(font)
        metrics = painter.fontMetrics()
        max_width = 380
        text = metrics.elidedText(text, Qt.TextElideMode.ElideRight, max_width)
        text_rect = metrics.boundingRect(text)
        padding_x, padding_y = 13, 8
        width = text_rect.width() + padding_x * 2
        height = text_rect.height() + padding_y * 2
        chip = QRectF(anchor.x(), anchor.y() - height, width, height)
        screen = QRectF(0, 0, self.width(), self.height())
        if chip.right() > screen.right() - 8:
            chip.moveRight(screen.right() - 8)
        if chip.left() < 8:
            chip.moveLeft(8)
        if chip.top() < 8:
            chip.moveTop(anchor.y() + 10)
        if chip.bottom() > screen.bottom() - 8:
            chip.moveBottom(screen.bottom() - 8)

        gradient = QLinearGradient(chip.topLeft(), chip.bottomRight())
        base = QColor(color)
        gradient.setColorAt(0.0, QColor(base.red(), base.green(), base.blue(), 244))
        gradient.setColorAt(1.0, QColor(base.darker(135).red(), base.darker(135).green(),
                                        base.darker(135).blue(), 244))
        painter.setPen(QPen(QColor(255, 255, 255, 46), 1.0))
        painter.setBrush(gradient)
        painter.drawRoundedRect(chip, 10, 10)

        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(chip.adjusted(padding_x, 0, -padding_x, 0),
                         int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), text)


def demo_annotations(overlay: AnnotationOverlay) -> None:
    """Small helper used by ``--demo-overlay`` to preview the drawing style."""
    overlay.set_frame_size(1920, 1080)
    overlay.show_arrow(300, 800, 900, 380, "Clique aqui")
    overlay.show_box(820, 300, 420, 180, "Campo de busca")
    overlay.show_circle(1500, 700, 90, "Arraste isto")
    overlay.show_label("Estou te guiando na tela", 120, 160)


def screen_union_geometry() -> Tuple[int, int, int, int]:
    screens = QGuiApplication.screens()
    if not screens:
        return (0, 0, 0, 0)
    union = screens[0].geometry()
    for screen in screens[1:]:
        union = union.united(screen.geometry())
    return (union.x(), union.y(), union.width(), union.height())
