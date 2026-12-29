"""Logo loading and painting for Gubby Dive.

The whole brand identity of the app hangs on a single external file:

    assets/gubby_logo.png

Everything else (buttons, rings, windows, tray) is vector drawn in
``ui/logos.py``. This module loads the user's logo with high quality smooth
scaling, crops it into a crisp circle and provides a clean generated fallback
when the file is missing, so a first launch never shows a broken image.
"""

from __future__ import annotations

import os
import shutil
import time
from typing import Optional

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import QWidget

from config.settings_manager import DEFAULT_LOGO_RELATIVE, APP_DIR
from ui import theme
from ui.logos import draw_pixmap, pixmap_logical_size

ASSETS_DIR = os.path.join(APP_DIR, "assets")
DEFAULT_LOGO_PATH = os.path.join(APP_DIR, DEFAULT_LOGO_RELATIVE)
SUPPORTED_LOGO_FILTER = "Imagens (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.tif *.tiff *.ico)"


# --------------------------------------------------------------------------
# Path + persistence helpers
# --------------------------------------------------------------------------
def ensure_assets_dir() -> str:
    os.makedirs(ASSETS_DIR, exist_ok=True)
    return ASSETS_DIR


def logo_exists(path: Optional[str] = None) -> bool:
    candidate = path or DEFAULT_LOGO_PATH
    return bool(candidate) and os.path.isfile(candidate)


