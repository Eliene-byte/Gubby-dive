"""Local settings storage for Gubby Dive.

Everything the app needs to remember lives in a single human-readable
``settings.json`` file next to ``main.py``:

* selected brain (provider + model) and API keys
* custom provider definition (name, base url, key, model id, wire format)
* voice studio configuration (STT + TTS providers/voices)
* logo path and window preferences

The manager is deliberately free of Qt imports so that the core modules can
use it from background threads without touching the GUI.
"""

from __future__ import annotations

import copy
import json
import os
import tempfile
import threading
from typing import Any, Callable, Dict, List, Optional

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SETTINGS_FILENAME = "settings.json"
DEFAULT_LOGO_RELATIVE = os.path.join("assets", "gubby_logo.png")

DEFAULTS: Dict[str, Any] = {
    "logo_path": DEFAULT_LOGO_RELATIVE,
    "first_run": True,
    "brain": {
        "provider": "google",
        "model": "gemini-2.5-flash",
        "temperature": 0.4,
        "keys": {
            "google": "",
            "openai": "",
            "anthropic": "",
            "groq": "",
            "openrouter": "",
            "ollama": "",
        },
        "custom": {
            "name": "Meu Provedor",
            "base_url": "",
            "api_key": "",
            "model_id": "",
            "format": "openai_chat",  # openai_chat | openai_responses | anthropic_messages
            "system_prompt": "",
        },
        "ollama_models": [],
    },
    "voice": {
        "realtime": False,
        "stt_provider": "groq",  # groq | openai | local | custom
        "stt_model": "whisper-large-v3-turbo",
        "stt_language": "pt",
        "tts_provider": "edge",  # edge | openai | elevenlabs | custom
        "tts_model": "tts-1",
        "tts_voice": "pt-BR-AntonioNeural",
        "tts_speed": 1.0,
        "keys": {"openai": "", "groq": "", "elevenlabs": ""},
        "custom_stt": {"name": "STT Personalizado", "base_url": "", "api_key": "", "model_id": "whisper-1"},
        "custom_tts": {"name": "TTS Personalizado", "base_url": "", "api_key": "", "model_id": "", "voice": ""},
    },
    "assistant": {
        "system_prompt": (
            "Voce e Gubby, um agente de computador divertido, direto e extremamente habilidoso. "
            "Voce ve a tela do usuario em tempo real. Responda sempre em portugues do Brasil, "
            "em frases curtas e falaveis. Quando precisar destacar algo na tela, use as anotacoes "
            "disponiveis. Quando precisar agir no computador, descreva a acao em uma frase."
        ),
        "max_actions": 12,
        "max_sensitive_actions_per_minute": 12,
    },
    "vision": {
        "enabled": True,
        "monitor": 1,
        "fps": 8,
        "diff_threshold": 1.5,
        "jpeg_quality": 70,
        "max_width": 1280,
    },
    "ui": {
        "mode": "copilot",  # copilot | control
        "always_on_top": True,
        "bar_x": -1,
        "bar_y": -1,
        "collapsed": False,
        "confirm_sensitive": True,
    },
}


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """Return ``base`` updated recursively with ``override`` without mutating."""
    result = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


class SettingsManager:
    """Tiny JSON-backed settings store with dotted-path access.

    ``get("brain.provider")`` / ``set("voice.tts_voice", "...")`` keep call
    sites short and make the on-disk format easy to inspect.
    """

    def __init__(self, app_dir: Optional[str] = None, filename: str = SETTINGS_FILENAME) -> None:
        self.app_dir = app_dir or APP_DIR
        self.path = os.path.join(self.app_dir, filename)
        self._lock = threading.RLock()
        self._listeners: List[Callable[[str, Any], None]] = []
        self._data: Dict[str, Any] = copy.deepcopy(DEFAULTS)
        self.load()

    # ------------------------------------------------------------------ io
    def load(self) -> Dict[str, Any]:
        with self._lock:
            raw: Dict[str, Any] = {}
            if os.path.exists(self.path):
                try:
                    with open(self.path, "r", encoding="utf-8") as handle:
                        raw = json.load(handle) or {}
                except (json.JSONDecodeError, OSError):
                    # A corrupted file must never stop the app from starting.
                    raw = {}
            self._data = _deep_merge(DEFAULTS, raw if isinstance(raw, dict) else {})
            return self._data

    def save(self) -> None:
        """Write atomically so a crash can never truncate settings.json."""
        with self._lock:
            os.makedirs(self.app_dir, exist_ok=True)
            payload = json.dumps(self._data, indent=2, ensure_ascii=False)
            fd, tmp_path = tempfile.mkstemp(prefix=".settings-", suffix=".json", dir=self.app_dir)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    handle.write(payload)
                os.replace(tmp_path, self.path)
            finally:
                if os.path.exists(tmp_path):
                    try:
                        os.unlink(tmp_path)
                    except OSError:
                        pass

    # --------------------------------------------------------------- access
    @property
    def data(self) -> Dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._data)

    def get(self, path: str, default: Any = None) -> Any:
        with self._lock:
            node: Any = self._data
            for part in path.split("."):
                if not isinstance(node, dict) or part not in node:
                    return default
                node = node[part]
            return copy.deepcopy(node)

    def set(self, path: str, value: Any, autosave: bool = True) -> Any:
        with self._lock:
            parts = path.split(".")
            node = self._data
            for part in parts[:-1]:
                if not isinstance(node.get(part), dict):
                    node[part] = {}
                node = node[part]
            node[parts[-1]] = value
            if autosave:
                self.save()
        for listener in list(self._listeners):
            try:
                listener(path, value)
            except Exception:  # listeners must never break persistence
                pass
        return value

    def update(self, mapping: Dict[str, Any], autosave: bool = True) -> None:
        for key, value in mapping.items():
            self.set(key, value, autosave=False)
        if autosave:
            self.save()

    def on_change(self, callback: Callable[[str, Any], None]) -> Callable[[], None]:
        self._listeners.append(callback)

        def unsubscribe() -> None:
            if callback in self._listeners:
                self._listeners.remove(callback)

        return unsubscribe

    # ------------------------------------------------------------- helpers
    def api_key(self, provider: str) -> str:
        """Resolve an API key for a brain or voice provider."""
        provider = (provider or "").lower()
        brain_key = self.get(f"brain.keys.{provider}", "") or ""
        if brain_key:
            return brain_key.strip()
        return (self.get(f"voice.keys.{provider}", "") or "").strip()

    def custom_brain(self) -> Dict[str, Any]:
        return self.get("brain.custom", {}) or {}

    def resolve_logo_path(self) -> str:
        raw = self.get("logo_path", DEFAULT_LOGO_RELATIVE) or DEFAULT_LOGO_RELATIVE
        return raw if os.path.isabs(raw) else os.path.join(self.app_dir, raw)

    def set_logo_path(self, path: str) -> str:
        """Store the logo path (relative to the project when possible)."""
        absolute = os.path.abspath(path)
        try:
            relative = os.path.relpath(absolute, self.app_dir)
            value = absolute if relative.startswith("..") else relative
        except ValueError:
            value = absolute
        self.set("logo_path", value)
        return absolute

    def mark_started(self) -> None:
        if self.get("first_run", True):
            self.set("first_run", False)


_GLOBAL: Optional[SettingsManager] = None


def get_settings(app_dir: Optional[str] = None) -> SettingsManager:
    """Process-wide settings singleton (safe to call from any thread)."""
    global _GLOBAL
    if _GLOBAL is None:
        _GLOBAL = SettingsManager(app_dir=app_dir)
    return _GLOBAL
