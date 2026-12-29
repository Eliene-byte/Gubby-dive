"""Vector logo library for Gubby Dive.

Nothing here depends on external image files: every company mark and every
button glyph is an inline SVG rendered crisply at any DPI. The floating bar,
the model hub and the tray icon all draw from this module, which keeps the app
pixel-sharp on 1x, 2x and 3x displays.

Brand marks come from the official monochrome outlines (Simple Icons, CC0)
with each brand's signature colour applied; Gemini keeps its four-stop
gradient, Microsoft keeps its four squares.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Dict, Optional

from PySide6.QtCore import QByteArray, QRectF, QSizeF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

# --------------------------------------------------------------------------
# Official brand outlines (24x24 view box)
# --------------------------------------------------------------------------
BRAND_PATHS: Dict[str, str] = {
    "openai": (
        "M22.2819 9.8211a5.9847 5.9847 0 0 0-.5157-4.9108 6.0462 6.0462 0 0 0-6.5098-2.9A6.0651 6.0651 0 "
        "0 0 4.9807 4.1818a5.9847 5.9847 0 0 0-3.9977 2.9 6.0462 6.0462 0 0 0 .7427 7.0966 5.98 5.98 0 0 "
        "0 .511 4.9107 6.051 6.051 0 0 0 6.5146 2.9001A5.9847 5.9847 0 0 0 13.2599 24a6.0557 6.0557 0 0 0"
        " 5.7718-4.2058 5.9894 5.9894 0 0 0 3.9977-2.9001 6.0557 6.0557 0 0 0-.7475-7.0729zm-9.022 "
        "12.6081a4.4755 4.4755 0 0 1-2.8764-1.0408l.1419-.0804 4.7783-2.7582a.7948.7948 0 0 0 "
        ".3927-.6813v-6.7369l2.02 1.1686a.071.071 0 0 1 .038.052v5.5826a4.504 4.504 0 0 1-4.4945 "
        "4.4944zm-9.6607-4.1254a4.4708 4.4708 0 0 1-.5346-3.0137l.142.0852 4.783 2.7582a.7712.7712 0 0 0 "
        ".7806 0l5.8428-3.3685v2.3324a.0804.0804 0 0 1-.0332.0615L9.74 19.9502a4.4992 4.4992 0 0 "
        "1-6.1408-1.6464zM2.3408 7.8956a4.485 4.485 0 0 1 2.3655-1.9728V11.6a.7664.7664 0 0 0 "
        ".3879.6765l5.8144 3.3543-2.0201 1.1685a.0757.0757 0 0 1-.071 0l-4.8303-2.7865A4.504 4.504 0 0 1 "
        "2.3408 7.872zm16.5963 3.8558L13.1038 8.364 15.1192 7.2a.0757.0757 0 0 1 .071 0l4.8303 "
        "2.7913a4.4944 4.4944 0 0 1-.6765 8.1042v-5.6772a.79.79 0 0 "
        "0-.407-.667zm2.0107-3.0231l-.142-.0852-4.7735-2.7818a.7759.7759 0 0 0-.7854 0L9.409 "
        "9.2297V6.8974a.0662.0662 0 0 1 .0284-.0615l4.8303-2.7866a4.4992 4.4992 0 0 1 6.6802 4.66zM8.3065"
        " 12.863l-2.02-1.1638a.0804.0804 0 0 1-.038-.0567V6.0742a4.4992 4.4992 0 0 1 "
        "7.3757-3.4537l-.142.0805L8.704 5.459a.7948.7948 0 0 0-.3927.6813zm1.0976-2.3654l2.602-1.4998 "
        "2.6069 1.4998v2.9994l-2.5974 1.4997-2.6067-1.4997Z"
    ),
    "anthropic": (
        "M17.3041 3.541h-3.6718l6.696 16.918H24Zm-10.6082 0L0 20.459h3.7442l1.3693-3.5527h7.0052l1.3693 "
        "3.5528h3.7442L10.5363 3.5409Zm-.3712 10.2232 2.2914-5.9456 2.2914 5.9456Z"
    ),
    "openrouter": (
        "M16.778 1.844v1.919q-.569-.026-1.138-.032-.708-.008-1.415.037c-1.93.126-4.023.728-6.149 "
        "2.237-2.911 2.066-2.731 1.95-4.14 "
        "2.75-.396.223-1.342.574-2.185.798-.841.225-1.753.333-1.751.333v4.229s.768.108 1.61.333c.842.224 "
        "1.789.575 2.185.799 1.41.798 1.228.683 4.14 2.75 2.126 1.509 4.22 2.11 6.148 2.236.88.058 "
        "1.716.041 2.555.005v1.918l7.222-4.168-7.222-4.17v2.176c-.86.038-1.611.065-2.278.021-1.364-.09-"
        "2.417-.357-3.979-1.465-2.244-1.593-2.866-2.027-3.68-2.508.889-.518 1.449-.906 3.822-2.59 "
        "1.56-1.109 2.614-1.377 3.978-1.466.667-.044 1.418-.017 2.278.02v2.176L24 6.014Z"
    ),
    "ollama": (
        "M16.361 10.26a.894.894 0 0 0-.558.47l-.072.148.001.207c0 "
        ".193.004.217.059.353.076.193.152.312.291.448.24.238.51.3.872.205a.86.86 0 0 0 .517-.436.752.752 "
        "0 0 0 .08-.498c-.064-.453-.33-.782-.724-.897a1.06 1.06 0 0 0-.466 "
        "0zm-9.203.005c-.305.096-.533.32-.65.639a1.187 1.187 0 0 0-"
        ".06.52c.057.309.31.59.598.667.362.095.632.033.872-.205.14-.136.215-.255.291-.448.055-.136.059-"
        ".16.059-.353l.001-.207-.072-.148a.894.894 0 0 0-.565-.472 1.02 1.02 0 0 0-.474.007Zm4.184 2c-"
        ".131.071-.223.25-.195.383.031.143.157.288.353.407.105.063.112.072.117.136.004.038-.01.146-"
        ".029.243-.02.094-.036.194-"
        ".036.222.002.074.07.195.143.253.064.052.076.054.255.059.164.005.198.001.264-.03.169-.082.212-"
        ".234.15-.525-.052-.243-.042-.28.087-.355.137-.08.281-.219.324-.314a.365.365 0 0 "
        "0-.175-.48.394.394 0 0 0-.181-.033c-.126 "
        "0-.207.03-.355.124l-.085.053-.053-.032c-.219-.13-.259-.145-.391-.143a.396.396 0 0 "
        "0-.193.032zm.39-2.195c-.373.036-.475.05-.654.086-.291.06-.68.195-.951.328-.94.46-1.589 "
        "1.226-1.787 2.114-.04.176-.045.234-.045.53 0 .294.005.357.043.524.264 1.16 1.332 2.017 2.714 "
        "2.173.3.033 1.596.033 1.896 0 1.11-.125 2.064-.727 "
        "2.493-1.571.114-.226.169-.372.22-.602.039-.167.044-.23.044-.523 "
        "0-.297-.005-.355-.045-.531-.288-1.29-1.539-2.304-3.072-2.497a6.873 6.873 0 0 "
        "0-.855-.031zm.645.937a3.283 3.283 0 0 1 1.44.514c.223.148.537.458.671.662.166.251.26.508.303.82."
        "02.143.01.251-.043.482-.08.345-.332.705-.672.957a3.115 3.115 0 0 1-.689.348c-.382.122-.632.144-"
        "1.525.138-.582-.006-.686-.01-.853-.042-.57-.107-1.022-.334-1.35-.68-.264-.28-.385-.535-.45-.946-"
        ".03-.192.025-.509.137-.776.136-.326.488-.73.836-.963.403-.269.934-.46 "
        "1.422-.512.187-.02.586-.02.773-.002zm-5.503-11a1.653 1.653 0 0 0-.683.298C5.617.74 5.173 1.666 "
        "4.985 2.819c-.07.436-.119 1.04-.119 1.503 0 .544.064 1.24.155 1.721.02.107.031.202.023.208a8.12 "
        "8.12 0 0 1-.187.152 5.324 5.324 0 0 0-.949 1.02 5.49 5.49 0 0 0-.94 2.339 6.625 6.625 0 0 0-.023"
        " 1.357c.091.78.325 1.438.727 2.04l.13.195-.037.064c-.269.452-.498 1.105-.605 "
        "1.732-.084.496-.095.629-.095 1.294 0 .67.009.803.088 1.266.095.555.288 1.143.503 "
        "1.534.071.128.243.393.264.407.007.003-.014.067-.046.141a7.405 7.405 0 0 0-.548 "
        "1.873c-.062.417-.071.552-.071.991 0 .56.031.832.148 1.279L3.42 24h1.478l-.05-.091c-.297-.552-"
        ".325-1.575-.068-2.597.117-.472.25-.819.498-1.296l.148-.29v-.177c0-.165-.003-.184-.057-"
        ".293a.915.915 0 0 0-.194-.25 1.74 1.74 0 0 "
        "1-.385-.543c-.424-.92-.506-2.286-.208-3.451.124-.486.329-.918.544-1.154a.787.787 0 0 0 "
        ".223-.531c0-.195-.07-.355-.224-.522a3.136 3.136 0 0 "
        "1-.817-1.729c-.14-.96.114-2.005.69-2.834.563-.814 1.353-1.336 2.237-1.475.199-.033.57-"
        ".028.776.01.226.04.367.028.512-.041.179-.085.268-.19.374-.431.093-.215.165-.333.36-.576.234-"
        ".29.46-.489.822-.729.413-.27.884-.467 1.352-.561.17-.035.25-.04.569-.04.319 0 "
        ".398.005.569.04a4.07 4.07 0 0 1 1.914.997c.117.109.398.457.488.602.034.057.095.177.132.267.105.2"
        "41.195.346.374.43.14.068.286.082.503.045.343-.058.607-.053.943.016 1.144.23 2.14 1.173 2.581 "
        "2.437.385 1.108.276 2.267-.296 3.153-.097.15-.193.27-.333.419-.301.322-.301.722-.001 "
        "1.053.493.539.801 1.866.708 3.036-.062.772-.26 1.463-.533 1.854a2.096 2.096 0 0 "
        "1-.224.258.916.916 0 0 0-.194.25c-.054.109-.057.128-.057.293v.178l.148.29c.248.476.38.823.498 "
        "1.295.253 1.008.231 2.01-.059 2.581a.845.845 0 0 0-.044.098c0 "
        ".006.329.009.732.009h.73l.02-.074.036-.134c.019-.076.057-.3.088-.516.029-.217.029-1.016 0-1.258-"
        ".11-.875-.295-1.57-.597-2.226-.032-.074-.053-.138-.046-.141.008-.005.057-.074.108-.152.376-"
        ".569.607-1.284.724-2.228.031-.26.031-1.378 0-1.628-.083-.645-.182-1.082-.348-1.525a6.083 6.083 0"
        " 0 0-.329-.7l-.038-.064.131-.194c.402-.604.636-1.262.727-2.04a6.625 6.625 0 0 0-.024-1.358 5.512"
        " 5.512 0 0 0-.939-2.339 5.325 5.325 0 0 0-.95-1.02 8.097 8.097 0 0 1-.186-.152.692.692 0 0 1 .02"
        "3-.208c.208-1.087.201-2.443-.017-3.503-.19-.924-.535-1.658-.98-2.082-.354-.338-.716-.482-1.15-"
        ".455-.996.059-1.8 1.205-2.116 3.01a6.805 6.805 0 0 0-.097.726c0 .036-.007.066-.015.066a.96.96 0 "
        "0 1-.149-.078A4.857 4.857 0 0 0 12 3.03c-.832 0-1.687.243-2.456.698a.958.958 0 0 "
        "1-.148.078c-.008 0-.015-.03-.015-.066a6.71 6.71 0 0 0-.097-.725C8.997 1.392 8.337.319 "
        "7.46.048a2.096 2.096 0 0 0-.585-.041Zm.293 1.402c.248.197.523.759.682 "
        "1.388.03.113.06.244.069.292.007.047.026.152.041.233.067.365.098.76.102 "
        "1.24l.002.475-.12.175-.118.178h-.278c-.324 "
        "0-.646.041-.954.124l-.238.06c-.033.007-.038-.003-.057-.144a8.438 8.438 0 0 1 .016-2.323c.124-"
        ".788.413-1.501.696-1.711.067-.05.079-.049.157.013zm9.825-.012c.17.126.358.46.498.888.28.854.36 "
        "2.028.212 3.145-.019.14-.024.151-.057.144l-.238-.06a3.693 3.693 0 0 0-.954-.124h-.278l-.119-"
        ".178-.119-.175.002-.474c.004-.669.066-1.19.214-1.772.157-.623.434-1.185.68-1.382.078-.062.09-"
        ".063.159-.012z"
    ),
    "elevenlabs": (
        "M4.6035 0v24h4.9317V0zm9.8613 0v24h4.9317V0z"
    ),
}

# --------------------------------------------------------------------------
# Brand metadata: label, tint and how the mark should be painted
# --------------------------------------------------------------------------
BRAND_COLORS: Dict[str, str] = {
    "google": "#4285F4",
    "openai": "#FFFFFF",
    "anthropic": "#D97757",
    "groq": "#F55036",
    "openrouter": "#8B8BF5",
    "ollama": "#E7ECF5",
    "elevenlabs": "#FFFFFF",
    "microsoft": "#00A4EF",
    "custom": "#1E88E5",
}

BRAND_LABELS: Dict[str, str] = {
    "google": "Google Gemini",
    "openai": "OpenAI",
    "anthropic": "Anthropic",
    "groq": "Groq",
    "openrouter": "OpenRouter",
    "ollama": "Ollama",
    "elevenlabs": "ElevenLabs",
    "microsoft": "Microsoft",
    "custom": "Provedor Personalizado",
}

# Groq's fresh angular bolt mark, drawn as a pure vector path.
_GROQ_PATH = (
    "M12 1.4 3.2 6.5v11L12 22.6l8.8-5.1v-5.9h-8.3v3.4h4.5v.8L12 18.9 "
    "l-5.2-3V8.1L12 5.1l5.2 3h4.1L12 1.4Z"
)

_CUSTOM_PATH = (
    "M8.4 3.2h7.2a1.6 1.6 0 0 1 1.6 1.6v3.6h-2.6V5.8H9.4v2.6H6.8V4.8"
    "a1.6 1.6 0 0 1 1.6-1.6Zm-4 6.6h15.2a1.6 1.6 0 0 1 1.6 1.6v3.2"
    "a1.6 1.6 0 0 1-1.6 1.6h-3.1v3.3h-2.6v-3.3H8.1v3.3H5.5v-3.3H4.4"
    "a1.6 1.6 0 0 1-1.6-1.6v-3.2a1.6 1.6 0 0 1 1.6-1.6Z"
)

_MICROSOFT_RECTS = (
    '<rect x="1" y="1" width="10" height="10" rx="1.1" fill="#F25022"/>'
    '<rect x="13" y="1" width="10" height="10" rx="1.1" fill="#7FBA00"/>'
    '<rect x="1" y="13" width="10" height="10" rx="1.1" fill="#00A4EF"/>'
    '<rect x="13" y="13" width="10" height="10" rx="1.1" fill="#FFB900"/>'
)


def _brand_body(name: str, color: Optional[str]) -> str:
    """Return the inner SVG markup for a brand mark."""
    name = (name or "").lower()
    tint = color or BRAND_COLORS.get(name, "#FFFFFF")

    if name == "google":
        # Gemini's four-point sparkle with its signature gradient.
        return (
            '<defs><linearGradient id="gem" x1="0" y1="24" x2="24" y2="0" '
            'gradientUnits="userSpaceOnUse">'
            '<stop offset="0" stop-color="#4285F4"/>'
            '<stop offset="0.45" stop-color="#9B72CB"/>'
            '<stop offset="0.75" stop-color="#D96570"/>'
            '<stop offset="1" stop-color="#F9AB00"/></linearGradient></defs>'
            '<path fill="url(#gem)" d="M12 0c0 3.32 1.32 6.32 3.44 8.56A12.1 12.1 0 0 0 24 12'
            'a12.1 12.1 0 0 0-8.56 3.44A12.1 12.1 0 0 0 12 24a12.1 12.1 0 0 0-3.44-8.56'
            'A12.1 12.1 0 0 0 0 12a12.1 12.1 0 0 0 8.56-3.44A12.1 12.1 0 0 0 12 0Z"/>'
        )
    if name == "microsoft":
        return _MICROSOFT_RECTS
    if name == "groq":
        return f'<path fill="{tint}" d="{_GROQ_PATH}"/>'
    if name == "custom":
        return (
            '<defs><linearGradient id="plug" x1="2" y1="2" x2="22" y2="22" '
            'gradientUnits="userSpaceOnUse">'
            '<stop offset="0" stop-color="#4FA8F5"/><stop offset="1" stop-color="#1E88E5"/>'
            "</linearGradient></defs>"
            f'<path fill="url(#plug)" d="{_CUSTOM_PATH}"/>'
            '<circle cx="7.1" cy="11" r="1.15" fill="#0F172A"/>'
            '<circle cx="16.9" cy="11" r="1.15" fill="#0F172A"/>'
        )
    if name in ("openai", "anthropic", "openrouter", "ollama", "elevenlabs"):
        path = BRAND_PATHS[name]
        return f'<path fill="{tint}" d="{path}"/>'
    if name in BRAND_PATHS:
        return f'<path fill="{tint}" d="{BRAND_PATHS[name]}"/>'
    # Unknown brand: neutral ring so the UI never breaks.
    return f'<circle cx="12" cy="12" r="9" fill="none" stroke="{tint}" stroke-width="2"/>'


def brand_svg(name: str, color: Optional[str] = None, size: int = 24) -> str:
    """Full standalone SVG markup for a company logo."""
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
        f'width="{size}" height="{size}">{_brand_body(name, color)}</svg>'
    )


# --------------------------------------------------------------------------
# UI glyphs (stroke icons in the exact Skydive language)
# --------------------------------------------------------------------------
GLYPHS: Dict[str, str] = {
    "monitor": (
        '<rect x="2.6" y="3.6" width="18.8" height="13" rx="2.6"/>'
        '<path d="M8.4 20.4h7.2M12 16.6v3.8"/>'
    ),
    "monitor_off": (
        '<rect x="2.6" y="3.6" width="18.8" height="13" rx="2.6"/>'
        '<path d="M8.4 20.4h7.2M12 16.6v3.8M3.4 3.4l17.2 17.2"/>'
    ),
    "guide": (
        '<circle cx="12" cy="12" r="8.4"/>'
        '<path d="M15.4 8.6 13.6 13.6 8.6 15.4 10.4 10.4Z"/>'
    ),
    "control": (
        '<path d="M6.2 3.8 18.4 12l-5.5 1.2-2.1 5.3Z"/>'
        '<path d="M12.9 13.2 18 18.3"/>'
    ),
    "mic": (
        '<rect x="9" y="2.8" width="6" height="10.4" rx="3"/>'
        '<path d="M5.6 11.4a6.4 6.4 0 0 0 12.8 0M12 17.8v3.4M9.2 21.2h5.6"/>'
    ),
    "mic_off": (
        '<path d="M9 5.2a3 3 0 0 1 6 0v4.2M9 9v4.2a3 3 0 0 0 4.6 2.5"/>'
        '<path d="M5.6 11.4a6.4 6.4 0 0 0 9.8 5.4M12 17.8v3.4M9.2 21.2h5.6"/>'
        '<path d="M3.4 3.4l17.2 17.2"/>'
    ),
    "send": '<path d="M12 19.4V4.8M6.2 10.6 12 4.8l5.8 5.8"/>',
    "stop": '<rect x="6.2" y="6.2" width="11.6" height="11.6" rx="2.6"/>',
    "gear": (
        '<circle cx="12" cy="12" r="3.1"/>'
        '<path d="M19.2 14.2a1.5 1.5 0 0 0 .3 1.7l.1.1a1.8 1.8 0 1 1-2.6 2.6l-.1-.1a1.5 1.5 0 0 0-1.7-.3'
        ' 1.5 1.5 0 0 0-.9 1.4v.2a1.8 1.8 0 1 1-3.6 0v-.1a1.5 1.5 0 0 0-1-1.4 1.5 1.5 0 0 0-1.7.3l-.1.1'
        'a1.8 1.8 0 1 1-2.6-2.6l.1-.1a1.5 1.5 0 0 0 .3-1.7 1.5 1.5 0 0 0-1.4-.9h-.2a1.8 1.8 0 1 1 0-3.6h.1'
        'a1.5 1.5 0 0 0 1.4-1 1.5 1.5 0 0 0-.3-1.7l-.1-.1a1.8 1.8 0 1 1 2.6-2.6l.1.1a1.5 1.5 0 0 0 1.7.3h.1'
        'a1.5 1.5 0 0 0 .9-1.4v-.2a1.8 1.8 0 1 1 3.6 0v.1a1.5 1.5 0 0 0 .9 1.4 1.5 1.5 0 0 0 1.7-.3l.1-.1'
        'a1.8 1.8 0 1 1 2.6 2.6l-.1.1a1.5 1.5 0 0 0-.3 1.7v.1a1.5 1.5 0 0 0 1.4.9h.2a1.8 1.8 0 1 1 0 3.6h-.1'
        'a1.5 1.5 0 0 0-1.4.9Z"/>'
    ),
    "collapse": '<path d="M4.8 9.4 12 16.2l7.2-6.8"/>',
    "expand": '<path d="M4.8 14.6 12 7.8l7.2 6.8"/>',
    "restore": '<rect x="3.4" y="7.4" width="12.2" height="12.2" rx="2.4"/>'
    '<path d="M8.4 7.4V4.6a1.2 1.2 0 0 1 1.2-1.2h9.6a1.2 1.2 0 0 1 1.2 1.2v9.6a1.2 1.2 0 0 1-1.2 1.2h-2.6"/>',
    "check": '<path d="M4.8 12.6 9.6 17.4 19.2 6.8"/>',
    "close": '<path d="M6 6l12 12M18 6 6 18"/>',
    "keyboard": (
        '<rect x="2.4" y="6" width="19.2" height="12" rx="2.6"/>'
        '<path d="M6.4 9.6h.1M9.6 9.6h.1M12.8 9.6h.1M16 9.6h.1M7.4 12.8h.1M10.6 12.8h.1'
        'M13.8 12.8h.1M17 12.8h.1M8.4 15.8h7.2"/>'
    ),
    "plug": (
        '<path d="M9 3.4v4.2M15 3.4v4.2"/>'
        '<path d="M6.6 7.6h10.8v3.2a5.4 5.4 0 0 1-10.8 0V7.6Z"/>'
        '<path d="M12 16.2v4.4"/>'
    ),
    "bolt": '<path d="M13.4 2.6 4.8 13.8h6.2l-.8 7.6 8.6-11.2h-6.2l.8-7.6Z"/>',
    "sparkle": (
        '<path d="M12 3.2l1.8 4.6 4.6 1.8-4.6 1.8L12 16l-1.8-4.6L5.6 9.6l4.6-1.8L12 3.2Z"/>'
        '<path d="M18.4 15.4l.8 2 2 .8-2 .8-.8 2-.8-2-2-.8 2-.8.8-2Z"/>'
    ),
    "eye": (
        '<path d="M2.6 12S6 6 12 6s9.4 6 9.4 6-3.4 6-9.4 6S2.6 12 2.6 12Z"/>'
        '<circle cx="12" cy="12" r="2.6"/>'
    ),
    "eye_off": (
        '<path d="M4.2 7.4C2.9 9 2.6 12 2.6 12s3.4 6 9.4 6c1.6 0 3-.5 4.2-1.2"/>'
        '<path d="M9.6 5.4A9.5 9.5 0 0 1 12 5.1c6 0 9.4 6.9 9.4 6.9a17 17 0 0 1-2.3 3.3"/>'
        '<path d="M3.4 3.4l17.2 17.2"/>'
    ),
    "volume": (
        '<path d="M4 9.4h3.6L12 5.6v12.8L7.6 14.6H4Z"/>'
        '<path d="M15.4 9.2a4 4 0 0 1 0 5.6M18 6.6a7.6 7.6 0 0 1 0 10.8"/>'
    ),
    "arrow_right": '<path d="M4.6 12h14.8M13.8 6.4 19.4 12l-5.6 5.6"/>',
    "user": '<circle cx="12" cy="8.2" r="3.6"/><path d="M4.8 20.2a7.2 7.2 0 0 1 14.4 0"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v5.4M12 7.8h.1"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
}


@lru_cache(maxsize=256)
def glyph_svg(name: str, color: str = "#FFFFFF", stroke: float = 1.7) -> str:
    """Standalone SVG markup for a UI glyph, stroked in ``color``."""
    body = GLYPHS.get(name)
    if body is None:
        body = GLYPHS["info"]
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="{stroke}" stroke-linecap="round" '
        f'stroke-linejoin="round">{body}</svg>'
    )


# --------------------------------------------------------------------------
# Rendering helpers
# --------------------------------------------------------------------------
def render_svg(markup: str, size: int, pixel_ratio: float = 2.0) -> QPixmap:
    """Render SVG markup into a high-DPI QPixmap with smooth scaling."""
    size = max(8, int(size))
    ratio = max(1.0, float(pixel_ratio))
    pixmap = QPixmap(int(size * ratio), int(size * ratio))
    pixmap.fill(Qt.GlobalColor.transparent)
    renderer = QSvgRenderer(QByteArray(markup.encode("utf-8")))
    if not renderer.isValid():
        return pixmap
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    renderer.render(painter, QRectF(0, 0, pixmap.width(), pixmap.height()))
    painter.end()
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


def pixmap_logical_size(pixmap: QPixmap) -> QSizeF:
    """Size in device independent pixels (HiDPI pixmaps have a ratio)."""
    size = pixmap.deviceIndependentSize()
    return QSizeF(size.width(), size.height())


def draw_pixmap(painter: QPainter, pixmap: QPixmap, rect: QRectF) -> None:
    """Draw ``pixmap`` inside ``rect`` regardless of its device pixel ratio."""
    if pixmap.isNull():
        return
    painter.drawPixmap(rect, pixmap, QRectF(pixmap.rect()))


def draw_pixmap_centered(painter: QPainter, pixmap: QPixmap, x: float, y: float) -> None:
    """Center ``pixmap`` on ``(x, y)`` using logical pixels."""
    size = pixmap_logical_size(pixmap)
    draw_pixmap(
        painter,
        pixmap,
        QRectF(x - size.width() / 2.0, y - size.height() / 2.0, size.width(), size.height()),
    )


@lru_cache(maxsize=128)
def _brand_pixmap_cached(name: str, color: Optional[str], size: int, ratio: float) -> QPixmap:
    return render_svg(brand_svg(name, color, size), size, ratio)


def brand_pixmap(name: str, size: int = 24, color: Optional[str] = None,
                 pixel_ratio: float = 2.0) -> QPixmap:
    """Pixmap of a company logo, cached per size/tint."""
    return _brand_pixmap_cached(name, color, int(size), float(pixel_ratio))


@lru_cache(maxsize=256)
def glyph_pixmap(name: str, size: int = 20, color: str = "#FFFFFF",
                 pixel_ratio: float = 2.0) -> QPixmap:
    """Pixmap of a stroke glyph, cached per size/tint."""
    return render_svg(glyph_svg(name, color), int(size), float(pixel_ratio))


def brand_icon(name: str, size: int = 24, color: Optional[str] = None) -> QIcon:
    icon = QIcon()
    icon.addPixmap(brand_pixmap(name, size, color, 1.0))
    icon.addPixmap(brand_pixmap(name, size, color, 2.0))
    return icon


def glyph_icon(name: str, size: int = 20, color: str = "#FFFFFF") -> QIcon:
    icon = QIcon()
    icon.addPixmap(glyph_pixmap(name, size, color, 1.0))
    icon.addPixmap(glyph_pixmap(name, size, color, 2.0))
    return icon
