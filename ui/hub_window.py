"""Gubby Dive — Central de Configuração.

The launch window: a dark glass hub with the user's logo on top, a click to
swap it, and two tabs (Brain & Vision, Voice Studio) built from clickable cards
with each company's vector logo. Everything is saved to settings.json as soon
as it changes, so the app can be closed at any moment without losing a key.
"""

from __future__ import annotations

import os
from typing import Dict, List, Optional

from PySide6.QtCore import QSize, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from config.settings_manager import SettingsManager
from core.async_bus import AsyncBus
from core.catalog import (
    BRAIN_PROVIDERS,
    EDGE_VOICES,
    OPENAI_TTS_VOICES,
    STT_PROVIDERS,
    TTS_PROVIDERS,
    TtsOption,
    default_model,
    stt_models,
    tts_display,
)
from core.llm_router import LLMRouter
from core.voice_router import VoicePlayer, VoiceRouter
from ui import theme
from ui.asset_loader import (
    DEFAULT_LOGO_PATH,
    SUPPORTED_LOGO_FILTER,
    LogoFooter,
    app_icon,
    logo_exists,
    save_logo,
)
from ui.logos import brand_pixmap, glyph_pixmap
from ui.widgets import Card, Field, StatusPill, ToggleSwitch


# --------------------------------------------------------------------------
# Provider card
# --------------------------------------------------------------------------
def _alive(widget) -> bool:
    """True when a Qt widget reference is still backed by a C++ object."""
    if widget is None:
        return False
    try:
        widget.objectName()
    except RuntimeError:
        return False
    return True


def _clear_layout(layout) -> None:
    """Remove every widget and nested layout so panels can be rebuilt safely."""
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()
            continue
        child = item.layout()
        if child is not None:
            _clear_layout(child)
            child.deleteLater()


class ProviderCard(Card):
    """Clickable logo card used by both tabs."""

    def __init__(
        self,
        key: str,
        name: str,
        tagline: str,
        brand: str,
        parent: Optional[QWidget] = None,
        compact: bool = False,
    ) -> None:
        super().__init__(parent)
        self.key = key
        self.setFixedHeight(74 if compact else 86)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 12, 12, 12)
        layout.setSpacing(12)

        logo = QLabel(self)
        size = 26 if compact else 30
        logo.setPixmap(brand_pixmap(brand, size))
        logo.setFixedSize(QSize(size, size))
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(logo, 0, Qt.AlignmentFlag.AlignTop)

        text_box = QVBoxLayout()
        text_box.setContentsMargins(0, 0, 0, 0)
        text_box.setSpacing(2)
        title = QLabel(name, self)
        title.setObjectName("CardTitle")
        title.setFont(theme.app_font(13 if compact else 14, QFont.Weight.DemiBold))
        subtitle = QLabel(tagline, self)
        subtitle.setObjectName("CardSubtitle")
        subtitle.setFont(theme.app_font(11))
        subtitle.setWordWrap(True)
        text_box.addWidget(title)
        text_box.addWidget(subtitle)
        layout.addLayout(text_box, 1)

        self._check = QLabel(self)
        self._check.setFixedSize(QSize(18, 18))
        self._check.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._check, 0, Qt.AlignmentFlag.AlignTop)
        self.set_selected(False)

    def set_selected(self, selected: bool) -> None:
        super().set_selected(selected)
        if selected:
            self._check.setPixmap(glyph_pixmap("check", 14, theme.SKY))
            self._check.setStyleSheet(
                "background: rgba(30, 136, 229, 0.18); border-radius: 9px;"
            )
        else:
            self._check.clear()
            self._check.setStyleSheet("")


