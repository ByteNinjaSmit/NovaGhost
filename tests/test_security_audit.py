"""
Automated security audit verification tests:
- DPAPI key encryption at rest & legacy migration in Config
- Gemini x-goog-api-key header (never URL query param)
- SecurityManager HMAC sec.dat tamper detection, NTP drift tolerance, config schema validation
- Log & crash-report secret/PII scrubbing
"""

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from PIL import Image

from config import Config
from helpers.crypto import is_protected_secret, protect_secret, unprotect_secret
from network.api_client import GeminiVisionProvider
from network.security import SecurityManager
from services.diag_service import scrub_sensitive_info
from utils.log import scrub_secrets, write_crash_report


class TestDpapiKeyProtection(unittest.TestCase):
    def test_protect_and_unprotect_roundtrip(self):
        secret = "AIzaSyTestSecretKey1234567890ABC"
        protected = protect_secret(secret)
        if sys.platform == "win32":
            self.assertTrue(is_protected_secret(protected))
            self.assertNotIn(secret, protected)
        self.assertEqual(unprotect_secret(protected), secret)
        self.assertEqual(protect_secret("local"), "local")
        self.assertEqual(protect_secret(""), "")
        self.assertEqual(unprotect_secret("dpapi:not_valid_b64!!!"), "")

    def test_config_save_encrypts_keys_and_migrates_legacy_plaintext(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            settings_path = tmp_dir / "settings.json"
            legacy_key = "sk-proj-LegacyPlaintextKey1234567890"
            settings_path.write_text(json.dumps({
                "API_KEYS": {"openai": legacy_key, "ollama": "local"},
            }), encoding="utf-8")

            cfg = Config.__new__(Config)
            cfg.LOG_DIR = tmp_dir
            cfg.SETTINGS_FILE = settings_path
            cfg.API_KEYS = {"gemini": "", "openrouter": "", "openai": "", "ollama": "local"}
            cfg.TRIPLE_TAP_WINDOW = 0.5
            cfg.CROP_BOX = None
            cfg.RESPONSE_DURATION = 2.0
            cfg.RESPONSE_FONT_SIZE = 13
            cfg.MAX_RESPONSE_LENGTH = 2000
            cfg.DEBUG_MODE = False
            cfg.GLOBAL_SHORTCUT = "Ctrl+Shift+S"
            cfg.ACTIVE_PROVIDER = "openai"
            cfg.ACTIVE_MODEL = "gpt-4o"
            cfg.FALLBACK_ENABLED = False
            cfg.FALLBACK_PROVIDER = "gemini"
            cfg.FALLBACK_MODEL = "gemini-3.5-flash"
            cfg.OLLAMA_BASE_URL = "http://localhost:11434"
            cfg.DEFAULT_DSA_LANGUAGE = "python"
            cfg.DSA_PROVIDER = ""
            cfg.DSA_MODEL = ""
            cfg.DSA_TIMEOUT = 60
            cfg.MODEL_RING = []
            cfg.CODE_HIDE_SHORTCUT = "Ctrl+Shift+H"
            cfg.CODE_CLEAR_SHORTCUT = "Ctrl+Shift+X"
            cfg.CODE_COPY_SHORTCUT = "Ctrl+Shift+C"
            cfg.CODE_CLICK_THROUGH_SHORTCUT = ""
            cfg.CODE_CLICK_THROUGH = False
            cfg.CODE_OVERLAY_OPACITY = 0.50
            cfg.CODE_OPACITY_UP_SHORTCUT = "Ctrl+Shift+Up"
            cfg.CODE_OPACITY_DOWN_SHORTCUT = "Ctrl+Shift+Down"
            cfg.CODE_SCROLL_UP_SHORTCUT = "Ctrl+Shift+Page_Up"
            cfg.CODE_SCROLL_DOWN_SHORTCUT = "Ctrl+Shift+Page_Down"
            cfg.STEALTH_TOAST_ENABLED = True
            cfg.DSA_ADD_SHORTCUT = "Ctrl+Shift+S"
            cfg.DSA_SOLVE_SHORTCUT = "Ctrl+Shift+D"
            cfg.MODEL_CYCLE_SHORTCUT = ""
            cfg.SUPPRESS_MODIFIER_CLICKS = True
            cfg.XBUTTON1_ACTION = "dsa_add"
            cfg.XBUTTON2_ACTION = "dsa_solve"
            cfg.LOCK_DASHBOARD_WHEN_ACTIVE = True

            cfg.load_from_disk()
            self.assertEqual(cfg.get_api_key("openai"), legacy_key)
            # Legacy plaintext must be auto-migrated to DPAPI immediately on load
            raw_migrated = settings_path.read_text(encoding="utf-8")
            self.assertNotIn(legacy_key, raw_migrated)
            if sys.platform == "win32":
                self.assertTrue(json.loads(raw_migrated)["API_KEYS"]["openai"].startswith("dpapi:"))

            cfg.set_api_key("gemini", "AIzaSySecretGeminiKey9876543210")
            cfg.save_to_disk()
            raw_disk = settings_path.read_text(encoding="utf-8")
            self.assertNotIn(legacy_key, raw_disk)
            self.assertNotIn("AIzaSySecretGeminiKey9876543210", raw_disk)
            if sys.platform == "win32":
                saved = json.loads(raw_disk)
                self.assertTrue(saved["API_KEYS"]["openai"].startswith("dpapi:"))
                self.assertTrue(saved["API_KEYS"]["gemini"].startswith("dpapi:"))

            # Reload into clean dict -> plaintext restored in memory
            cfg.API_KEYS = {}
            cfg.load_from_disk()
            self.assertEqual(cfg.get_api_key("openai"), legacy_key)
            self.assertEqual(cfg.get_api_key("gemini"), "AIzaSySecretGeminiKey9876543210")


class TestGeminiHeaderAuth(unittest.TestCase):
    def test_gemini_uses_header_not_url_query_param(self):
        prov = GeminiVisionProvider()
        fake_resp = MagicMock()
        fake_resp.status_code = 200
        fake_resp.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}]
        }
        img = Image.new("RGB", (4, 4), "red")
        secret = "AIzaSyHeaderOnlyKey1234567890"
        with patch("network.api_client.requests.post", return_value=fake_resp) as mock_post:
            out = prov.analyze_images([img], secret, "gemini-2.5-pro", 30, prompt="ONLY raw JSON")
        self.assertEqual(out, '{"ok": true}')
        args, kwargs = mock_post.call_args
        self.assertNotIn("key=", args[0])
        self.assertFalse(kwargs.get("params"))
        self.assertEqual(kwargs["headers"]["x-goog-api-key"], secret)


