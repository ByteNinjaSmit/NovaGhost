"""
Tests for the DSA coding-practice feature: buffer, schema, prompt, query_dsa, detector modifiers.
"""

import json
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from PIL import Image

from config import Config
from engine.detector import InputDetector
from engine.dsa_buffer import DsaBuffer
from engine.schemas import CodeAnswer
from network.api_client import ApiClient, GEN_MAX_TOKENS_DSA
from network.prompt_engine import PromptEngine


def _img(color):
    return Image.new("RGB", (4, 4), color)


class TestDsaBuffer(unittest.TestCase):
    def test_add_order_and_count(self):
        buf = DsaBuffer()
        a, b = _img("red"), _img("blue")
        self.assertEqual(buf.add(a), 1)
        self.assertEqual(buf.add(b), 2)
        self.assertEqual(buf.count(), 2)
        snap = buf.snapshot()
        self.assertIs(snap[0], a)
        self.assertIs(snap[1], b)

    def test_snapshot_is_copy_and_clear(self):
        buf = DsaBuffer()
        buf.add(_img("red"))
        snap = buf.snapshot()
        buf.clear()
        self.assertEqual(buf.count(), 0)
        self.assertEqual(len(snap), 1)


class TestCodeAnswer(unittest.TestCase):
    def test_to_display_is_code_only(self):
        ans = CodeAnswer(language="python", code="print(1)")
        self.assertEqual(ans.to_display(), "print(1)")


class TestDsaPrompt(unittest.TestCase):
    def test_prompt_contents(self):
        p = PromptEngine.get_dsa_prompt(3, "java")
        self.assertIn("3 image", p)
        self.assertIn("java", p)
        self.assertIn("ONLY a single JSON object", p)
        self.assertIn('"language"', p)
        self.assertIn('"needs_clarification"', p)


def _client(reply):
    cfg = Config()
    cfg.ACTIVE_PROVIDER = "gemini"
    cfg.ACTIVE_MODEL = "m"
    cfg.FALLBACK_ENABLED = False
    cfg.DEFAULT_DSA_LANGUAGE = "python"
    cfg.API_KEYS = {"gemini": "k"}
    client = ApiClient(cfg)
    provider = MagicMock()
    provider.analyze_images.return_value = reply
    provider._last_error = ""
    client.providers["gemini"] = provider
    return client, provider


class TestQueryDsa(unittest.TestCase):
    def test_json_reply_parsed(self):
        reply = json.dumps({"language": "cpp", "code": "int main(){}", "needs_clarification": False,
                            "missing_information": None})
        client, provider = _client(reply)
        imgs = [_img("red"), _img("blue")]
        ans = client.query_dsa(imgs)
        self.assertEqual(ans.language, "cpp")
        self.assertEqual(ans.code, "int main(){}")
        args, kwargs = provider.analyze_images.call_args
        self.assertEqual(args[0], imgs)
        self.assertEqual(kwargs["max_tokens"], GEN_MAX_TOKENS_DSA)

    def test_non_json_reply_falls_back_to_code(self):
        client, _ = _client("def solve():\n    return 1")
        ans = client.query_dsa([_img("red")])
        self.assertEqual(ans.language, "python")
        self.assertEqual(ans.code, "def solve():\n    return 1")

    def test_total_failure_returns_none(self):
        client, _ = _client(None)
        with patch("network.api_client.time.sleep"):
            self.assertIsNone(client.query_dsa([_img("red")]))
        self.assertTrue(client._last_error)


class TestDetectorModifier(unittest.TestCase):
    def test_modifier_priority_and_callback(self):
        det = InputDetector(tap_window=5)
        got = []
        det.set_callback(got.append)
        key = lambda n: SimpleNamespace(name=n)
        self.assertEqual(det.current_modifier(), "none")
        det._on_key_press(key("shift"))
        det._on_key_press(key("ctrl_l"))
        self.assertEqual(det.current_modifier(), "ctrl")
        det._on_key_release(key("ctrl_l"))
        self.assertEqual(det.current_modifier(), "shift")
        for _ in range(3):
            det._on_click(10, 10, None, True)
        self.assertEqual(got, ["shift"])


if __name__ == "__main__":
    unittest.main()
