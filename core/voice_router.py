"""Voice studio: speech in (STT) and speech out (TTS) with barge-in support.

Supported engines
-----------------
STT : Groq Whisper, OpenAI Whisper, faster-whisper local, custom endpoint
TTS : Edge TTS (free), OpenAI TTS, ElevenLabs, custom endpoint

Microphone capture uses ``sounddevice`` and reports an RMS level so the
floating bar can animate a live waveform. Playback uses Qt Multimedia, which
keeps the same code path on Windows, macOS and Linux.
"""

from __future__ import annotations

import asyncio
import os
import re
import tempfile
import time
import wave
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

import httpx

from config.settings_manager import SettingsManager
from core.catalog import TTS_BY_KEY


class VoiceError(RuntimeError):
    """User readable voice pipeline error."""


@dataclass
class TTSResult:
    path: str
    latency_ms: int
    engine: str
    text: str


@dataclass
class STTResult:
    text: str
    latency_ms: int
    engine: str


def voice_cache_dir() -> str:
    base = os.path.join(tempfile.gettempdir(), "gubby-voice")
    os.makedirs(base, exist_ok=True)
    return base


def _cleanup(directory: str, keep: int = 12) -> None:
    """Keep the voice cache small; old clips are useless once played."""
    try:
        entries = [
            os.path.join(directory, name)
            for name in os.listdir(directory)
            if name.endswith((".mp3", ".wav", ".ogg"))
        ]
        entries.sort(key=lambda path: os.path.getmtime(path), reverse=True)
        for stale in entries[keep:]:
            try:
                os.unlink(stale)
            except OSError:
                pass
    except OSError:
        pass


def split_sentences(text: str, max_chars: int = 280) -> List[str]:
    """Split a reply into speakable chunks so playback can start sooner.

    Short sentences are merged into one chunk (cheaper synthesis); paragraphs
    that exceed ``max_chars`` are cut at word boundaries.
    """
    text = re.sub(r"\s+", " ", (text or "").strip())
    if not text:
        return []
    sentences = [part.strip() for part in re.split(r"(?<=[\.\!\?…])\s+", text) if part.strip()]
    chunks: List[str] = []
    current = ""
    for sentence in sentences:
        while len(sentence) > max_chars:
            cut = sentence.rfind(" ", 0, max_chars)
            cut = cut if cut > 40 else max_chars
            if current:
                chunks.append(current)
                current = ""
            chunks.append(sentence[:cut].strip())
            sentence = sentence[cut:].strip()
        if not sentence:
            continue
        if not current:
            current = sentence
        elif len(current) + len(sentence) + 1 <= max_chars:
            current = f"{current} {sentence}"
        else:
            chunks.append(current)
            current = sentence
    if current:
        chunks.append(current)
    return [chunk for chunk in chunks if chunk]