class TestSecurityManager(unittest.TestCase):
    def test_ntp_drift_tolerance_rollback_and_hmac_tamper_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            sm = SecurityManager(Path(tmp), max_drift_seconds=120)
            now = int(time.time())
            sm.save_security_metadata(now + 30)  # small NTP drift ahead -> <=120s
            self.assertFalse(sm.check_clock_rollback())

            # Large rollback -> flagged
            sm.save_security_metadata(now + 5000)
            self.assertTrue(sm.check_clock_rollback())

            # Tampering sec.dat last_run without valid HMAC -> flagged
            sm.save_security_metadata(now)
            sec_data = json.loads(sm.integrity_file.read_text(encoding="utf-8"))
            sec_data["last_run"] = now - 10
            sm.integrity_file.write_text(json.dumps(sec_data), encoding="utf-8")
            self.assertTrue(sm.check_clock_rollback())

    def test_legacy_sec_dat_upgrades_once_and_rejects_legacy_after_key_exists(self):
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            now = int(time.time())
            legacy_tok = hashlib.sha256(str(now).encode("utf-8")).hexdigest()
            (d / "sec.dat").write_text(json.dumps({"last_run": now, "token": legacy_tok}), encoding="utf-8")
            sm = SecurityManager(d)
            # First run before .sec.key exists: migrates legacy token cleanly
            self.assertFalse(sm.check_clock_rollback())
            self.assertTrue((d / ".sec.key").exists())

            # Once .sec.key exists, forging an unkeyed legacy SHA-256 token must fail
            (d / "sec.dat").write_text(json.dumps({"last_run": now, "token": legacy_tok}), encoding="utf-8")
            self.assertTrue(sm.check_clock_rollback())

    def test_config_integrity_schema_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            sm = SecurityManager(Path(tmp))
            sm.config_file.write_text('{"API_KEYS": {"gemini": "dpapi:abc"}}', encoding="utf-8")
            self.assertTrue(sm.verify_config_integrity())

            sm.config_file.write_text('["not-a-dict"]', encoding="utf-8")
            self.assertFalse(sm.verify_config_integrity())

            sm.config_file.write_text('{"API_KEYS": ["invalid"]}', encoding="utf-8")
            self.assertFalse(sm.verify_config_integrity())

            sm.config_file.write_text("{corrupt", encoding="utf-8")
            self.assertFalse(sm.verify_config_integrity())


class TestLogAndCrashScrubbing(unittest.TestCase):
    def test_scrub_secrets_redacts_unconfigured_key_patterns(self):
        sample = (
            "URL=https://example.com?key=AIzaSyUnconfiguredSecret99999999999 "
            "Authorization: Bearer tok_supersecret1234567890 "
            "OpenAI=sk-proj-AnotherSecretKey1234567890123 "
            "x-goog-api-key: AIzaSyHeaderSecret123456789012345"
        )
        cleaned = scrub_secrets(sample)
        self.assertNotIn("AIzaSyUnconfiguredSecret", cleaned)
        self.assertNotIn("tok_supersecret", cleaned)
        self.assertNotIn("sk-proj-AnotherSecretKey", cleaned)
        self.assertNotIn("AIzaSyHeaderSecret", cleaned)
        self.assertEqual(scrub_sensitive_info("key=sk-1234567890abcdef1234567890"), scrub_secrets("key=sk-1234567890abcdef1234567890"))

    def test_write_crash_report_scrubs_secrets_and_home_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            crash_path = Path(tmp) / "crash.log"
            home_sample = str(Path.home() / "secret_file.py")
            write_crash_report(
                crash_log_file=crash_path,
                version="3.0.0",
                module="TestMod",
                function="test_fn",
                error=RuntimeError(f"Leak AIzaSyCrashSecret1234567890123 at {home_sample}"),
                recent_events=["Bearer my_secret_bearer_token_12345678"],
            )
            txt = crash_path.read_text(encoding="utf-8")
            self.assertNotIn("AIzaSyCrashSecret", txt)
            self.assertNotIn("my_secret_bearer_token", txt)
            self.assertNotIn(str(Path.home()), txt)
            self.assertIn("User:        <redacted>", txt)


if __name__ == "__main__":
    unittest.main()
