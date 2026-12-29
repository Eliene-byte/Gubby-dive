"""Configuration package for Gubby Dive."""

from config.settings_manager import (  # noqa: F401
    DEFAULTS,
    DEFAULT_LOGO_RELATIVE,
    SettingsManager,
    get_settings,
)

__all__ = ["SettingsManager", "get_settings", "DEFAULTS", "DEFAULT_LOGO_RELATIVE"]