class VoiceRouter:
    """Synthesises and transcribes speech with the provider chosen in the hub."""

    def __init__(self, settings: SettingsManager) -> None:
        self.settings = settings
        self._client: Optional[httpx.AsyncClient] = None
        self._whisper_model = None
        self._whisper_key = None
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------ transport
    async def _http(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(120.0, connect=15.0),
                follow_redirects=True,
                headers={"User-Agent": "GubbyDive/1.0"},
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
        self._client = None

    # ---------------------------------------------------------------- state
    def tts_provider(self) -> str:
        return (self.settings.get("voice.tts_provider", "edge") or "edge").lower()

    def tts_voice(self) -> str:
        provider = self.tts_provider()
        voice = (self.settings.get("voice.tts_voice", "") or "").strip()
        if provider == "custom":
            return (self.settings.get("voice.custom_tts.voice") or voice or "default").strip()
        if voice:
            return voice
        info = TTS_BY_KEY.get(provider)
        return info.voices[0][0] if info and info.voices else "pt-BR-AntonioNeural"

    def tts_model(self) -> str:
        provider = self.tts_provider()
        if provider == "custom":
            return (self.settings.get("voice.custom_tts.model_id") or "tts-1").strip()
        return (self.settings.get("voice.tts_model", "") or "").strip() or (
            TTS_BY_KEY[provider].models[0].id if provider in TTS_BY_KEY and TTS_BY_KEY[provider].models else "tts-1"
        )

    def stt_provider(self) -> str:
        return (self.settings.get("voice.stt_provider", "groq") or "groq").lower()

    def stt_model(self) -> str:
        provider = self.stt_provider()
        if provider == "custom":
            return (self.settings.get("voice.custom_stt.model_id") or "whisper-1").strip()
        return (self.settings.get("voice.stt_model", "") or "").strip() or "whisper-large-v3-turbo"

    def stt_language(self) -> str:
        return (self.settings.get("voice.stt_language", "pt") or "pt").strip()

    def _voice_key(self, provider: str) -> str:
        key = (self.settings.get(f"voice.keys.{provider}", "") or "").strip()
        if key:
            return key
        return (self.settings.get(f"brain.keys.{provider}", "") or "").strip()

    def _require_key(self, provider: str) -> str:
        key = self._voice_key(provider)
        if not key:
            raise VoiceError(
                f"Adicione a API key de {provider.title()} na aba Estúdio de Voz."
            )
        return key

    # ------------------------------------------------------------------ tts
    async def synthesize(
        self,
        text: str,
        provider: Optional[str] = None,
        voice: Optional[str] = None,
        model: Optional[str] = None,
    ) -> TTSResult:
        provider = (provider or self.tts_provider()).lower()
        voice = voice or self.tts_voice()
        model = model or self.tts_model()
        text = (text or "").strip()
        if not text:
            raise VoiceError("Nada para falar.")

        started = time.perf_counter()
        cache = voice_cache_dir()
        _cleanup(cache)
        stamp = f"{int(time.time() * 1000)}"
        # Edge and ElevenLabs only stream mp3; OpenAI compatible endpoints can
        # answer with WAV, which is what the sounddevice fallback can play.
        wav_out = preferred_audio_format() == "wav"
        ext = ".wav" if wav_out else ".mp3"

        if provider == "edge":
            path = os.path.join(cache, f"gubby-{stamp}.mp3")
            await self._edge_tts(text, voice, path)
        elif provider == "openai":
            path = os.path.join(cache, f"gubby-{stamp}{ext}")
            await self._openai_tts(text, voice, model, path, wav=wav_out)
        elif provider == "elevenlabs":
            path = os.path.join(cache, f"gubby-{stamp}.mp3")
            await self._elevenlabs_tts(text, voice, model, path)
        elif provider == "custom":
            path = os.path.join(cache, f"gubby-{stamp}{ext}")
            await self._custom_tts(text, voice, model, path, wav=wav_out)
        else:
            raise VoiceError(f"Motor de voz desconhecido: {provider}")

        latency_ms = int((time.perf_counter() - started) * 1000)
        if not os.path.isfile(path) or os.path.getsize(path) == 0:
            raise VoiceError("O motor de voz retornou um áudio vazio.")
        return TTSResult(path=path, latency_ms=latency_ms, engine=provider, text=text)

    async def _edge_tts(self, text: str, voice: str, path: str) -> None:
        try:
            import edge_tts  # imported lazily: optional dependency
        except ImportError as exc:  # pragma: no cover - depends on environment
            raise VoiceError(
                "Edge TTS não instalado. Rode: pip install edge-tts"
            ) from exc

        rate = self.settings.get("voice.tts_speed", 1.0) or 1.0
        percent = int(round((float(rate) - 1.0) * 100))
        communicate = edge_tts.Communicate(
            text, voice=voice or "pt-BR-AntonioNeural", rate=f"{percent:+d}%"
        )
        await communicate.save(path)

    async def _openai_tts(
        self, text: str, voice: str, model: str, path: str, wav: bool = False
    ) -> None:
        key = self._require_key("openai")
        payload = {
            "model": model or "tts-1",
            "voice": voice or "alloy",
            "input": text,
            "response_format": "wav" if wav else "mp3",
        }
        client = await self._http()
        response = await client.post(
            "https://api.openai.com/v1/audio/speech",
            json=payload,
            headers={"Authorization": f"Bearer {key}"},
        )
        if response.status_code >= 400:
            raise VoiceError(self._http_error(response))
        with open(path, "wb") as handle:
            handle.write(response.content)

    async def _elevenlabs_tts(self, text: str, voice: str, model: str, path: str) -> None:
        key = self._require_key("elevenlabs")
        voice_id = voice or "21m00Tcm4TlvDq8ikWAM"
        client = await self._http()
        response = await client.post(
            f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}",
            params={"output_format": "mp3_44100_128"},
            json={
                "text": text,
                "model_id": model or "eleven_multilingual_v2",
                "voice_settings": {"stability": 0.45, "similarity_boost": 0.75},
            },
            headers={"xi-api-key": key, "accept": "audio/mpeg"},
        )
        if response.status_code >= 400:
            raise VoiceError(self._http_error(response))
        with open(path, "wb") as handle:
            handle.write(response.content)

    async def _custom_tts(
        self, text: str, voice: str, model: str, path: str, wav: bool = False
    ) -> None:
        base = (self.settings.get("voice.custom_tts.base_url", "") or "").strip()
        if not base:
            raise VoiceError("Configure a Base URL do TTS personalizado.")
        key = (self.settings.get("voice.custom_tts.api_key", "") or "").strip()
        headers: Dict[str, str] = {}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        url = base.rstrip("/")
        if not url.endswith("/audio/speech"):
            url = f"{url}/audio/speech"
        client = await self._http()
        response = await client.post(
            url,
            json={
                "model": model or self.settings.get("voice.custom_tts.model_id") or "tts-1",
                "voice": voice or "alloy",
                "input": text,
                "response_format": "wav" if wav else "mp3",
            },
            headers=headers,
        )
        if response.status_code >= 400:
            raise VoiceError(self._http_error(response))
        content_type = response.headers.get("content-type", "")
        if "json" in content_type:
            payload = response.json()
            audio = payload.get("audio") or payload.get("audio_base64") or payload.get("data")
            if not audio:
                raise VoiceError("O TTS personalizado não retornou áudio.")
            import base64

            with open(path, "wb") as handle:
                handle.write(base64.b64decode(audio))
            return
        with open(path, "wb") as handle:
            handle.write(response.content)

    # ------------------------------------------------------------------ stt
    async def transcribe(
        self,
        audio_path: str,
        provider: Optional[str] = None,
        model: Optional[str] = None,
        language: Optional[str] = None,
    ) -> STTResult:
        provider = (provider or self.stt_provider()).lower()
        model = model or self.stt_model()
        language = (language or self.stt_language()).lower()
        if not os.path.isfile(audio_path):
            raise VoiceError("Áudio não encontrado para transcrição.")

        started = time.perf_counter()
        if provider == "groq":
            text = await self._whisper_remote(
                "https://api.groq.com/openai/v1", audio_path, model, language, "groq"
            )
        elif provider == "openai":
            text = await self._whisper_remote(
                "https://api.openai.com/v1", audio_path, model, language, "openai"
            )
        elif provider == "local":
            text = await self._whisper_local(audio_path, model, language)
        elif provider == "custom":
            text = await self._whisper_custom(audio_path, model, language)
        else:
            raise VoiceError(f"Motor de STT desconhecido: {provider}")

        latency_ms = int((time.perf_counter() - started) * 1000)
        return STTResult(text=(text or "").strip(), latency_ms=latency_ms, engine=provider)

    async def _whisper_remote(
        self, base_url: str, audio_path: str, model: str, language: str, provider: str
    ) -> str:
        key = self._require_key(provider)
        client = await self._http()
        with open(audio_path, "rb") as handle:
            files = {"file": (os.path.basename(audio_path), handle, "audio/wav")}
            data = {"model": model, "response_format": "json"}
            if language:
                data["language"] = language
            response = await client.post(
                f"{base_url}/audio/transcriptions",
                files=files,
                data=data,
                headers={"Authorization": f"Bearer {key}"},
            )
        if response.status_code >= 400:
            raise VoiceError(self._http_error(response))
        payload = response.json()
        return str(payload.get("text", "")).strip()

    async def _whisper_custom(self, audio_path: str, model: str, language: str) -> str:
        base = (self.settings.get("voice.custom_stt.base_url", "") or "").strip()
        if not base:
            raise VoiceError("Configure a Base URL do STT personalizado.")
        key = (self.settings.get("voice.custom_stt.api_key", "") or "").strip()
        url = base.rstrip("/")
        if not url.endswith("/audio/transcriptions"):
            url = f"{url}/audio/transcriptions"
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        client = await self._http()
        with open(audio_path, "rb") as handle:
            files = {"file": (os.path.basename(audio_path), handle, "audio/wav")}
            data = {"model": model or "whisper-1", "response_format": "json"}
            if language:
                data["language"] = language
            response = await client.post(url, files=files, data=data, headers=headers)
        if response.status_code >= 400:
            raise VoiceError(self._http_error(response))
        return str(response.json().get("text", "")).strip()

    async def _whisper_local(self, audio_path: str, model: str, language: str) -> str:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            None, self._whisper_local_blocking, audio_path, model, language
        )

    def _whisper_local_blocking(self, audio_path: str, model: str, language: str) -> str:
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:  # pragma: no cover
            raise VoiceError(
                "Whisper local não instalado. Rode: pip install faster-whisper"
            ) from exc

        size = model or "small"
        cache_key = (size, "cpu")
        if self._whisper_model is None or self._whisper_key != cache_key:
            self._whisper_model = WhisperModel(size, device="cpu", compute_type="int8")
            self._whisper_key = cache_key
        segments, _info = self._whisper_model.transcribe(
            audio_path, language=language or None, vad_filter=True
        )
        return " ".join(segment.text.strip() for segment in segments).strip()

    # ---------------------------------------------------------------- tests
    async def test_voice(self, text: Optional[str] = None) -> TTSResult:
        phrase = text or (
            "Oi! Eu sou o Gubby, seu copiloto de tela. "
            "Estou pronto para decolar com você."
        )
        return await self.synthesize(phrase)

    # -------------------------------------------------------------- internal
    @staticmethod
    def _http_error(response: httpx.Response) -> str:
        try:
            payload = response.json()
        except Exception:
            return f"HTTP {response.status_code}: {(response.text or '')[:200]}"
        if isinstance(payload, dict):
            error = payload.get("error")
            if isinstance(error, dict):
                return str(error.get("message") or error)[:280]
            if isinstance(error, str):
                return error[:280]
            detail = payload.get("detail")
            if isinstance(detail, dict):
                return str(detail.get("message") or detail)[:280]
        return f"HTTP {response.status_code}"


