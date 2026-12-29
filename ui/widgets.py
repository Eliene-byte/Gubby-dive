"""Small custom-painted building blocks shared by the hub and the pill bar.

Everything here is a QWidget with a hand painted surface (no QSS guessing) so
the Skydive look survives on Windows, macOS and Linux alike: tactile circular
buttons, a two-segment mode toggle, live waveform bars and rounded cards.
"""

from __future__ import annotations

import math
from typing import Optional

from PySide6.QtCore import (
    QEasingCurve,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QFrame, QLabel, QLineEdit, QSizePolicy, QVBoxLayout, QWidget

from ui import theme
from ui.logos import draw_pixmap, glyph_pixmap, pixmap_logical_size


class IconButton(QAbstractButton):
    """Circular (or rounded-square) vector button used across the whole UI."""

    def __init__(
        self,
        glyph: str,
        parent: Optional[QWidget] = None,
        size: int = theme.BUTTON_SIZE,
        icon_size: int = 18,
        color: str = theme.TEXT,
        filled: Optional[str] = None,
        hover_color: str = theme.TEXT,
        radius: Optional[float] = None,
        tooltip: str = "",
        glyph_scale: float = 0.5,
    ) -> None:
        super().__init__(parent)
        self._glyph = glyph
        self._size = size
        self._icon_size = icon_size or max(12, int(size * glyph_scale))
        self._color = color
        self._hover_color = hover_color
        self._filled = QColor(filled) if filled else None
        self._radius = radius if radius is not None else size / 2.0
        self._active = False
        self._hovered = False
        self._icon_color = color
        self.setFixedSize(QSize(size, size))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        if tooltip:
            self.setToolTip(tooltip)

    # ------------------------------------------------------------ behaviour
    def set_glyph(self, glyph: str) -> None:
        if glyph != self._glyph:
            self._glyph = glyph
            self.update()

    def glyph(self) -> str:
        return self._glyph

    def set_icon_color(self, color: str) -> None:
        self._color = color
        if not self._hovered:
            self._icon_color = color
        self.update()

    def set_filled(self, color: Optional[str]) -> None:
        self._filled = QColor(color) if color else None
        self.update()

    def set_active(self, active: bool) -> None:
        if active != self._active:
            self._active = active
            self.update()

    def is_active(self) -> bool:
        return self._active

    # ------------------------------------------------------------- painting
    def enterEvent(self, event) -> None:  # noqa: N802
        self._hovered = True
        self._icon_color = self._hover_color
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hovered = False
        self._icon_color = self._hover_color if self._active else self._color
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
        )
        rect = QRectF(0.6, 0.6, self._size - 1.2, self._size - 1.2)

        base = QColor(self._filled) if self._filled else None
        if base is not None and self._hovered:
            base = QColor(theme.ORANGE) if base.name().lower() == theme.SKY.lower() else QColor(
                theme.ORANGE_LIGHT
            )
        if self._active and base is None:
            base = QColor(255, 255, 255, 26)
        if base is not None and self.isDown():
            base = base.darker(112)

        if base is not None:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(base)
            painter.drawRoundedRect(rect, self._radius, self._radius)
        elif self._hovered or self.isDown():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, 34 if self._hovered else 20))
            painter.drawRoundedRect(rect, self._radius, self._radius)

        icon_pixmap = glyph_pixmap(
            self._glyph,
            self._icon_size,
            self._icon_color if (self._hovered or self._active or self._filled is not None) else self._color,
            float(self.devicePixelRatioF() or 1.0),
        )
        icon_size = pixmap_logical_size(icon_pixmap)
        target = QRectF(
            (self._size - icon_size.width()) / 2.0,
            (self._size - icon_size.height()) / 2.0,
            icon_size.width(),
            icon_size.height(),
        )
        draw_pixmap(painter, icon_pixmap, target)
        painter.end()


