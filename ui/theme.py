"""Design tokens for Gubby Dive.

A single source of truth for the Skydive-inspired visual language: sky blue,
orange, dark slate, glass surfaces and the pill geometry used by the floating
bar. All UI modules import from here so the look can be tuned in one place.
"""

from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QFontDatabase

# --------------------------------------------------------------------- colors
SKY = "#1E88E5"
SKY_LIGHT = "#4FA8F5"
SKY_DEEP = "#0D6FC0"
ORANGE = "#FF6D00"
ORANGE_LIGHT = "#FF8F3F"
RED = "#EF4444"
GREEN = "#22C55E"
SLATE = "#0F172A"
SURFACE = "#141E33"
SURFACE_HIGH = "#1B2942"
SURFACE_LOW = "#0B1220"
TEXT = "#E8EEF9"
TEXT_MUTED = "#93A4BF"
TEXT_DIM = "#64748B"
BORDER = "rgba(255, 255, 255, 0.10)"

GLASS_BG = "rgba(18, 22, 31, 0.88)"
GLASS_BORDER = "rgba(255, 255, 255, 0.14)"
GLASS_SHADOW = "rgba(0, 0, 0, 0.45)"


def qcolor(value: str, alpha: float | None = None) -> QColor:
    """Build a QColor from a hex string, optionally overriding alpha (0..1)."""
    color = QColor(value)
    if alpha is not None:
        color.setAlphaF(max(0.0, min(1.0, alpha)))
    return color


# ---------------------------------------------------------------------- fonts
FONT_STACK = ("Segoe UI", "SF Pro Text", "Inter", "Helvetica Neue", "Ubuntu", "Arial")


