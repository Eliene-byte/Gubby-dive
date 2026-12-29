"""Unified brain router: Google, OpenAI, Anthropic, Groq, OpenRouter, Ollama
and fully custom OpenAI/Anthropic compatible endpoints.

Every provider is normalised to the same call:

    reply = await router.chat(messages, image=frame, system=prompt)

which returns text plus timing. Screenshots travel as base64 JPEG and are
mapped to each vendor's native image format (``inline_data``, ``image_url`` or
Anthropic ``source`` blocks).
"""

from __future__ import annotations

import base64
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

import httpx

from config.settings_manager import SettingsManager
from core.catalog import BRAIN_BY_KEY, OLLAMA_DEFAULT_BASE


class LLMError(RuntimeError):
    """Raised with a user readable message when a provider call fails."""


@dataclass
class ScreenFrame:
    """A captured screen, ready to be sent to any vision model."""

    data: bytes
    mime: str = "image/jpeg"
    monitor: int = 1
    width: int = 0
    height: int = 0

    def base64(self) -> str:
        return base64.b64encode(self.data).decode("ascii")

    def data_url(self) -> str:
        return f"data:{self.mime};base64,{self.base64()}"


@dataclass
class LLMReply:
    text: str
    provider: str
    model: str
    latency_ms: int = 0
    raw: Dict[str, Any] = field(default_factory=dict)


Message = Dict[str, Any]


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def _join(base: str, path: str) -> str:
    base = (base or "").strip().rstrip("/")
    path = "/" + path.lstrip("/")
    if base.endswith("/v1") and path.startswith("/v1/"):
        path = path[3:]
    return f"{base}{path}"


def _error_message(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except Exception:
        text = (response.text or "").strip()
        return f"HTTP {response.status_code}: {text[:240] or response.reason_phrase}"
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict):
            return str(error.get("message") or error.get("code") or error)[:300]
        if isinstance(error, str):
            return error[:300]
        if payload.get("message"):
            return str(payload["message"])[:300]
    return f"HTTP {response.status_code}"


def _text_content(message: Message) -> str:
    content = message.get("content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(
            str(part.get("text", "")) for part in content if isinstance(part, dict)
        ).strip()
    return str(content)


def _merge_alternating(messages: Sequence[Message]) -> List[Dict[str, str]]:
    """Anthropic requires user/assistant turns to alternate."""
    merged: List[Dict[str, str]] = []
    for message in messages:
        role = "assistant" if message.get("role") == "assistant" else "user"
        text = _text_content(message)
        if not text:
            continue
        if merged and merged[-1]["role"] == role:
            merged[-1]["content"] = f"{merged[-1]['content']}\n\n{text}"
        else:
            merged.append({"role": role, "content": text})
    if not merged or merged[0]["role"] != "user":
        merged.insert(0, {"role": "user", "content": "Olá, Gubby."})
    return merged


