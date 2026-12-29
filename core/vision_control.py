"""Screen streaming (frame diffing at up to 60 FPS) and OS input control.

``ScreenGrabber`` runs a dedicated capture thread so the UI never stutters:
each frame is compared against the previous one on a coarse grayscale grid and
only *changed* frames are encoded to JPEG and forwarded to the agent.
``InputController`` wraps pyautogui with strict safety rails (corner fail-safe,
coordinate clamping, instant abort).
"""

from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QObject, QThread, Qt, Signal
from PySide6.QtGui import QImage

from config.settings_manager import SettingsManager
from core.frame_diff import FrameDiffer


# --------------------------------------------------------------------------
# Monitor enumeration
# --------------------------------------------------------------------------
@dataclass
class MonitorInfo:
    index: int
    left: int
    top: int
    width: int
    height: int

    @property
    def label(self) -> str:
        if self.index == 0:
            return f"Todas as telas ({self.width}x{self.height})"
        return f"Monitor {self.index} ({self.width}x{self.height})"

    @property
    def geometry(self) -> Tuple[int, int, int, int]:
        return (self.left, self.top, self.width, self.height)


def list_monitors() -> List[MonitorInfo]:
    """All screens available to mss (index 0 is the virtual desktop)."""
    try:
        import mss

        with mss.mss() as sct:
            monitors = sct.monitors or []
    except Exception:
        monitors = []
    infos: List[MonitorInfo] = []
    for index, monitor in enumerate(monitors):
        infos.append(
            MonitorInfo(
                index=index,
                left=int(monitor.get("left", 0)),
                top=int(monitor.get("top", 0)),
                width=int(monitor.get("width", 0)),
                height=int(monitor.get("height", 0)),
            )
        )
    return infos