# --------------------------------------------------------------------------
# Microphone capture (with live level for the waveform)
# --------------------------------------------------------------------------
try:  # Qt imports are cheap, but keep the module importable without widgets
    from PySide6.QtCore import QObject, Signal
except Exception:  # pragma: no cover
    QObject = object  # type: ignore
    Signal = None  # type: ignore


class AudioRecorder(QObject):
    """Records 16 kHz mono audio and streams the RMS level to the UI."""

    level_changed = Signal(float) if Signal else None
    recorded = Signal(str) if Signal else None
    failed = Signal(str) if Signal else None
    state_changed = Signal(bool) if Signal else None

    SAMPLE_RATE = 16000
    CHANNELS = 1

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._stream = None
        self._frames: List[bytes] = []
        self._recording = False
        self._last_level_emit = 0.0

    def is_recording(self) -> bool:
        return self._recording

    def start(self) -> None:
        if self._recording:
            return
        try:
            import sounddevice as sd
        except ImportError:
            self._emit_failure("Microfone indisponível: instale sounddevice e numpy.")
            return

        self._frames = []
        try:
            self._stream = sd.InputStream(
                samplerate=self.SAMPLE_RATE,
                channels=self.CHANNELS,
                dtype="int16",
                blocksize=int(self.SAMPLE_RATE * 0.05),
                callback=self._on_audio,
            )
            self._stream.start()
        except Exception as exc:
            self._emit_failure(f"Não foi possível abrir o microfone: {exc}")
            self._stream = None
            return
        self._recording = True
        if self.state_changed:
            self.state_changed.emit(True)

    def stop(self) -> Optional[str]:
        if not self._recording:
            return None
        self._recording = False
        try:
            if self._stream is not None:
                self._stream.stop()
                self._stream.close()
        except Exception:
            pass
        self._stream = None
        if self.state_changed:
            self.state_changed.emit(False)
        if not self._frames:
            return None

        path = os.path.join(voice_cache_dir(), f"gubby-mic-{int(time.time() * 1000)}.wav")
        try:
            with wave.open(path, "wb") as handle:
                handle.setnchannels(self.CHANNELS)
                handle.setsampwidth(2)
                handle.setframerate(self.SAMPLE_RATE)
                handle.writeframes(b"".join(self._frames))
        except Exception as exc:
            self._emit_failure(f"Falha ao salvar o áudio: {exc}")
            return None
        self._frames = []
        if self.recorded:
            self.recorded.emit(path)
        return path

    def cancel(self) -> None:
        self._frames = []
        if self._recording:
            self._recording = False
            try:
                if self._stream is not None:
                    self._stream.stop()
                    self._stream.close()
            except Exception:
                pass
            self._stream = None
            if self.state_changed:
                self.state_changed.emit(False)

    # -------------------------------------------------------------- internal
    def _on_audio(self, indata, frames, time_info, status) -> None:  # noqa: ARG002
        chunk = bytes(indata)
        self._frames.append(chunk)
        if not self.level_changed:
            return
        now = time.perf_counter()
        if now - self._last_level_emit < 0.05:
            return
        self._last_level_emit = now
        try:
            import numpy as np

            samples = np.frombuffer(chunk, dtype=np.int16).astype("float32") / 32768.0
            rms = float(np.sqrt(np.mean(samples**2))) if samples.size else 0.0
        except Exception:
            rms = 0.0
        boosted = min(1.0, rms * 6.5)
        try:
            self.level_changed.emit(boosted)
        except RuntimeError:
            pass

    def _emit_failure(self, message: str) -> None:
        if self.failed:
            self.failed.emit(message)


