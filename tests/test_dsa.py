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
        self.assertIn("CONCISE & OPTIMAL CODE", p)
        self.assertIn("NO comments inside the code", p)
        self.assertIn('"needs_clarification"', p)


def _client(reply):
    cfg = Config()
    cfg.ACTIVE_PROVIDER = "gemini"
    cfg.ACTIVE_MODEL = "m"
    cfg.FALLBACK_ENABLED = False
    cfg.AUTO_OFFLINE_FALLBACK = False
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


class TestLeetCodeKB(unittest.TestCase):
    def _build_temp_kb(self, tmp_dir: str):
        import json
        import zipfile
        from pathlib import Path
        from engine.leetcode_kb import LeetCodeKB, build_kb_from_archives

        root = Path(tmp_dir)
        json_path = root / "merged_problems.json"
        zip_path = root / "walkccc.zip"
        db_path = root / "leetcode.db"

        payload = {
            "questions": [
                {
                    "problem_id": "1",
                    "title": "Two Sum",
                    "problem_slug": "two-sum",
                    "difficulty": "Easy",
                    "topics": ["Array", "Hash Table"],
                    "description": "Given an array of integers nums and an integer target, return indices of the two numbers such that they add up to target.",
                    "constraints": ["2 <= nums.length <= 10^4"],
                },
                {
                    "problem_id": "146",
                    "title": "LRU Cache",
                    "problem_slug": "lru-cache",
                    "difficulty": "Medium",
                    "topics": ["Hash Table", "Linked List", "Design"],
                    "description": "Design a data structure that follows the constraints of a Least Recently Used (LRU) cache.",
                    "constraints": ["1 <= capacity <= 3000"],
                },
            ]
        }
        json_path.write_text(json.dumps(payload), encoding="utf-8")

        with zipfile.ZipFile(zip_path, "w") as zf:
            zf.writestr(
                "LeetCode-main/solutions/1. Two Sum/1.py",
                "class Solution:\n  def twoSum(self, nums, target):\n    seen = {}\n    for i, x in enumerate(nums):\n      if target - x in seen:\n        return [seen[target - x], i]\n      seen[x] = i\n",
            )
            zf.writestr(
                "LeetCode-main/solutions/1. Two Sum/1.cpp",
                "class Solution {\n public:\n  vector<int> twoSum(vector<int>& nums, int target) {\n    return {};\n  }\n};\n",
            )
            zf.writestr(
                "LeetCode-main/solutions/146. LRU Cache/146.py",
                "class LRUCache:\n  def __init__(self, capacity: int):\n    self.cap = capacity\n",
            )

        stats = build_kb_from_archives(json_path, zip_path, db_path)
        return stats, LeetCodeKB(db_path=db_path)

    def test_build_and_find_best_match(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            stats, kb = self._build_temp_kb(tmp)
            self.assertEqual(stats["total_problems"], 2)
            self.assertEqual(stats["with_solutions"], 2)
            self.assertTrue(kb.is_available())
            self.assertEqual(kb.count(), 2)

            m_py = kb.find_best_match("1. Two Sum\nGiven an array of integers nums and an integer target", language="python")
            self.assertIsNotNone(m_py)
            self.assertEqual(m_py.problem_id, 1)
            self.assertIn("def twoSum", m_py.code)

            m_cpp = kb.find_best_match("1. Two Sum\nreturn indices of the two numbers", language="cpp")
            self.assertIsNotNone(m_cpp)
            self.assertEqual(m_cpp.code_language, "cpp")
            self.assertIn("vector<int> twoSum", m_cpp.code)

            m_desc = kb.find_best_match("Least Recently Used cache capacity design", language="python")
            self.assertIsNotNone(m_desc)
            self.assertEqual(m_desc.problem_id, 146)

    def test_prompt_injects_kb_reference(self):
        from engine.leetcode_kb import KBMatch
        from network.prompt_engine import PromptEngine

        kb_ref = KBMatch(
            problem_id=1,
            title="Two Sum",
            slug="two-sum",
            difficulty="Easy",
            topics="Array, Hash Table",
            description="Return indices of two numbers adding to target.",
            constraints_text="2 <= nums.length <= 10^4",
            code="class Solution:\n    def twoSum(self, nums, target):\n        seen = {}\n",
            code_language="python",
            score=12.0,
        )
        prompt = PromptEngine.get_dsa_prompt(1, "python", kb_reference=kb_ref)
        self.assertIn("[LOCAL LEETCODE REFERENCE MATCH", prompt)
        self.assertIn("#1 Two Sum", prompt)
        self.assertIn("def twoSum", prompt)

    def test_query_dsa_uses_kb_and_offline_fallback(self):
        import tempfile
        from unittest.mock import MagicMock
        from PIL import Image
        from config import config

        with tempfile.TemporaryDirectory() as tmp:
            _, kb = self._build_temp_kb(tmp)
            client, provider = _client('{"language":"python","code":"class Solution:\\n    pass"}')
            client.leetcode_kb = kb
            big_img = Image.new("RGB", (64, 64), "white")

            old_kb_enabled = config.DSA_KB_ENABLED
            config.DSA_KB_ENABLED = True
            try:
                with patch("network.api_client.extract_text_winrt_ocr", return_value="1. Two Sum\nGiven an array of integers nums"):
                    ans = client.query_dsa([big_img])
                self.assertIsNotNone(ans)
                _, kwargs = provider.analyze_images.call_args
                self.assertIn("[LOCAL LEETCODE REFERENCE MATCH", kwargs["prompt"])
                self.assertIn("#1 Two Sum", kwargs["prompt"])

                # Offline fallback when all providers return None
                provider.analyze_images.return_value = None
                with patch("network.api_client.extract_text_winrt_ocr", return_value="1. Two Sum\nGiven an array of integers nums"):
                    offline_ans = client.query_dsa([big_img])
                self.assertIsNotNone(offline_ans)
                self.assertEqual(offline_ans.completion_mode, "kb_offline")
                self.assertIn("def twoSum", offline_ans.code)
            finally:
                config.DSA_KB_ENABLED = old_kb_enabled


class TestOfflineOllamaAndAdvisor(unittest.TestCase):
    def test_advisor_recommendations_by_hardware(self):
        from engine.ollama_advisor import HardwareProfile, detect_hardware, recommend_ollama_models

        rtx4070 = HardwareProfile("Intel i9-14900HX", 32, 31.7, "NVIDIA GeForce RTX 4070 Laptop GPU", 8.0)
        rec = recommend_ollama_models(rtx4070)
        self.assertEqual(rec["best_vision"], "qwen3-vl:8b")
        self.assertEqual(rec["best_dsa_coder"], "qwen2.5-coder:14b")
        self.assertTrue(any(s.model == "qwen2.5-coder:7b" for s in rec["recommended"]))

        low_vram = HardwareProfile("Laptop CPU", 12, 16.0, "RTX 3050", 4.0)
        rec_low = recommend_ollama_models(low_vram)
        self.assertEqual(rec_low["best_vision"], "qwen3-vl:4b")
        self.assertEqual(rec_low["best_dsa_coder"], "qwen2.5-coder:7b")

        live_hw = detect_hardware()
        self.assertGreater(live_hw.cpu_threads, 0)
        self.assertGreater(live_hw.ram_gb, 0.0)

    def test_ollama_provider_vision_and_text_coder_routing(self):
        from unittest.mock import MagicMock
        from network.api_client import OllamaVisionProvider

        prov = OllamaVisionProvider()
        img = _img("blue")

        def _fake_get(url, timeout=3):
            resp = MagicMock()
            resp.status_code = 200
            resp.json.return_value = {"models": [{"name": "qwen3-vl:8b"}, {"name": "qwen2.5-coder:14b"}]}
            return resp

        captured_payloads = []

        def _fake_post(url, json=None, timeout=60):
            resp = MagicMock()
            resp.status_code = 200
            if url.endswith("/api/show"):
                if json["name"] == "qwen3-vl:8b":
                    resp.json.return_value = {"capabilities": ["completion", "vision"]}
                else:
                    resp.json.return_value = {"capabilities": ["completion"]}
                return resp
            captured_payloads.append((timeout, json))
            resp.json.return_value = {
                "message": {"content": '<think>internal reasoning</think>\n{"language":"python","code":"print(1)"}'}
            }
            return resp

        with patch("network.api_client.requests.get", side_effect=_fake_get), \
             patch("network.api_client.requests.post", side_effect=_fake_post):
            out_vlm = prov.analyze_images(
                [img], "local", "qwen3-vl:8b", 20, prompt="ONLY raw JSON", max_tokens=4096
            )
            self.assertEqual(out_vlm, '{"language":"python","code":"print(1)"}')
            vlm_timeout, vlm_body = captured_payloads[0]
            self.assertGreaterEqual(vlm_timeout, 120)
            self.assertEqual(vlm_body.get("format"), "json")
            self.assertGreaterEqual(vlm_body["options"]["num_ctx"], 4096)
            self.assertIn("images", vlm_body["messages"][0])

            with patch("network.api_client.extract_text_winrt_ocr", return_value="Solve Two Sum"):
                out_coder = prov.analyze_images(
                    [img], "local", "qwen2.5-coder:14b", 20, prompt="ONLY raw JSON", max_tokens=4096
                )
            self.assertEqual(out_coder, '{"language":"python","code":"print(1)"}')
            _, coder_body = captured_payloads[1]
            self.assertNotIn("images", coder_body["messages"][0])
            self.assertIn("Solve Two Sum", coder_body["messages"][0]["content"])

    def test_dsa_candidates_routes_ollama_tags(self):
        from network.api_client import ApiClient
        from config import Config

        cfg = Config.__new__(Config)
        cfg.ACTIVE_PROVIDER = "gemini"
        cfg.ACTIVE_MODEL = "gemini-2.5-flash-lite"
        cfg.DSA_PROVIDER = ""
        cfg.DSA_MODEL = "qwen2.5-coder:14b"
        cfg.FALLBACK_ENABLED = True
        cfg.FALLBACK_PROVIDER = "ollama"
        cfg.FALLBACK_MODEL = "qwen3-vl:8b"
        cfg.API_KEYS = {"gemini": "k", "ollama": "local"}
        client = ApiClient(cfg)
        self.assertEqual(
            client._dsa_candidates(),
            [("ollama", "qwen2.5-coder:14b"), ("ollama", "qwen3-vl:8b")],
        )

    def test_auto_offline_failover_on_connection_error(self):
        import requests
        from network.api_client import GeminiVisionProvider, OllamaVisionProvider

        cfg = Config.__new__(Config)
        cfg.ACTIVE_PROVIDER = "gemini"
        cfg.ACTIVE_MODEL = "gemini-2.5-flash-lite"
        cfg.DSA_PROVIDER = ""
        cfg.DSA_MODEL = ""
        cfg.FALLBACK_ENABLED = True
        cfg.FALLBACK_PROVIDER = "gemini"
        cfg.FALLBACK_MODEL = "gemini-2.5-flash"
        cfg.AUTO_OFFLINE_FALLBACK = True
        cfg.DSA_KB_ENABLED = False
        cfg.DSA_TIMEOUT = 60
        cfg.API_TIMEOUT = 20
        cfg.DEFAULT_DSA_LANGUAGE = "python"
        cfg.OLLAMA_BASE_URL = "http://localhost:11434"
        cfg.API_KEYS = {"gemini": "fake-key", "ollama": "local"}

        client = ApiClient(cfg)
        mock_ollama = MagicMock(spec=OllamaVisionProvider)
        mock_ollama.is_running.return_value = True
        mock_ollama.list_models.return_value = ["qwen3-vl:8b", "qwen2.5-coder:14b"]
        mock_ollama._is_vision_model.side_effect = lambda _u, m: "vl" in m

        def _fake_ollama_reply(images, api_key, model, timeout, prompt=None, max_tokens=1536):
            if max_tokens > 2048:
                return '{"language":"python","completion_mode":"function_only","code":"def solve(x): return x"}'
            return '{"question_category":"numerical_aptitude","assessment_format":"MCQ","option_label":"B","option_index":1,"total_options":4,"full_answer":"42","confidence":0.95,"needs_clarification":false}'

        mock_ollama.analyze_images.side_effect = _fake_ollama_reply
        client.providers["gemini"] = GeminiVisionProvider()
        client.providers["ollama"] = mock_ollama

        img = Image.new("RGB", (640, 480), "green")
        fake_cache = MagicMock()
        fake_cache.lookup.return_value = None

        with patch("network.api_client.requests.post", side_effect=requests.exceptions.ConnectionError("DNS fail")), \
             patch("network.api_client.get_perceptual_cache", return_value=fake_cache), \
             patch("network.api_client.time.sleep") as mock_sleep:
            # 1. Aptitude auto-fails over immediately on first ConnectionError to qwen3-vl:8b
            formatted, multi = client.query_structured(img)
            self.assertIsNotNone(multi)
            self.assertIn("42", formatted)
            mock_sleep.assert_not_called()
            used_vlm = mock_ollama.analyze_images.call_args[0][2]
            self.assertEqual(used_vlm, "qwen3-vl:8b")

            # 2. DSA auto-fails over immediately on first ConnectionError to qwen2.5-coder:14b
            mock_ollama.analyze_images.reset_mock()
            ans = client.query_dsa([img])
            self.assertIsNotNone(ans)
            self.assertIn("def solve", ans.code)
            mock_sleep.assert_not_called()
            used_coder = mock_ollama.analyze_images.call_args[0][2]
            self.assertEqual(used_coder, "qwen2.5-coder:14b")

    def test_sanitize_unflattens_single_line_cpp_and_python(self):
        one_line_cpp = (
            "class Solution { public: vector<int> twoSum(vector<int>& nums, int target) { "
            "unordered_map<int, int> seen; for (int i = 0; i < nums.size(); i++) { "
            "int need = target - nums[i]; if (seen.count(need)) { return {seen[need], i}; } "
            "seen[nums[i]] = i; } return {}; } };"
        )
        fmt_cpp = sanitize_dsa_code(one_line_cpp, language="cpp")
        lines = fmt_cpp.splitlines()
        self.assertGreaterEqual(len(lines), 8)
        self.assertIn("for (int i = 0; i < nums.size(); i++) {", fmt_cpp)
        self.assertIn("return {};", fmt_cpp)
        self.assertIsNone(find_dsa_code_issue(fmt_cpp, "class_solution", "cpp"))

        one_line_py = "class Solution: def solve(self, nums: List[int]) -> int: ans = 0; for x in nums: ans += x; return ans"
        fmt_py = sanitize_dsa_code(one_line_py, language="python")
        self.assertGreaterEqual(len(fmt_py.splitlines()), 4)
        self.assertIn("def solve(self, nums: List[int]) -> int:", fmt_py)
        self.assertIsNone(find_dsa_code_issue(fmt_py, "class_solution", "python"))

        # Literal escaped newlines paired with single-line JSON also unescape
        escaped = "def solve(n):\\n    return n * 2"
        self.assertEqual(sanitize_dsa_code(escaped, language="python"), "def solve(n):\n    return n * 2")

    def test_ollama_thinking_model_disables_format_json_and_sets_think_false(self):
        from network.api_client import OllamaVisionProvider

        prov = OllamaVisionProvider()
        img = _img("red")
        posted = []

        def _fake_get(url, timeout=3):
            resp = MagicMock()
            resp.status_code = 200
            resp.json.return_value = {"models": [{"name": "qwen3-vl:8b"}]}
            return resp

        def _fake_post(url, json=None, timeout=60):
            resp = MagicMock()
            resp.status_code = 200
            if url.endswith("/api/show"):
                resp.json.return_value = {"capabilities": ["completion", "vision", "thinking"]}
                return resp
            posted.append(json)
            resp.json.return_value = {"message": {"content": '{"language":"python","code":"def f():\\n    return 1"}'}}
            return resp

        with patch("network.api_client.requests.get", side_effect=_fake_get), \
             patch("network.api_client.requests.post", side_effect=_fake_post):
            out = prov.analyze_images([img], "local", "qwen3-vl:8b", 20, prompt="ONLY raw JSON", max_tokens=4096)
        self.assertIsNotNone(out)
        self.assertIs(posted[0].get("think"), False)
        self.assertNotIn("format", posted[0])


if __name__ == "__main__":
    unittest.main()
