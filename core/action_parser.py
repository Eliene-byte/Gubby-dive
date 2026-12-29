"""Parsing of the optional JSON block a model returns alongside its sentence.

Kept free of Qt so it can be unit tested and reused by any transport: the agent
calls :func:`parse_reply` and receives ``(sentence, actions, annotations)``.
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Tuple

JSON_BLOCK = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)

SUPPORTED_ACTIONS = (
    "move",
    "click",
    "double_click",
    "right_click",
    "drag",
    "scroll",
    "type",
    "key",
    "hotkey",
    "wait",
    "done",
    "noop",
)

SUPPORTED_ANNOTATIONS = ("arrow", "box", "circle", "label")


def _clean_text(text: str) -> str:
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def parse_reply(raw: str) -> Tuple[str, List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Split a model answer into spoken text, actions and annotations."""
    if not raw:
        return "", [], []

    text = raw.strip()
    actions: List[Dict[str, Any]] = []
    annotations: List[Dict[str, Any]] = []

    match = JSON_BLOCK.search(text)
    payload_text = match.group(1) if match else None
    if payload_text is None and text.startswith("{") and text.endswith("}"):
        payload_text = text

    if payload_text:
        try:
            payload = json.loads(payload_text)
        except json.JSONDecodeError:
            payload = None
        if isinstance(payload, dict):
            actions = _normalise_actions(payload.get("actions") or payload.get("steps") or [])
            annotations = _normalise_annotations(
                payload.get("annotations") or payload.get("annotate") or []
            )
            said = payload.get("say") or payload.get("text")
            if said and not match:
                text = str(said)
            if match:
                text = text[: match.start()] + text[match.end():]
        elif match:
            # An invalid JSON block still should not be spoken aloud.
            text = text[: match.start()] + text[match.end():]

    return _clean_text(text), actions, annotations


def _normalise_actions(raw: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    result: List[Dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        action = dict(item)
        kind = str(action.get("type") or action.get("action") or "").strip().lower()
        if kind == "left_click":
            kind = "click"
        if kind == "doubleclick":
            kind = "double_click"
        if kind == "rightclick":
            kind = "right_click"
        if kind not in SUPPORTED_ACTIONS:
            continue
        action["type"] = kind
        result.append(action)
    return result


def _normalise_annotations(raw: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    result: List[Dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        annotation = dict(item)
        kind = str(annotation.get("type", annotation.get("kind", ""))).strip().lower()
        if kind in ("seta", "arrow"):
            kind = "arrow"
        elif kind in ("box", "retangulo", "caixa", "highlight"):
            kind = "box"
        elif kind in ("circle", "circulo"):
            kind = "circle"
        elif kind in ("label", "legenda", "caption"):
            kind = "label"
        if kind not in SUPPORTED_ANNOTATIONS:
            continue
        annotation["type"] = kind
        result.append(annotation)
    return result
