"""Configuration schema and TOML loader package."""

from src.settings.loader import load_config
from src.settings.schema import (
    BASE_DIR,
    DEFAULT_CONFIG_PATH,
    DEFAULT_MODEL_URL,
    ActionConfig,
    AppConfig,
    BindingRule,
    CameraConfig,
    DetectorConfig,
    GestureConfig,
    ProcessingConfig,
    UIConfig,
)

__all__ = [
    "ActionConfig",
    "AppConfig",
    "BASE_DIR",
    "BindingRule",
    "CameraConfig",
    "DEFAULT_CONFIG_PATH",
    "DEFAULT_MODEL_URL",
    "DetectorConfig",
    "GestureConfig",
    "ProcessingConfig",
    "UIConfig",
    "load_config",
]
