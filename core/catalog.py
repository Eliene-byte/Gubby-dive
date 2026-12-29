"""Static catalogue of brains, ears and voices available in Gubby Dive.

Keeping this data separate from the routers means the hub can populate itself
without touching the network, and swapping a model list never risks breaking
request logic.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Tuple


@dataclass(frozen=True)
class ModelInfo:
    id: str
    label: str
    badge: str = ""
    multimodal: bool = True


@dataclass(frozen=True)
class ProviderInfo:
    key: str
    name: str
    brand: str
    tagline: str
    models: Tuple[ModelInfo, ...] = ()
    needs_key: bool = True
    key_hint: str = ""
    docs_url: str = ""
    local: bool = False
    custom: bool = False
    formats: Tuple[Tuple[str, str], ...] = field(default_factory=tuple)


# --------------------------------------------------------------------------
# Brain / vision providers
# --------------------------------------------------------------------------
BRAIN_PROVIDERS: Tuple[ProviderInfo, ...] = (
    ProviderInfo(
        key="google",
        name="Google Gemini",
        brand="google",
        tagline="Grátis e rápido, enxerga a tela",
        models=(
            ModelInfo("gemini-2.5-flash", "gemini-2.5-flash", "Grátis / Rápido"),
            ModelInfo("gemini-2.5-pro", "gemini-2.5-pro", "Raciocínio profundo"),
            ModelInfo("gemini-2.0-flash-live", "gemini-2.0-flash-live", "Realtime"),
        ),
        key_hint="Chave gratuita em aistudio.google.com/apikey",
        docs_url="https://aistudio.google.com/apikey",
    ),
    ProviderInfo(
        key="openai",
        name="OpenAI",
        brand="openai",
        tagline="GPT-4o e modelo de Computer Use",
        models=(
            ModelInfo("gpt-4o", "gpt-4o", "Visão + voz"),
            ModelInfo("gpt-4o-mini", "gpt-4o-mini", "Econômico"),
            ModelInfo("computer-use-preview", "computer-use-preview", "Computer Use"),
        ),
        key_hint="platform.openai.com/api-keys",
        docs_url="https://platform.openai.com/api-keys",
    ),
    ProviderInfo(
        key="anthropic",
        name="Anthropic",
        brand="anthropic",
        tagline="Claude com leitura de tela",
        models=(
            ModelInfo("claude-3-7-sonnet", "claude-3-7-sonnet", "Híbrido"),
            ModelInfo("claude-3-5-haiku", "claude-3-5-haiku", "Rápido"),
        ),
        key_hint="console.anthropic.com/settings/keys",
        docs_url="https://console.anthropic.com/settings/keys",
    ),
    ProviderInfo(
        key="groq",
        name="Groq",
        brand="groq",
        tagline="Llama Vision ultrarrápido e grátis",
        models=(
            ModelInfo("llama-3.2-90b-vision-preview", "llama-3.2-90b-vision", "Grátis / Ultra-rápido"),
            ModelInfo("llama-3.2-11b-vision-preview", "llama-3.2-11b-vision", "Grátis"),
            ModelInfo("llama-3.3-70b-versatile", "llama-3.3-70b-versatile", "Texto", False),
        ),
        key_hint="console.groq.com/keys",
        docs_url="https://console.groq.com/keys",
    ),
    ProviderInfo(
        key="openrouter",
        name="OpenRouter",
        brand="openrouter",
        tagline="Centenas de modelos, grátis e pagos",
        models=(
            ModelInfo("google/gemini-2.0-flash-exp:free", "Gemini 2.0 Flash", "Grátis"),
            ModelInfo("meta-llama/llama-3.2-11b-vision-instruct:free", "Llama 3.2 Vision", "Grátis"),
            ModelInfo("qwen/qwen2.5-vl-72b-instruct:free", "Qwen 2.5 VL 72B", "Grátis"),
            ModelInfo("anthropic/claude-3.7-sonnet", "Claude 3.7 Sonnet", "Pago"),
            ModelInfo("openai/gpt-4o", "GPT-4o", "Pago"),
        ),
        key_hint="openrouter.ai/keys",
        docs_url="https://openrouter.ai/keys",
    ),
    ProviderInfo(
        key="ollama",
        name="Ollama",
        brand="ollama",
        tagline="Local e offline, na sua máquina",
        models=(
            ModelInfo("llama3.2-vision", "llama3.2-vision"),
            ModelInfo("qwen2.5vl", "qwen2.5vl"),
            ModelInfo("llava", "llava"),
        ),
        needs_key=False,
        key_hint="Roda em http://localhost:11434",
        local=True,
    ),
    ProviderInfo(
        key="custom",
        name="Provedor Personalizado",
        brand="custom",
        tagline="Qualquer API compatível via Base URL",
        needs_key=False,
        custom=True,
        formats=(
            ("openai_chat", "OpenAI Chat Completions"),
            ("openai_responses", "OpenAI Responses"),
            ("anthropic_messages", "Anthropic Messages"),
        ),
    ),
)

BRAIN_BY_KEY: Dict[str, ProviderInfo] = {p.key: p for p in BRAIN_PROVIDERS}

OLLAMA_DEFAULT_BASE = "http://localhost:11434"
OLLAMA_TAGS_PATH = "/api/tags"


# --------------------------------------------------------------------------
# Voice: speech to text
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class SttOption:
    key: str
    name: str
    brand: str
    tagline: str
    models: Tuple[ModelInfo, ...]
    needs_key: bool = True
    custom: bool = False


STT_PROVIDERS: Tuple[SttOption, ...] = (
    SttOption(
        key="groq",
        name="Groq Whisper",
        brand="groq",
        tagline="Grátis e instantâneo",
        models=(
            ModelInfo("whisper-large-v3-turbo", "whisper-large-v3-turbo", "Grátis"),
            ModelInfo("whisper-large-v3", "whisper-large-v3", "Grátis"),
        ),
    ),
    SttOption(
        key="openai",
        name="OpenAI Whisper",
        brand="openai",
        tagline="Preciso e multilíngue",
        models=(
            ModelInfo("whisper-1", "whisper-1"),
            ModelInfo("gpt-4o-transcribe", "gpt-4o-transcribe", "Nova geração"),
        ),
    ),
    SttOption(
        key="local",
        name="Whisper Local",
        brand="microsoft",
        tagline="faster-whisper, 100% offline",
        models=(
            ModelInfo("base", "base", "Leve"),
            ModelInfo("small", "small", "Equilibrado"),
            ModelInfo("medium", "medium", "Preciso"),
            ModelInfo("large-v3", "large-v3", "Máxima precisão"),
        ),
        needs_key=False,
    ),
    SttOption(
        key="custom",
        name="STT Personalizado",
        brand="custom",
        tagline="Qualquer endpoint compatível",
        models=(ModelInfo("whisper-1", "whisper-1"),),
        needs_key=False,
        custom=True,
    ),
)

STT_BY_KEY: Dict[str, SttOption] = {p.key: p for p in STT_PROVIDERS}


# --------------------------------------------------------------------------
# Voice: text to speech
# --------------------------------------------------------------------------
EDGE_VOICES: Tuple[Tuple[str, str], ...] = (
    ("pt-BR-AntonioNeural", "Antônio (Brasil)"),
    ("pt-BR-FranciscaNeural", "Francisca (Brasil)"),
    ("pt-BR-ThalitaNeural", "Thalita (Brasil)"),
    ("pt-BR-BrendaNeural", "Brenda (Brasil)"),
    ("pt-BR-DonatoNeural", "Donato (Brasil)"),
    ("pt-BR-GiovanaNeural", "Giovana (Brasil)"),
    ("pt-BR-HumbertoNeural", "Humberto (Brasil)"),
    ("pt-BR-LeilaNeural", "Leila (Brasil)"),
    ("pt-BR-ManuelaNeural", "Manuela (Brasil)"),
    ("pt-BR-ValerioNeural", "Valério (Brasil)"),
    ("pt-PT-DuarteNeural", "Duarte (Portugal)"),
    ("pt-PT-RaquelNeural", "Raquel (Portugal)"),
    ("en-US-AvaNeural", "Ava (English)"),
    ("en-US-AndrewNeural", "Andrew (English)"),
    ("es-MX-JorgeNeural", "Jorge (Español)"),
)

OPENAI_TTS_VOICES: Tuple[Tuple[str, str], ...] = (
    ("alloy", "Alloy"),
    ("echo", "Echo"),
    ("fable", "Fable"),
    ("onyx", "Onyx"),
    ("nova", "Nova"),
    ("shimmer", "Shimmer"),
)


@dataclass(frozen=True)
class TtsOption:
    key: str
    name: str
    brand: str
    tagline: str
    models: Tuple[ModelInfo, ...]
    voices: Tuple[Tuple[str, str], ...] = ()
    needs_key: bool = True
    custom: bool = False


TTS_PROVIDERS: Tuple[TtsOption, ...] = (
    TtsOption(
        key="edge",
        name="Edge TTS",
        brand="microsoft",
        tagline="100% grátis, vozes neurais",
        models=(ModelInfo("edge-neural", "Edge Neural"),),
        voices=EDGE_VOICES,
        needs_key=False,
    ),
    TtsOption(
        key="openai",
        name="OpenAI TTS",
        brand="openai",
        tagline="Voz natural, muitas opções",
        models=(
            ModelInfo("tts-1", "tts-1", "Rápido"),
            ModelInfo("tts-1-hd", "tts-1-hd", "Alta definição"),
        ),
        voices=OPENAI_TTS_VOICES,
    ),
    TtsOption(
        key="elevenlabs",
        name="ElevenLabs",
        brand="elevenlabs",
        tagline="Clonagem e vozes premium",
        models=(
            ModelInfo("eleven_multilingual_v2", "Multilingual v2"),
            ModelInfo("eleven_turbo_v2_5", "Turbo v2.5"),
        ),
        voices=(
            ("21m00Tcm4TlvDq8ikWAM", "Rachel"),
            ("AZnzlk1XvdvUeBnXmlld", "Domi"),
            ("EXAVITQu4vr4xnSDxMaL", "Sarah"),
            ("ErXwobaYiN019PkySvjV", "Antoni"),
            ("TxGEqnHWrfWFTfGW9XjX", "Josh"),
        ),
    ),
    TtsOption(
        key="custom",
        name="TTS Personalizado",
        brand="custom",
        tagline="Sua própria Base URL",
        models=(ModelInfo("custom", "Custom"),),
        needs_key=False,
        custom=True,
    ),
)

TTS_BY_KEY: Dict[str, TtsOption] = {p.key: p for p in TTS_PROVIDERS}


def default_model(provider: str) -> str:
    info = BRAIN_BY_KEY.get(provider)
    if info and info.models:
        return info.models[0].id
    return ""


def model_label(provider: str, model_id: str) -> str:
    info = BRAIN_BY_KEY.get(provider)
    if info:
        for model in info.models:
            if model.id == model_id:
                return model.label
    return model_id or "—"


def provider_display(provider: str) -> str:
    info = BRAIN_BY_KEY.get(provider)
    return info.name if info else provider.title()


def stt_display(provider: str) -> str:
    info = STT_BY_KEY.get(provider)
    return info.name if info else provider.title()


def tts_display(provider: str) -> str:
    info = TTS_BY_KEY.get(provider)
    return info.name if info else provider.title()


def voice_label(provider: str, voice_id: str) -> str:
    info = TTS_BY_KEY.get(provider)
    if info:
        for value, label in info.voices:
            if value == voice_id:
                return label
    return voice_id or "—"


def stt_models(provider: str) -> List[ModelInfo]:
    info = STT_BY_KEY.get(provider)
    return list(info.models) if info else []
