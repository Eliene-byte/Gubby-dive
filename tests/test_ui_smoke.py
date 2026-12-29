"""Smoke tests for the Qt side of Gubby Dive (no display required).

The suite runs the real widgets on the ``offscreen`` Qt platform, feeds them
synthetic events and checks the state machine end to end:

* every brain / STT / TTS provider builds its panel and persists its values;
* the floating capsule submits prompts, toggles modes, collapses and restores;
* the confirmation drawer answers with ``Permitir`` / ``Recusar``;
* the agent asks for confirmation after the reply, and the kill switch drops
  late answers instead of executing them.

    python tests/test_ui_smoke.py

If Qt cannot start on this machine the suite is skipped with exit code 0, so
``python tests/test_ui_smoke.py`` stays safe in CI containers without a GPU.
"""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import traceback
from typing import Any, Callable, List

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:  # pragma: no cover - depends on the machine
    from PySide6.QtCore import QEventLoop, Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
except Exception as exc:  # pragma: no cover
    print(f"Qt indisponível ({exc}) — testes de UI ignorados.")
    raise SystemExit(0)

from config.settings_manager import SettingsManager  # noqa: E402
from core import catalog  # noqa: E402
from core.agent import Agent  # noqa: E402
from core.llm_router import LLMReply  # noqa: E402
from core.voice_router import TTSResult  # noqa: E402
from ui.floating_bar import BarController  # noqa: E402
from ui.hub_window import HubWindow  # noqa: E402
from ui.overlay import AnnotationOverlay  # noqa: E402

LOGIN_REPLY = """Vou clicar no campo de busca.

```json
{"actions":[{"type":"click","x":845,"y":612},{"type":"type","text":"recife"}],
 "annotations":[{"kind":"box","x":800,"y":560,"w":200,"h":90,"label":"Buscar"}]}
```"""


class Harness:
    """Owns the QApplication plus the temporary settings used by every test."""

    def __init__(self) -> None:
        self.app = QApplication.instance() or QApplication([])
        self.tmp = tempfile.mkdtemp(prefix="gubby-ui-")
        self.settings = SettingsManager(app_dir=self.tmp)
        self.settings.set("logo_path", os.path.join(ROOT, "assets", "gubby_logo.png"), autosave=True)
        self.errors: List[str] = []
        sys.excepthook = self._on_error

    def _on_error(self, exc_type, exc, tb) -> None:
        self.errors.append("".join(traceback.format_exception(exc_type, exc, tb)))

    def pump(self, ms: int = 140) -> None:
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()


H: Harness


# --------------------------------------------------------------------------
# Hub
# --------------------------------------------------------------------------
def test_brain_providers_round_trip() -> None:
    hub = HubWindow(H.settings)
    hub.show()
    H.pump(180)
    try:
        for provider in catalog.BRAIN_PROVIDERS:
            hub._select_brain(provider.key)
            H.pump(40)
            field = getattr(hub, "brain_key_field", None)
            assert (field is not None) == bool(provider.needs_key and provider.key != "custom"), provider.key
            if field is not None:
                field.edit.setText(f"key-{provider.key}")
                field.edit.editingFinished.emit()
                H.pump(20)
                assert H.settings.get(f"brain.keys.{provider.key}") == f"key-{provider.key}"
            if provider.key == "custom":
                assert hub.custom_url is not None
                continue
            combo = hub.brain_model_combo
            assert combo is not None and combo.count() >= 1, provider.key
            combo.setCurrentIndex(combo.count() - 1)
            H.pump(20)
            assert H.settings.get("brain.model") == combo.currentData(), provider.key
    finally:
        hub.close()
    assert not H.errors, H.errors


def test_custom_provider_fields_persist() -> None:
    hub = HubWindow(H.settings)
    hub._select_brain("custom")
    H.pump(80)
    try:
        for field, value in (
            (hub.custom_name, "Meu Hub"),
            (hub.custom_url, "https://api.exemplo.com/v1"),
            (hub.custom_model, "modelo-x"),
            (hub.custom_key, "sk-custom"),
        ):
            field.edit.setText(value)
            field.edit.editingFinished.emit()
        hub.custom_format.setCurrentIndex(2)
        H.pump(60)
        assert H.settings.get("brain.custom.name") == "Meu Hub"
        assert H.settings.get("brain.custom.base_url") == "https://api.exemplo.com/v1"
        assert H.settings.get("brain.custom.model_id") == "modelo-x"
        assert H.settings.get("brain.custom.api_key") == "sk-custom"
        assert H.settings.get("brain.custom.format") == hub.custom_format.currentData()
    finally:
        hub.close()
    assert not H.errors, H.errors


def test_missing_key_is_a_friendly_error() -> None:
    hub = HubWindow(H.settings)
    hub._select_brain("openai")
    H.pump(60)
    H.settings.set("brain.keys.openai", "", autosave=True)
    try:
        for button in hub.brain_panel.findChildren(type(hub.start_button)):
            if "Testar" in button.text():
                button.click()
                break
        H.pump(220)
        assert H.settings.get("brain.keys.openai") == ""
        assert not H.errors, H.errors
    finally:
        hub.close()


