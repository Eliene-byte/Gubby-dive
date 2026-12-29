"""Gubby Dive — desktop entry point.

Boots the configuration hub, the Skydive-style floating bar, the click-through
annotation layer and the agent that connects them. Run with:

    python main.py

Extras used while developing the visuals:

    python main.py --demo-overlay   # preview the annotation layer
    python main.py --bar-only       # skip the hub and go straight to the pill
    python main.py --reset          # forget settings.json and start over
"""

from __future__ import annotations

import os
import sys
import threading
from typing import Optional

from PySide6.QtCore import QObject, QTimer, Qt, Signal
from PySide6.QtGui import QAction, QGuiApplication, QKeySequence, QPalette, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QMenu,
    QSystemTrayIcon,
)

from config.settings_manager import SettingsManager
from core.agent import Agent
from core.async_bus import AsyncBus
from ui import theme
from ui.asset_loader import app_icon
from ui.floating_bar import BarController
from ui.hub_window import HubWindow
from ui.overlay import AnnotationOverlay, demo_annotations


# --------------------------------------------------------------------------
# Global kill switch (Esc + Esc), works even when another app has focus
# --------------------------------------------------------------------------
class HotkeyBridge(QObject):
    double_escape = Signal()


class KillSwitchListener:
    """Listens for a double Escape anywhere in the OS."""

    WINDOW = 0.7

    def __init__(self, bridge: HotkeyBridge) -> None:
        self._bridge = bridge
        self._listener = None
        self._last_escape = 0.0
        self._lock = threading.Lock()

    def start(self) -> bool:
        try:
            from pynput import keyboard
        except Exception:
            return False

        def on_press(key) -> None:
            try:
                is_escape = key == keyboard.Key.esc
            except Exception:
                is_escape = False
            if not is_escape:
                return
            import time

            now = time.perf_counter()
            with self._lock:
                delta = now - self._last_escape
                self._last_escape = now
            if delta < self.WINDOW:
                self._last_escape = 0.0
                self._bridge.double_escape.emit()

        try:
            self._listener = keyboard.Listener(on_press=on_press)
            self._listener.daemon = True
            self._listener.start()
            return True
        except Exception:
            self._listener = None
            return False

    def stop(self) -> None:
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception:
                pass
            self._listener = None