# --------------------------------------------------------------------------
# Playback (TTS output with instant barge-in)
# --------------------------------------------------------------------------
@lru_cache(maxsize=1)
def qt_multimedia_available() -> bool:
    """True when Qt Multimedia can be imported (it needs OS media libraries)."""
    try:
        from PySide6.QtMultimedia import QMediaPlayer  # noqa: F401
    except Exception:
        return False
    return True


_CLI_PLAYERS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("ffplay", ("-nodisp", "-autoexit", "-loglevel", "quiet")),
    ("mpv", ("--no-video", "--really-quiet")),
    ("afplay", ()),
    ("mpg123", ("-q",)),
    ("cvlc", ("--play-and-exit", "--quiet")),
)


@lru_cache(maxsize=1)
def cli_audio_player() -> Optional[Tuple[str, Tuple[str, ...]]]:
    """First command line player available on PATH, if any."""
    import shutil

    for name, args in _CLI_PLAYERS:
        executable = shutil.which(name)
        if executable:
            return executable, args
    return None


@lru_cache(maxsize=1)
def sounddevice_available() -> bool:
    try:
        import numpy  # noqa: F401
        import sounddevice  # noqa: F401
    except Exception:
        return False
    return True


def preferred_audio_format() -> str:
    """Container the TTS engines should generate for this machine."""
    if qt_multimedia_available() or cli_audio_player():
        return "mp3"
    return "wav"


