"""OpenAI Skydive style floating pill.

A 54 px glass capsule pinned to the top of the desktop: Gubby's avatar with a
live status ring, a screen-share control with an activity dot, the guide/control
mode toggle, an expanding prompt field, a microphone with five live audio bars,
the sky-blue send arrow, a coral kill switch, plus settings and collapse.

Under the capsule a translucent drawer slides in with the live transcript and
the tactile ``Permitir (Enter)`` / ``Recusar (Esc)`` confirmation pair.
"""

from __future__ import annotations

import sys
from typing import List, Optional, Tuple

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QPoint,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QGuiApplication,
    QKeyEvent,
    QLinearGradient,
    QPainter,
    QPen,
)
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from config.settings_manager import SettingsManager
from core.vision_control import list_monitors
from ui import theme
from ui.asset_loader import LogoAvatar, load_logo_pixmap
from ui.logos import draw_pixmap, pixmap_logical_size
from ui.widgets import IconButton, ModeToggle, WaveformBars

def _floating_flags(*extra) -> "Qt.WindowType":
    """Always-on-top flags that stay visible on macOS too.

    Qt hides ``Tool`` windows whenever the application is inactive, which would
    make the pill disappear as soon as the user touched another app. macOS
    therefore gets a real borderless window; Windows and Linux keep the tool
    window so nothing lands in the taskbar.
    """
    flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
    for flag in extra:
        flags |= flag
    if sys.platform == "darwin":
        return flags | Qt.WindowType.Window
    return flags | Qt.WindowType.Tool


MARGIN = 24  # transparent room around the capsule for the soft shadow
BASE_WIDTH = 780
EXPANDED_WIDTH = 880


class _ShadowPill:
    """Shared drawing routine for the glass capsule surfaces."""

    @staticmethod
    def paint_surface(painter: QPainter, rect: QRectF, radius: float,
                      accent: Optional[QColor] = None) -> None:
        # Soft ambient shadow built from concentric rounded rects.
        painter.setPen(Qt.PenStyle.NoPen)
        steps = 9
        for step in range(steps, 0, -1):
            spread = step * 1.9
            alpha = int(52 * (1.0 - step / (steps + 1)) ** 1.6)
            if alpha <= 0:
                continue
            painter.setBrush(QColor(0, 0, 0, alpha))
            painter.drawRoundedRect(
                rect.adjusted(-spread, -spread * 0.45 + 3, spread, spread * 0.95 + 5),
                radius + spread * 0.6,
                radius + spread * 0.6,
            )

        gradient = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        gradient.setColorAt(0.0, QColor(26, 31, 43, 242))
        gradient.setColorAt(0.55, QColor(18, 22, 31, 235))
        gradient.setColorAt(1.0, QColor(13, 17, 25, 240))
        painter.setBrush(gradient)
        painter.setPen(QPen(QColor(255, 255, 255, 36), 1.0))
        painter.drawRoundedRect(rect, radius, radius)

        # Top inner highlight for the glassy edge.
        highlight = QRectF(rect.left() + 14, rect.top() + 1.2, rect.width() - 28, 1.2)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 46))
        painter.drawRoundedRect(highlight, 0.6, 0.6)

        if accent is not None:
            painter.setPen(QPen(accent, 1.4))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), radius - 1, radius - 1)