# --------------------------------------------------------------------------
# Application shell
# --------------------------------------------------------------------------
class GubbyDive(QObject):
    def __init__(self, app: QApplication, settings: SettingsManager) -> None:
        super().__init__()
        self.app = app
        self.settings = settings
        self.bus = AsyncBus(self)

        self.hub = HubWindow(settings, self.bus)
        self.bar_controller = BarController(settings)
        self.bar = self.bar_controller.bar
        self.overlay = AnnotationOverlay()
        self.agent = Agent(settings, self.bus, self)
        self.hotkey_bridge = HotkeyBridge()
        self.kill_switch = KillSwitchListener(self.hotkey_bridge)
        self._agent_started = False
        self._quitting = False

        self._build_tray()
        self._wire_hub()
        self._wire_bar()
        self._wire_agent()
        self._install_shortcuts()

        self.hotkey_bridge.double_escape.connect(self.trigger_kill_switch)
        self.kill_switch.start()

        self.agent.set_ui_rects(self._ui_rects())
        QTimer.singleShot(120, self._boot)

    # ------------------------------------------------------------------- boot
    def _boot(self) -> None:
        self.hub.show_hub()
        self.bar_controller.show()
        self._sync_logo()
        if "--bar-only" in sys.argv:
            self.start_session()
        if "--demo-overlay" in sys.argv:
            demo_annotations(self.overlay)

    def _sync_logo(self) -> None:
        path = self.settings.resolve_logo_path()
        self.bar_controller.set_logo(path)
        icon = app_icon(128)
        self.app.setWindowIcon(icon)
        self.hub.setWindowIcon(icon)
        if self.tray is not None:
            self.tray.setIcon(icon)

    # ------------------------------------------------------------------- tray
    def _build_tray(self) -> None:
        self.tray: Optional[QSystemTrayIcon] = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(app_icon(64), self)
        menu = QMenu()
        menu.setFont(theme.app_font(12))
        menu.setStyleSheet(
            f"""
            QMenu {{ background: {theme.SURFACE_HIGH}; color: {theme.TEXT};
                     border: 1px solid {theme.BORDER}; border-radius: 10px; padding: 6px; }}
            QMenu::item {{ padding: 7px 22px 7px 12px; border-radius: 6px; }}
            QMenu::item:selected {{ background: {theme.SKY}; color: #FFFFFF; }}
            QMenu::separator {{ height: 1px; background: {theme.BORDER}; margin: 4px 6px; }}
            """
        )

        open_bar = QAction("Mostrar barra do Gubby", menu)
        open_bar.triggered.connect(self.bar_controller.restore)
        menu.addAction(open_bar)

        open_hub = QAction("Central de modelos e voz", menu)
        open_hub.triggered.connect(lambda: self.hub.show_hub())
        menu.addAction(open_hub)

        menu.addSeparator()
        kill = QAction("Interromper tudo (Esc + Esc)", menu)
        kill.triggered.connect(self.trigger_kill_switch)
        menu.addAction(kill)
        menu.addSeparator()

        quit_action = QAction("Sair do Gubby Dive", menu)
        quit_action.triggered.connect(self.quit)
        menu.addAction(quit_action)

        self.tray.setContextMenu(menu)
        self.tray.setToolTip("Gubby Dive — seu copiloto de tela")
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _on_tray_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                      QSystemTrayIcon.ActivationReason.DoubleClick):
            if self.bar.isVisible():
                self.bar_controller.collapse()
            else:
                self.bar_controller.restore()

    # ------------------------------------------------------------------ wiring
    def _wire_hub(self) -> None:
        self.hub.start_requested.connect(self.start_session)
        self.hub.logo_changed.connect(self._on_logo_changed)
        self.hub.settings_saved.connect(self._apply_settings)

    def _wire_bar(self) -> None:
        bar = self.bar
        bar.submit_prompt.connect(self._on_prompt)
        bar.voice_toggle.connect(self._on_voice_toggle)
        bar.ptt_started.connect(self._ensure_agent_started)
        bar.ptt_started.connect(self.agent.start_ptt)
        bar.ptt_finished.connect(self.agent.end_ptt)
        bar.mode_changed.connect(self._on_mode_changed)
        bar.vision_pause_changed.connect(self._on_vision_pause)
        bar.monitor_selected.connect(self.agent.set_monitor)
        bar.settings_requested.connect(lambda tab=0: self.hub.show_hub(tab))
        bar.avatar_clicked.connect(lambda: self.hub.show_hub(0))
        bar.collapse_requested.connect(self.bar_controller.collapse)
        bar.stop_requested.connect(self.trigger_kill_switch)
        bar.permitted.connect(lambda: self.agent.resolve_confirmation(True))
        bar.denied.connect(lambda: self.agent.resolve_confirmation(False))
        bar.moved.connect(lambda _pos: self._refresh_ui_rects())
        bar.drawer.dismissed.connect(lambda: self.agent.resolve_confirmation(False))

    def _wire_agent(self) -> None:
        agent = self.agent
        agent.state_changed.connect(self._on_agent_state)
        agent.transcript.connect(self._on_transcript)
        agent.annotations_ready.connect(self._on_annotations)
        agent.confirmation_requested.connect(self._on_confirmation)
        agent.info.connect(lambda message: self.bar.show_info(message))
        agent.error.connect(self._on_agent_error)
        agent.level_changed.connect(self.bar.set_level)
        agent.vision_changed.connect(self.bar.set_vision_live)
        agent.mode_changed.connect(self.bar.set_mode)

    def _install_shortcuts(self) -> None:
        self._kill_shortcut = QShortcut(QKeySequence("Esc, Esc"), self.bar)
        self._kill_shortcut.activated.connect(self.trigger_kill_switch)

        self._focus_shortcut = QShortcut(QKeySequence("Ctrl+Space"), self.bar)
        self._focus_shortcut.activated.connect(self.bar.focus_prompt)

        self._mode_shortcut = QShortcut(QKeySequence("Ctrl+M"), self.bar)
        self._mode_shortcut.activated.connect(self.bar.mode_toggle.toggle)

    # --------------------------------------------------------------- session
    def start_session(self) -> None:
        self._ensure_agent_started()
        self.bar_controller.restore()
        self.bar.set_status("idle")
        self._apply_settings()
        self._refresh_ui_rects()
        self.bar.show_info(
            "Gubby pronto para decolar. Segure o microfone para falar ou escreva um pedido.",
            theme.SKY,
        )

    def _ensure_agent_started(self) -> None:
        if self._agent_started:
            return
        self.agent.start()
        self._agent_started = True

    def _apply_settings(self) -> None:
        mode = str(self.settings.get("ui.mode", "copilot"))
        self.bar.set_mode(mode)
        self.agent.apply_mode(mode)
        self.agent.set_vision_enabled(bool(self.settings.get("vision.enabled", True)))
        self.agent.set_monitor(int(self.settings.get("vision.monitor", 1) or 1))
        self._sync_logo()

    def _on_logo_changed(self, path: str) -> None:
        self.bar_controller.set_logo(path)
        icon = app_icon(128)
        self.app.setWindowIcon(icon)
        self.hub.setWindowIcon(icon)
        if self.tray is not None:
            self.tray.setIcon(icon)

    # ----------------------------------------------------------------- events
    def _on_prompt(self, text: str) -> None:
        self._ensure_agent_started()
        self.bar.set_vision_live(bool(self.settings.get("vision.enabled", True)))
        self.agent.submit_prompt(text)

    def _on_voice_toggle(self) -> None:
        self._ensure_agent_started()
        self.agent.toggle_listening()

    def _on_mode_changed(self, mode: str) -> None:
        self.agent.apply_mode(mode)

    def _on_vision_pause(self, paused: bool) -> None:
        self.agent.set_vision_enabled(not paused)
        self.bar.set_vision_live(not paused)

    def _on_agent_state(self, state: str) -> None:
        self.bar.set_status(state)
        if state == "listening":
            self.bar.drawer.show_transcript(
                "Estou ouvindo você...", "GUBBY", theme.SKY_LIGHT
            )

    def _on_transcript(self, role: str, text: str) -> None:
        if role == "user":
            self.bar.drawer.show_transcript(text, "VOCÊ", theme.TEXT_MUTED)
        else:
            self.bar.drawer.show_transcript(text, "GUBBY", theme.SKY)

    def _on_annotations(self, items: list, frame_width: int, frame_height: int) -> None:
        if not bool(self.settings.get("vision.enabled", True)):
            return
        monitor_index = int(self.settings.get("vision.monitor", 1) or 1)
        from core.vision_control import list_monitors

        monitors = list_monitors()
        chosen = next((m for m in monitors if m.index == monitor_index), None)
        if chosen is not None:
            self.overlay.set_monitor_geometry(*chosen.geometry)
        if frame_width and frame_height:
            self.overlay.set_frame_size(frame_width, frame_height)
        self.overlay.draw_annotations(items)

    def _on_confirmation(self, title: str, detail: str) -> None:
        self.bar.show_confirmation(title, detail)

    def _on_agent_error(self, message: str) -> None:
        self.bar.show_info(message, theme.RED)

    def trigger_kill_switch(self) -> None:
        """Esc+Esc: stop speech, input and pending work in one shot."""
        self.agent.stop_all()
        self.overlay.clear_annotations()
        self.bar.hide_drawer()
        self.bar.show_info("Tudo parado. Estou aqui quando precisar.", theme.ORANGE)

    # ------------------------------------------------------------------ utils
    def _ui_rects(self) -> list:
        rects = []
        if self.bar.isVisible():
            rect = self.bar.pill_global_rect()
            rects.append((rect.x(), rect.y(), rect.width(), rect.height()))
        if self.bar_controller.mini.isVisible():
            rect = self.bar_controller.mini.frameGeometry()
            rects.append((rect.x(), rect.y(), rect.width(), rect.height()))
        return rects

    def _refresh_ui_rects(self) -> None:
        self.agent.set_ui_rects(self._ui_rects())

    # ------------------------------------------------------------------- quit
    def quit(self) -> None:
        if self._quitting:
            return
        self._quitting = True
        try:
            self.kill_switch.stop()
            self.overlay.clear()
            self.agent.shutdown()
            self.bar_controller.shutdown()
            self.hub.shutdown()
            if self.tray is not None:
                self.tray.hide()
            self.bus.shutdown()
        finally:
            self.app.quit()