class ModeToggle(QWidget):
    """Skydive-style pill toggle: Visual guide vs. full mouse/keyboard control."""

    mode_changed = Signal(str)

    LABELS = (("copilot", "Guia"), ("control", "Controle"))
    WIDTH = 138

    def __init__(self, parent: Optional[QWidget] = None, mode: str = "copilot") -> None:
        super().__init__(parent)
        self._mode = mode if mode in ("copilot", "control") else "copilot"
        self._pos = 0.0 if self._mode == "copilot" else 1.0
        self._hover_index = -1
        self._hovered = False
        self.setFixedSize(QSize(self.WIDTH, 34))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setToolTip("Modo Guia Visual (anota na tela) ou Controle Total (mouse e teclado)")

        self._anim = QVariantAnimation(self)
        self._anim.setDuration(180)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim)
        self._anim.finished.connect(self._on_done)

    # ------------------------------------------------------------ behaviour
    def mode(self) -> str:
        return self._mode

    def set_mode(self, mode: str, animate: bool = True) -> None:
        if mode not in ("copilot", "control") or mode == self._mode:
            return
        self._mode = mode
        target = 0.0 if mode == "copilot" else 1.0
        self._anim.stop()
        if animate:
            self._anim.setStartValue(self._pos)
            self._anim.setEndValue(target)
            self._anim.start()
        else:
            self._pos = target
            self.update()
        self.mode_changed.emit(mode)

    def toggle(self) -> None:
        self.set_mode("control" if self._mode == "copilot" else "copilot")

    def _on_anim(self, value) -> None:
        self._pos = float(value)
        self.update()

    def _on_done(self) -> None:
        self._pos = 0.0 if self._mode == "copilot" else 1.0
        self.update()

    # ------------------------------------------------------------- painting
    def enterEvent(self, event) -> None:  # noqa: N802
        self._hovered = True
        self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hovered = False
        self._hover_index = -1
        self.update()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        index = 0 if event.position().x() < self.width() / 2 else 1
        if index != self._hover_index:
            self._hover_index = index
            self.update()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.set_mode("copilot" if event.position().x() < self.width() / 2 else "control")

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0.6, 0.6, self.width() - 1.2, self.height() - 1.2)
        painter.setPen(QPen(QColor(255, 255, 255, 28), 1.0))
        painter.setBrush(QColor(255, 255, 255, 12))
        painter.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)

        seg_w = (rect.width() - 4) / 2
        indicator = QRectF(rect.x() + 2 + self._pos * seg_w, rect.y() + 2, seg_w, rect.height() - 4)
        color = QColor(theme.SKY) if self._mode == "copilot" else QColor(theme.ORANGE)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawRoundedRect(indicator, indicator.height() / 2, indicator.height() / 2)

        font = theme.app_font(11, QFont.Weight.DemiBold)
        painter.setFont(font)
        for index, (key, label) in enumerate(self.LABELS):
            cell = QRectF(rect.x() + 2 + index * seg_w, rect.y() + 2, seg_w, rect.height() - 4)
            selected = (key == self._mode)
            painter.setPen(
                QColor("#FFFFFF")
                if selected
                else (QColor(theme.TEXT) if self._hover_index == index else QColor(theme.TEXT_MUTED))
            )
            painter.drawText(cell, int(Qt.AlignmentFlag.AlignCenter), label)
        painter.end()


class WaveformBars(QWidget):
    """Five live audio bars, Skydive style."""

    def __init__(self, parent: Optional[QWidget] = None, bars: int = 5,
                 width: int = 34, height: int = 18, color: str = theme.SKY_LIGHT) -> None:
        super().__init__(parent)
        self._bar_count = bars
        self._level = 0.0
        self._smoothed = 0.0
        self._phases = [i * 0.9 for i in range(bars)]
        self._color = QColor(color)
        self.setFixedSize(QSize(width, height))
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self._timer = QTimer(self)
        self._timer.setInterval(60)
        self._timer.timeout.connect(self._advance)

    def _advance(self) -> None:
        for index in range(self._bar_count):
            self._phases[index] += 0.32 + index * 0.05
        self.update()

    def set_level(self, level: float) -> None:
        level = max(0.0, min(1.0, float(level)))
        if abs(level - self._level) > 0.01:
            self._level = level
            if level > 0.01 and not self._timer.isActive():
                self._timer.start()
            elif level <= 0.01:
                self._timer.stop()
            self.update()

    def set_color(self, color: str) -> None:
        self._color = QColor(color)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._color)

        bar_w = 2.6
        gap = (self.width() - self._bar_count * bar_w) / max(1, self._bar_count - 1)
        base = 3.0
        for index in range(self._bar_count):
            wave = 0.55 + 0.45 * math.sin(self._phases[index] + index * 0.7)
            height = base + (self.height() - base) * self._level * wave
            x = index * (bar_w + gap)
            rect = QRectF(x, (self.height() - height) / 2.0, bar_w, height)
            painter.drawRoundedRect(rect, bar_w / 2, bar_w / 2)
        painter.end()