class ScreenButton(IconButton):
    """Monitor button with the green "vision is live" indicator dot."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(
            "monitor",
            parent,
            size=32,
            icon_size=17,
            color=theme.TEXT_MUTED,
            hover_color=theme.TEXT,
            tooltip="Compartilhar tela · escolher monitor ou pausar a visão",
        )
        self._live = True
        self._menu = QMenu(self)
        self._menu.setFont(theme.app_font(12))
        self._menu.setStyleSheet(
            f"""
            QMenu {{
                background: {theme.SURFACE_HIGH};
                color: {theme.TEXT};
                border: 1px solid {theme.BORDER};
                border-radius: 10px;
                padding: 6px;
            }}
            QMenu::item {{ padding: 7px 18px 7px 12px; border-radius: 6px; }}
            QMenu::item:selected {{ background: {theme.SKY}; color: #FFFFFF; }}
            QMenu::separator {{ height: 1px; background: {theme.BORDER}; margin: 4px 6px; }}
            """
        )

    def set_live(self, live: bool) -> None:
        self._live = live
        self.set_glyph("monitor" if live else "monitor_off")
        self.set_icon_color(theme.TEXT if live else theme.TEXT_DIM)
        self.update()

    def set_monitors(self, monitors: List[Tuple[int, str]], current: int, paused: bool) -> None:
        self._menu.clear()
        pause_label = "Retomar visão contínua" if paused else "Pausar visão contínua"
        pause_action = self._menu.addAction(pause_label)
        pause_action.triggered.connect(lambda: self.pause_clicked.emit(paused))
        self._menu.addSeparator()
        for index, label in monitors:
            action = self._menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(index == current)
            action.triggered.connect(lambda _=False, idx=index: self.monitor_selected.emit(idx))

    monitor_selected = Signal(int)
    pause_clicked = Signal(bool)

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        if not self._live:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor("#12161F"), 1.6))
        painter.setBrush(QColor(theme.GREEN))
        painter.drawEllipse(QRectF(self.width() - 11, self.height() - 12, 7.2, 7.2))
        painter.end()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._menu.exec(self.mapToGlobal(QPoint(0, self.height() + 8)))
            return
        super().mousePressEvent(event)


class MicButton(IconButton):
    """Microphone with click-to-toggle and hold-to-talk behaviour."""

    toggled = Signal()
    ptt_started = Signal()
    ptt_finished = Signal()

    HOLD_MS = 240

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(
            "mic",
            parent,
            size=theme.BUTTON_SIZE,
            icon_size=19,
            color=theme.TEXT,
            hover_color="#FFFFFF",
            tooltip="Clique para conversar · segure para falar (push-to-talk)",
        )
        self._listening = False
        self._ptt_active = False
        self._hold_timer = QTimer(self)
        self._hold_timer.setSingleShot(True)
        self._hold_timer.setInterval(self.HOLD_MS)
        self._hold_timer.timeout.connect(self._begin_ptt)

    def is_listening(self) -> bool:
        return self._listening

    def set_listening(self, listening: bool) -> None:
        self._listening = listening
        self.set_active(listening)
        self.set_glyph("mic")
        self.set_icon_color(theme.SKY_LIGHT if listening else theme.TEXT)
        self.setToolTip(
            "Ouvindo... clique para parar · segure para falar"
            if listening
            else "Clique para conversar · segure para falar (push-to-talk)"
        )

    def _begin_ptt(self) -> None:
        self._ptt_active = True
        self.set_active(True)
        self.set_icon_color(theme.ORANGE_LIGHT)
        self.ptt_started.emit()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._hold_timer.start()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            was_ptt = self._ptt_active
            self._hold_timer.stop()
            self._ptt_active = False
            if was_ptt:
                self.set_active(self._listening)
                self.set_icon_color(theme.SKY_LIGHT if self._listening else theme.TEXT)
                self.ptt_finished.emit()
            else:
                self.toggled.emit()
            return
        super().mouseReleaseEvent(event)


class MiniLogo(QWidget):
    """The collapsed state: nothing but Gubby's logo floating in the corner."""

    clicked = Signal()
    moved = Signal(QPoint)

    def __init__(self, parent: Optional[QWidget] = None, size: int = 62,
                 source: Optional[str] = None) -> None:
        super().__init__(parent)
        self._size = size
        self._pixmap = load_logo_pixmap(source, size - 12, circular=True)
        self._hover = False
        self._drag_offset: Optional[QPoint] = None
        self.setFixedSize(QSize(size + 12, size + 12))
        self.setWindowFlags(_floating_flags())
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Gubby Dive — clique para abrir a barra")
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def set_source(self, path: Optional[str]) -> None:
        self._pixmap = load_logo_pixmap(path, self._size - 12, circular=True)
        self.update()

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(6, 6, self._size, self._size)
        _ShadowPill.paint_surface(painter, rect, self._size / 2, accent=None)
        if self._pixmap is not None:
            logo_size = pixmap_logical_size(self._pixmap)
            draw_pixmap(
                painter,
                self._pixmap,
                QRectF(
                    rect.center().x() - logo_size.width() / 2.0,
                    rect.center().y() - logo_size.height() / 2.0,
                    logo_size.width(),
                    logo_size.height(),
                ),
            )
        if self._hover:
            painter.setPen(QPen(QColor(theme.SKY_LIGHT), 2.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(rect.adjusted(2, 2, -2, -2))
        painter.end()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self._press_pos = event.globalPosition().toPoint()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            self.moved.emit(self.pos())

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            return
        travel = (
            event.globalPosition().toPoint()
            - getattr(self, "_press_pos", event.globalPosition().toPoint())
        ).manhattanLength()
        self._drag_offset = None
        if travel < 6:
            self.clicked.emit()

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        self.clicked.emit()


# --------------------------------------------------------------------------
# Transcript / confirmation drawer
# --------------------------------------------------------------------------
class TranscriptDrawer(QWidget):
    """Slides under the capsule: live transcript, errors and confirmations."""

    permitted = Signal()
    denied = Signal()
    dismissed = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(_floating_flags(Qt.WindowType.WindowDoesNotAcceptFocus))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setStyleSheet(theme.TRANSCRIPT_STYLESHEET)
        self.setFixedWidth(560)

        self._mode = "hidden"  # transcript | confirm | info
        self._accent = QColor(theme.SKY)
        self._auto_hide = QTimer(self)
        self._auto_hide.setSingleShot(True)
        self._auto_hide.timeout.connect(self.hide_drawer)
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._finish_hide)
        self._anim = QPropertyAnimation(self, b"pos", self)
        self._anim.setDuration(200)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 14, 14)
        layout.setSpacing(8)

        header = QHBoxLayout()
        header.setSpacing(8)
        self.role_label = QLabel("GUBBY", self)
        self.role_label.setObjectName("SpeakerRole")
        header.addWidget(self.role_label)
        header.addStretch(1)
        self.close_button = IconButton(
            "close", self, size=22, icon_size=12, color=theme.TEXT_MUTED,
            hover_color=theme.TEXT, tooltip="Fechar",
        )
        self.close_button.clicked.connect(self.hide_drawer)
        header.addWidget(self.close_button)
        layout.addLayout(header)

        self.text_label = QLabel("", self)
        self.text_label.setObjectName("Transcript")
        self.text_label.setFont(theme.app_font(13))
        self.text_label.setWordWrap(True)
        self.text_label.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        layout.addWidget(self.text_label)

        self.actions = QWidget(self)
        actions_layout = QHBoxLayout(self.actions)
        actions_layout.setContentsMargins(0, 2, 0, 0)
        actions_layout.setSpacing(8)
        actions_layout.addStretch(1)

        self.deny_button = QPushButton("Recusar  (Esc)", self.actions)
        self.deny_button.setObjectName("Ghost")
        self.deny_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.deny_button.clicked.connect(self._on_deny)
        actions_layout.addWidget(self.deny_button)

        self.allow_button = QPushButton("Permitir  (Enter)", self.actions)
        self.allow_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.allow_button.setStyleSheet(
            f"""
            QPushButton {{
                background: {theme.SKY};
                color: #FFFFFF;
                border: none;
                border-radius: 10px;
                padding: 8px 16px;
                font-size: 12px;
                font-weight: 600;
            }}
            QPushButton:hover {{ background: {theme.ORANGE}; }}
            """
        )
        self.allow_button.clicked.connect(self._on_allow)
        actions_layout.addWidget(self.allow_button)
        layout.addWidget(self.actions)
        self.actions.hide()
        self.hide()

    # ------------------------------------------------------------- API
    def show_transcript(self, text: str, role: str = "GUBBY", accent: Optional[str] = None) -> None:
        self._mode = "transcript"
        self._accent = QColor(accent or theme.SKY)
        self.role_label.setText(role.upper())
        self.role_label.setStyleSheet(f"color: {self._accent.name()};")
        self.text_label.setText(text)
        self.actions.hide()
        self._auto_hide.stop()
        self._present()

    def show_confirmation(self, title: str, detail: str = "") -> None:
        self._mode = "confirm"
        self._accent = QColor(theme.ORANGE)
        self.role_label.setText("CONFIRMAÇÃO")
        self.role_label.setStyleSheet(f"color: {theme.ORANGE};")
        message = title if not detail else f"{title}\n{detail}"
        self.text_label.setText(message)
        self.actions.show()
        self._auto_hide.stop()
        self._set_focusable(True)
        self._present()
        self.activateWindow()
        self.setFocus(Qt.FocusReason.OtherFocusReason)

    def show_info(self, message: str, accent: Optional[str] = None, timeout_ms: int = 4200) -> None:
        self._mode = "info"
        self._accent = QColor(accent or theme.TEXT_MUTED)
        self.role_label.setText("GUBBY")
        self.role_label.setStyleSheet(f"color: {self._accent.name()};")
        self.text_label.setText(message)
        self.actions.hide()
        self._present()
        if timeout_ms > 0:
            self._auto_hide.start(timeout_ms)

    def hide_drawer(self) -> None:
        if not self.isVisible():
            return
        self._auto_hide.stop()
        self._anim.stop()
        target = QPoint(self.x(), max(0, self.y() - 10))
        self._anim.setStartValue(self.pos())
        self._anim.setEndValue(target)
        self._anim.start()
        self._mode = "hidden"
        self._set_focusable(False)
        self._hide_timer.start(150)
        self.dismissed.emit()

    def _finish_hide(self) -> None:
        if self._mode == "hidden":
            self.hide()

    def _set_focusable(self, focusable: bool) -> None:
        flags = self.windowFlags()
        if focusable:
            flags &= ~Qt.WindowType.WindowDoesNotAcceptFocus
        else:
            flags |= Qt.WindowType.WindowDoesNotAcceptFocus
        self.setWindowFlags(flags)

    def is_confirming(self) -> bool:
        return self._mode == "confirm"

    # ------------------------------------------------------------- internal
    def _present(self) -> None:
        self._hide_timer.stop()
        parent = self.parent()
        available = (parent.width() - 2 * MARGIN) if parent is not None else 560
        self.setFixedWidth(max(420, min(620, available)))
        self.adjustSize()
        self.reposition()
        self.show()
        self.raise_()
        self._anim.stop()
        start = QPoint(self.x(), max(0, self.y() - 10))
        self._anim.setStartValue(start)
        self._anim.setEndValue(QPoint(self.x(), self.y()))
        self._anim.start()

    def reposition(self) -> None:
        parent = self.parent()
        if parent is None:
            return
        anchor = parent.pill_global_rect()
        self.move(anchor.center().x() - self.width() // 2, anchor.bottom() + 10)

    def _on_allow(self) -> None:
        self.permitted.emit()
        self.hide_drawer()

    def _on_deny(self) -> None:
        self.denied.emit()
        self.hide_drawer()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self._mode == "confirm":
            self._on_allow()
            return
        if event.key() == Qt.Key.Key_Escape:
            self._on_deny() if self._mode == "confirm" else self.hide_drawer()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(7, 6, self.width() - 14, self.height() - 14)
        _ShadowPill.paint_surface(painter, rect, theme.DRAWER_RADIUS, accent=self._accent)
        painter.end()


# --------------------------------------------------------------------------
# Floating bar
# --------------------------------------------------------------------------
class FloatingBar(QWidget):
    """The Skydive-style capsule the user actually lives in."""

    submit_prompt = Signal(str)
    voice_toggle = Signal()
    ptt_started = Signal()
    ptt_finished = Signal()
    mode_changed = Signal(str)
    vision_pause_changed = Signal(bool)
    monitor_selected = Signal(int)
    settings_requested = Signal(int)
    collapse_requested = Signal()
    stop_requested = Signal()
    avatar_clicked = Signal()
    moved = Signal(QPoint)
    permitted = Signal()
    denied = Signal()

    def __init__(self, settings: SettingsManager, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.settings = settings
        self._drag_offset: Optional[QPoint] = None
        self._busy = False
        self._vision_live = True
        self._collapsed = False

        self.setWindowFlags(_floating_flags())
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setWindowTitle("Gubby Dive")
        self.setFixedHeight(theme.BAR_HEIGHT + MARGIN * 2)

        self.drawer = TranscriptDrawer(self)
        self.drawer.permitted.connect(self._on_permitted)
        self.drawer.denied.connect(self._on_denied)

        self._build_content()
        self._restore_position()
        self._refresh_monitors()

    # ------------------------------------------------------------------ ui
    def _build_content(self) -> None:
        row = QHBoxLayout(self)
        row.setContentsMargins(MARGIN, MARGIN, MARGIN, MARGIN)
        row.setSpacing(6)

        self.avatar = LogoAvatar(self, size=theme.AVATAR_SIZE, source=self.settings.resolve_logo_path())
        self.avatar.clicked.connect(self.avatar_clicked.emit)
        row.addWidget(self.avatar, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addSpacing(2)

        self.screen_button = ScreenButton(self)
        self.screen_button.monitor_selected.connect(self._on_monitor_selected)
        self.screen_button.pause_clicked.connect(self._on_pause_clicked)
        row.addWidget(self.screen_button, 0, Qt.AlignmentFlag.AlignVCenter)

        self.mode_toggle = ModeToggle(self, mode=str(self.settings.get("ui.mode", "copilot")))
        self.mode_toggle.mode_changed.connect(self._on_mode_changed)
        row.addWidget(self.mode_toggle, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addSpacing(2)

        self.prompt = QLineEdit(self)
        self.prompt.setPlaceholderText("Pergunte ou peça algo ao Gubby...")
        self.prompt.setFont(theme.app_font(13))
        self.prompt.setMinimumWidth(180)
        self.prompt.setMaximumWidth(4000)
        self.prompt.setFixedHeight(34)
        self.prompt.setStyleSheet(
            f"""
            QLineEdit {{
                background: rgba(255, 255, 255, 0.055);
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 17px;
                padding: 4px 14px;
                color: {theme.TEXT};
                selection-background-color: {theme.SKY};
            }}
            QLineEdit:focus {{
                background: rgba(255, 255, 255, 0.09);
                border: 1px solid rgba(30, 136, 229, 0.75);
            }}
            """
        )
        self.prompt.returnPressed.connect(self._submit)
        self.prompt.installEventFilter(self)
        row.addWidget(self.prompt, 1)

        self.mic_button = MicButton(self)
        self.mic_button.toggled.connect(self._on_mic_toggled)
        self.mic_button.ptt_started.connect(self.ptt_started.emit)
        self.mic_button.ptt_finished.connect(self.ptt_finished.emit)
        row.addWidget(self.mic_button, 0, Qt.AlignmentFlag.AlignVCenter)

        self.waveform = WaveformBars(self, width=30, height=18)
        self.waveform.hide()
        row.addWidget(self.waveform, 0, Qt.AlignmentFlag.AlignVCenter)

        self.send_button = IconButton(
            "send",
            self,
            size=theme.BUTTON_SIZE,
            icon_size=18,
            color="#FFFFFF",
            hover_color="#FFFFFF",
            filled=theme.SKY,
            tooltip="Enviar (Enter)",
        )
        self.send_button.clicked.connect(self._submit)
        row.addWidget(self.send_button, 0, Qt.AlignmentFlag.AlignVCenter)

        self.stop_button = IconButton(
            "stop",
            self,
            size=theme.BUTTON_SIZE,
            icon_size=16,
            color="#FFFFFF",
            hover_color="#FFFFFF",
            filled=theme.RED,
            tooltip="Interromper tudo (Esc + Esc)",
        )
        self.stop_button.clicked.connect(self.stop_requested.emit)
        self.stop_button.hide()
        row.addWidget(self.stop_button, 0, Qt.AlignmentFlag.AlignVCenter)

        row.addSpacing(2)
        self.settings_button = IconButton(
            "gear", self, size=theme.SMALL_BUTTON, icon_size=15,
            color=theme.TEXT_MUTED, hover_color=theme.TEXT, tooltip="Central de modelos e voz",
        )
        self.settings_button.clicked.connect(lambda: self.settings_requested.emit(0))
        row.addWidget(self.settings_button, 0, Qt.AlignmentFlag.AlignVCenter)

        self.collapse_button = IconButton(
            "collapse", self, size=theme.SMALL_BUTTON, icon_size=15,
            color=theme.TEXT_MUTED, hover_color=theme.TEXT,
            tooltip="Recolher para a logo",
        )
        self.collapse_button.clicked.connect(self.collapse_requested.emit)
        row.addWidget(self.collapse_button, 0, Qt.AlignmentFlag.AlignVCenter)

        self._width_anim = QVariantAnimation(self)
        self._width_anim.setDuration(190)
        self._width_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._width_anim.valueChanged.connect(self._apply_width)
        self._expanded = False

    def _restore_position(self) -> None:
        x = int(self.settings.get("ui.bar_x", -1) or -1)
        y = int(self.settings.get("ui.bar_y", -1) or -1)
        screen = QGuiApplication.primaryScreen()
        area = screen.availableGeometry() if screen else QRect(0, 0, 1440, 900)
        width = self.sizeHint().width()
        if x < 0 or y < 0:
            x = area.center().x() - width // 2
            y = area.top() + 8
        self.setFixedWidth(width)
        self.move(self._clamp_position(QPoint(x, y)))

    def _clamp_position(self, point: QPoint) -> QPoint:
        screen = QGuiApplication.screenAt(point) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry() if screen else QRect(0, 0, 1440, 900)
        x = min(max(point.x(), area.left() - MARGIN), area.right() - self.width() + MARGIN)
        y = min(max(point.y(), area.top() - MARGIN + 2), area.bottom() - self.height() + MARGIN)
        return QPoint(x, y)

    # -------------------------------------------------------------- geometry
    def pill_rect(self) -> QRect:
        return QRect(MARGIN, MARGIN, self.width() - MARGIN * 2, theme.BAR_HEIGHT)

    def pill_global_rect(self) -> QRect:
        local = self.pill_rect()
        return QRect(self.mapToGlobal(local.topLeft()), local.size())

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(BASE_WIDTH, theme.BAR_HEIGHT + MARGIN * 2)

    # --------------------------------------------------------------- public
    def set_avatar_source(self, path: Optional[str]) -> None:
        self.avatar.set_source(path)

    def set_status(self, status: str) -> None:
        self.avatar.set_status(status)
        listening = status == "listening"
        self.mic_button.set_listening(listening)
        self.waveform.setVisible(listening or status == "speaking")
        self.waveform.set_color(theme.ORANGE_LIGHT if status == "speaking" else theme.SKY_LIGHT)
        busy = status in ("thinking", "speaking")
        self._busy = busy
        self.stop_button.setVisible(busy)
        self._resize_to_content()

    def set_level(self, level: float) -> None:
        self.avatar.set_level(level)
        self.waveform.set_level(level)

    def set_vision_live(self, live: bool) -> None:
        self._vision_live = live
        self.screen_button.set_live(live)

    def set_monitor(self, index: int) -> None:
        self.settings.set("vision.monitor", index)
        self._refresh_monitors()

    def set_mode(self, mode: str) -> None:
        self.mode_toggle.set_mode(mode, animate=False)

    def focus_prompt(self) -> None:
        self.prompt.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def show_drawer_transcript(self, text: str, role: str = "GUBBY", accent: Optional[str] = None) -> None:
        if not self.isVisible():
            return
        self.drawer.show_transcript(text, role, accent)
        self.drawer.reposition()

    def show_confirmation(self, title: str, detail: str = "") -> None:
        if not self.isVisible():
            self.raise_()
            self.show()
        self.drawer.show_confirmation(title, detail)

    def show_info(self, message: str, accent: Optional[str] = None) -> None:
        if not self.isVisible():
            return
        self.drawer.show_info(message, accent)

    def hide_drawer(self) -> None:
        self.drawer.hide_drawer()

    def set_collapsed(self, collapsed: bool) -> None:
        self._collapsed = collapsed

    def refresh_theme(self) -> None:
        self.update()

    # ------------------------------------------------------------- internals
    def _refresh_monitors(self) -> None:
        monitors = list_monitors()
        current = int(self.settings.get("vision.monitor", 1) or 1)
        entries = []
        for monitor in monitors:
            label = monitor.label
            if monitor.index == 0:
                label = "Todas as telas"
            entries.append((monitor.index, label))
        if not entries:
            entries = [(0, "Tela principal")]
        paused = not bool(self.settings.get("vision.enabled", True))
        self.screen_button.set_monitors(entries, current, paused)
        self.screen_button.set_live(not paused)

    def _on_monitor_selected(self, index: int) -> None:
        self.set_monitor(index)
        self.monitor_selected.emit(index)

    def _on_pause_clicked(self, currently_paused: bool) -> None:
        new_state = bool(currently_paused)  # clicking "retomar" resumes
        self.settings.set("vision.enabled", new_state)
        self.set_vision_live(new_state)
        self.vision_pause_changed.emit(not new_state)
        self._refresh_monitors()

    def _on_mode_changed(self, mode: str) -> None:
        self.settings.set("ui.mode", mode)
        self.mode_changed.emit(mode)
        self.show_info(
            "Modo Controle Total: o Gubby pode mover mouse e teclado."
            if mode == "control"
            else "Modo Guia Visual: o Gubby aponta na tela sem tocar no seu mouse.",
            theme.ORANGE if mode == "control" else theme.SKY,
        )

    def _on_mic_toggled(self) -> None:
        self.voice_toggle.emit()

    def _on_permitted(self) -> None:
        self.permitted.emit()

    def _on_denied(self) -> None:
        self.denied.emit()

    def _submit(self) -> None:
        text = self.prompt.text().strip()
        if not text:
            return
        self.prompt.clear()
        self.prompt.clearFocus()
        self.submit_prompt.emit(text)

    def _resize_to_content(self) -> None:
        """Grow only if the layout needs more room than the pill has."""
        needed = self.layout().minimumSize().width() + 8
        if needed > self.width():
            centre = self.x() + self.width() // 2
            self.setFixedWidth(needed)
            self.move(self._clamp_position(QPoint(centre - needed // 2, self.y())))
        if self.drawer.isVisible():
            self.drawer.reposition()

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if watched is self.prompt:
            if event.type() == QEvent.Type.FocusIn:
                self._animate_width(EXPANDED_WIDTH)
            elif event.type() == QEvent.Type.FocusOut:
                self._animate_width(BASE_WIDTH)
        return super().eventFilter(watched, event)

    def _animate_width(self, target: int) -> None:
        if target == self.width() and (target == EXPANDED_WIDTH) == self._expanded:
            return
        self._expanded = target == EXPANDED_WIDTH
        self._width_anim.stop()
        self._width_anim.setStartValue(float(self.width()))
        self._width_anim.setEndValue(float(target))
        self._width_anim.start()

    def _apply_width(self, value) -> None:
        new_width = int(value)
        if new_width == self.width():
            return
        centre = self.x() + self.width() // 2
        self.setFixedWidth(new_width)
        self.move(self._clamp_position(QPoint(centre - new_width // 2, self.y())))
        self.drawer.reposition()

    # ------------------------------------------------------------- painting
    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.pill_rect())
        accent = None
        status = self.avatar.status()
        if status == "thinking":
            accent = QColor(theme.ORANGE)
        elif status == "listening":
            accent = QColor(theme.SKY_LIGHT)
        _ShadowPill.paint_surface(painter, rect, theme.BAR_RADIUS, accent=accent)
        painter.end()

    # --------------------------------------------------------------- events
    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self.drawer.hide_drawer()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(self._clamp_position(event.globalPosition().toPoint() - self._drag_offset))
            if self.drawer.isVisible():
                self.drawer.reposition()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._drag_offset is not None:
            self._drag_offset = None
            self.settings.set("ui.bar_x", self.x())
            self.settings.set("ui.bar_y", self.y())
            self.moved.emit(self.pos())

    def moveEvent(self, event) -> None:  # noqa: N802
        super().moveEvent(event)
        if self.drawer.isVisible():
            self.drawer.reposition()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            if self.drawer.is_confirming():
                self.drawer.denied.emit()
                self.drawer.hide_drawer()
                return
            self.hide_drawer()
            self.prompt.clearFocus()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event) -> None:  # noqa: N802
        self.drawer.hide()
        super().closeEvent(event)


class BarController:
    """Glue object that owns the bar, the mini logo and their shared state."""

    def __init__(self, settings: SettingsManager) -> None:
        self.settings = settings
        self.bar = FloatingBar(settings)
        self.mini = MiniLogo(source=settings.resolve_logo_path())
        self.mini.clicked.connect(self.restore)
        self.bar.collapse_requested.connect(self.collapse)
        self.bar.moved.connect(self._move_mini_near_bar)
        self.mini.moved.connect(self._persist_mini)

    # ---------------------------------------------------------------- state
    def show(self) -> None:
        self.bar.show()
        self.bar.raise_()
        if self.settings.get("ui.collapsed", False):
            self.collapse()
        else:
            self.mini.hide()

    def collapse(self) -> None:
        self.bar.drawer.hide()
        self.bar.hide()
        self.settings.set("ui.collapsed", True)
        self._place_mini()
        self.mini.show()
        self.mini.raise_()

    def restore(self) -> None:
        self.mini.hide()
        self.settings.set("ui.collapsed", False)
        self.bar.show()
        self.bar.raise_()
        self.bar.activateWindow()

    def toggle(self) -> None:
        if self.bar.isVisible():
            self.collapse()
        else:
            self.restore()

    def set_logo(self, path: Optional[str]) -> None:
        self.bar.set_avatar_source(path)
        self.mini.set_source(path)

    def shutdown(self) -> None:
        self.bar.drawer.hide()
        self.bar.hide()
        self.mini.hide()

    # ------------------------------------------------------------- internal
    def _place_mini(self) -> None:
        screen = QGuiApplication.primaryScreen()
        area = screen.availableGeometry() if screen else QRect(0, 0, 1440, 900)
        x = int(self.settings.get("ui.mini_x", -1) or -1)
        y = int(self.settings.get("ui.mini_y", -1) or -1)
        if x < 0 or y < 0:
            x = area.right() - self.mini.width() - 24
            y = area.bottom() - self.mini.height() - 24
        self.mini.move(x, y)

    def _move_mini_near_bar(self, bar_pos: QPoint) -> None:
        if not self.mini.isVisible():
            return
        screen = QGuiApplication.screenAt(bar_pos) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry() if screen else QRect(0, 0, 1440, 900)
        self.mini.move(
            min(area.right() - self.mini.width() - 12, bar_pos.x() + self.bar.width() - self.mini.width()),
            min(area.bottom() - self.mini.height() - 12, bar_pos.y() + self.bar.height()),
        )

    def _persist_mini(self, pos: QPoint) -> None:
        self.settings.set("ui.mini_x", pos.x())
        self.settings.set("ui.mini_y", pos.y())


def current_app() -> Optional[QApplication]:
    return QApplication.instance()