def configure_application(app: QApplication) -> None:
    app.setApplicationName("Gubby Dive")
    app.setApplicationDisplayName("Gubby Dive")
    app.setOrganizationName("Gubby")
    app.setApplicationVersion("1.0.0")
    app.setQuitOnLastWindowClosed(False)
    app.setFont(theme.app_font(13))
    app.setStyle("Fusion")
    palette = app.palette()
    palette.setColor(QPalette.ColorRole.PlaceholderText, theme.qcolor(theme.TEXT_DIM))
    palette.setColor(QPalette.ColorRole.Window, theme.qcolor(theme.SLATE))
    palette.setColor(QPalette.ColorRole.WindowText, theme.qcolor(theme.TEXT))
    palette.setColor(QPalette.ColorRole.Base, theme.qcolor(theme.SURFACE_LOW))
    palette.setColor(QPalette.ColorRole.Text, theme.qcolor(theme.TEXT))
    palette.setColor(QPalette.ColorRole.Button, theme.qcolor(theme.SURFACE))
    palette.setColor(QPalette.ColorRole.ButtonText, theme.qcolor(theme.TEXT))
    app.setPalette(palette)
    if sys.platform.startswith("win"):
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(  # type: ignore[attr-defined]
                "Gubby.Dive.Agent.1"
            )
        except Exception:
            pass


def main(argv: Optional[list] = None) -> int:
    argv = list(sys.argv if argv is None else argv)

    if "--reset" in argv:
        settings_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "settings.json")
        if os.path.exists(settings_path):
            os.unlink(settings_path)

    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(argv)
    configure_application(app)

    settings = SettingsManager()
    shell = GubbyDive(app, settings)

    app.aboutToQuit.connect(shell.quit)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