# --------------------------------------------------------------------------
# Frame diffing
# --------------------------------------------------------------------------
# --------------------------------------------------------------------------
# Capture thread
# --------------------------------------------------------------------------
class _CaptureThread(QThread):
    frame = Signal(bytes, float, int)
    failed = Signal(str)

    def __init__(self, settings: SettingsManager, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.settings = settings
        self._running = False
        self._paused = False
        self._force = True
        self._monitor = int(settings.get("vision.monitor", 1) or 1)
        self._fps = max(1, min(60, int(settings.get("vision.fps", 8) or 8)))
        self._threshold = float(settings.get("vision.diff_threshold", 1.5) or 1.5)
        self._quality = int(settings.get("vision.jpeg_quality", 70) or 70)
        self._max_width = int(settings.get("vision.max_width", 1280) or 1280)
        self._lock = threading.Lock()

    # ----------------------------------------------------------- controls
    def configure(self, monitor: Optional[int] = None, fps: Optional[int] = None) -> None:
        with self._lock:
            if monitor is not None:
                self._monitor = max(0, int(monitor))
            if fps is not None:
                self._fps = max(1, min(60, int(fps)))
            self._force = True

    def set_paused(self, paused: bool) -> None:
        self._paused = paused
        if not paused:
            self._force = True

    def request_frame(self) -> None:
        self._force = True

    def stop(self) -> None:
        self._running = False

    # --------------------------------------------------------------- loop
    def run(self) -> None:  # noqa: C901 - a capture loop is linear by nature
        try:
            import mss
            import numpy as np
        except ImportError as exc:
            self.failed.emit(f"Captura de tela indisponível: {exc}")
            return

        self._running = True
        differ = FrameDiffer()
        try:
            with mss.mss() as sct:
                while self._running:
                    started = time.perf_counter()
                    with self._lock:
                        monitor_index = self._monitor
                        fps = self._fps
                        force = self._force
                        self._force = False
                    if self._paused and not force:
                        time.sleep(0.08)
                        continue

                    monitors = sct.monitors or []
                    if not monitors:
                        time.sleep(0.4)
                        continue
                    if monitor_index >= len(monitors):
                        monitor_index = 1 if len(monitors) > 1 else 0
                    monitor = monitors[monitor_index]

                    try:
                        shot = sct.grab(monitor)
                    except Exception as exc:
                        self.failed.emit(f"Falha ao capturar a tela: {exc}")
                        time.sleep(0.5)
                        continue

                    array = np.frombuffer(shot.bgra, dtype=np.uint8).reshape(
                        shot.height, shot.width, 4
                    )
                    changed = differ.score(array[:, :, :3])
                    if not force and not self._paused and changed < self._threshold:
                        self._sleep_remaining(started, fps)
                        continue

                    jpeg = self._encode(array, shot.width, shot.height)
                    if jpeg:
                        self.frame.emit(jpeg, changed, monitor_index)
                    self._sleep_remaining(started, fps)
        except Exception as exc:  # pragma: no cover - safety net for odd drivers
            self.failed.emit(f"Captura interrompida: {exc}")

    def _sleep_remaining(self, started: float, fps: int) -> None:
        budget = 1.0 / max(1, fps)
        elapsed = time.perf_counter() - started
        remaining = budget - elapsed
        if remaining > 0:
            time.sleep(remaining)

    def _encode(self, array, width: int, height: int) -> bytes:
        """BGRA numpy array -> JPEG bytes, downscaled for cheap tokens."""
        image = QImage(
            array.data, width, height, width * 4, QImage.Format.Format_ARGB32
        ).copy()
        if width > self._max_width:
            image = image.scaled(
                self._max_width,
                int(height * self._max_width / width),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, "JPEG", self._quality)
        data = bytes(buffer.data())
        buffer.close()
        return data


class ScreenGrabber(QObject):
    """Public facade around the capture thread."""

    frame_ready = Signal(bytes, float, int)
    failed = Signal(str)
    active_changed = Signal(bool)

    def __init__(self, settings: SettingsManager, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.settings = settings
        self._thread: Optional[_CaptureThread] = None
        self._latest: Optional[bytes] = None
        self._latest_score = 0.0
        self._active = False

    # ------------------------------------------------------------- control
    def start(self) -> None:
        if self._thread is not None and self._thread.isRunning():
            self._thread.set_paused(False)
            return
        self._thread = _CaptureThread(self.settings, self)
        self._thread.frame.connect(self._on_frame)
        self._thread.failed.connect(self.failed.emit)
        self._thread.start()
        self._active = True
        self.active_changed.emit(True)

    def stop(self) -> None:
        if self._thread is not None:
            self._thread.stop()
            self._thread.wait(1500)
            self._thread = None
        self._active = False
        self._latest = None
        self.active_changed.emit(False)

    def pause(self, paused: bool) -> None:
        if self._thread is not None:
            self._thread.set_paused(paused)
        if not paused and self._thread is None:
            self.start()
        self._active = not paused
        self.active_changed.emit(self._active)

    def is_active(self) -> bool:
        return self._active and self._thread is not None

    def set_monitor(self, index: int) -> None:
        self.settings.set("vision.monitor", int(index))
        if self._thread is not None:
            self._thread.configure(monitor=index)

    def set_fps(self, fps: int) -> None:
        self.settings.set("vision.fps", int(fps))
        if self._thread is not None:
            self._thread.configure(fps=fps)

    def request_frame(self) -> None:
        if self._thread is not None:
            self._thread.request_frame()

    # ---------------------------------------------------------------- data
    @property
    def latest(self) -> Optional[bytes]:
        return self._latest

    @property
    def latest_score(self) -> float:
        return self._latest_score

    def _on_frame(self, data: bytes, score: float, monitor: int) -> None:
        self._latest = data
        self._latest_score = score
        self.frame_ready.emit(data, score, monitor)


# --------------------------------------------------------------------------
# OS input control
# --------------------------------------------------------------------------
SENSITIVE_KEYWORDS = (
    "senha",
    "password",
    "pagar",
    "comprar",
    "payment",
    "checkout",
    "excluir",
    "deletar",
    "delete",
    "formatar",
    "transferir",
    "banco",
    "bank",
    "sudo",
    "rm -rf",
    "shutdown",
)


def is_sensitive(action: Dict[str, Any]) -> bool:
    """Heuristic: does this action deserve an explicit confirmation?"""
    if action.get("sensitive"):
        return True
    text = " ".join(str(value) for value in action.values()).lower()
    return any(keyword in text for keyword in SENSITIVE_KEYWORDS)


class InputController:
    """Mouse and keyboard control with explicit, revocable permission."""

    def __init__(self) -> None:
        self._backend = None
        self._enabled = False
        self._abort = threading.Event()
        self._exclusions: List[Tuple[int, int, int, int]] = []
        self._last_action_at = 0.0
        self._screen_size = (0, 0)
        self._lock = threading.Lock()

    # ----------------------------------------------------------- lifecycle
    def _ensure_backend(self) -> bool:
        if self._backend is not None:
            return True
        try:
            import pyautogui

            pyautogui.FAILSAFE = True
            pyautogui.PAUSE = 0.03
            self._backend = pyautogui
            size = pyautogui.size()
            self._screen_size = (int(size.width), int(size.height))
            return True
        except Exception:
            self._backend = False
            return False

    def available(self) -> bool:
        return self._ensure_backend()

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)

    def enabled(self) -> bool:
        return self._enabled

    def abort(self) -> None:
        """Kill switch: stop any gesture in progress immediately."""
        self._abort.set()
        self._enabled = False

    def reset_abort(self) -> None:
        self._abort.clear()

    def set_exclusions(self, rects: Sequence[Tuple[int, int, int, int]]) -> None:
        """UI rectangles (e.g. the floating bar) where Gubby must not click."""
        self._exclusions = [(int(x), int(y), int(w), int(h)) for x, y, w, h in rects]

    def screen_size(self) -> Tuple[int, int]:
        self._ensure_backend()
        return self._screen_size

    # ------------------------------------------------------------ execution
    def execute(self, action: Dict[str, Any]) -> str:
        """Run one action dict; returns a short human readable log line."""
        kind = str(action.get("type") or action.get("action") or "").lower()
        if not kind:
            raise ValueError("Ação sem tipo.")
        if self._abort.is_set():
            raise RuntimeError("Ação cancelada pelo usuário.")
        if kind not in ("wait", "done", "noop") and not self._enabled:
            raise PermissionError(
                "Modo Guia Visual ativo: mude para Controle Total para usar o mouse e o teclado."
            )
        if not self._ensure_backend() and kind not in ("wait", "done", "noop"):
            raise RuntimeError("pyautogui não está disponível neste sistema.")

        backend = self._backend
        self._last_action_at = time.perf_counter()

        if kind in ("move", "mousemove"):
            x, y = self._clamp(action.get("x"), action.get("y"))
            backend.moveTo(x, y, duration=float(action.get("duration", 0.18)))
            return f"mover para ({x}, {y})"

        if kind in ("click", "left_click"):
            x, y = self._clamp(action.get("x"), action.get("y"), keep_none=True)
            self._guard_point(x, y)
            if x is None:
                backend.click(button="left")
            else:
                backend.click(x=x, y=y, button="left")
            return f"clique em ({x}, {y})" if x is not None else "clique"

        if kind in ("double_click", "doubleclick"):
            x, y = self._clamp(action.get("x"), action.get("y"), keep_none=True)
            self._guard_point(x, y)
            if x is None:
                backend.doubleClick(button="left")
            else:
                backend.doubleClick(x=x, y=y, interval=0.08)
            return f"duplo clique em ({x}, {y})"

        if kind in ("right_click", "rightclick"):
            x, y = self._clamp(action.get("x"), action.get("y"), keep_none=True)
            self._guard_point(x, y)
            if x is None:
                backend.click(button="right")
            else:
                backend.click(x=x, y=y, button="right")
            return f"clique direito em ({x}, {y})"

        if kind == "drag":
            start = self._clamp(action.get("from_x"), action.get("from_y"))
            end = self._clamp(action.get("to_x"), action.get("to_y"))
            self._guard_point(*start)
            self._guard_point(*end)
            backend.moveTo(*start, duration=0.15)
            backend.mouseDown()
            backend.moveTo(*end, duration=float(action.get("duration", 0.45)))
            backend.mouseUp()
            return f"arrastar de {start} até {end}"

        if kind == "scroll":
            amount = int(action.get("amount", action.get("clicks", 3)))
            x, y = self._clamp(action.get("x"), action.get("y"), keep_none=True)
            if x is not None:
                backend.moveTo(x, y)
            backend.scroll(amount)
            return f"rolar {amount}"

        if kind in ("type", "write", "text"):
            text = str(action.get("text", ""))
            if self._abort.is_set():
                raise RuntimeError("Digitação cancelada.")
            backend.write(text, interval=float(action.get("interval", 0.012)))
            return f'digitar "{text[:32]}{"…" if len(text) > 32 else ""}"'

        if kind in ("key", "press"):
            key = str(action.get("key") or action.get("name") or "").lower()
            if not key:
                raise ValueError("Ação de tecla sem 'key'.")
            backend.press(key)
            return f"tecla {key}"

        if kind == "hotkey":
            keys = action.get("keys") or []
            if isinstance(keys, str):
                keys = [part.strip() for part in keys.split("+") if part.strip()]
            keys = [str(key).lower() for key in keys]
            if not keys:
                raise ValueError("Atalho sem teclas.")
            backend.hotkey(*keys)
            return "atalho " + "+".join(keys)

        if kind == "wait":
            seconds = max(0.0, min(10.0, float(action.get("seconds", 1.0))))
            deadline = time.perf_counter() + seconds
            while time.perf_counter() < deadline:
                if self._abort.is_set():
                    raise RuntimeError("Ação cancelada pelo usuário.")
                time.sleep(0.05)
            return f"aguardar {seconds:.1f}s"

        if kind in ("done", "noop"):
            return "concluído"

        raise ValueError(f"Ação não suportada: {kind}")

    # -------------------------------------------------------------- internal
    def _clamp(self, x: Any, y: Any, keep_none: bool = False):
        self._ensure_backend()
        width, height = self._screen_size or (0, 0)
        if x is None or y is None:
            if keep_none:
                return None, None
            raise ValueError("Coordenadas ausentes para a ação.")
        try:
            px = int(float(x))
            py = int(float(y))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Coordenadas inválidas: {x}, {y}") from exc
        if width and height:
            px = max(0, min(width - 1, px))
            py = max(0, min(height - 1, py))
        return px, py

    def _guard_point(self, x: Optional[int], y: Optional[int]) -> None:
        """Refuse clicks that would land on Gubby's own controls."""
        if x is None or y is None:
            return
        for left, top, width, height in self._exclusions:
            if left <= x <= left + width and top <= y <= top + height:
                raise PermissionError(
                    "Essa região pertence à interface do Gubby. Ajuste a ação."
                )


def actions_per_minute_limit() -> int:
    return 90


def estimate_animation_frames(distance: float, speed: float = 1800.0) -> int:
    """Number of interpolation steps for a natural looking cursor glide."""
    return max(4, int(math.ceil(max(1.0, distance) / max(1.0, speed) * 60)))


def frame_dimensions(jpeg: bytes) -> Tuple[int, int]:
    """Size of an encoded screen frame, used to map annotations to the screen."""
    if not jpeg:
        return (0, 0)
    image = QImage.fromData(QByteArray(jpeg), "JPEG")
    if image.isNull():
        return (0, 0)
    return (image.width(), image.height())