class Card(QFrame):
    """Selectable rounded card used by the model / voice hub."""

    clicked = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setProperty("selected", "false")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

    def set_selected(self, selected: bool) -> None:
        self.setProperty("selected", "true" if selected else "false")
        style = self.style()
        style.unpolish(self)
        style.polish(self)
        self.update()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class Field(QWidget):
    """Label + line edit pair with an optional hint underneath."""

    def __init__(
        self,
        label: str,
        placeholder: str = "",
        parent: Optional[QWidget] = None,
        password: bool = False,
        hint: str = "",
    ) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)

        caption = QLabel(label.upper())
        caption.setObjectName("ChipLabel")
        caption.setFont(theme.app_font(10, QFont.Weight.DemiBold))
        layout.addWidget(caption)

        self.edit = QLineEdit()
        self.edit.setPlaceholderText(placeholder)
        self.edit.setFont(theme.app_font(12))
        self.edit.setMinimumHeight(34)
        if password:
            self.edit.setEchoMode(QLineEdit.EchoMode.Password)
        layout.addWidget(self.edit)

        self.hint = QLabel(hint)
        self.hint.setObjectName("SectionHint")
        self.hint.setFont(theme.app_font(11))
        self.hint.setWordWrap(True)
        self.hint.setVisible(bool(hint))
        layout.addWidget(self.hint)

    def value(self) -> str:
        return self.edit.text().strip()

    def set_value(self, value: str) -> None:
        self.edit.setText(value or "")


class ToggleSwitch(QWidget):
    """Compact switch used for realtime audio and vision toggles."""

    toggled = Signal(bool)

    def __init__(self, parent: Optional[QWidget] = None, checked: bool = False) -> None:
        super().__init__(parent)
        self._checked = checked
        self._pos = 1.0 if checked else 0.0
        self.setFixedSize(QSize(40, 22))
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._anim = QVariantAnimation(self)
        self._anim.setDuration(150)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim)

    def isChecked(self) -> bool:  # noqa: N802
        return self._checked

    def setChecked(self, checked: bool) -> None:  # noqa: N802
        if checked == self._checked:
            return
        self._checked = checked
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()
        self.toggled.emit(checked)

    def _on_anim(self, value) -> None:
        self._pos = float(value)
        self.update()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.setChecked(not self._checked)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0.6, 0.6, self.width() - 1.2, self.height() - 1.2)
        off = QColor(148, 163, 191, 70)
        on = QColor(theme.SKY)
        color = QColor(
            int(off.red() + (on.red() - off.red()) * self._pos),
            int(off.green() + (on.green() - off.green()) * self._pos),
            int(off.blue() + (on.blue() - off.blue()) * self._pos),
            int(off.alpha() + (on.alpha() - off.alpha()) * self._pos),
        )
        painter.setPen(QPen(QColor(255, 255, 255, 40), 1.0))
        painter.setBrush(color)
        painter.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)

        knob_d = rect.height() - 5
        knob_x = rect.x() + 2.5 + self._pos * (rect.width() - knob_d - 5)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#F8FAFC"))
        painter.drawEllipse(QRectF(knob_x, rect.y() + 2.5, knob_d, knob_d))
        painter.end()


class Separator(QFrame):
    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("Divider")
        self.setFixedHeight(1)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)


class StatusPill(QWidget):
    """Rounded pill with a dot and a short status string (e.g. "Visão ativa")."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._text = "Pronto"
        self._color = QColor(theme.GREEN)
        self._font = theme.app_font(11, QFont.Weight.Medium)
        self.setFont(self._font)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFixedHeight(24)
        self._width = 90

    def set_status(self, text: str, color: str = theme.GREEN) -> None:
        self._text = text
        self._color = QColor(color)
        painter_width = self.fontMetrics().horizontalAdvance(text) + 34
        self._width = max(70, painter_width)
        self.setFixedWidth(self._width)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        painter.setPen(QPen(QColor(255, 255, 255, 26), 1.0))
        painter.setBrush(QColor(255, 255, 255, 16))
        painter.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)

        dot = self._color
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(dot)
        painter.drawEllipse(QRectF(10, self.height() / 2 - 3.2, 6.4, 6.4))

        painter.setFont(self._font)
        painter.setPen(QColor(theme.TEXT))
        painter.drawText(
            QRectF(22, 0, self.width() - 28, self.height()),
            int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
            self._text,
        )
        painter.end()


class FadeWidget(QWidget):
    """Widget helper that fades a window in/out safely."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._anim = QPropertyAnimation(self, b"windowOpacity", self)
        self._anim.setDuration(160)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def fade_in(self) -> None:
        self.setWindowOpacity(0.0)
        self._anim.stop()
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.start()

    def fade_out(self, on_done=None) -> None:
        self._anim.stop()
        self._anim.setStartValue(self.windowOpacity())
        self._anim.setEndValue(0.0)
        if on_done is not None:
            try:
                self._anim.finished.disconnect()
            except (RuntimeError, TypeError):
                pass
            self._anim.finished.connect(on_done)
        self._anim.start()