def save_logo(source_path: str, destination: Optional[str] = None) -> str:
    """Copy ``source_path`` into the assets folder as ``gubby_logo.png``.

    Any format Qt can read is converted to PNG so the rest of the app always
    deals with a predictable, lossless file.
    """
    if not source_path or not os.path.isfile(source_path):
        raise FileNotFoundError(source_path)
    target = destination or DEFAULT_LOGO_PATH
    ensure_assets_dir()

    image = QImage(source_path)
    if image.isNull():
        # Unknown format for Qt: keep the original bytes.
        shutil.copyfile(source_path, target)
        return target

    if image.width() != image.height():
        side = min(image.width(), image.height())
        image = image.copy(
            (image.width() - side) // 2, (image.height() - side) // 2, side, side
        )
    if image.width() > 1024:
        image = image.scaled(
            1024,
            1024,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    if not image.save(target, "PNG"):
        shutil.copyfile(source_path, target)
    return target


# --------------------------------------------------------------------------
# Painting helpers
# --------------------------------------------------------------------------
def _placeholder_pixmap(size: int, pixel_ratio: float = 2.0) -> QPixmap:
    """Clean generated emblem used until the user picks a logo."""
    side = max(16, int(size * pixel_ratio))
    pixmap = QPixmap(side, side)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

    gradient = QLinearGradient(0, 0, side, side)
    gradient.setColorAt(0.0, QColor(theme.SKY_LIGHT))
    gradient.setColorAt(1.0, QColor(theme.SKY_DEEP))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(gradient)
    painter.drawEllipse(QRectF(0, 0, side, side))

    # Soft top-left highlight so the badge does not look flat.
    shine = QRadialGradient(QPointF(side * 0.32, side * 0.28), side * 0.7)
    shine.setColorAt(0.0, QColor(255, 255, 255, 46))
    shine.setColorAt(1.0, QColor(255, 255, 255, 0))
    painter.setBrush(shine)
    painter.drawEllipse(QRectF(0, 0, side, side))

    # Parachute canopy: three ribs leaving a G monogram below.
    canopy = QPainterPath()
    canopy.moveTo(side * 0.14, side * 0.47)
    canopy.cubicTo(side * 0.18, side * 0.1, side * 0.82, side * 0.1, side * 0.86, side * 0.47)
    canopy.closeSubpath()
    painter.setBrush(QColor(255, 255, 255, 240))
    painter.drawPath(canopy)

    # Ribs stay inside the canopy silhouette, like a real parachute.
    painter.save()
    painter.setClipPath(canopy)
    painter.setPen(QPen(QColor(theme.ORANGE), max(1.2, side * 0.055)))
    for offset in (0.33, 0.5, 0.67):
        painter.drawLine(
            QPointF(side * offset, side * 0.1),
            QPointF(side * offset, side * 0.5),
        )
    painter.restore()

    font = QFont(theme.app_font(max(10, int(side * 0.36))))
    font.setWeight(QFont.Weight.Black)
    painter.setFont(font)
    painter.setPen(QColor(255, 255, 255))
    painter.drawText(
        QRectF(0, side * 0.48, side, side * 0.46),
        int(Qt.AlignmentFlag.AlignCenter),
        "G",
    )
    painter.end()
    pixmap.setDevicePixelRatio(pixel_ratio)
    return pixmap


def circular_pixmap(pixmap: QPixmap, size: int, pixel_ratio: float = 2.0) -> QPixmap:
    """Center-crop ``pixmap`` into a smooth, antialiased circle."""
    side = max(8, int(size * pixel_ratio))
    if pixmap.isNull():
        return _placeholder_pixmap(size, pixel_ratio)

    square = pixmap
    if pixmap.width() != pixmap.height():
        edge = min(pixmap.width(), pixmap.height())
        square = pixmap.copy(
            (pixmap.width() - edge) // 2, (pixmap.height() - edge) // 2, edge, edge
        )
    scaled = square.scaled(
        QSize(side, side),
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )

    out = QPixmap(side, side)
    out.fill(Qt.GlobalColor.transparent)
    painter = QPainter(out)
    painter.setRenderHints(
        QPainter.RenderHint.Antialiasing
        | QPainter.RenderHint.SmoothPixmapTransform
        | QPainter.RenderHint.TextAntialiasing
    )
    path = QPainterPath()
    path.addEllipse(QRectF(0, 0, side, side))
    painter.setClipPath(path)
    painter.drawPixmap(0, 0, scaled)
    painter.end()
    out.setDevicePixelRatio(pixel_ratio)
    return out


def load_logo_pixmap(
    path: Optional[str] = None,
    size: int = 64,
    circular: bool = True,
    pixel_ratio: float = 2.0,
) -> QPixmap:
    """Load the user's logo (or the generated fallback) at any size."""
    candidate = path or DEFAULT_LOGO_PATH
    pixmap = QPixmap(candidate) if candidate and os.path.isfile(candidate) else QPixmap()
    if pixmap.isNull():
        base = _placeholder_pixmap(size, pixel_ratio)
    else:
        base = pixmap
    return circular_pixmap(base, size, pixel_ratio) if circular else base


def app_icon(size: int = 128):
    """QIcon for the main window and the system tray."""
    from PySide6.QtGui import QIcon

    icon = QIcon()
    for ratio in (1.0, 2.0):
        icon.addPixmap(load_logo_pixmap(size=size, pixel_ratio=ratio))
    if icon.isNull():
        icon = QIcon(_placeholder_pixmap(size, 1.0))
    return icon


# --------------------------------------------------------------------------
# Animated avatar widget
# --------------------------------------------------------------------------
IDLE = "idle"
LISTENING = "listening"
THINKING = "thinking"
SPEAKING = "speaking"
ERROR = "error"


class LogoAvatar(QWidget):
    """Circular logo with a live status ring.

    idle      -> soft sky ring
    listening -> pulsing sky ring driven by microphone level
    thinking  -> rotating orange arc
    speaking  -> orange ring pulsing with playback level
    """

    clicked = Signal()

    def __init__(self, parent: Optional[QWidget] = None, size: int = theme.AVATAR_SIZE,
                 source: Optional[str] = None) -> None:
        super().__init__(parent)
        self._size = size
        self._source = source
        self._status = IDLE
        self._level = 0.0
        self._smoothed_level = 0.0
        self._phase = 0.0
        self._pixmap: Optional[QPixmap] = None
        self.setFixedSize(QSize(size, size))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setToolTip("Abrir a Central do Gubby")

        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)
        self._reload_pixmap()
        self._timer.start()

    # -------------------------------------------------------------- public
    def set_source(self, path: Optional[str]) -> None:
        self._source = path
        self._reload_pixmap()

    def set_status(self, status: str) -> None:
        status = status if status in (IDLE, LISTENING, THINKING, SPEAKING, ERROR) else IDLE
        if status == self._status:
            return
        self._status = status
        self._timer.start()
        self.update()

    def status(self) -> str:
        return self._status

    def set_level(self, level: float) -> None:
        """Feed a 0..1 audio level (microphone or TTS output)."""
        value = max(0.0, min(1.0, float(level)))
        if abs(value - self._level) > 0.004 and not self._timer.isActive():
            self._timer.start()
        self._level = value

    def _reload_pixmap(self) -> None:
        self._pixmap = load_logo_pixmap(self._source, self._size, circular=True, pixel_ratio=2.0)
        self.update()

    # ------------------------------------------------------------- internal
    def _tick(self) -> None:
        active = self._status in (LISTENING, THINKING, SPEAKING)
        self._smoothed_level += (self._level - self._smoothed_level) * 0.28
        if active:
            self._phase = (self._phase + 0.055) % 1.0
            self.update()
        elif abs(self._smoothed_level) > 0.005:
            self._smoothed_level *= 0.85
            self.update()
        else:
            self._smoothed_level = 0.0
            self._level = 0.0
            self._timer.stop()

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        painter = QPainter(self)
        painter.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
            | QPainter.RenderHint.TextAntialiasing
        )
        rect = QRectF(1.6, 1.6, self._size - 3.2, self._size - 3.2)

        if self._pixmap is not None:
            logo_size = pixmap_logical_size(self._pixmap)
            draw_pixmap(
                painter,
                self._pixmap,
                QRectF(
                    (self._size - logo_size.width()) / 2.0,
                    (self._size - logo_size.height()) / 2.0,
                    logo_size.width(),
                    logo_size.height(),
                ),
            )

        ring_color = {
            IDLE: QColor(theme.SKY),
            LISTENING: QColor(theme.SKY_LIGHT),
            THINKING: QColor(theme.ORANGE),
            SPEAKING: QColor(theme.ORANGE_LIGHT),
            ERROR: QColor(theme.RED),
        }.get(self._status, QColor(theme.SKY))

        if self._status == IDLE:
            halo = QRadialGradient(rect.center(), self._size * 0.56)
            glow = QColor(theme.SKY_LIGHT)
            glow.setAlphaF(0.22)
            halo.setColorAt(0.0, QColor(0, 0, 0, 0))
            halo.setColorAt(0.74, glow)
            halo.setColorAt(1.0, QColor(0, 0, 0, 0))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(halo)
            painter.drawEllipse(rect.adjusted(-3, -3, 3, 3))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor("#DCEEFF"), 2.0))
            painter.drawEllipse(rect)
            return

        if self._status == LISTENING:
            pulse = 0.45 + 0.55 * self._smoothed_level
            halo = QRadialGradient(rect.center(), self._size * 0.55)
            glow = QColor(ring_color)
            glow.setAlphaF(0.35 * pulse)
            halo.setColorAt(0.0, QColor(0, 0, 0, 0))
            halo.setColorAt(0.72, glow)
            halo.setColorAt(1.0, QColor(0, 0, 0, 0))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(halo)
            painter.drawEllipse(rect.adjusted(-3, -3, 3, 3))
            pen = QPen(ring_color, 2.0 + 1.6 * self._smoothed_level)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(rect)
            return

        if self._status in (THINKING, SPEAKING):
            width = 2.6 + (1.2 * self._smoothed_level if self._status == SPEAKING else 0.0)
            painter.setPen(QPen(QColor(255, 255, 255, 34), 2.4))
            painter.drawEllipse(rect)
            arc_pen = QPen(ring_color, width)
            arc_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(arc_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            span = 3000 if self._status == THINKING else 2200
            painter.drawArc(
                rect,
                int(-self._phase * 360 * 16),
                int(span),
            )
            if self._status == SPEAKING:
                inner = QPen(ring_color.lighter(120), 1.4)
                inner.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(inner)
                painter.drawArc(rect.adjusted(4, 4, -4, -4), int(-(1 - self._phase) * 360 * 16), 1400)
            return

        painter.setPen(QPen(ring_color, 2.2))
        painter.drawEllipse(rect)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class LogoFooter(QWidget):
    """Large clickable logo used at the top of the configuration hub."""

    clicked = Signal()

    def __init__(self, parent: Optional[QWidget] = None, size: int = 96,
                 source: Optional[str] = None) -> None:
        super().__init__(parent)
        self._size = size
        self._source = source
        self._pixmap = load_logo_pixmap(source, size, circular=True, pixel_ratio=2.0)
        self._hover = False
        self.setFixedSize(QSize(size + 10, size + 10))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Clique para escolher outra logo (assets/gubby_logo.png)")
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def set_source(self, path: Optional[str]) -> None:
        self._source = path
        self._pixmap = load_logo_pixmap(path, self._size, circular=True, pixel_ratio=2.0)
        self.update()

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
            | QPainter.RenderHint.TextAntialiasing
        )
        pad = 5
        rect = QRectF(pad, pad, self._size, self._size)

        glow = QRadialGradient(rect.center(), self._size * 0.72)
        sky = QColor(theme.SKY)
        sky.setAlphaF(0.32 if self._hover else 0.16)
        glow.setColorAt(0.0, sky)
        glow.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(rect.adjusted(-6, -6, 6, 6))

        if self._pixmap is not None:
            logo_size = pixmap_logical_size(self._pixmap)
            draw_pixmap(
                painter,
                self._pixmap,
                QRectF(pad, pad, logo_size.width(), logo_size.height()),
            )
        painter.setPen(QPen(QColor(255, 255, 255, 60 if self._hover else 30), 1.4))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(rect)

        if self._hover:
            badge = QRectF(self._size - 16, self._size - 16, 24, 24)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.SKY))
            painter.drawEllipse(badge)
            painter.setPen(QPen(QColor(255, 255, 255), 1.9))
            painter.drawLine(QPointF(badge.center().x() - 4, badge.center().y()),
                             QPointF(badge.center().x() + 4, badge.center().y()))
            painter.drawLine(QPointF(badge.center().x(), badge.center().y() - 4),
                             QPointF(badge.center().x(), badge.center().y() + 4))
        painter.end()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()


def timestamp() -> str:
    return time.strftime("%H:%M:%S")