# --------------------------------------------------------------------------
# Hub window
# --------------------------------------------------------------------------
class HubWindow(QMainWindow):
    """Model & voice configuration hub."""

    start_requested = Signal()
    logo_changed = Signal(str)
    settings_saved = Signal()

    def __init__(
        self,
        settings: SettingsManager,
        bus: Optional[AsyncBus] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.bus = bus or AsyncBus(self)
        self.llm = LLMRouter(settings)
        self.voice = VoiceRouter(settings)
        self.test_player = VoicePlayer(self)

        self._brain_cards: Dict[str, ProviderCard] = {}
        self._stt_cards: Dict[str, ProviderCard] = {}
        self._tts_cards: Dict[str, ProviderCard] = {}
        self._brain_widgets: Dict[str, QWidget] = {}
        self._voice_status = ""
        self._ollama_models: List[str] = list(settings.get("brain.ollama_models", []) or [])

        self.setWindowTitle("Gubby Dive — Central de Configuração")
        self.setWindowIcon(app_icon(128))
        self.setMinimumSize(QSize(1020, 720))
        self.resize(1120, 840)
        self.setStyleSheet(theme.HUB_STYLESHEET)

        root = QWidget(self)
        root.setObjectName("HubRoot")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(30, 22, 30, 18)
        outer.setSpacing(16)

        outer.addWidget(self._build_header())
        self.tabs = QTabWidget(self)
        self.tabs.setDocumentMode(True)
        self.tabs.setTabPosition(QTabWidget.TabPosition.North)
        self.tabs.tabBar().setDrawBase(False)
        self.tabs.addTab(self._wrap_scroll(self._build_brain_tab()), "Cérebro & Visão")
        self.tabs.addTab(self._wrap_scroll(self._build_voice_tab()), "Estúdio de Voz")
        outer.addWidget(self.tabs, 1)
        outer.addWidget(self._build_footer())

        self._refresh_all()

    # ------------------------------------------------------------------ ui
    def _wrap_scroll(self, widget: QWidget) -> QScrollArea:
        area = QScrollArea(self)
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setWidget(widget)
        return area

    def _build_header(self) -> QWidget:
        header = QWidget(self)
        header.setObjectName("Header")
        layout = QHBoxLayout(header)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(18)

        self.logo_widget = LogoFooter(header, size=86, source=self.settings.resolve_logo_path())
        self.logo_widget.clicked.connect(self._choose_logo)
        layout.addWidget(self.logo_widget, 0, Qt.AlignmentFlag.AlignVCenter)

        titles = QVBoxLayout()
        titles.setContentsMargins(0, 0, 0, 0)
        titles.setSpacing(3)
        title = QLabel("Gubby Dive", header)
        title.setObjectName("BrandTitle")
        subtitle = QLabel("Central de Configuração · escolha o cérebro e a voz do seu copiloto", header)
        subtitle.setObjectName("BrandSubtitle")
        self.logo_hint = QLabel(
            "Clique na logo para trocar (assets/gubby_logo.png)", header
        )
        self.logo_hint.setObjectName("SectionHint")
        self.logo_hint.setFont(theme.app_font(11))
        titles.addWidget(title)
        titles.addWidget(subtitle)
        titles.addWidget(self.logo_hint)
        layout.addLayout(titles, 1)

        self.header_status = StatusPill(header)
        layout.addWidget(self.header_status, 0, Qt.AlignmentFlag.AlignTop)
        return header

    # ------------------------------------------------------------ brain tab
    def _build_brain_tab(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(2, 12, 8, 18)
        layout.setSpacing(12)

        layout.addWidget(self._section_title(
            "Cérebro & Visão",
            "Quem enxerga a tela e decide o próximo passo. Modelos Google, OpenAI, "
            "Anthropic, Groq e OpenRouter funcionam com sua própria key; Ollama roda offline.",
        ))

        grid = QGridLayout()
        grid.setSpacing(10)
        for index, provider in enumerate(BRAIN_PROVIDERS):
            card = ProviderCard(provider.key, provider.name, provider.tagline, provider.brand, page)
            card.clicked.connect(lambda key=provider.key: self._select_brain(key))
            grid.addWidget(card, index // 4, index % 4)
            self._brain_cards[provider.key] = card
        layout.addLayout(grid)

        self.brain_panel = QFrame(page)
        self.brain_panel.setObjectName("Panel")
        self.brain_panel_layout = QVBoxLayout(self.brain_panel)
        self.brain_panel_layout.setContentsMargins(16, 14, 16, 16)
        self.brain_panel_layout.setSpacing(10)
        layout.addWidget(self.brain_panel)

        layout.addWidget(self._section_title(
            "Como o Gubby enxerga",
            "A visão contínua é ativada na barra flutuante. O Gubby compara frames e só "
            "envia a imagem quando a tela muda de verdade, economizando tokens.",
        ))
        vision_panel = QFrame(page)
        vision_panel.setObjectName("Panel")
        vision_layout = QHBoxLayout(vision_panel)
        vision_layout.setContentsMargins(16, 12, 16, 12)
        vision_layout.setSpacing(14)
        label = QLabel("Enviar a tela junto com cada pergunta", vision_panel)
        label.setObjectName("CardTitle")
        vision_layout.addWidget(label)
        vision_layout.addStretch(1)
        self.vision_toggle = ToggleSwitch(vision_panel, checked=bool(self.settings.get("vision.enabled", True)))
        self.vision_toggle.toggled.connect(self._on_vision_toggled)
        vision_layout.addWidget(self.vision_toggle)
        layout.addWidget(vision_panel)
        layout.addStretch(1)
        return page

    def _rebuild_brain_panel(self) -> None:
        _clear_layout(self.brain_panel_layout)
        # Old widgets are scheduled for deletion: drop every reference first.
        self.brain_key_field = None
        self.brain_model_combo = None
        self.custom_name = None
        self.custom_url = None
        self.custom_key = None
        self.custom_model = None
        self.custom_format = None

        provider_key = str(self.settings.get("brain.provider", "google") or "google")
        provider = next((p for p in BRAIN_PROVIDERS if p.key == provider_key), BRAIN_PROVIDERS[0])
        self._brain_provider = provider

        top = QHBoxLayout()
        top.setSpacing(10)
        heading = QLabel(f"{provider.name}", self.brain_panel)
        heading.setObjectName("SectionTitle")
        heading.setFont(theme.app_font(14, QFont.Weight.DemiBold))
        top.addWidget(heading)
        top.addStretch(1)
        self.brain_key_status = QLabel("", self.brain_panel)
        self.brain_key_status.setObjectName("SectionHint")
        self.brain_key_status.setFont(theme.app_font(11))
        top.addWidget(self.brain_key_status)
        self.brain_panel_layout.addLayout(top)

        if provider.custom:
            self._build_custom_brain_fields()
            return

        row = QHBoxLayout()
        row.setSpacing(12)

        model_box = QVBoxLayout()
        model_box.setSpacing(5)
        model_caption = QLabel("MODELO", self.brain_panel)
        model_caption.setObjectName("ChipLabel")
        model_caption.setFont(theme.app_font(10, QFont.Weight.DemiBold))
        model_box.addWidget(model_caption)
        self.brain_model_combo = QComboBox(self.brain_panel)
        self.brain_model_combo.setMinimumHeight(34)
        self.brain_model_combo.setFont(theme.app_font(12))
        models = self._brain_model_choices(provider.key)
        for model_id, label_text, badge in models:
            self.brain_model_combo.addItem(f"{label_text}{f'  ·  {badge}' if badge else ''}", model_id)
        current = str(self.settings.get("brain.model", "") or "")
        if current:
            index = self.brain_model_combo.findData(current)
            if index >= 0:
                self.brain_model_combo.setCurrentIndex(index)
        self.brain_model_combo.currentIndexChanged.connect(self._on_brain_model_changed)
        model_box.addWidget(self.brain_model_combo)
        row.addLayout(model_box, 3)

        if provider.key == "ollama":
            refresh = QPushButton("Buscar modelos instalados", self.brain_panel)
            refresh.setObjectName("Ghost")
            refresh.setCursor(Qt.CursorShape.PointingHandCursor)
            refresh.clicked.connect(self._refresh_ollama)
            row.addWidget(refresh, 0, Qt.AlignmentFlag.AlignBottom)
        elif provider.needs_key:
            self.brain_key_field = Field(
                f"API key · {provider.name}", "cole sua chave aqui", self.brain_panel, password=True
            )
            self.brain_key_field.set_value(self._stored_key(provider.key))
            self.brain_key_field.edit.editingFinished.connect(
                lambda field=self.brain_key_field: self._on_brain_key_changed(field)
            )
            row.addWidget(self.brain_key_field, 2)

        self.brain_panel_layout.addLayout(row)

        hint_text = provider.key_hint
        if hint_text:
            hint_row = QHBoxLayout()
            hint_row.setSpacing(8)
            hint = QLabel(hint_text, self.brain_panel)
            hint.setObjectName("SectionHint")
            hint.setFont(theme.app_font(11))
            hint_row.addWidget(hint)
            if provider.docs_url:
                open_link = QPushButton("Abrir", self.brain_panel)
                open_link.setObjectName("Ghost")
                open_link.setCursor(Qt.CursorShape.PointingHandCursor)
                open_link.setFixedHeight(26)
                open_link.clicked.connect(
                    lambda _=False, url=provider.docs_url: QDesktopServices.openUrl(QUrl(url))
                )
                hint_row.addWidget(open_link)
            hint_row.addStretch(1)
            self.brain_panel_layout.addLayout(hint_row)

        test_row = QHBoxLayout()
        test_row.setSpacing(10)
        button = QPushButton("Testar conexão", self.brain_panel)
        button.setObjectName("Ghost")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(lambda _=False: self._test_brain_connection(button))
        test_row.addWidget(button)
        self.brain_test_label = QLabel("", self.brain_panel)
        self.brain_test_label.setObjectName("SectionHint")
        self.brain_test_label.setFont(theme.app_font(11))
        self.brain_test_label.setWordWrap(True)
        test_row.addWidget(self.brain_test_label, 1)
        self.brain_panel_layout.addLayout(test_row)

        if provider.key == "ollama" and self._ollama_models:
            self._apply_ollama_models()

    def _build_custom_brain_fields(self) -> None:
        custom = self.settings.custom_brain()
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)

        self.custom_name = Field("Nome do provedor", "Meu provedor", self.brain_panel)
        self.custom_name.set_value(custom.get("name", ""))
        self.custom_name.edit.editingFinished.connect(
            lambda: self._save_custom_field("name", self.custom_name.value())
        )
        grid.addWidget(self.custom_name, 0, 0)

        self.custom_url = Field("Base URL", "https://minha-api.com/v1", self.brain_panel)
        self.custom_url.set_value(custom.get("base_url", ""))
        self.custom_url.edit.editingFinished.connect(
            lambda: self._save_custom_field("base_url", self.custom_url.value())
        )
        grid.addWidget(self.custom_url, 0, 1)

        self.custom_key = Field("API key", "sk-...", self.brain_panel, password=True)
        self.custom_key.set_value(custom.get("api_key", ""))
        self.custom_key.edit.editingFinished.connect(
            lambda: self._save_custom_field("api_key", self.custom_key.value())
        )
        grid.addWidget(self.custom_key, 1, 0)

        self.custom_model = Field("Model ID", "meu-modelo-vision", self.brain_panel)
        self.custom_model.set_value(custom.get("model_id", ""))
        self.custom_model.edit.editingFinished.connect(
            lambda: self._save_custom_field("model_id", self.custom_model.value())
        )
        grid.addWidget(self.custom_model, 1, 1)
        self.brain_panel_layout.addLayout(grid)

        format_row = QHBoxLayout()
        format_row.setSpacing(12)
        format_box = QVBoxLayout()
        format_box.setSpacing(5)
        caption = QLabel("FORMATO DA API", self.brain_panel)
        caption.setObjectName("ChipLabel")
        caption.setFont(theme.app_font(10, QFont.Weight.DemiBold))
        format_box.addWidget(caption)
        self.custom_format = QComboBox(self.brain_panel)
        self.custom_format.setMinimumHeight(34)
        self.custom_format.setFont(theme.app_font(12))
        self._format_values = []
        for value, label_text in BRAIN_PROVIDERS[-1].formats:
            self.custom_format.addItem(label_text, value)
            self._format_values.append(value)
        index = self.custom_format.findData(custom.get("format", "openai_chat"))
        if index >= 0:
            self.custom_format.setCurrentIndex(index)
        self.custom_format.currentIndexChanged.connect(self._on_custom_format_changed)
        format_box.addWidget(self.custom_format)
        format_row.addLayout(format_box, 2)

        test_button = QPushButton("Testar conexão", self.brain_panel)
        test_button.setObjectName("Ghost")
        test_button.setCursor(Qt.CursorShape.PointingHandCursor)
        test_button.clicked.connect(lambda _=False: self._test_brain_connection(test_button))
        format_row.addWidget(test_button, 0, Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight)
        self.brain_panel_layout.addLayout(format_row)

        self.brain_test_label = QLabel(
            "Compatible com OpenAI Chat Completions, OpenAI Responses e Anthropic Messages.",
            self.brain_panel,
        )
        self.brain_test_label.setObjectName("SectionHint")
        self.brain_test_label.setFont(theme.app_font(11))
        self.brain_test_label.setWordWrap(True)
        self.brain_panel_layout.addWidget(self.brain_test_label)

    def _brain_model_choices(self, provider: str):
        if provider == "ollama":
            names = self._ollama_models or [model.id for model in BRAIN_PROVIDERS[5].models]
            return [(name, name, "local") for name in names]
        info = next((p for p in BRAIN_PROVIDERS if p.key == provider), None)
        if info is None:
            return []
        return [(model.id, model.label, model.badge) for model in info.models]

    # ------------------------------------------------------------ voice tab
    def _build_voice_tab(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(2, 12, 8, 18)
        layout.setSpacing(12)

        realtime = QFrame(page)
        realtime.setObjectName("Panel")
        realtime_layout = QHBoxLayout(realtime)
        realtime_layout.setContentsMargins(16, 12, 16, 12)
        realtime_layout.setSpacing(14)
        realtime_text = QVBoxLayout()
        realtime_text.setSpacing(2)
        realtime_title = QLabel("Modo Realtime · conversa mãos livres", realtime)
        realtime_title.setObjectName("CardTitle")
        realtime_title.setFont(theme.app_font(13, QFont.Weight.DemiBold))
        realtime_hint = QLabel(
            "O microfone fica aberto: ao detectar silêncio, o Gubby transcreve, responde e "
            "volta a escutar. Com Gemini 2.0 Flash Live o áudio é trocado em streaming.",
            realtime,
        )
        realtime_hint.setObjectName("SectionHint")
        realtime_hint.setFont(theme.app_font(11))
        realtime_hint.setWordWrap(True)
        realtime_text.addWidget(realtime_title)
        realtime_text.addWidget(realtime_hint)
        realtime_layout.addLayout(realtime_text, 1)
        self.realtime_toggle = ToggleSwitch(realtime, checked=bool(self.settings.get("voice.realtime", False)))
        self.realtime_toggle.toggled.connect(self._on_realtime_toggled)
        realtime_layout.addWidget(self.realtime_toggle)
        layout.addWidget(realtime)

        layout.addWidget(self._section_title(
            "Entrada de voz (STT)",
            "Como o Gubby te ouve. Groq Whisper é gratuito e responde em décimos de segundo.",
        ))
        stt_grid = QGridLayout()
        stt_grid.setSpacing(10)
        for index, option in enumerate(STT_PROVIDERS):
            card = ProviderCard(option.key, option.name, option.tagline, option.brand, page, compact=True)
            card.clicked.connect(lambda key=option.key: self._select_stt(key))
            stt_grid.addWidget(card, 0, index)
            self._stt_cards[option.key] = card
        layout.addLayout(stt_grid)

        self.stt_panel = QFrame(page)
        self.stt_panel.setObjectName("Panel")
        self.stt_panel_layout = QVBoxLayout(self.stt_panel)
        self.stt_panel_layout.setContentsMargins(16, 14, 16, 16)
        self.stt_panel_layout.setSpacing(10)
        layout.addWidget(self.stt_panel)

        layout.addWidget(self._section_title(
            "Saída de voz (TTS)",
            "Como o Gubby fala. Edge TTS é 100% grátis e já vem com vozes do Brasil.",
        ))
        tts_grid = QGridLayout()
        tts_grid.setSpacing(10)
        for index, option in enumerate(TTS_PROVIDERS):
            card = ProviderCard(option.key, option.name, option.tagline, option.brand, page, compact=True)
            card.clicked.connect(lambda key=option.key: self._select_tts(key))
            tts_grid.addWidget(card, 0, index)
            self._tts_cards[option.key] = card
        layout.addLayout(tts_grid)

        self.tts_panel = QFrame(page)
        self.tts_panel.setObjectName("Panel")
        self.tts_panel_layout = QVBoxLayout(self.tts_panel)
        self.tts_panel_layout.setContentsMargins(16, 14, 16, 16)
        self.tts_panel_layout.setSpacing(10)
        layout.addWidget(self.tts_panel)
        layout.addStretch(1)
        return page

    def _rebuild_stt_panel(self) -> None:
        _clear_layout(self.stt_panel_layout)
        self.stt_key_field = None
        self.stt_model_combo = None
        self.stt_lang_combo = None
        self.custom_stt_url = None
        self.custom_stt_key = None

        provider_key = str(self.settings.get("voice.stt_provider", "groq") or "groq")
        option = next((p for p in STT_PROVIDERS if p.key == provider_key), STT_PROVIDERS[0])

        heading = QLabel(f"Entrada · {option.name}", self.stt_panel)
        heading.setObjectName("SectionTitle")
        heading.setFont(theme.app_font(14, QFont.Weight.DemiBold))
        self.stt_panel_layout.addWidget(heading)

        row = QHBoxLayout()
        row.setSpacing(12)

        model_col = QVBoxLayout()
        model_col.setSpacing(5)
        caption = QLabel("MODELO", self.stt_panel)
        caption.setObjectName("ChipLabel")
        caption.setFont(theme.app_font(10, QFont.Weight.DemiBold))
        model_col.addWidget(caption)
        self.stt_model_combo = QComboBox(self.stt_panel)
        self.stt_model_combo.setMinimumHeight(34)
        self.stt_model_combo.setFont(theme.app_font(12))
        for model in stt_models(provider_key):
            self.stt_model_combo.addItem(
                f"{model.label}{f'  ·  {model.badge}' if model.badge else ''}", model.id
            )
        current = str(self.settings.get("voice.stt_model", "") or "")
        index = self.stt_model_combo.findData(current)
        if index >= 0:
            self.stt_model_combo.setCurrentIndex(index)
        self.stt_model_combo.currentIndexChanged.connect(self._on_stt_model_changed)
        model_col.addWidget(self.stt_model_combo)
        row.addLayout(model_col, 2)

        lang_col = QVBoxLayout()
        lang_col.setSpacing(5)
        lang_caption = QLabel("IDIOMA", self.stt_panel)
        lang_caption.setObjectName("ChipLabel")
        lang_caption.setFont(theme.app_font(10, QFont.Weight.DemiBold))
        lang_col.addWidget(lang_caption)
        self.stt_lang_combo = QComboBox(self.stt_panel)
        self.stt_lang_combo.setMinimumHeight(34)
        self.stt_lang_combo.setFont(theme.app_font(12))
        for value, label_text in (("pt", "Português"), ("en", "English"), ("es", "Español"), ("", "Automático")):
            self.stt_lang_combo.addItem(label_text, value)
        lang_index = self.stt_lang_combo.findData(str(self.settings.get("voice.stt_language", "pt") or ""))
        if lang_index >= 0:
            self.stt_lang_combo.setCurrentIndex(lang_index)
        self.stt_lang_combo.currentIndexChanged.connect(
            lambda _: self.settings.set("voice.stt_language", self.stt_lang_combo.currentData())
        )
        lang_col.addWidget(self.stt_lang_combo)
        row.addLayout(lang_col, 1)

        if option.needs_key:
            self.stt_key_field = Field(
                f"API key · {option.name}", "cole sua chave aqui", self.stt_panel, password=True
            )
            self.stt_key_field.set_value(self._stored_key(option.key))
            self.stt_key_field.edit.editingFinished.connect(
                lambda key=option.key, field=self.stt_key_field: self._save_key(key, field.value())
            )
            row.addWidget(self.stt_key_field, 2)

        self.stt_panel_layout.addLayout(row)

        if option.custom:
            custom = self.settings.get("voice.custom_stt", {}) or {}
            custom_grid = QGridLayout()
            custom_grid.setHorizontalSpacing(12)
            custom_grid.setVerticalSpacing(10)
            self.custom_stt_url = Field("Base URL do STT", "https://minha-api.com/v1", self.stt_panel)
            self.custom_stt_url.set_value(custom.get("base_url", ""))
            self.custom_stt_url.edit.editingFinished.connect(
                lambda: self._save_custom_voice("custom_stt", "base_url", self.custom_stt_url.value())
            )
            custom_grid.addWidget(self.custom_stt_url, 0, 0)
            self.custom_stt_key = Field("API key", "opcional", self.stt_panel, password=True)
            self.custom_stt_key.set_value(custom.get("api_key", ""))
            self.custom_stt_key.edit.editingFinished.connect(
                lambda: self._save_custom_voice("custom_stt", "api_key", self.custom_stt_key.value())
            )
            custom_grid.addWidget(self.custom_stt_key, 0, 1)
            self.stt_panel_layout.addLayout(custom_grid)
        elif option.key == "local":
            hint = QLabel(
                "Transcrição local com faster-whisper (pip install faster-whisper). "
                "Nenhum áudio sai da sua máquina.",
                self.stt_panel,
            )
            hint.setObjectName("SectionHint")
            hint.setFont(theme.app_font(11))
            hint.setWordWrap(True)
            self.stt_panel_layout.addWidget(hint)

    def _rebuild_tts_panel(self) -> None:
        _clear_layout(self.tts_panel_layout)
        self.tts_key_field = None
        self.tts_voice_combo = None
        self.tts_model_combo = None
        self.tts_speed_combo = None
        self.custom_tts_url = None
        self.custom_tts_key = None
        self.custom_tts_model = None
        self.custom_tts_voice = None

        provider_key = str(self.settings.get("voice.tts_provider", "edge") or "edge")
        option: TtsOption = next((p for p in TTS_PROVIDERS if p.key == provider_key), TTS_PROVIDERS[0])

        heading = QLabel(f"Saída · {option.name}", self.tts_panel)
        heading.setObjectName("SectionTitle")
        heading.setFont(theme.app_font(14, QFont.Weight.DemiBold))
        self.tts_panel_layout.addWidget(heading)

        row = QHBoxLayout()
        row.setSpacing(12)

        voice_col = QVBoxLayout()
        voice_col.setSpacing(5)
        caption = QLabel("VOZ", self.tts_panel)
        caption.setObjectName("ChipLabel")
        caption.setFont(theme.app_font(10, QFont.Weight.DemiBold))
        voice_col.addWidget(caption)
        self.tts_voice_combo = QComboBox(self.tts_panel)
        self.tts_voice_combo.setMinimumHeight(34)
        self.tts_voice_combo.setFont(theme.app_font(12))
        voices = option.voices or EDGE_VOICES
        if option.key == "openai":
            voices = OPENAI_TTS_VOICES
        for value, label_text in voices:
            self.tts_voice_combo.addItem(label_text, value)
        current_voice = str(self.settings.get("voice.tts_voice", "") or "")
        index = self.tts_voice_combo.findData(current_voice)
        if index >= 0:
            self.tts_voice_combo.setCurrentIndex(index)
        self.tts_voice_combo.currentIndexChanged.connect(self._on_tts_voice_changed)
        voice_col.addWidget(self.tts_voice_combo)
        row.addLayout(voice_col, 2)

        if option.key != "custom":
            model_col = QVBoxLayout()
            model_col.setSpacing(5)
            model_caption = QLabel("MODELO", self.tts_panel)
            model_caption.setObjectName("ChipLabel")
            model_caption.setFont(theme.app_font(10, QFont.Weight.DemiBold))
            model_col.addWidget(model_caption)
            self.tts_model_combo = QComboBox(self.tts_panel)
            self.tts_model_combo.setMinimumHeight(34)
            self.tts_model_combo.setFont(theme.app_font(12))
            for model in option.models:
                self.tts_model_combo.addItem(model.label, model.id)
            model_index = self.tts_model_combo.findData(str(self.settings.get("voice.tts_model", "") or ""))
            if model_index >= 0:
                self.tts_model_combo.setCurrentIndex(model_index)
            self.tts_model_combo.currentIndexChanged.connect(
                lambda _: self.settings.set("voice.tts_model", self.tts_model_combo.currentData())
            )
            model_col.addWidget(self.tts_model_combo)
            row.addLayout(model_col, 1)

        speed_col = QVBoxLayout()
        speed_col.setSpacing(5)
        speed_caption = QLabel("VELOCIDADE", self.tts_panel)
        speed_caption.setObjectName("ChipLabel")
        speed_caption.setFont(theme.app_font(10, QFont.Weight.DemiBold))
        speed_col.addWidget(speed_caption)
        self.tts_speed_combo = QComboBox(self.tts_panel)
        self.tts_speed_combo.setMinimumHeight(34)
        self.tts_speed_combo.setFont(theme.app_font(12))
        for value, label_text in (("0.9", "0.9x"), ("1.0", "1.0x"), ("1.15", "1.15x"), ("1.3", "1.3x")):
            self.tts_speed_combo.addItem(label_text, value)
        speed_index = self.tts_speed_combo.findData(str(self.settings.get("voice.tts_speed", 1.0)))
        if speed_index >= 0:
            self.tts_speed_combo.setCurrentIndex(speed_index)
        self.tts_speed_combo.currentIndexChanged.connect(
            lambda _: self.settings.set("voice.tts_speed", float(self.tts_speed_combo.currentData()))
        )
        speed_col.addWidget(self.tts_speed_combo)
        row.addLayout(speed_col, 1)

        if option.needs_key and option.key != "custom":
            self.tts_key_field = Field(
                f"API key · {option.name}", "cole sua chave aqui", self.tts_panel, password=True
            )
            self.tts_key_field.set_value(self._stored_key(option.key))
            self.tts_key_field.edit.editingFinished.connect(
                lambda key=option.key, field=self.tts_key_field: self._save_key(key, field.value())
            )
            row.addWidget(self.tts_key_field, 2)

        self.tts_panel_layout.addLayout(row)

        if option.key == "custom":
            custom = self.settings.get("voice.custom_tts", {}) or {}
            custom_grid = QGridLayout()
            custom_grid.setHorizontalSpacing(12)
            custom_grid.setVerticalSpacing(10)
            self.custom_tts_url = Field("Base URL do TTS", "https://minha-api.com/v1", self.tts_panel)
            self.custom_tts_url.set_value(custom.get("base_url", ""))
            self.custom_tts_url.edit.editingFinished.connect(
                lambda: self._save_custom_voice("custom_tts", "base_url", self.custom_tts_url.value())
            )
            custom_grid.addWidget(self.custom_tts_url, 0, 0)
            self.custom_tts_key = Field("API key", "opcional", self.tts_panel, password=True)
            self.custom_tts_key.set_value(custom.get("api_key", ""))
            self.custom_tts_key.edit.editingFinished.connect(
                lambda: self._save_custom_voice("custom_tts", "api_key", self.custom_tts_key.value())
            )
            custom_grid.addWidget(self.custom_tts_key, 0, 1)
            self.custom_tts_model = Field("Model ID", "tts-1", self.tts_panel)
            self.custom_tts_model.set_value(custom.get("model_id", ""))
            self.custom_tts_model.edit.editingFinished.connect(
                lambda: self._save_custom_voice("custom_tts", "model_id", self.custom_tts_model.value())
            )
            custom_grid.addWidget(self.custom_tts_model, 1, 0)
            self.custom_tts_voice = Field("Voice ID", "alloy", self.tts_panel)
            self.custom_tts_voice.set_value(custom.get("voice", ""))
            self.custom_tts_voice.edit.editingFinished.connect(
                lambda: self._save_custom_voice("custom_tts", "voice", self.custom_tts_voice.value())
            )
            custom_grid.addWidget(self.custom_tts_voice, 1, 1)
            self.tts_panel_layout.addLayout(custom_grid)

        test_row = QHBoxLayout()
        test_row.setSpacing(10)
        self.test_voice_button = QPushButton("Testar Voz do Gubby", self.tts_panel)
        self.test_voice_button.setObjectName("Primary")
        self.test_voice_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.test_voice_button.clicked.connect(lambda _=False: self._test_voice())
        test_row.addWidget(self.test_voice_button)
        self.voice_test_label = QLabel("", self.tts_panel)
        self.voice_test_label.setObjectName("SectionHint")
        self.voice_test_label.setFont(theme.app_font(11))
        self.voice_test_label.setWordWrap(True)
        test_row.addWidget(self.voice_test_label, 1)
        self.tts_panel_layout.addLayout(test_row)

    def _build_footer(self) -> QWidget:
        footer = QWidget(self)
        layout = QHBoxLayout(footer)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(12)

        self.footer_hint = QLabel(
            "Tudo é salvo em settings.json. Suas chaves ficam só no seu computador.",
            footer,
        )
        self.footer_hint.setObjectName("SectionHint")
        self.footer_hint.setFont(theme.app_font(11))
        layout.addWidget(self.footer_hint, 1)

        reset = QPushButton("Restaurar padrões", footer)
        reset.setObjectName("Ghost")
        reset.setCursor(Qt.CursorShape.PointingHandCursor)
        reset.clicked.connect(self._reset_defaults)
        layout.addWidget(reset)

        self.start_button = QPushButton("Iniciar Gubby", footer)
        self.start_button.setObjectName("Primary")
        self.start_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_button.setMinimumWidth(170)
        self.start_button.clicked.connect(self._on_start)
        layout.addWidget(self.start_button)
        return footer

    def _section_title(self, title: str, hint: str) -> QWidget:
        wrapper = QWidget(self)
        layout = QVBoxLayout(wrapper)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        heading = QLabel(title, wrapper)
        heading.setObjectName("SectionTitle")
        description = QLabel(hint, wrapper)
        description.setObjectName("SectionHint")
        description.setFont(theme.app_font(11))
        description.setWordWrap(True)
        layout.addWidget(heading)
        layout.addWidget(description)
        return wrapper

    # -------------------------------------------------------------- helpers
    def _stored_key(self, provider: str) -> str:
        return (
            str(self.settings.get(f"brain.keys.{provider}", "") or "")
            or str(self.settings.get(f"voice.keys.{provider}", "") or "")
        )

    def _save_key(self, provider: str, value: str) -> None:
        value = (value or "").strip()
        if not value:
            return
        self.settings.set(f"brain.keys.{provider}", value)
        self.settings.set(f"voice.keys.{provider}", value)
        self._refresh_status()

    def _save_custom_field(self, field: str, value: str) -> None:
        custom = dict(self.settings.custom_brain())
        custom[field] = (value or "").strip()
        self.settings.set("brain.custom", custom)
        self._refresh_status()

    def _save_custom_voice(self, group: str, field: str, value: str) -> None:
        data = dict(self.settings.get(f"voice.{group}", {}) or {})
        data[field] = (value or "").strip()
        self.settings.set(f"voice.{group}", data)

    # ------------------------------------------------------------- actions
    def _choose_logo(self) -> None:
        start_dir = os.path.dirname(self.settings.resolve_logo_path()) or os.path.dirname(DEFAULT_LOGO_PATH)
        path, _selected = QFileDialog.getOpenFileName(
            self, "Escolha a logo do Gubby", start_dir, SUPPORTED_LOGO_FILTER
        )
        if not path:
            return
        try:
            target = save_logo(path, DEFAULT_LOGO_PATH)
        except Exception as exc:  # noqa: BLE001 - report any file problem to the user
            self.footer_hint.setText(f"Não foi possível usar essa imagem: {exc}")
            return
        stored = self.settings.set_logo_path(target)
        self.logo_widget.set_source(stored)
        self.logo_hint.setText("Logo atualizada! Clique de novo para trocar quando quiser.")
        self.logo_changed.emit(stored)
        self._refresh_status()

    def _select_brain(self, provider: str) -> None:
        self.settings.set("brain.provider", provider)
        current_model = str(self.settings.get("brain.model", "") or "")
        info = next((p for p in BRAIN_PROVIDERS if p.key == provider), None)
        if info and not info.custom and not info.local:
            valid = [model.id for model in info.models]
            if current_model not in valid:
                self.settings.set("brain.model", default_model(provider))
        self._refresh_all()

    def _select_stt(self, provider: str) -> None:
        self.settings.set("voice.stt_provider", provider)
        info = next((p for p in STT_PROVIDERS if p.key == provider), None)
        if info and info.models:
            current = str(self.settings.get("voice.stt_model", "") or "")
            if current not in [model.id for model in info.models]:
                self.settings.set("voice.stt_model", info.models[0].id)
        self._refresh_all()

    def _select_tts(self, provider: str) -> None:
        self.settings.set("voice.tts_provider", provider)
        info = next((p for p in TTS_PROVIDERS if p.key == provider), None)
        if info:
            current = str(self.settings.get("voice.tts_voice", "") or "")
            voice_ids = [value for value, _ in info.voices]
            if voice_ids and current not in voice_ids:
                self.settings.set("voice.tts_voice", voice_ids[0])
            if info.models:
                current_model = str(self.settings.get("voice.tts_model", "") or "")
                if current_model not in [model.id for model in info.models]:
                    self.settings.set("voice.tts_model", info.models[0].id)
        self._refresh_all()

    def _on_brain_model_changed(self, _index: int) -> None:
        if not _alive(getattr(self, "brain_model_combo", None)):
            return
        model = self.brain_model_combo.currentData()
        if model:
            self.settings.set("brain.model", model)
            self._refresh_status()

    def _on_brain_key_changed(self, field=None) -> None:
        provider = getattr(self, "_brain_provider", None)
        field = field if field is not None else getattr(self, "brain_key_field", None)
        if provider is None or not _alive(field):
            return
        try:
            self._save_key(provider.key, field.value())
        except RuntimeError:  # widget rebuilt while the signal was queued
            return

    def _on_stt_model_changed(self, _index: int) -> None:
        if not _alive(getattr(self, "stt_model_combo", None)):
            return
        model = self.stt_model_combo.currentData()
        if model:
            self.settings.set("voice.stt_model", model)

    def _on_tts_voice_changed(self, _index: int) -> None:
        if not _alive(getattr(self, "tts_voice_combo", None)):
            return
        voice = self.tts_voice_combo.currentData()
        if voice:
            self.settings.set("voice.tts_voice", voice)
            self._refresh_status()

    def _on_custom_format_changed(self, _index: int) -> None:
        self._save_custom_field("format", self.custom_format.currentData())

    def _on_vision_toggled(self, checked: bool) -> None:
        self.settings.set("vision.enabled", bool(checked))

    def _on_realtime_toggled(self, checked: bool) -> None:
        self.settings.set("voice.realtime", bool(checked))

    def _refresh_ollama(self) -> None:
        self.brain_test_label.setText("Buscando modelos instalados no Ollama...")
        self.bus.submit(
            self.llm.list_ollama_models(),
            on_done=self._on_ollama_models,
            on_error=self._on_ollama_error,
        )

    def _on_ollama_models(self, models: List[str]) -> None:
        self._ollama_models = list(models or [])
        self.settings.set("brain.ollama_models", self._ollama_models)
        if not self._ollama_models:
            self.brain_test_label.setText(
                "Nenhum modelo encontrado. Rode por exemplo: ollama pull llama3.2-vision"
            )
            return
        self.brain_test_label.setText(f"{len(self._ollama_models)} modelo(s) encontrados no Ollama.")
        self._apply_ollama_models()

    def _on_ollama_error(self, message: str) -> None:
        if hasattr(self, "brain_test_label"):
            self.brain_test_label.setText(f"Ollama indisponível: {message}")

    def _apply_ollama_models(self) -> None:
        combo = getattr(self, "brain_model_combo", None)
        if combo is None:
            return
        current = str(self.settings.get("brain.model", "") or "")
        combo.blockSignals(True)
        combo.clear()
        for name in self._ollama_models:
            combo.addItem(name, name)
        index = combo.findData(current)
        combo.setCurrentIndex(index if index >= 0 else 0)
        combo.blockSignals(False)
        if combo.count():
            self.settings.set("brain.model", combo.currentData())

    def _test_brain_connection(self, button: QPushButton) -> None:
        provider = str(self.settings.get("brain.provider", "google"))
        custom = None
        if provider == "custom":
            custom = dict(self.settings.custom_brain())
            if hasattr(self, "custom_url"):
                custom.update(
                    {
                        "name": self.custom_name.value(),
                        "base_url": self.custom_url.value(),
                        "api_key": self.custom_key.value(),
                        "model_id": self.custom_model.value(),
                        "format": self.custom_format.currentData(),
                    }
                )
            if not custom.get("base_url") or not custom.get("model_id"):
                self.brain_test_label.setText("Preencha Base URL e Model ID antes de testar.")
                return
            model = custom.get("model_id", "")
        else:
            model = str(self.settings.get("brain.model", "") or default_model(provider))

        self._set_brain_testing(button, True, "Testando conexão...")
        self.bus.submit(
            self.llm.test_connection(provider=provider, model=model, custom=custom),
            on_done=lambda result: self._on_brain_test_done(button, result),
            on_error=lambda message: self._on_brain_test_error(button, message),
        )

    def _set_brain_testing(self, button: QPushButton, testing: bool, message: str = "") -> None:
        button.setEnabled(not testing)
        if not hasattr(self, "brain_test_label"):
            return
        self.brain_test_label.setText(message)
        color = theme.TEXT_MUTED if testing else theme.TEXT
        self.brain_test_label.setStyleSheet(f"color: {color};")

    def _on_brain_test_done(self, button: QPushButton, result: Dict[str, object]) -> None:
        self._set_brain_testing(button, False)
        ok = bool(result.get("ok"))
        message = str(result.get("message", ""))
        color = theme.GREEN if ok else theme.RED
        self.brain_test_label.setStyleSheet(f"color: {color};")
        self.brain_test_label.setText(("✓ " if ok else "✕ ") + message)

    def _on_brain_test_error(self, button: QPushButton, message: str) -> None:
        self._set_brain_testing(button, False)
        self.brain_test_label.setStyleSheet(f"color: {theme.RED};")
        self.brain_test_label.setText(f"✕ {message}")

    def _test_voice(self) -> None:
        button = getattr(self, "test_voice_button", None)
        if button is not None:
            button.setEnabled(False)
        self.voice_test_label.setStyleSheet(f"color: {theme.TEXT_MUTED};")
        self.voice_test_label.setText("Sintetizando a voz do Gubby...")
        self.bus.submit(
            self.voice.test_voice(),
            on_done=self._on_voice_tested,
            on_error=self._on_voice_error,
        )

    def _on_voice_tested(self, result) -> None:
        if getattr(self, "test_voice_button", None) is not None:
            self.test_voice_button.setEnabled(True)
        self.voice_test_label.setStyleSheet(f"color: {theme.GREEN};")
        self.voice_test_label.setText(
            f"✓ {tts_display(result.engine)} gerou o áudio em {result.latency_ms} ms"
        )
        self.test_player.play(result.path)

    def _on_voice_error(self, message: str) -> None:
        if getattr(self, "test_voice_button", None) is not None:
            self.test_voice_button.setEnabled(True)
        self.voice_test_label.setStyleSheet(f"color: {theme.RED};")
        self.voice_test_label.setText(f"✕ {message}")

    def _reset_defaults(self) -> None:
        self.settings.set("brain.provider", "google")
        self.settings.set("brain.model", default_model("google"))
        self.settings.set("voice.stt_provider", "groq")
        self.settings.set("voice.stt_model", "whisper-large-v3-turbo")
        self.settings.set("voice.tts_provider", "edge")
        self.settings.set("voice.tts_voice", "pt-BR-AntonioNeural")
        self.settings.set("voice.tts_speed", 1.0)
        self.settings.set("vision.enabled", True)
        self.settings.set("voice.realtime", False)
        self.footer_hint.setText("Padrões restaurados (suas chaves foram mantidas).")
        self._refresh_all()

    def _on_start(self) -> None:
        self.settings.save()
        self.settings.mark_started()
        if not self._settings_ready():
            return
        self.settings_saved.emit()
        self.start_requested.emit()
        self.hide()

    def _settings_ready(self) -> bool:
        provider = str(self.settings.get("brain.provider", "google"))
        if provider in ("ollama",):
            return True
        if provider == "custom":
            custom = self.settings.custom_brain()
            if not custom.get("base_url") or not custom.get("model_id"):
                self.footer_hint.setText("Preencha a Base URL e o Model ID do provedor personalizado.")
                return False
            return True
        if not self._stored_key(provider):
            self.footer_hint.setText(
                f"Cole a API key de {provider.title()} para o Gubby enxergar e responder."
            )
            return False
        if self.settings.get("voice.tts_provider") == "edge":
            return True
        return True

    # -------------------------------------------------------------- refresh
    def _refresh_all(self) -> None:
        brain_provider = str(self.settings.get("brain.provider", "google") or "google")
        for key, card in self._brain_cards.items():
            card.set_selected(key == brain_provider)
        stt_provider = str(self.settings.get("voice.stt_provider", "groq") or "groq")
        for key, card in self._stt_cards.items():
            card.set_selected(key == stt_provider)
        tts_provider = str(self.settings.get("voice.tts_provider", "edge") or "edge")
        for key, card in self._tts_cards.items():
            card.set_selected(key == tts_provider)

        self._rebuild_brain_panel()
        self._rebuild_stt_panel()
        self._rebuild_tts_panel()
        self._refresh_status()
        self._update_logo_hint()

    def _refresh_status(self) -> None:
        provider = str(self.settings.get("brain.provider", "google"))
        model = str(self.settings.get("brain.model", "") or default_model(provider))
        if provider == "custom":
            model = str(self.settings.custom_brain().get("model_id") or "personalizado")
        self.header_status.set_status(f"{model}", theme.SKY)
        self.setWindowTitle(f"Gubby Dive — {provider.title()} · {model}")

        if hasattr(self, "brain_key_status") and self._brain_provider.key not in ("ollama", "custom"):
            has_key = bool(self._stored_key(self._brain_provider.key))
            self.brain_key_status.setText(
                "chave configurada" if has_key else "chave pendente"
            )
            self.brain_key_status.setStyleSheet(
                f"color: {theme.GREEN if has_key else theme.ORANGE};"
            )
        elif hasattr(self, "brain_key_status"):
            self.brain_key_status.setText("")

    def _update_logo_hint(self) -> None:
        if logo_exists(self.settings.resolve_logo_path()):
            self.logo_hint.setText("Clique na logo para trocar (assets/gubby_logo.png)")
        else:
            self.logo_hint.setText("Logo padrão em uso — clique para escolher sua imagem")

    # -------------------------------------------------------------- window
    def show_hub(self, tab: Optional[int] = None) -> None:
        self._refresh_all()
        if tab is not None and 0 <= tab < self.tabs.count():
            self.tabs.setCurrentIndex(tab)
        self.show()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event) -> None:  # noqa: N802
        self.settings.save()
        super().closeEvent(event)

    def shutdown(self) -> None:
        self.test_player.stop()
        self.bus.shutdown()


class HubLauncher:
    """Convenience factory used by ``main.py``."""

    @staticmethod
    def create(settings: SettingsManager, bus: Optional[AsyncBus] = None) -> HubWindow:
        return HubWindow(settings, bus)