def test_voice_tabs_and_toggles() -> None:
    hub = HubWindow(H.settings)
    hub.tabs.setCurrentIndex(1)
    H.pump(120)
    try:
        for stt in catalog.STT_PROVIDERS:
            hub._select_stt(stt.key)
            H.pump(40)
            assert H.settings.get("voice.stt_provider") == stt.key
        for tts in catalog.TTS_PROVIDERS:
            hub._select_tts(tts.key)
            H.pump(40)
            assert H.settings.get("voice.tts_provider") == tts.key
            combo = hub.tts_voice_combo
            assert combo is not None and combo.count() >= 1, tts.key
            combo.setCurrentIndex(combo.count() - 1)
            H.pump(20)
            assert H.settings.get("voice.tts_voice") == combo.currentData(), tts.key
        hub.realtime_toggle.setChecked(True)
        H.pump(40)
        assert H.settings.get("voice.realtime") is True
        hub.realtime_toggle.setChecked(False)
        H.pump(40)
        assert H.settings.get("voice.realtime") is False
        hub.vision_toggle.setChecked(False)
        H.pump(40)
        assert H.settings.get("vision.enabled") is False
        hub.vision_toggle.setChecked(True)
        H.pump(40)
        assert H.settings.get("vision.enabled") is True
    finally:
        hub.close()
    assert not H.errors, H.errors


# --------------------------------------------------------------------------
# Floating capsule
# --------------------------------------------------------------------------
def test_capsule_interactions() -> None:
    controller = BarController(H.settings)
    bar = controller.bar
    controller.show()
    H.pump(220)

    seen: List[Any] = []
    bar.submit_prompt.connect(lambda text: seen.append(("prompt", text)))
    bar.voice_toggle.connect(lambda: seen.append(("voice",)))
    bar.ptt_started.connect(lambda: seen.append(("ptt_start",)))
    bar.ptt_finished.connect(lambda: seen.append(("ptt_end",)))
    bar.mode_changed.connect(lambda mode: seen.append(("mode", mode)))
    bar.permitted.connect(lambda: seen.append(("permit",)))
    bar.denied.connect(lambda: seen.append(("deny",)))
    bar.stop_requested.connect(lambda: seen.append(("kill",)))

    try:
        bar.prompt.setText("abrir o spotify")
        QTest.keyClick(bar.prompt, Qt.Key.Key_Return)
        H.pump(80)
        assert ("prompt", "abrir o spotify") in seen and bar.prompt.text() == ""

        QTest.mouseClick(bar.mic_button, Qt.MouseButton.LeftButton)
        H.pump(60)
        assert ("voice",) in seen

        QTest.mousePress(bar.mic_button, Qt.MouseButton.LeftButton)
        H.pump(420)
        QTest.mouseRelease(bar.mic_button, Qt.MouseButton.LeftButton)
        H.pump(60)
        assert ("ptt_start",) in seen and ("ptt_end",) in seen

        assert bar.mode_toggle.mode() == "copilot"
        bar.mode_toggle.toggle()
        H.pump(60)
        assert ("mode", "control") in seen and H.settings.get("ui.mode") == "control"

        for state in ("listening", "thinking", "speaking", "error", "idle"):
            bar.set_status(state)
            H.pump(30)
        assert bar.avatar.status() == "idle"

        bar.show_confirmation("Posso clicar?", "click em (10, 20)")
        H.pump(180)
        assert bar.drawer.isVisible() and bar.drawer.is_confirming()
        bar.drawer.allow_button.click()
        H.pump(220)
        assert ("permit",) in seen and not bar.drawer.isVisible()

        bar.show_confirmation("Posso digitar?", 'type "oi"')
        H.pump(180)
        bar.drawer.deny_button.click()
        H.pump(220)
        assert ("deny",) in seen and not bar.drawer.isVisible()

        bar.set_status("speaking")
        H.pump(140)
        assert bar.stop_button.isVisible()
        bar.stop_button.click()
        H.pump(60)
        assert ("kill",) in seen
        bar.set_status("idle")

        controller.collapse()
        H.pump(200)
        assert not bar.isVisible() and controller.mini.isVisible()
        QTest.mouseClick(controller.mini, Qt.MouseButton.LeftButton)
        H.pump(200)
        assert bar.isVisible() and not controller.mini.isVisible()

        rect = bar.pill_global_rect()
        assert rect.width() > 100 and rect.height() > 20
    finally:
        controller.shutdown()
    assert not H.errors, H.errors