class LLMRouter:
    """Sends prompts (with optional screen image) to the selected provider."""

    TIMEOUT = httpx.Timeout(90.0, connect=15.0)
    DEFAULT_MAX_TOKENS = 1024

    def __init__(self, settings: SettingsManager) -> None:
        self.settings = settings
        self._client: Optional[httpx.AsyncClient] = None

    # ------------------------------------------------------------ transport
    async def _http(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=self.TIMEOUT,
                follow_redirects=True,
                headers={"User-Agent": "GubbyDive/1.0 (+desktop agent)"},
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
        self._client = None

    # ---------------------------------------------------------------- state
    def provider(self) -> str:
        return (self.settings.get("brain.provider", "google") or "google").lower()

    def model(self) -> str:
        provider = self.provider()
        model = self.settings.get("brain.model", "") or ""
        if provider == "custom":
            return (self.settings.custom_brain().get("model_id") or model).strip()
        if model:
            return model
        info = BRAIN_BY_KEY.get(provider)
        return info.models[0].id if info and info.models else "gpt-4o"

    def api_key(self, provider: Optional[str] = None) -> str:
        provider = (provider or self.provider()).lower()
        if provider == "custom":
            return (self.settings.custom_brain().get("api_key") or "").strip()
        return self.settings.api_key(provider)

    def missing_key(self, provider: Optional[str] = None) -> bool:
        provider = (provider or self.provider()).lower()
        info = BRAIN_BY_KEY.get(provider)
        if info is not None and not info.needs_key:
            return False
        if provider == "custom":
            return False
        return not self.api_key(provider)

    # ----------------------------------------------------------------- chat
    async def chat(
        self,
        messages: Sequence[Message],
        image: Optional[ScreenFrame] = None,
        system: Optional[str] = None,
        provider: Optional[str] = None,
        model: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> LLMReply:
        provider = (provider or self.provider()).lower()
        model = model or self.model()
        system = system if system is not None else self.settings.get("assistant.system_prompt", "")
        temperature = (
            temperature if temperature is not None else float(self.settings.get("brain.temperature", 0.4))
        )
        max_tokens = max_tokens or self.DEFAULT_MAX_TOKENS
        started = time.perf_counter()

        if provider == "google":
            raw, text = await self._google(messages, image, system, model, temperature, max_tokens)
        elif provider == "openai":
            raw, text = await self._openai(messages, image, system, model, temperature, max_tokens)
        elif provider == "anthropic":
            raw, text = await self._anthropic(messages, image, system, model, temperature, max_tokens)
        elif provider == "groq":
            raw, text = await self._openai_compatible(
                "https://api.groq.com/openai/v1",
                messages, image, system, model, temperature, max_tokens,
                headers={"Authorization": f"Bearer {self._require_key('groq')}"},
            )
        elif provider == "openrouter":
            raw, text = await self._openai_compatible(
                "https://openrouter.ai/api/v1",
                messages, image, system, model, temperature, max_tokens,
                headers={
                    "Authorization": f"Bearer {self._require_key('openrouter')}",
                    "HTTP-Referer": "https://github.com/gubby-dive",
                    "X-Title": "Gubby Dive",
                },
            )
        elif provider == "ollama":
            raw, text = await self._ollama(messages, image, system, model, temperature)
        elif provider == "custom":
            raw, text = await self._custom(messages, image, system, model, temperature, max_tokens)
        else:
            raise LLMError(f"Provedor desconhecido: {provider}")

        latency_ms = int((time.perf_counter() - started) * 1000)
        return LLMReply(
            text=(text or "").strip(),
            provider=provider,
            model=model,
            latency_ms=latency_ms,
            raw=raw,
        )

    # ------------------------------------------------------------ providers
    async def _google(
        self,
        messages: Sequence[Message],
        image: Optional[ScreenFrame],
        system: str,
        model: str,
        temperature: float,
        max_tokens: int,
    ) -> tuple[Dict[str, Any], str]:
        key = self._require_key("google")
        # The Live model is websocket-only; text turns use its Flash sibling.
        api_model = "gemini-2.0-flash" if model.endswith("-live") else model
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{api_model}:generateContent"

        contents: List[Dict[str, Any]] = []
        for message in messages:
            role = "model" if message.get("role") == "assistant" else "user"
            parts: List[Dict[str, Any]] = [{"text": _text_content(message)}]
            contents.append({"role": role, "parts": parts})
        if image is not None and contents:
            contents[-1]["parts"].insert(
                0,
                {"inline_data": {"mime_type": image.mime, "data": image.base64()}},
            )

        payload: Dict[str, Any] = {
            "contents": contents,
            "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
        }
        if system:
            payload["systemInstruction"] = {"parts": [{"text": system}]}

        client = await self._http()
        response = await client.post(url, params={"key": key}, json=payload)
        if response.status_code >= 400:
            raise LLMError(_error_message(response))
        data = response.json()

        candidates = data.get("candidates") or []
        if not candidates:
            feedback = (data.get("promptFeedback") or {}).get("blockReason")
            raise LLMError(f"Sem resposta do Gemini{f' ({feedback})' if feedback else ''}.")
        parts = ((candidates[0].get("content") or {}).get("parts")) or []
        text = "".join(part.get("text", "") for part in parts if isinstance(part, dict))
        return data, text

    async def _openai(
        self,
        messages: Sequence[Message],
        image: Optional[ScreenFrame],
        system: str,
        model: str,
        temperature: float,
        max_tokens: int,
    ) -> tuple[Dict[str, Any], str]:
        key = self._require_key("openai")
        return await self._openai_compatible(
            "https://api.openai.com/v1",
            messages, image, system, model, temperature, max_tokens,
            headers={"Authorization": f"Bearer {key}"},
        )

    async def _openai_compatible(
        self,
        base_url: str,
        messages: Sequence[Message],
        image: Optional[ScreenFrame],
        system: str,
        model: str,
        temperature: float,
        max_tokens: int,
        headers: Optional[Dict[str, str]] = None,
    ) -> tuple[Dict[str, Any], str]:
        payload_messages: List[Dict[str, Any]] = []
        if system:
            payload_messages.append({"role": "system", "content": system})

        for message in messages:
            role = message.get("role", "user")
            if role not in ("system", "user", "assistant", "tool"):
                role = "user"
            text = _text_content(message)
            payload_messages.append({"role": role, "content": text})

        if image is not None and payload_messages:
            last = payload_messages[-1]
            if last["role"] != "user":
                last = {"role": "user", "content": ""}
                payload_messages.append(last)
            last["content"] = [
                {"type": "text", "text": last["content"] or "Veja a tela."},
                {"type": "image_url", "image_url": {"url": image.data_url()}},
            ]

        payload: Dict[str, Any] = {
            "model": model,
            "messages": payload_messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        client = await self._http()
        response = await client.post(_join(base_url, "/chat/completions"), json=payload,
                                     headers=headers or {})
        if response.status_code >= 400:
            raise LLMError(_error_message(response))
        data = response.json()
        choices = data.get("choices") or []
        if not choices:
            raise LLMError("O provedor retornou uma resposta vazia.")
        content = (choices[0].get("message") or {}).get("content")
        if isinstance(content, list):
            text = "".join(
                part.get("text", "") for part in content if isinstance(part, dict)
            )
        else:
            text = content or ""
        return data, text

    async def _anthropic(
        self,
        messages: Sequence[Message],
        image: Optional[ScreenFrame],
        system: str,
        model: str,
        temperature: float,
        max_tokens: int,
    ) -> tuple[Dict[str, Any], str]:
        key = self._require_key("anthropic")
        turns = _merge_alternating(messages)
        blocks: List[Dict[str, Any]] = []
        if image is not None:
            blocks.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": image.mime,
                        "data": image.base64(),
                    },
                }
            )
        blocks.append({"type": "text", "text": turns[-1]["content"]})

        payload_turns: List[Dict[str, Any]] = [
            {"role": turn["role"], "content": turn["content"]} for turn in turns[:-1]
        ]
        payload_turns.append({"role": turns[-1]["role"], "content": blocks})

        payload: Dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": payload_turns,
        }
        if system:
            payload["system"] = system

        client = await self._http()
        response = await client.post(
            "https://api.anthropic.com/v1/messages",
            json=payload,
            headers={
                "x-api-key": key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
        )
        if response.status_code >= 400:
            raise LLMError(_error_message(response))
        data = response.json()
        text = "".join(
            block.get("text", "")
            for block in data.get("content", [])
            if isinstance(block, dict)
        )
        return data, text

    async def _ollama(
        self,
        messages: Sequence[Message],
        image: Optional[ScreenFrame],
        system: str,
        model: str,
        temperature: float,
    ) -> tuple[Dict[str, Any], str]:
        base = (self.settings.get("brain.custom.base_url") or OLLAMA_DEFAULT_BASE).strip()
        if "11434" not in base:
            base = OLLAMA_DEFAULT_BASE
        payload_messages: List[Dict[str, Any]] = []
        if system:
            payload_messages.append({"role": "system", "content": system})
        for message in messages:
            payload_messages.append(
                {"role": message.get("role", "user"), "content": _text_content(message)}
            )
        if image is not None and payload_messages:
            payload_messages[-1]["images"] = [image.base64()]

        client = await self._http()
        response = await client.post(
            _join(base, "/api/chat"),
            json={
                "model": model,
                "messages": payload_messages,
                "stream": False,
                "options": {"temperature": temperature},
            },
        )
        if response.status_code >= 400:
            raise LLMError(_error_message(response))
        data = response.json()
        text = (data.get("message") or {}).get("content", "")
        return data, text

    async def _custom(
        self,
        messages: Sequence[Message],
        image: Optional[ScreenFrame],
        system: str,
        model: str,
        temperature: float,
        max_tokens: int,
    ) -> tuple[Dict[str, Any], str]:
        custom = self.settings.custom_brain()
        base_url = (custom.get("base_url") or "").strip()
        if not base_url:
            raise LLMError("Configure a Base URL do provedor personalizado.")
        model = (custom.get("model_id") or model or "").strip()
        if not model:
            raise LLMError("Informe o Model ID do provedor personalizado.")
        fmt = (custom.get("format") or "openai_chat").lower()
        key = (custom.get("api_key") or "").strip()
        headers: Dict[str, str] = {}
        if key:
            headers["Authorization"] = f"Bearer {key}"

        if fmt == "openai_chat":
            return await self._openai_compatible(
                base_url, messages, image, system, model, temperature, max_tokens, headers
            )

        if fmt == "openai_responses":
            payload_messages: List[Dict[str, Any]] = []
            for message in messages:
                content: List[Dict[str, Any]] = [
                    {"type": "input_text", "text": _text_content(message)}
                ]
                payload_messages.append(
                    {
                        "role": message.get("role", "user"),
                        "content": content,
                    }
                )
            if image is not None and payload_messages:
                payload_messages[-1]["content"].append(
                    {"type": "input_image", "image_url": image.data_url()}
                )
            payload: Dict[str, Any] = {"model": model, "input": payload_messages,
                                       "max_output_tokens": max_tokens}
            if system:
                payload["instructions"] = system
            client = await self._http()
            response = await client.post(_join(base_url, "/responses"), json=payload,
                                         headers=headers)
            if response.status_code >= 400:
                raise LLMError(_error_message(response))
            data = response.json()
            text = data.get("output_text") or ""
            if not text:
                chunks: List[str] = []
                for item in data.get("output", []) or []:
                    for part in item.get("content", []) or []:
                        if isinstance(part, dict) and part.get("type") in (
                            "output_text",
                            "text",
                        ):
                            chunks.append(str(part.get("text", "")))
                text = "".join(chunks)
            return data, text

        if fmt == "anthropic_messages":
            turns = _merge_alternating(messages)
            blocks: List[Dict[str, Any]] = []
            if image is not None:
                blocks.append(
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": image.mime,
                            "data": image.base64(),
                        },
                    }
                )
            blocks.append({"type": "text", "text": turns[-1]["content"]})
            payload = {
                "model": model,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "messages": [
                    {"role": turn["role"], "content": turn["content"]} for turn in turns[:-1]
                ]
                + [{"role": turns[-1]["role"], "content": blocks}],
            }
            if system:
                payload["system"] = system
            headers = dict(headers)
            headers.setdefault("anthropic-version", "2023-06-01")
            if key:
                headers["x-api-key"] = key
            client = await self._http()
            response = await client.post(_join(base_url, "/messages"), json=payload,
                                         headers=headers)
            if response.status_code >= 400:
                raise LLMError(_error_message(response))
            data = response.json()
            text = "".join(
                block.get("text", "")
                for block in data.get("content", [])
                if isinstance(block, dict)
            )
            return data, text

        raise LLMError(f"Formato de API desconhecido: {fmt}")

    # ---------------------------------------------------------------- tests
    async def test_connection(
        self,
        provider: Optional[str] = None,
        model: Optional[str] = None,
        api_key: Optional[str] = None,
        custom: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Cheap round-trip used by the "Testar Conexão" buttons."""
        provider = (provider or self.provider()).lower()
        model = model or self.model()

        original_key = self.settings.get(f"brain.keys.{provider}", "")
        original_custom = self.settings.get("brain.custom", {}) or {}
        try:
            if api_key is not None and provider not in ("custom", "ollama"):
                self.settings.set(f"brain.keys.{provider}", api_key, autosave=False)
            if custom is not None and provider == "custom":
                self.settings.set("brain.custom", {**original_custom, **custom}, autosave=False)

            reply = await self.chat(
                [{"role": "user", "content": "Responda apenas: ok"}],
                system="Você é um verificador de conexão. Responda apenas ok.",
                provider=provider,
                model=model,
                temperature=0.0,
                max_tokens=16,
            )
            return {
                "ok": True,
                "message": f"Conectado a {model} em {reply.latency_ms} ms",
                "latency_ms": reply.latency_ms,
                "reply": reply.text[:120],
            }
        except Exception as exc:
            return {"ok": False, "message": str(exc), "latency_ms": 0, "reply": ""}
        finally:
            if api_key is not None and provider not in ("custom", "ollama"):
                self.settings.set(f"brain.keys.{provider}", original_key, autosave=False)
            if custom is not None and provider == "custom":
                self.settings.set("brain.custom", original_custom, autosave=False)

    async def list_ollama_models(self, base_url: Optional[str] = None) -> List[str]:
        base = (base_url or OLLAMA_DEFAULT_BASE).strip() or OLLAMA_DEFAULT_BASE
        client = await self._http()
        try:
            response = await client.get(_join(base, "/api/tags"), timeout=8.0)
        except Exception as exc:
            raise LLMError(f"Ollama não respondeu em {base}: {exc}") from exc
        if response.status_code >= 400:
            raise LLMError(_error_message(response))
        data = response.json()
        models = []
        for item in data.get("models", []) or []:
            name = item.get("name") or item.get("model")
            if name:
                models.append(str(name))
        return sorted(set(models))

    # -------------------------------------------------------------- internal
    def _require_key(self, provider: str) -> str:
        key = self.api_key(provider)
        if not key:
            pretty = BRAIN_BY_KEY.get(provider).name if provider in BRAIN_BY_KEY else provider
            raise LLMError(f"Adicione a API key de {pretty} na Central de Configuração.")
        return key
