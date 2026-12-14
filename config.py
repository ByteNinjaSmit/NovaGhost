import os
import json
import logging
import threading
from pathlib import Path
from dotenv import load_dotenv
from dataclasses import dataclass, field
from helpers.crypto import is_protected_secret, protect_secret, unprotect_secret

load_dotenv()

logger = logging.getLogger("Config")
_CONFIG_LOCK = threading.Lock()

@dataclass
class Config:
    CURRENT_VERSION: str = "3.0.0"

    # Active visual provider and model settings
    ACTIVE_PROVIDER: str = "gemini"
    ACTIVE_MODEL: str = "gemini-2.5-flash-lite"
    
    # Provider keys (ollama uses "local" sentinel — no real key needed)
    API_KEYS: dict = field(default_factory=lambda: {
        "gemini": os.getenv("GEMINI_API_KEY", ""),
        "openrouter": os.getenv("OPENROUTER_API_KEY", ""),
        "openai": os.getenv("OPENAI_API_KEY", ""),
        "ollama": "local"
    })

    OLLAMA_BASE_URL: str = "http://localhost:11434"
    AUTO_OFFLINE_FALLBACK: bool = True
    
    # Fallback configuration.
    # Default fallback stays on Gemini (same GEMINI_API_KEY as primary) using a
    # fuller model than the lite primary — no extra key required and no provider
    # mismatch. "gemini-3.5-flash" is a Gemini model id, so the provider must be
    # "gemini"; routing it through OpenRouter would need a namespaced id
    # (e.g. "google/gemini-2.0-flash-001") and 404s otherwise.
    FALLBACK_ENABLED: bool = True
    FALLBACK_PROVIDER: str = "gemini"
    FALLBACK_MODEL: str = "gemini-3.5-flash"
    
    # DSA practice mode
    DEFAULT_DSA_LANGUAGE: str = "python"
    DSA_PROVIDER: str = ""
    DSA_MODEL: str = ""
    DSA_TIMEOUT: int = 60
    DSA_KB_ENABLED: bool = True
    MODEL_RING: list = field(default_factory=lambda: [
        {"provider": "gemini", "model": "gemini-2.5-pro"},
        {"provider": "gemini", "model": "gemini-2.5-flash"},
        {"provider": "gemini", "model": "gemini-2.5-flash-lite"},
        {"provider": "gemini", "model": "gemini-3.5-flash"},
    ])
    CODE_HIDE_SHORTCUT: str = "Ctrl+Shift+H"
    CODE_CLEAR_SHORTCUT: str = "Ctrl+Shift+X"
    CODE_COPY_SHORTCUT: str = "Ctrl+Shift+C"
    CODE_CLICK_THROUGH_SHORTCUT: str = ""
    CODE_CLICK_THROUGH: bool = False
    CODE_OVERLAY_OPACITY: float = 0.50
    CODE_OPACITY_UP_SHORTCUT: str = "Ctrl+Shift+Up"
    CODE_OPACITY_DOWN_SHORTCUT: str = "Ctrl+Shift+Down"
    CODE_SCROLL_UP_SHORTCUT: str = "Ctrl+Shift+Page_Up"
    CODE_SCROLL_DOWN_SHORTCUT: str = "Ctrl+Shift+Page_Down"
    STEALTH_TOAST_ENABLED: bool = True
    DSA_ADD_SHORTCUT: str = "Ctrl+Shift+S"
    DSA_SOLVE_SHORTCUT: str = "Ctrl+Shift+D"
    MODEL_CYCLE_SHORTCUT: str = ""
    SUPPRESS_MODIFIER_CLICKS: bool = True
    XBUTTON1_ACTION: str = "dsa_add"
    XBUTTON2_ACTION: str = "dsa_solve"
    LOCK_DASHBOARD_WHEN_ACTIVE: bool = True

    TRIPLE_TAP_WINDOW: float = float(os.getenv("TRIPLE_TAP_WINDOW", "0.5"))
    TAP_DETECTION_RADIUS: int = 50
    CROP_BOX: list = None
    RESPONSE_DURATION: float = float(os.getenv("RESPONSE_DURATION", "2.0"))
    RESPONSE_FONT_SIZE: int = 13
    RESPONSE_TEXT_COLOR: list = field(default_factory=lambda: [255, 255, 255])
    RESPONSE_BG_COLOR: list = field(default_factory=lambda: [0, 0, 0])
    RESPONSE_OPACITY: float = 0.95
    INJECT_X: int = 80
    INJECT_Y: int = 80
    INJECT_WIDTH: int = 1200
    INJECT_MAX_HEIGHT: int = 400
    MAX_RESPONSE_LENGTH: int = 2000
    API_TIMEOUT: int = 20
    GLOBAL_SHORTCUT: str = os.getenv("GLOBAL_SHORTCUT", "Ctrl+Shift+S")
    HIDE_PROCESS: bool = os.getenv("HIDE_PROCESS", "true").lower() == "true"
    HIDE_CONSOLE: bool = os.getenv("HIDE_CONSOLE", "true").lower() == "true"
    HIDE_WINDOW: bool = True
    HIDE_FROM_TASKBAR: bool = True
    DISABLE_CAPTURE_PROTECTION: bool = os.getenv("DISABLE_CAPTURE_PROTECTION", "false").lower() == "true"
    LOG_DIR: Path = Path.home() / ".novaghost"
    LOG_FILE: Path = Path.home() / ".novaghost" / "novaghost.log"
    CRASH_LOG_FILE: Path = Path.home() / ".novaghost" / "crash.log"
    TEST_LOG_FILE: Path = Path.home() / ".novaghost" / "test.log"
    SETTINGS_FILE: Path = Path.home() / ".novaghost" / "settings.json"
    DEBUG_MODE: bool = os.getenv("DEBUG_MODE", "false").lower() == "true"
    SAFE_MODE: bool = False

    def __post_init__(self):
        self.LOG_DIR.mkdir(parents=True, exist_ok=True)
        self.load_from_disk()

    def load_from_disk(self):
        if not self.SETTINGS_FILE.exists():
            return
        try:
            with open(self.SETTINGS_FILE, "r", encoding="utf-8-sig") as f:
                saved_data = json.load(f)
            allowed_fields = [
                "TRIPLE_TAP_WINDOW",
                "CROP_BOX",
                "RESPONSE_DURATION",
                "RESPONSE_FONT_SIZE",
                "MAX_RESPONSE_LENGTH",
                "DEBUG_MODE",
                "GLOBAL_SHORTCUT",
                "ACTIVE_PROVIDER",
                "ACTIVE_MODEL",
                "API_KEYS",
                "FALLBACK_ENABLED",
                "FALLBACK_PROVIDER",
                "FALLBACK_MODEL",
                "OLLAMA_BASE_URL",
                "AUTO_OFFLINE_FALLBACK",
                "DEFAULT_DSA_LANGUAGE",
                "DSA_PROVIDER",
                "DSA_MODEL",
                "DSA_TIMEOUT",
                "DSA_KB_ENABLED",
                "MODEL_RING",
                "CODE_HIDE_SHORTCUT",
                "CODE_CLEAR_SHORTCUT",
                "CODE_COPY_SHORTCUT",
                "CODE_CLICK_THROUGH_SHORTCUT",
                "CODE_CLICK_THROUGH",
                "CODE_OVERLAY_OPACITY",
                "CODE_OPACITY_UP_SHORTCUT",
                "CODE_OPACITY_DOWN_SHORTCUT",
                "CODE_SCROLL_UP_SHORTCUT",
                "CODE_SCROLL_DOWN_SHORTCUT",
                "STEALTH_TOAST_ENABLED",
                "DSA_ADD_SHORTCUT",
                "DSA_SOLVE_SHORTCUT",
                "MODEL_CYCLE_SHORTCUT",
                "SUPPRESS_MODIFIER_CLICKS",
                "XBUTTON1_ACTION",
                "XBUTTON2_ACTION",
                "LOCK_DASHBOARD_WHEN_ACTIVE",
            ]
            for field_name in allowed_fields:
                if field_name in saved_data and hasattr(self, field_name):
                    setattr(self, field_name, saved_data[field_name])
            # Decrypt DPAPI-protected keys into memory; auto-migrate legacy plaintext on disk
            needs_key_migration = False
            if isinstance(self.API_KEYS, dict):
                decrypted = {}
                for k, v in self.API_KEYS.items():
                    if k != "ollama" and isinstance(v, str) and v:
                        if not is_protected_secret(v):
                            needs_key_migration = True
                        decrypted[k] = unprotect_secret(v)
                    else:
                        decrypted[k] = v
                decrypted.setdefault("ollama", "local")
                self.API_KEYS = decrypted
            logger.info("Configuration preferences loaded from settings.json.")
            if needs_key_migration:
                self.save_to_disk()
        except Exception as e:
            logger.error(f"Failed to load settings.json: {e}")

    def save_to_disk(self):
        try:
            with _CONFIG_LOCK:
                self.LOG_DIR.mkdir(parents=True, exist_ok=True)
                protected_keys = {
                    k: (protect_secret(v) if k != "ollama" and isinstance(v, str) else v)
                    for k, v in (self.API_KEYS or {}).items()
                }
                serializable = {
                    "TRIPLE_TAP_WINDOW": self.TRIPLE_TAP_WINDOW,
                    "CROP_BOX": self.CROP_BOX,
                    "RESPONSE_DURATION": self.RESPONSE_DURATION,
                    "RESPONSE_FONT_SIZE": self.RESPONSE_FONT_SIZE,
                    "MAX_RESPONSE_LENGTH": self.MAX_RESPONSE_LENGTH,
                    "DEBUG_MODE": self.DEBUG_MODE,
                    "GLOBAL_SHORTCUT": self.GLOBAL_SHORTCUT,
                    "ACTIVE_PROVIDER": self.ACTIVE_PROVIDER,
                    "ACTIVE_MODEL": self.ACTIVE_MODEL,
                    "API_KEYS": protected_keys,
                    "FALLBACK_ENABLED": self.FALLBACK_ENABLED,
                    "FALLBACK_PROVIDER": self.FALLBACK_PROVIDER,
                    "FALLBACK_MODEL": self.FALLBACK_MODEL,
                    "OLLAMA_BASE_URL": self.OLLAMA_BASE_URL,
                    "AUTO_OFFLINE_FALLBACK": self.AUTO_OFFLINE_FALLBACK,
                    "DEFAULT_DSA_LANGUAGE": self.DEFAULT_DSA_LANGUAGE,
                    "DSA_PROVIDER": self.DSA_PROVIDER,
                    "DSA_MODEL": self.DSA_MODEL,
                    "DSA_TIMEOUT": self.DSA_TIMEOUT,
                    "DSA_KB_ENABLED": self.DSA_KB_ENABLED,
                    "MODEL_RING": self.MODEL_RING,
                    "CODE_HIDE_SHORTCUT": self.CODE_HIDE_SHORTCUT,
                    "CODE_CLEAR_SHORTCUT": self.CODE_CLEAR_SHORTCUT,
                    "CODE_COPY_SHORTCUT": self.CODE_COPY_SHORTCUT,
                    "CODE_CLICK_THROUGH_SHORTCUT": self.CODE_CLICK_THROUGH_SHORTCUT,
                    "CODE_CLICK_THROUGH": self.CODE_CLICK_THROUGH,
                    "CODE_OVERLAY_OPACITY": self.CODE_OVERLAY_OPACITY,
                    "CODE_OPACITY_UP_SHORTCUT": self.CODE_OPACITY_UP_SHORTCUT,
                    "CODE_OPACITY_DOWN_SHORTCUT": self.CODE_OPACITY_DOWN_SHORTCUT,
                    "CODE_SCROLL_UP_SHORTCUT": self.CODE_SCROLL_UP_SHORTCUT,
                    "CODE_SCROLL_DOWN_SHORTCUT": self.CODE_SCROLL_DOWN_SHORTCUT,
                    "STEALTH_TOAST_ENABLED": self.STEALTH_TOAST_ENABLED,
                    "DSA_ADD_SHORTCUT": self.DSA_ADD_SHORTCUT,
                    "DSA_SOLVE_SHORTCUT": self.DSA_SOLVE_SHORTCUT,
                    "MODEL_CYCLE_SHORTCUT": self.MODEL_CYCLE_SHORTCUT,
                    "SUPPRESS_MODIFIER_CLICKS": self.SUPPRESS_MODIFIER_CLICKS,
                    "XBUTTON1_ACTION": self.XBUTTON1_ACTION,
                    "XBUTTON2_ACTION": self.XBUTTON2_ACTION,
                    "LOCK_DASHBOARD_WHEN_ACTIVE": self.LOCK_DASHBOARD_WHEN_ACTIVE,
                }
                tmp_path = self.SETTINGS_FILE.with_suffix(".json.tmp")
                with open(tmp_path, "w", encoding="utf-8") as f:
                    json.dump(serializable, f, indent=4)
                os.replace(tmp_path, self.SETTINGS_FILE)
                logger.info("Configuration saved to settings.json.")
        except Exception as e:
            logger.error(f"Failed to save settings.json: {e}")

    def get_api_key(self, provider: str) -> str:
        if provider.lower() == "ollama":
            return "local"
        return self.API_KEYS.get(provider.lower(), "")

    def set_api_key(self, provider: str, key: str) -> None:
        self.API_KEYS[provider.lower()] = key

    def has_primary_key(self) -> bool:
        return bool(self.get_api_key(self.ACTIVE_PROVIDER))

    def has_fallback_key(self) -> bool:
        if self.FALLBACK_ENABLED:
            return bool(self.get_api_key(self.FALLBACK_PROVIDER))
        return False

    @staticmethod
    def _model_provider_mismatch(provider: str, model: str) -> bool:
        """
        Heuristic: a bare (non-namespaced) vendor model id sent to OpenRouter is
        almost always wrong — OpenRouter expects 'vendor/model' ids and 404s on a
        bare one. Returns True when the pairing looks inconsistent.
        """
        if not model:
            return False
        if provider.lower() == "openrouter" and "/" not in model:
            return True
        return False

    def validate(self) -> bool:
        if not self.has_primary_key():
            raise ValueError(
                f"No API key configured for the active visual analysis provider '{self.ACTIVE_PROVIDER}'. "
                "Configure it in settings."
            )
        if self._model_provider_mismatch(self.ACTIVE_PROVIDER, self.ACTIVE_MODEL):
            logger.warning(
                f"Model '{self.ACTIVE_MODEL}' looks inconsistent with provider "
                f"'{self.ACTIVE_PROVIDER}' (OpenRouter expects a 'vendor/model' id)."
            )
        if self.FALLBACK_ENABLED and self._model_provider_mismatch(self.FALLBACK_PROVIDER, self.FALLBACK_MODEL):
            logger.warning(
                f"Fallback model '{self.FALLBACK_MODEL}' looks inconsistent with fallback provider "
                f"'{self.FALLBACK_PROVIDER}' (OpenRouter expects a 'vendor/model' id)."
            )
        return True

config = Config()