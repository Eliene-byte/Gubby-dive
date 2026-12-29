"""Gubby's brain stem: turns one prompt into look -> think -> speak -> act.

The agent owns the conversation, the camera (screen frames), the microphone,
the speaker and the input controller. It never touches widgets directly; the UI
subscribes to its signals, which keeps the interface a thin, replaceable shell.
"""

from __future__ import annotations

import asyncio
import os
import time
from typing import Any, Dict, List, Optional, Sequence

from PySide6.QtCore import QObject, QTimer, Signal

from config.settings_manager import SettingsManager
from core.action_parser import parse_reply
from core.async_bus import AsyncBus
from core.llm_router import LLMReply, LLMRouter, ScreenFrame
from core.voice_router import AudioRecorder, VoicePlayer, VoiceRouter, split_sentences
from core.vision_control import (
    InputController,
    ScreenGrabber,
    frame_dimensions,
    is_sensitive,
)


ACTION_INSTRUCTIONS = """
Você é o Gubby, um agente de computador. Você recebe uma captura da tela e o pedido do usuário.

Regras de resposta:
1. Fale como uma pessoa simpática e objetiva, em português do Brasil, no máximo 3 frases.
2. Quando for útil apontar algo na tela, desenhe anotações.
3. Quando for útil agir (mover mouse, clicar, digitar), descreva e devolva as ações.
4. Se a tela não for necessária, responda normalmente sem blocos JSON.

Formato opcional (sempre ao final, em um único bloco ```json):
```json
{
  "annotations": [
    {"type": "arrow", "x1": 120, "y1": 640, "x2": 480, "y2": 320, "label": "Clique aqui"},
    {"type": "box", "x": 300, "y": 200, "width": 420, "height": 120, "label": "Campo de busca"},
    {"type": "circle", "x": 900, "y": 500, "radius": 80, "label": "Arraste isto"},
    {"type": "label", "x": 200, "y": 120, "label": "Observação"}
  ],
  "actions": [
    {"type": "move", "x": 480, "y": 320},
    {"type": "click", "x": 480, "y": 320},
    {"type": "type", "text": "texto para digitar"},
    {"type": "hotkey", "keys": ["ctrl", "l"]},
    {"type": "wait", "seconds": 0.8},
    {"type": "done"}
  ]
}
```

Coordenadas são pixels da imagem que você recebeu. Use apenas tipos suportados:
move, click, double_click, right_click, drag, scroll, type, key, hotkey, wait, done.
"""