class VoicePlayer(QObject):
    """Plays synthesised audio; ``stop()`` gives the kill switch its teeth.

    Three backends keep the voice alive even on minimal systems:
    ``qt`` (Qt Multimedia, supports mp3), ``cli`` (ffplay/mpv/afplay/mpg123)
    and ``sounddevice`` (WAV only). ``none`` fails with a clear hint.
    """

    started = Signal(str) if Signal else None
    finished = Signal() if Signal else None
    failed = Signal(str) if Signal else None
    level_changed = Signal(float) if Signal else None

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._player: Any = None
        self._output: Any = None
        self._process: Any = None
        self._cli: Optional[Tuple[str, Tuple[str, ...]]] = None
        self._sounddevice: Any = None
        self._current_path: Optional[str] = None
        self._level_timer: Any = None
        self._stop_timer: Any = None
        self._backend: Optional[str] = None
        self._playing = False

    # ------------------------------------------------------------- backends
    def _ensure_backend(self) -> str:
        if self._backend is not None:
            return self._backend

        if qt_multimedia_available():
            try:
                from PySide6.QtCore import QTimer, QUrl
                from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
            except Exception:
                pass
            else:
                self._QUrl = QUrl
                self._player = QMediaPlayer(self)
                self._output = QAudioOutput(self)
                self._output.setVolume(1.0)
                self._player.setAudioOutput(self._output)
                self._player.mediaStatusChanged.connect(self._on_status)
                self._player.errorOccurred.connect(self._on_error)
                self._level_timer = QTimer(self)
                self._level_timer.setInterval(90)
                self._level_timer.timeout.connect(self._emit_fake_level)
                self._backend = "qt"
                return "qt"

        cli = cli_audio_player()
        if cli is not None:
            from PySide6.QtCore import QProcess, QTimer

            self._cli = cli
            self._process = QProcess(self)
            self._process.finished.connect(self._on_cli_finished)
            self._process.errorOccurred.connect(self._on_cli_error)
            self._level_timer = QTimer(self)
            self._level_timer.setInterval(90)
            self._level_timer.timeout.connect(self._emit_fake_level)
            self._backend = "cli"
            return "cli"

        if sounddevice_available():
            from PySide6.QtCore import QTimer

            self._sounddevice = None
            self._level_timer = QTimer(self)
            self._level_timer.setInterval(90)
            self._level_timer.timeout.connect(self._emit_fake_level)
            self._stop_timer = QTimer(self)
            self._stop_timer.setSingleShot(True)
            self._stop_timer.timeout.connect(self._on_stream_finished)
            self._backend = "sounddevice"
            return "sounddevice"

        self._backend = "none"
        self._emit_failure(
            "Sem saída de áudio neste sistema: instale as bibliotecas multimídia do Qt, "
            "o ffplay/mpv ou o pacote sounddevice."
        )
        return "none"

    # ----------------------------------------------------------------- api
    def play(self, path: str, cleanup: bool = True) -> bool:
        if not path or not os.path.isfile(path):
            self._emit_failure("Arquivo de áudio inexistente.")
            return False

        self.stop()
        backend = self._ensure_backend()
        if backend == "none":
            self._discard(path if cleanup else None)
            return False

        self._current_path = path if cleanup else None
        if backend == "qt":
            self._player.setSource(self._QUrl.fromLocalFile(path))
            self._player.play()
        elif backend == "cli":
            program, args = self._cli or ("", ())
            self._process.start(program, [*args, path])
        else:
            try:
                self._play_with_sounddevice(path)
            except Exception as exc:
                self._emit_failure(f"Não foi possível tocar o áudio: {exc}")
                self._finish()
                return False

        self._playing = True
        if self._level_timer is not None:
            self._level_timer.start()
        if self.started:
            self.started.emit(path)
        return True

    def stop(self) -> None:
        if self._level_timer is not None:
            self._level_timer.stop()
        if self._stop_timer is not None:
            self._stop_timer.stop()
        if self._player is not None:
            try:
                self._player.stop()
            except Exception:
                pass
        if self._process is not None:
            try:
                if self._process.state() != self._process.ProcessState.NotRunning:
                    self._process.kill()
                    self._process.waitForFinished(200)
            except Exception:
                pass
        if self._backend == "sounddevice" and sounddevice_available():
            try:
                import sounddevice as sd

                sd.stop()
            except Exception:
                pass
        self._playing = False
        self._cleanup_current()

    def is_playing(self) -> bool:
        return self._playing

    # ------------------------------------------------------------ internal
    def _play_with_sounddevice(self, path: str) -> None:
        import numpy as np
        import sounddevice as sd

        with wave.open(path, "rb") as handle:
            channels = handle.getnchannels()
            width = handle.getsampwidth()
            rate = handle.getframerate()
            raw = handle.readframes(handle.getnframes())
        dtype = {1: "int8", 2: "int16", 4: "int32"}.get(width, "int16")
        samples = np.frombuffer(raw, dtype=np.dtype(dtype).newbyteorder("<")).astype("float32")
        peak = float(np.iinfo(dtype).max)
        samples = samples / peak
        if channels > 1:
            samples = samples.reshape(-1, channels)
        sd.play(samples, rate)
        duration = len(raw) / float(max(1, rate * channels * width))
        if self._stop_timer is not None:
            self._stop_timer.start(int(duration * 1000) + 120)

    def _on_stream_finished(self) -> None:
        self._finish()
        if self.finished:
            self.finished.emit()

    def _on_cli_finished(self, code: int, status: Any) -> None:  # noqa: ARG002
        self._finish()
        if self.finished:
            self.finished.emit()

    def _on_cli_error(self, error: Any) -> None:  # noqa: ARG002
        self._finish()
        self._emit_failure("Não foi possível iniciar o reprodutor de áudio (ffplay/mpv).")
        if self.finished:
            self.finished.emit()

    def _finish(self) -> None:
        self._playing = False
        if self._level_timer is not None:
            self._level_timer.stop()
        self._cleanup_current()

    def _on_status(self, status: Any) -> None:
        from PySide6.QtMultimedia import QMediaPlayer

        if status == QMediaPlayer.MediaStatus.EndOfMedia:
            self._finish()
            if self.finished:
                self.finished.emit()
        elif status == QMediaPlayer.MediaStatus.InvalidMedia:
            self._finish()
            self._emit_failure("Não foi possível reproduzir o áudio gerado.")

    def _on_error(self, error: Any, message: str = "") -> None:  # noqa: ARG002
        if error:
            self._finish()
            self._emit_failure(message or "Erro ao reproduzir áudio.")

    def _emit_fake_level(self) -> None:
        """VU-ish motion while speaking; replaced by real levels when available."""
        if not self.level_changed:
            return
        import math

        phase = time.perf_counter() * 4.4
        if self._playing:
            level = 0.35 + 0.35 * abs(math.sin(phase)) + 0.12 * abs(math.sin(phase * 2.7))
            self.level_changed.emit(min(1.0, level))
        else:
            self.level_changed.emit(0.05)

    def _discard(self, path: Optional[str]) -> None:
        if path and os.path.isfile(path):
            try:
                os.unlink(path)
            except OSError:
                pass

    def _cleanup_current(self) -> None:
        path, self._current_path = self._current_path, None
        self._discard(path)

    def _emit_failure(self, message: str) -> None:
        if self.failed:
            self.failed.emit(message)