# --------------------------------------------------------------------------
# Agent end to end (fake model + fake audio)
# --------------------------------------------------------------------------
def _install_fake_agent(tmp: str, settings: SettingsManager) -> Agent:
    settings.set("vision.enabled", False, autosave=True)
    settings.set("ui.mode", "control", autosave=True)
    settings.set("voice.tts_provider", "edge", autosave=True)
    agent = Agent(settings)

    async def fake_chat(*_args, **_kwargs) -> LLMReply:
        return LLMReply(text=LOGIN_REPLY, raw=LOGIN_REPLY, latency_ms=9, provider="fake", model="fake")

    audio = os.path.join(tmp, "reply.wav")
    with wave_writer(audio):
        pass

    async def fake_synthesize(*_args, **_kwargs) -> TTSResult:
        return TTSResult(path=audio, latency_ms=7, engine="fake", text="ok")

    agent.llm.chat = fake_chat  # type: ignore[method-assign]
    agent.voice.synthesize = fake_synthesize  # type: ignore[method-assign]
    # This test machine has no audio player: the agent must still confirm.
    agent.player.play = lambda path, cleanup=True: False  # type: ignore[method-assign]
    return agent


class wave_writer:
    """Tiny helper that writes a valid (silent) WAV file."""

    def __init__(self, path: str) -> None:
        self.path = path

    def __enter__(self):
        import wave

        handle = wave.open(self.path, "wb")
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(b"\x00\x00" * 1600)
        handle.close()
        return self.path

    def __exit__(self, *_exc) -> None:
        return None


def test_agent_confirm_and_execute() -> None:
    agent = _install_fake_agent(H.tmp, H.settings)
    events: List[Any] = []
    agent.annotations_ready.connect(lambda items, w, h: events.append(("annot", len(items))))
    agent.confirmation_requested.connect(lambda title, detail: events.append(("confirm", detail)))
    agent.state_changed.connect(lambda state: events.append(("state", state)))

    executed: List[str] = []
    agent.input.execute = lambda action: executed.append(action.get("type")) or "ok"  # type: ignore[method-assign]

    try:
        agent.submit_prompt("clique em buscar e digite recife")
        H.pump(800)
        assert ("annot", 1) in events, events
        assert any(event[0] == "confirm" for event in events), events
        assert agent.state() == "idle"

        agent.resolve_confirmation(True)
        H.pump(800)
        assert executed == ["click", "type"], executed
    finally:
        agent.shutdown()
    assert not H.errors, H.errors


def test_kill_switch_drops_late_reply() -> None:
    agent = _install_fake_agent(H.tmp, H.settings)

    async def slow_chat(*_args, **_kwargs) -> LLMReply:
        await asyncio.sleep(0.25)
        return LLMReply(text=LOGIN_REPLY, raw=LOGIN_REPLY, latency_ms=250, provider="fake", model="fake")

    agent.llm.chat = slow_chat  # type: ignore[method-assign]
    events: List[Any] = []
    agent.confirmation_requested.connect(lambda *_: events.append("confirm"))
    agent.transcript.connect(lambda role, text: events.append((role, text)))

    try:
        agent.submit_prompt("clique agora")
        QTimer.singleShot(40, agent.stop_all)
        H.pump(700)
        assert agent.state() == "idle"
        assert "confirm" not in events, events
        assert not any(event[0] == "gubby" for event in events if isinstance(event, tuple)), events
    finally:
        agent.shutdown()
    assert not H.errors, H.errors


# --------------------------------------------------------------------------
# Overlay
# --------------------------------------------------------------------------
def test_overlay_is_click_through_and_scaled() -> None:
    overlay = AnnotationOverlay()
    overlay.set_monitor_geometry(0, 0, 1280, 720)
    overlay.set_frame_size(1280, 720)
    overlay.show()
    H.pump(120)
    try:
        assert overlay.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        assert overlay.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        overlay.show_arrow(100, 100, 400, 400, "aqui")
        overlay.show_box(500, 200, 300, 150, "caixa")
        overlay.show_circle(900, 500, 60, "círculo")
        overlay.show_label("dica", 40, 40)
        H.pump(140)
        overlay.set_frame_size(0, 0)  # must be ignored, never divide by zero
        overlay.clear()
        H.pump(80)
        overlay.reset_pinned_geometry()
    finally:
        overlay.hide()
    assert not H.errors, H.errors


TESTS: List[Callable[[], None]] = [
    test_brain_providers_round_trip,
    test_custom_provider_fields_persist,
    test_missing_key_is_a_friendly_error,
    test_voice_tabs_and_toggles,
    test_capsule_interactions,
    test_agent_confirm_and_execute,
    test_kill_switch_drops_late_reply,
    test_overlay_is_click_through_and_scaled,
]


def main() -> int:
    global H
    try:
        H = Harness()
    except Exception as exc:  # pragma: no cover - no Qt platform plugin
        print(f"QApplication indisponível ({exc}) — testes de UI ignorados.")
        return 0

    failures = 0
    for fn in TESTS:
        try:
            fn()
            print(f"  ok   {fn.__name__}")
        except Exception:
            failures += 1
            print(f"  FAIL {fn.__name__}")
            traceback.print_exc()
    total = len(TESTS)
    print(f"\n{total - failures}/{total} testes de UI passaram")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