class Agent(QObject):
    """Conversation controller with screen vision, voice and computer control."""

    state_changed = Signal(str)
    transcript = Signal(str, str)          # role, text
    annotations_ready = Signal(list, int, int)  # items, frame_w, frame_h
    confirmation_requested = Signal(str, str)   # title, detail
    info = Signal(str)
    error = Signal(str)
    level_changed = Signal(float)
    vision_changed = Signal(bool)
    mode_changed = Signal(str)
    ended = Signal()

    def __init__(
        self,
        settings: SettingsManager,
        bus: Optional[AsyncBus] = None,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.bus = bus or AsyncBus(self)
        self.llm = LLMRouter(settings)
        self.voice = VoiceRouter(settings)
        self.grabber = ScreenGrabber(settings, self)
        self.input = InputController()
        self.recorder = AudioRecorder(self)
        self.player = VoicePlayer(self)

        self._messages: List[Dict[str, str]] = []
        self._state = "idle"
        self._pending_confirmation = None  # (title, detail, actions)
        self._deferred_confirmation = None  # (summary, actions) waiting for TTS

        self._speaking_task: Optional[str] = None
        self._response_task: Optional[str] = None
        self._continuous = False
        self._aborted = False  # set by the kill switch; late callbacks are dropped
        self._utterance_started_at = 0.0
        self._last_voice_at = 0.0
        self._listen_watchdog = QTimer(self)
        self._listen_watchdog.setInterval(220)
        self._listen_watchdog.timeout.connect(self._check_silence)
        self._ui_rects: List[tuple] = []

        self.recorder.level_changed.connect(self._on_mic_level)
        self.recorder.recorded.connect(self._on_utterance)
        self.recorder.failed.connect(self.error.emit)
        self.grabber.failed.connect(self.error.emit)
        self.player.failed.connect(self.error.emit)
        self.player.started.connect(lambda _path: self._set_state("speaking"))
        self.player.finished.connect(self._on_speech_finished)
        self.player.level_changed.connect(self.level_changed.emit)

    # ------------------------------------------------------------------ state
    def state(self) -> str:
        return self._state

    def _set_state(self, state: str) -> None:
        if state == self._state:
            return
        self._state = state
        self.state_changed.emit(state)

    def history(self) -> List[Dict[str, str]]:
        return list(self._messages)

    def clear_history(self) -> None:
        self._messages.clear()

    def set_ui_rects(self, rects: Sequence[tuple]) -> None:
        """Regions that belong to Gubby's own UI (never clickable by the agent)."""
        self._ui_rects = list(rects)
        self.input.set_exclusions(self._ui_rects)

    # ------------------------------------------------------------- lifecycle
    def start(self) -> None:
        if bool(self.settings.get("vision.enabled", True)):
            self.grabber.start()
            self.vision_changed.emit(True)
        self.apply_mode(str(self.settings.get("ui.mode", "copilot")))
        self._set_state("idle")

    def shutdown(self) -> None:
        self.stop_all()
        try:
            self.grabber.stop()
        except Exception:
            pass
        self.recorder.cancel()
        self.player.stop()

    # ----------------------------------------------------------------- vision
    def set_vision_enabled(self, enabled: bool) -> None:
        self.settings.set("vision.enabled", bool(enabled))
        if enabled:
            self.grabber.start()
        else:
            self.grabber.pause(True)
        self.vision_changed.emit(bool(enabled))

    def set_monitor(self, index: int) -> None:
        self.grabber.set_monitor(index)
        self.grabber.request_frame()

    def apply_mode(self, mode: str) -> None:
        mode = mode if mode in ("copilot", "control") else "copilot"
        self.settings.set("ui.mode", mode)
        allowed = mode == "control" and bool(self.settings.get("vision.enabled", True))
        self.input.set_enabled(allowed)
        if allowed:
            self.input.reset_abort()
        self.mode_changed.emit(mode)

    # ------------------------------------------------------------------ text
    def submit_prompt(self, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        if self._state in ("thinking",):
            self.info.emit("O Gubby ainda está pensando na pergunta anterior.")
            return
        self._messages.append({"role": "user", "content": text})
        self.transcript.emit("user", text)
        self._respond()

    def _respond(self) -> None:
        self._aborted = False
        self._set_state("thinking")
        frame = self.grabber.latest if self.settings.get("vision.enabled", True) else None
        image = None
        if frame:
            width, height = frame_dimensions(frame)
            image = ScreenFrame(data=frame, monitor=int(self.settings.get("vision.monitor", 1) or 1),
                                width=width, height=height)

        system = self._system_prompt(with_actions=frame is not None)
        messages = self._trimmed_history()
        self._response_task = self.bus.submit(
            self.llm.chat(messages, image=image, system=system),
            on_done=self._on_reply,
            on_error=self._on_llm_error,
        )

    def _system_prompt(self, with_actions: bool = True) -> str:
        base = str(self.settings.get("assistant.system_prompt", "") or "")
        mode = str(self.settings.get("ui.mode", "copilot"))
        extras = [base]
        if with_actions:
            extras.append(ACTION_INSTRUCTIONS)
        if mode == "control":
            extras.append(
                "O usuário liberou o CONTROLE TOTAL: você pode agir no mouse e teclado. "
                "Prefira ações curtas e seguras, uma de cada vez."
            )
        else:
            extras.append(
                "Modo GUIA VISUAL: não use ações de mouse/teclado. Apenas explique e anote na tela."
            )
        return "\n\n".join(part for part in extras if part).strip()

    def _trimmed_history(self, limit: int = 16) -> List[Dict[str, str]]:
        return self._messages[-limit:]

    def _on_reply(self, reply: LLMReply) -> None:
        self._response_task = None
        if self._aborted:
            # The kill switch fired while the model was answering.
            return
        clean_text, actions, annotations = self._parse_reply(reply.text)
        if not clean_text:
            clean_text = "Pronto." if (actions or annotations) else (reply.text or "Não consegui responder.")
        self._messages.append({"role": "assistant", "content": clean_text})
        self.transcript.emit("gubby", clean_text)

        if annotations:
            width, height = frame_dimensions(self.grabber.latest or b"")
            self.annotations_ready.emit(annotations, width, height)

        mode = str(self.settings.get("ui.mode", "copilot"))
        executable = [action for action in actions if action.get("type") not in ("done", "noop")]
        if mode != "control":
            executable = []

        self._deferred_confirmation = (clean_text, executable) if executable else None
        if self.settings.get("voice.tts_provider"):
            self._speak(clean_text)
        else:
            self._set_state("idle")
            if self._deferred_confirmation:
                summary, actions = self._deferred_confirmation
                self._deferred_confirmation = None
                self._request_confirmation(summary, actions)

    def _on_llm_error(self, message: str) -> None:
        self._response_task = None
        if self._aborted:
            return
        self._set_state("error")
        self.error.emit(message)
        QTimer.singleShot(1400, lambda: self._set_state("idle"))

    @staticmethod
    def _parse_reply(raw: str) -> tuple[str, List[Dict[str, Any]], List[Dict[str, Any]]]:
        return parse_reply(raw)

    # ----------------------------------------------------------------- voice
    def toggle_listening(self) -> None:
        if self.recorder.is_recording():
            self.finish_utterance()
            return
        if self.player.is_playing():
            self.player.stop()
            self._set_state("idle")
        self._continuous = bool(self.settings.get("voice.realtime", True))
        self.start_listening()

    def start_listening(self) -> None:
        self._set_state("listening")
        self._utterance_started_at = time.perf_counter()
        self._last_voice_at = time.perf_counter()
        self.recorder.start()
        self._listen_watchdog.start()
        self.info.emit("Ouvindo..." if self._continuous else "Fale agora — clique de novo para enviar.")

    def start_ptt(self) -> None:
        if self.player.is_playing():
            self.player.stop()
        self._continuous = False
        self._set_state("listening")
        self._utterance_started_at = time.perf_counter()
        self._last_voice_at = time.perf_counter()
        self.recorder.start()
        self._listen_watchdog.stop()

    def end_ptt(self) -> None:
        self.finish_utterance()

    def finish_utterance(self) -> None:
        self._listen_watchdog.stop()
        if not self.recorder.is_recording():
            self._set_state("idle")
            return
        duration = time.perf_counter() - self._utterance_started_at
        path = self.recorder.stop()
        if not path or duration < 0.35:
            self._set_state("idle")
            return
        self._set_state("thinking")
        self.bus.submit(
            self.voice.transcribe(path),
            on_done=self._on_transcribed,
            on_error=self._on_stt_error,
        )

    def _on_mic_level(self, level: float) -> None:
        self.level_changed.emit(level)
        if level > 0.06:
            self._last_voice_at = time.perf_counter()

    def _check_silence(self) -> None:
        if not self.recorder.is_recording() or not self._continuous:
            return
        silence = time.perf_counter() - self._last_voice_at
        spoken = time.perf_counter() - self._utterance_started_at
        if spoken > 0.8 and silence > 1.5:
            self.finish_utterance()

    def _on_utterance(self, path: str) -> None:  # pragma: no cover - emitted by recorder
        self._on_mic_level(0.0)

    def _on_transcribed(self, result) -> None:
        if self._aborted:
            return
        text = (getattr(result, "text", "") or "").strip()
        if not text:
            self._set_state("idle")
            self.info.emit("Não entendi o áudio. Tente falar mais perto do microfone.")
            return
        self.transcript.emit("user", text)
        self._messages.append({"role": "user", "content": text})
        self._respond()

    def _on_stt_error(self, message: str) -> None:
        self._set_state("error")
        self.error.emit(f"Transcrição falhou: {message}")
        QTimer.singleShot(1400, lambda: self._set_state("idle"))

    # ------------------------------------------------------------------- tts
    def _speak(self, text: str) -> None:
        chunks = split_sentences(text, 240)
        if not chunks:
            self._set_state("idle")
            return
        spoken = " ".join(chunks)
        self._set_state("speaking")
        self._speaking_task = self.bus.submit(
            self.voice.synthesize(spoken),
            on_done=self._on_speech_ready,
            on_error=self._on_tts_error,
        )

    def _on_speech_ready(self, result) -> None:
        self._speaking_task = None
        if self._aborted or self._state in ("idle", "error"):
            self._discard_audio(result)
            return
        if not self.player.play(result.path):
            # No audio device/player: keep the conversation flowing and still
            # ask for confirmation instead of stalling the turn.
            self._set_state("idle")
            self._on_speech_finished()

    def _on_tts_error(self, message: str) -> None:
        self._speaking_task = None
        self._set_state("idle")
        self.error.emit(f"Voz indisponível: {message}")
        # The reply is already on screen; never swallow its confirmation.
        self._on_speech_finished()

    def _on_speech_finished(self) -> None:
        if self._aborted:
            return
        if self._state == "speaking":
            self._set_state("idle")
        if self._deferred_confirmation is not None:
            summary, actions = self._deferred_confirmation
            self._deferred_confirmation = None
            self._request_confirmation(summary, actions)

    # ------------------------------------------------------------ confirmation
    def _request_confirmation(self, summary: str, actions: List[Dict[str, Any]]) -> None:
        # A single confirmation covers a bounded plan; the kill switch stays live.
        limit = int(self.settings.get("assistant.max_actions", 12) or 12)
        actions = actions[:limit]
        sensitive = any(is_sensitive(action) for action in actions)
        first = actions[0]
        detail = self._describe_action(first)
        title = (
            "Posso executar esta ação?"
            if len(actions) == 1
            else f"Posso executar estas {len(actions)} ações?"
        )
        if sensitive:
            title = "Ação sensível — confirme antes de eu continuar"
        self._pending_confirmation = (title, detail, actions)
        self.confirmation_requested.emit(title, detail)

    @staticmethod
    def _describe_action(action: Dict[str, Any]) -> str:
        kind = str(action.get("type", "")).lower()
        if kind in ("click", "double_click", "right_click", "move"):
            return f"{kind} em ({action.get('x')}, {action.get('y')})"
        if kind == "type":
            return f'digitar "{str(action.get("text", ""))[:80]}"'
        if kind == "hotkey":
            keys = action.get("keys") or []
            return "atalho " + "+".join(str(key) for key in keys)
        if kind == "key":
            return f"tecla {action.get('key')}"
        if kind == "drag":
            return "arrastar o mouse"
        if kind == "scroll":
            return f"rolar {action.get('amount', 3)}"
        if kind == "wait":
            return f"aguardar {action.get('seconds', 1)}s"
        return kind or "ação"

    def resolve_confirmation(self, allowed: bool) -> None:
        pending, self._pending_confirmation = self._pending_confirmation, None
        if pending is None:
            return
        _, _, actions = pending
        if not allowed:
            self.transcript.emit("gubby", "Sem problemas, não vou executar.")
            self._set_state("idle")
            return
        self._set_state("thinking")
        self.bus.submit(self._run_actions(actions), on_done=self._on_actions_done,
                        on_error=self._on_actions_error)

    async def _run_actions(self, actions: List[Dict[str, Any]]) -> List[str]:
        log: List[str] = []
        self.input.set_exclusions(self._ui_rects)
        for action in actions:
            if self._state in ("idle", "error"):
                break
            line = await asyncio.to_thread(self.input.execute, action)
            log.append(line)
            await asyncio.sleep(0.12)
        return log

    def _on_actions_done(self, log: List[str]) -> None:
        if log:
            self.transcript.emit("gubby", "Feito: " + "; ".join(log[:4]))
        self._set_state("idle")
        self.grabber.request_frame()

    def _on_actions_error(self, message: str) -> None:
        self._set_state("error")
        self.error.emit(message)
        QTimer.singleShot(1400, lambda: self._set_state("idle"))

    # ---------------------------------------------------------------- control
    def stop_all(self) -> None:
        """Kill switch: silence the voice, stop the hands and drop any request."""
        self._aborted = True
        for task in (self._response_task, self._speaking_task):
            if task:
                self.bus.cancel(task)
        self._response_task = None
        self._speaking_task = None
        try:
            self.player.stop()
        except Exception:
            pass
        self.recorder.cancel()
        self._listen_watchdog.stop()
        self.input.abort()
        self._pending_confirmation = None
        self._deferred_confirmation = None
        self._set_state("idle")

    @staticmethod
    def _discard_audio(result) -> None:
        path = getattr(result, "path", None)
        if path and os.path.isfile(path):
            try:
                os.unlink(path)
            except OSError:
                pass

    def stop_speaking(self) -> None:
        if self._speaking_task:
            self.bus.cancel(self._speaking_task)
            self._speaking_task = None
        self.player.stop()
        if self._state == "speaking":
            self._set_state("idle")

    def is_busy(self) -> bool:
        return self._state in ("thinking", "speaking", "listening")

    def is_recording(self) -> bool:
        return self.recorder.is_recording()
