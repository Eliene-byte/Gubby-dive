"""Headless test suite for the non-GUI half of Gubby Dive.

No display, no network: providers are exercised through ``httpx.MockTransport``
and the settings store runs inside a temporary directory.

    python tests/test_logic.py
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import traceback
from typing import Any, Dict, List, Tuple

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import httpx  # noqa: E402
import numpy as np  # noqa: E402

from config.settings_manager import DEFAULTS, SettingsManager  # noqa: E402
from core.action_parser import parse_reply  # noqa: E402
from core.catalog import (  # noqa: E402
    BRAIN_BY_KEY,
    BRAIN_PROVIDERS,
    EDGE_VOICES,
    STT_BY_KEY,
    TTS_BY_KEY,
    default_model,
    stt_display,
    tts_display,
    voice_label,
)
from core.frame_diff import FrameDiffer  # noqa: E402
from core.llm_router import LLMError, LLMRouter, ScreenFrame  # noqa: E402
from core.voice_router import VoiceError, VoiceRouter, split_sentences  # noqa: E402

TESTS: List[Any] = []


def test(fn):
    TESTS.append(fn)
    return fn


def make_settings(tmp: str, **overrides: Any) -> SettingsManager:
    manager = SettingsManager(app_dir=tmp, filename="settings.json")
    for key, value in overrides.items():
        manager.set(key, value, autosave=False)
    manager.save()
    return manager


def client_with(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


# --------------------------------------------------------------------------
# Settings
# --------------------------------------------------------------------------
@test
def settings_defaults_and_paths() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        settings = SettingsManager(app_dir=tmp)
        assert settings.get("brain.provider") == "google"
        assert settings.get("vision.fps") == DEFAULTS["vision"]["fps"]
        settings.set("brain.provider", "groq")
        settings.set("brain.keys.groq", "  gsk_test  ")
        assert settings.get("brain.provider") == "groq"
        assert settings.api_key("groq") == "gsk_test"
        assert settings.get("does.not.exist", "fallback") == "fallback"

        reloaded = SettingsManager(app_dir=tmp)
        assert reloaded.get("brain.provider") == "groq"
        assert reloaded.api_key("groq") == "gsk_test"

        logo = settings.set_logo_path(os.path.join(tmp, "assets", "gubby_logo.png"))
        assert logo.endswith("gubby_logo.png")
        assert settings.get("logo_path") == os.path.join("assets", "gubby_logo.png")
        assert settings.resolve_logo_path() == logo

        external = os.path.join(tempfile.gettempdir(), "outside.png")
        settings.set_logo_path(external)
        assert os.path.isabs(settings.get("logo_path"))

        listeners: List[str] = []
        settings.on_change(lambda path, _value: listeners.append(path))
        settings.set("ui.mode", "control")
        assert listeners == ["ui.mode"]
        assert settings.get("ui.mode") == "control"


@test
def settings_survives_corrupted_file() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        with open(os.path.join(tmp, "settings.json"), "w", encoding="utf-8") as fh:
            fh.write("{ this is not json")
        settings = SettingsManager(app_dir=tmp)
        assert settings.get("brain.provider") == "google"


# --------------------------------------------------------------------------
# Catalogue
# --------------------------------------------------------------------------
@test
def catalog_is_complete() -> None:
    keys = [p.key for p in BRAIN_PROVIDERS]
    assert keys == ["google", "openai", "anthropic", "groq", "openrouter", "ollama", "custom"]
    for provider in BRAIN_PROVIDERS:
        if not provider.custom:
            assert provider.models, provider.key
            assert each_has(provider.models, "id")
        if provider.needs_key:
            assert provider.key_hint
    assert BRAIN_BY_KEY["google"].models[0].id == "gemini-2.5-flash"
    assert [m.id for m in BRAIN_BY_KEY["openai"].models] == [
        "gpt-4o",
        "gpt-4o-mini",
        "computer-use-preview",
    ]
    assert "pt-BR-AntonioNeural" in [value for value, _ in EDGE_VOICES]
    assert BRAIN_BY_KEY["ollama"].local and not BRAIN_BY_KEY["ollama"].needs_key
    assert BRAIN_BY_KEY["custom"].custom
    assert set(STT_BY_KEY) == {"groq", "openai", "local", "custom"}
    assert set(TTS_BY_KEY) == {"edge", "openai", "elevenlabs", "custom"}
    assert default_model("anthropic") == "claude-3-7-sonnet"
    assert "Whisper" in stt_display("groq")
    assert "Edge" in tts_display("edge")
    assert voice_label("edge", "pt-BR-FranciscaNeural") == "Francisca (Brasil)"


def each_has(items, attr) -> bool:
    return all(getattr(item, attr) for item in items)


# --------------------------------------------------------------------------
# Reply parsing
# --------------------------------------------------------------------------
@test
def parse_fenced_json_block() -> None:
    raw = (
        "Vou clicar no botão azul da direita.\n\n"
        '```json\n{"actions": [{"type": "click", "x": 640, "y": 320},'
        ' {"type": "done"}], "annotations": [{"type": "arrow", "x1": 1, "y1": 2,'
        ' "x2": 3, "y2": 4, "label": "aqui"}]}\n```'
    )
    text, actions, annotations = parse_reply(raw)
    assert text == "Vou clicar no botão azul da direita."
    assert [a["type"] for a in actions] == ["click", "done"]
    assert annotations[0]["type"] == "arrow" and annotations[0]["label"] == "aqui"


@test
def parse_plain_json_payload() -> None:
    raw = '{"say": "Pronto!", "actions": [{"type": "key", "key": "enter"}]}'
    text, actions, _annotations = parse_reply(raw)
    assert text == "Pronto!"
    assert actions == [{"type": "key", "key": "enter"}]


@test
def parse_rejects_unknown_actions_and_broken_json() -> None:
    text, actions, annotations = parse_reply(
        'Feito.\n```json\n{"actions": [{"type": "self_destruct"}, {"type": "click", "x": 1}],'
        ' "annotations": [{"type": "nonsense"}]}\n```'
    )
    assert text == "Feito."
    assert [a["type"] for a in actions] == ["click"]
    assert annotations == []

    text, actions, annotations = parse_reply("Só conversa, sem bloco.")
    assert text == "Só conversa, sem bloco."
    assert actions == [] and annotations == []

    text, _, _ = parse_reply('Oi.\n```json\n{broken json}\n```')
    assert text == "Oi."


@test
def parse_normalises_aliases() -> None:
    _text, actions, annotations = parse_reply(
        'ok ```json {"actions": [{"type": "left_click", "x": 5, "y": 6}],'
        ' "annotations": [{"type": "caixa", "x": 1}, {"type": "seta"}]} ```'
    )
    assert actions[0]["type"] == "click"
    assert [a["type"] for a in annotations] == ["box", "arrow"]


# --------------------------------------------------------------------------
# Voice helpers
# --------------------------------------------------------------------------
@test
def sentence_splitting() -> None:
    assert split_sentences("") == []
    merged = split_sentences("Primeira frase. Segunda frase! Terceira pergunta?")
    assert len(merged) == 1 and merged[0].startswith("Primeira frase.")
    long_text = ("palavra " * 40 + ". ") * 3
    parts = split_sentences(long_text, max_chars=220)
    assert len(parts) >= 2
    assert all(len(part) <= 220 for part in parts)
    long_word = "x" * 600
    assert all(len(part) <= 220 for part in split_sentences(long_word, max_chars=220))


# --------------------------------------------------------------------------
# Frame diffing
# --------------------------------------------------------------------------
@test
def frame_differ_scores_changes() -> None:
    differ = FrameDiffer()
    base = np.zeros((360, 640, 3), dtype=np.uint8)
    assert differ.score(base) == 100.0

    still = differ.score(base.copy())
    assert still == 0.0

    moved = base.copy()
    moved[:, 320:, :] = 255
    changed = differ.score(moved)
    assert 20.0 < changed < 80.0

    same_again = differ.score(moved.copy())
    assert same_again == 0.0


# --------------------------------------------------------------------------
# LLM router (mocked HTTP)
# --------------------------------------------------------------------------
def router_with(handler, **settings_overrides: Any):
    tmp = tempfile.mkdtemp()
    settings = make_settings(
        tmp,
        **{
            "brain.keys.google": "g-key",
            "brain.keys.openai": "o-key",
            "brain.keys.anthropic": "a-key",
            "brain.keys.groq": "gq-key",
            "brain.keys.openrouter": "or-key",
            **settings_overrides,
        },
    )
    router = LLMRouter(settings)
    router._client = client_with(handler)
    return router, settings


def run(coro):
    return asyncio.run(coro)


@test
def google_request_shape() -> None:
    captured: Dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "Olá da Gemini"}]}}]},
        )

    router, _settings = router_with(handler)
    frame = ScreenFrame(data=b"jpeg-bytes", width=1280, height=720)
    reply = run(
        router.chat(
            [{"role": "user", "content": "o que está na tela?"}],
            image=frame,
            system="seja breve",
            provider="google",
            model="gemini-2.5-flash",
        )
    )
    assert reply.text == "Olá da Gemini"
    assert "models/gemini-2.5-flash:generateContent" in captured["url"]
    assert "key=g-key" in captured["url"]
    body = captured["body"]
    assert body["systemInstruction"]["parts"][0]["text"] == "seja breve"
    parts = body["contents"][0]["parts"]
    assert parts[0]["inline_data"]["mime_type"] == "image/jpeg"
    assert parts[0]["inline_data"]["data"]
    assert parts[1]["text"] == "o que está na tela?"
    assert body["generationConfig"]["temperature"] == 0.4


@test
def google_live_model_falls_back_to_flash() -> None:
    captured: Dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "ok"}]}}]})

    router, _ = router_with(handler)
    run(router.chat([{"role": "user", "content": "oi"}], provider="google",
                    model="gemini-2.0-flash-live"))
    assert "gemini-2.0-flash:generateContent" in captured["url"]


@test
def openai_request_shape() -> None:
    captured: Dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "Aqui está"}}]}
        )

    router, _ = router_with(handler)
    run(
        router.chat(
            [{"role": "user", "content": "clique no botão"}],
            image=ScreenFrame(data=b"abc"),
            system="sistema",
            provider="openai",
            model="gpt-4o",
        )
    )
    assert captured["url"].endswith("/v1/chat/completions")
    assert captured["auth"] == "Bearer o-key"
    messages = captured["body"]["messages"]
    assert messages[0]["role"] == "system"
    content = messages[-1]["content"]
    assert content[0]["type"] == "text"
    assert content[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


@test
def anthropic_request_shape() -> None:
    captured: Dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["key"] = request.headers.get("x-api-key")
        captured["version"] = request.headers.get("anthropic-version")
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"content": [{"type": "text", "text": "Certo."}]})

    router, _ = router_with(handler)
    reply = run(
        router.chat(
            [
                {"role": "user", "content": "primeira"},
                {"role": "assistant", "content": "segunda"},
                {"role": "user", "content": "terceira"},
            ],
            image=ScreenFrame(data=b"img"),
            system="seja útil",
            provider="anthropic",
            model="claude-3-7-sonnet",
        )
    )
    assert reply.text == "Certo."
    assert captured["url"].endswith("/v1/messages")
    assert captured["key"] == "a-key" and captured["version"] == "2023-06-01"
    body = captured["body"]
    assert body["system"] == "seja útil"
    assert [turn["role"] for turn in body["messages"]] == ["user", "assistant", "user"]
    assert body["messages"][-1]["content"][0]["type"] == "image"
    assert body["messages"][-1]["content"][0]["source"]["media_type"] == "image/jpeg"


@test
def groq_and_openrouter_endpoints() -> None:
    seen: List[Tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((str(request.url), request.headers.get("authorization", "")))
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    router, _ = router_with(handler)
    run(router.chat([{"role": "user", "content": "oi"}], provider="groq",
                    model="llama-3.2-90b-vision-preview"))
    run(router.chat([{"role": "user", "content": "oi"}], provider="openrouter",
                    model="google/gemini-2.0-flash-exp:free"))
    assert seen[0][0] == "https://api.groq.com/openai/v1/chat/completions"
    assert seen[0][1] == "Bearer gq-key"
    assert seen[1][0] == "https://openrouter.ai/api/v1/chat/completions"
    assert seen[1][1] == "Bearer or-key"


@test
def ollama_chat_and_tags() -> None:
    captured: Dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/api/tags"):
            return httpx.Response(200, json={"models": [{"name": "llama3.2-vision:latest"},
                                                       {"name": "qwen2.5vl:7b"}]})
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"message": {"content": "local ok"}})

    router, _ = router_with(handler)
    reply = run(
        router.chat(
            [{"role": "user", "content": "veja"}],
            image=ScreenFrame(data=b"img"),
            provider="ollama",
            model="llama3.2-vision",
        )
    )
    assert reply.text == "local ok"
    assert captured["url"].endswith("/api/chat")
    assert captured["body"]["messages"][-1]["images"]
    assert captured["body"]["stream"] is False

    models = run(router.list_ollama_models())
    assert models == ["llama3.2-vision:latest", "qwen2.5vl:7b"]


@test
def custom_provider_formats() -> None:
    seen: List[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.path.endswith("/responses"):
            return httpx.Response(200, json={"output_text": "responses ok"})
        if request.url.path.endswith("/messages"):
            return httpx.Response(200, json={"content": [{"type": "text", "text": "messages ok"}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": "chat ok"}}]})

    router, settings = router_with(handler)
    settings.set(
        "brain.custom",
        {
            "name": "Meu",
            "base_url": "https://api.minha.ai/v1",
            "api_key": "custom-key",
            "model_id": "vision-1",
            "format": "openai_chat",
        },
    )
    assert run(router.chat([{"role": "user", "content": "oi"}], provider="custom")).text == "chat ok"

    settings.set("brain.custom.format", "openai_responses")
    assert run(router.chat([{"role": "user", "content": "oi"}], provider="custom")).text == "responses ok"

    settings.set("brain.custom.format", "anthropic_messages")
    assert run(router.chat([{"role": "user", "content": "oi"}], provider="custom")).text == "messages ok"

    assert seen[0] == "https://api.minha.ai/v1/chat/completions"
    assert seen[1] == "https://api.minha.ai/v1/responses"
    assert seen[2] == "https://api.minha.ai/v1/messages"


@test
def router_reports_friendly_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "Invalid API key"}})

    router, _ = router_with(handler)
    try:
        run(router.chat([{"role": "user", "content": "oi"}], provider="openai", model="gpt-4o"))
    except LLMError as exc:
        assert "Invalid API key" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("LLMError expected")

    tmp = tempfile.mkdtemp()
    settings = SettingsManager(app_dir=tmp)
    plain = LLMRouter(settings)
    try:
        run(plain.chat([{"role": "user", "content": "oi"}], provider="groq",
                       model="llama-3.2-90b-vision-preview"))
    except LLMError as exc:
        assert "API key" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("missing key should raise")


@test
def test_connection_restores_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    router, settings = router_with(handler)
    original = settings.get("brain.keys.openai")
    result = run(router.test_connection(provider="openai", model="gpt-4o", api_key="temporary"))
    assert result["ok"] is True
    assert settings.get("brain.keys.openai") == original


# --------------------------------------------------------------------------
# Voice router (mocked HTTP)
# --------------------------------------------------------------------------
@test
def custom_tts_and_stt_roundtrip() -> None:
    audio = b"fake-mp3-bytes"
    calls: List[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if request.url.path.endswith("/audio/speech"):
            return httpx.Response(200, content=audio, headers={"content-type": "audio/mpeg"})
        if request.url.path.endswith("/audio/transcriptions"):
            return httpx.Response(200, json={"text": "abrir o navegador"})
        return httpx.Response(404, json={"error": "not found"})

    with tempfile.TemporaryDirectory() as tmp:
        settings = make_settings(
            tmp,
            **{
                "voice.tts_provider": "custom",
                "voice.stt_provider": "custom",
                "voice.custom_tts": {
                    "name": "TTS",
                    "base_url": "https://voz.minha.ai/v1",
                    "api_key": "k",
                    "model_id": "tts-1",
                    "voice": "alloy",
                },
                "voice.custom_stt": {
                    "name": "STT",
                    "base_url": "https://voz.minha.ai/v1",
                    "api_key": "k",
                    "model_id": "whisper-1",
                },
            },
        )
        router = VoiceRouter(settings)
        router._client = client_with(handler)
        result = run(router.synthesize("Olá, mundo!"))
        assert os.path.getsize(result.path) == len(audio)
        assert result.latency_ms >= 0
        assert calls[0].endswith("/audio/speech")

        wav_path = os.path.join(tmp, "mic.wav")
        with open(wav_path, "wb") as fh:
            fh.write(b"RIFF....WAVEfmt ")
        transcript = run(router.transcribe(wav_path))
        assert transcript.text == "abrir o navegador"
        assert calls[1].endswith("/audio/transcriptions")


@test
def voice_errors_are_actionable() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        settings = make_settings(
            tmp,
            **{
                "voice.tts_provider": "custom",
                "voice.custom_tts.base_url": "",
            },
        )
        try:
            run(VoiceRouter(settings).synthesize("oi"))
        except VoiceError as exc:
            assert "Base URL" in str(exc)
        else:  # pragma: no cover
            raise AssertionError("VoiceError expected")

        settings.set("voice.tts_provider", "elevenlabs")
        try:
            run(VoiceRouter(settings).synthesize("oi"))
        except VoiceError as exc:
            assert "API key" in str(exc)
        else:  # pragma: no cover
            raise AssertionError("VoiceError expected")


# --------------------------------------------------------------------------
# Runner
# --------------------------------------------------------------------------
def main() -> int:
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
    print(f"\n{total - failures}/{total} testes passaram")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