def app_font(size: int = 13, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    font = QFont()
    font.setFamilies(list(FONT_STACK))
    font.setPixelSize(size)
    font.setWeight(weight)
    font.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
    return font


def mono_font(size: int = 12) -> QFont:
    font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    font.setPixelSize(size)
    return font


# ------------------------------------------------------------------- geometry
BAR_HEIGHT = 54
BAR_RADIUS = 27.0
AVATAR_SIZE = 38
BUTTON_SIZE = 36
SMALL_BUTTON = 28
DRAWER_RADIUS = 18.0


# ------------------------------------------------------------------------ qss
HUB_STYLESHEET = f"""
QWidget#HubRoot {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #131F38, stop:0.42 {SLATE}, stop:1 #0A101C);
    color: {TEXT};
}}
QWidget#Header {{
    background: transparent;
}}
QLabel#BrandTitle {{
    color: {TEXT};
    font-size: 26px;
    font-weight: 700;
    letter-spacing: -0.4px;
}}
QLabel#BrandSubtitle {{
    color: {TEXT_MUTED};
    font-size: 13px;
}}
QLabel#SectionTitle {{
    color: {TEXT};
    font-size: 15px;
    font-weight: 600;
}}
QLabel#SectionHint {{
    color: {TEXT_DIM};
    font-size: 12px;
}}
QLabel#CardTitle {{
    color: {TEXT};
    font-size: 14px;
    font-weight: 600;
}}
QLabel#CardSubtitle {{
    color: {TEXT_MUTED};
    font-size: 11px;
}}
QLabel#ChipLabel {{
    color: {TEXT_MUTED};
    font-size: 11px;
}}
QLabel#Placeholder {{
    color: {TEXT_DIM};
}}
QLabel#Status {{
    color: {TEXT_MUTED};
    font-size: 12px;
}}
QFrame#Card {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 16px;
}}
QFrame#Card[selected="true"] {{
    background: {SURFACE_HIGH};
    border: 1px solid {SKY};
}}
QFrame#Card:hover {{
    border: 1px solid rgba(30, 136, 229, 0.55);
}}
QFrame#Panel {{
    background: rgba(255, 255, 255, 0.03);
    border: 1px solid {BORDER};
    border-radius: 14px;
}}
QFrame#Divider {{
    background: {BORDER};
    max-height: 1px;
    border: none;
}}
QPushButton#Primary {{
    background: {SKY};
    color: #FFFFFF;
    border: none;
    border-radius: 13px;
    padding: 11px 26px;
    font-size: 14px;
    font-weight: 600;
}}
QPushButton#Primary:hover {{ background: {SKY_LIGHT}; }}
QPushButton#Primary:pressed {{ background: {SKY_DEEP}; }}
QPushButton#Primary:disabled {{ background: #22334D; color: #6B7C96; }}
QPushButton#Ghost {{
    background: rgba(255, 255, 255, 0.05);
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 11px;
    padding: 8px 16px;
    font-size: 12px;
    font-weight: 500;
}}
QPushButton#Ghost:hover {{ background: rgba(255, 255, 255, 0.09); }}
QPushButton#Danger {{
    background: rgba(239, 68, 68, 0.14);
    color: #FCA5A5;
    border: 1px solid rgba(239, 68, 68, 0.35);
    border-radius: 11px;
    padding: 8px 16px;
    font-size: 12px;
}}
QPushButton#Danger:hover {{ background: rgba(239, 68, 68, 0.22); }}
QComboBox, QLineEdit {{
    background: {SURFACE_LOW};
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 10px;
    padding: 8px 10px;
    font-size: 12px;
    selection-background-color: {SKY};
}}
QComboBox:hover, QLineEdit:hover {{ border: 1px solid rgba(255, 255, 255, 0.18); }}
QComboBox:focus, QLineEdit:focus {{ border: 1px solid {SKY}; }}
QComboBox::drop-down {{ border: none; width: 20px; }}
QComboBox QAbstractItemView {{
    background: {SURFACE_HIGH};
    color: {TEXT};
    border: 1px solid {BORDER};
    selection-background-color: {SKY};
    outline: none;
}}
QCheckBox {{ color: {TEXT_MUTED}; font-size: 12px; spacing: 8px; }}
QCheckBox::indicator {{
    width: 16px; height: 16px;
    border-radius: 5px;
    border: 1px solid rgba(255, 255, 255, 0.22);
    background: {SURFACE_LOW};
}}
QCheckBox::indicator:checked {{
    background: {SKY};
    border: 1px solid {SKY};
    image: none;
}}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollArea > QWidget > QScrollBar {{ background: transparent; }}
QScrollBar:vertical {{
    background: transparent; width: 10px; margin: 4px 2px 4px 2px;
}}
QScrollBar::handle:vertical {{
    background: rgba(255, 255, 255, 0.14);
    border-radius: 5px; min-height: 30px;
}}
QScrollBar::handle:vertical:hover {{ background: rgba(255, 255, 255, 0.24); }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QToolTip {{
    background: {SURFACE_HIGH};
    color: {TEXT};
    border: 1px solid {BORDER};
    padding: 6px;
    border-radius: 6px;
}}
QTabBar::tab {{
    background: transparent;
    color: {TEXT_MUTED};
    padding: 9px 20px;
    margin-right: 6px;
    border-radius: 11px;
    font-size: 13px;
    font-weight: 600;
}}
QTabBar::tab:selected {{
    background: rgba(30, 136, 229, 0.16);
    color: {TEXT};
}}
QTabBar::tab:hover:!selected {{ color: {TEXT}; }}
QTabWidget::pane {{ border: none; }}
QProgressBar {{
    background: {SURFACE_LOW};
    border: none;
    border-radius: 5px;
    height: 8px;
    text-align: center;
    color: transparent;
}}
QProgressBar::chunk {{
    border-radius: 5px;
    background: {SKY};
}}
"""


TRANSCRIPT_STYLESHEET = f"""
QWidget#Drawer {{
    background: {GLASS_BG};
    border: 1px solid {GLASS_BORDER};
    border-radius: 18px;
}}
QLabel#Transcript {{
    color: {TEXT};
    font-size: 13px;
}}
QLabel#SpeakerRole {{
    color: {TEXT_MUTED};
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 1px;
}}
QPushButton#Ghost {{
    background: rgba(255, 255, 255, 0.07);
    color: {TEXT};
    border: 1px solid rgba(255, 255, 255, 0.14);
    border-radius: 10px;
    padding: 8px 16px;
    font-size: 12px;
    font-weight: 500;
}}
QPushButton#Ghost:hover {{ background: rgba(255, 255, 255, 0.13); }}
"""
