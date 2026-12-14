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
from network.api_client import (
    ApiClient,
    GEN_MAX_TOKENS_DSA,
    GeminiVisionProvider,
    find_dsa_code_issue,
    sanitize_dsa_code,
)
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
        self.assertIn('"completion_mode"', p)
        self.assertIn('"detected_signature"', p)
        self.assertIn("marker_body", p)
        self.assertIn("List<Integer>", p)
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

    def test_dsa_candidates_upgrades_lite_model_automatically(self):
        cfg = Config()
        cfg.ACTIVE_PROVIDER = "gemini"
        cfg.ACTIVE_MODEL = "gemini-2.5-flash-lite"
        cfg.DSA_PROVIDER = ""
        cfg.DSA_MODEL = ""
        cfg.FALLBACK_ENABLED = True
        cfg.FALLBACK_PROVIDER = "gemini"
        cfg.FALLBACK_MODEL = "gemini-3.5-flash"
        client = ApiClient(cfg)
        self.assertEqual(
            client._dsa_candidates(),
            [
                ("gemini", "gemini-2.5-pro"),
                ("gemini", "gemini-2.5-flash"),
                ("gemini", "gemini-2.5-flash-lite"),
                ("gemini", "gemini-3.5-flash"),
            ],
        )

    def test_sanitize_and_structural_repair_flow(self):
        self.assertEqual(sanitize_dsa_code("```cpp\nint x = 1;\n```"), "int x = 1;")
        self.assertIsNotNone(find_dsa_code_issue("int solve() {", "function_only", "cpp"))
        self.assertIsNotNone(find_dsa_code_issue("int main() { return 0; }", "marker_body", "cpp"))
        self.assertIsNone(find_dsa_code_issue("return n * 2;", "marker_body", "cpp"))

        bad_reply = json.dumps({
            "language": "python",
            "completion_mode": "function_only",
            "detected_signature": "def solve(nums: List[int]) -> int:",
            "code": "def solve(nums):\n    if True:\n",  # SyntaxError -> triggers repair
            "needs_clarification": False,
            "missing_information": None,
        })
        fixed_reply = json.dumps({
            "language": "python",
            "completion_mode": "function_only",
            "detected_signature": "def solve(nums: List[int]) -> int:",
            "code": "def solve(nums: List[int]) -> int:\n    return sum(nums)",
            "needs_clarification": False,
            "missing_information": None,
        })
        client, provider = _client(bad_reply)
        provider.analyze_images.side_effect = [bad_reply, fixed_reply]
        ans = client.query_dsa([_img("red")])
        self.assertEqual(provider.analyze_images.call_count, 2)
        self.assertEqual(ans.completion_mode, "function_only")
        self.assertIn("return sum(nums)", ans.code)

    def test_gemini_provider_skips_thought_parts(self):
        prov = GeminiVisionProvider()
        fake_resp = MagicMock()
        fake_resp.status_code = 200
        fake_resp.json.return_value = {
            "candidates": [{
                "content": {
                    "parts": [
                        {"text": "internal thought...", "thought": True},
                        {"text": '{"language":"python","code":"print(42)"}'},
                    ]
                }
            }]
        }
        with patch("network.api_client.requests.post", return_value=fake_resp):
            out = prov.analyze_images([_img("red")], "key", "gemini-2.5-pro", 30, prompt="ONLY raw JSON")
        self.assertEqual(out, '{"language":"python","code":"print(42)"}')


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
