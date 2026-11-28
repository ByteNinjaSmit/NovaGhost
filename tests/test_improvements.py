"""
Regression tests for the reliability, verification, and config improvements:
- question_text-driven deterministic SymPy correction (and its no-override guard)
- StructuredAnswer never renders question_text
- capture_screen falls back to full-screen grab instead of building Tk off-thread
- fallback provider/model consistency and the mismatch heuristic
"""

import unittest
from unittest import mock

from PIL import Image

from config import config, Config
from engine.schemas import StructuredAnswer, QuestionCategory, AssessmentFormat
from engine.capture import ScreenCaptureManager
import engine.capture as capture_mod
from network.api_client import ApiClient


class TestSymPyCorrectionOverride(unittest.TestCase):
    def setUp(self):
        self.client = ApiClient(config)

    def test_override_applies_on_deterministic_match(self):
        # A is 25% more than B -> B is 20% less than A. Model guessed 30.
        ans = StructuredAnswer(
            question_category=QuestionCategory.NUMERICAL_APTITUDE,
            question_text="A's salary is 25% more than B. By what percentage is B less than A?",
            numerical_value="30",
            full_answer="30",
        )
        self.client._apply_sympy_correction(ans)
        self.assertEqual(ans.numerical_value, "20.00")

    def test_series_override(self):
        ans = StructuredAnswer(
            question_category=QuestionCategory.NUMERICAL_APTITUDE,
            question_text="Find the next term of the series: 2, 6, 12, 20, 30, ?",
            numerical_value="41",
            full_answer="41",
        )
        self.client._apply_sympy_correction(ans)
        self.assertEqual(ans.numerical_value, "42")

    def test_no_override_without_match(self):
        ans = StructuredAnswer(
            question_category=QuestionCategory.NUMERICAL_APTITUDE,
            question_text="What is the capital city mentioned in the passage?",
            numerical_value="7",
            full_answer="7",
        )
        self.client._apply_sympy_correction(ans)
        self.assertEqual(ans.numerical_value, "7")

    def test_no_override_for_non_numerical_category(self):
        ans = StructuredAnswer(
            question_category=QuestionCategory.LOGICAL_REASONING,
            question_text="A's salary is 25% more than B. By what percentage is B less than A?",
            numerical_value="30",
            full_answer="30",
        )
        self.client._apply_sympy_correction(ans)
        self.assertEqual(ans.numerical_value, "30")


class TestQuestionTextNotRendered(unittest.TestCase):
    def test_strict_format_excludes_question_text(self):
        secret = "SENSITIVE-PROBLEM-RESTATEMENT-SHOULD-NOT-APPEAR"
        ans = StructuredAnswer(
            question_category=QuestionCategory.NUMERICAL_APTITUDE,
            assessment_format=AssessmentFormat.NAT,
            numerical_value="42",
            full_answer="42",
            question_text=secret,
        )
        out = ans.to_strict_format()
        self.assertNotIn(secret, out)
        self.assertIn("42", out)


class TestCaptureThreadSafety(unittest.TestCase):
    def test_invalid_crop_box_does_not_launch_selector(self):
        fake_cfg = mock.Mock()
        fake_cfg.CROP_BOX = [0, 0, 10, 10]
        mgr = ScreenCaptureManager(fake_cfg)
        stub = Image.new("RGB", (5, 5))

        with mock.patch.object(mgr, "is_crop_box_valid", return_value=False), \
             mock.patch.object(mgr, "request_screen_selection") as selector, \
             mock.patch.object(capture_mod, "ImageGrab") as grab:
            grab.grab.return_value = stub
            result = mgr.capture_screen()

        # Must fall back to a plain full-screen grab, never spawn the Tk selector
        # (capture_screen runs on the pipeline worker thread).
        self.assertIs(result, stub)
        selector.assert_not_called()
        grab.grab.assert_called_once_with(all_screens=True)


class TestConfigFallbackConsistency(unittest.TestCase):
    def test_default_fallback_is_consistent(self):
        self.assertFalse(
            Config._model_provider_mismatch(config.FALLBACK_PROVIDER, config.FALLBACK_MODEL)
        )

    def test_mismatch_heuristic(self):
        # Bare vendor id on OpenRouter -> inconsistent
        self.assertTrue(Config._model_provider_mismatch("openrouter", "gemini-3.5-flash"))
        # Namespaced id on OpenRouter -> fine
        self.assertFalse(Config._model_provider_mismatch("openrouter", "google/gemini-2.0-flash-001"))
        # Bare id on its native provider -> fine
        self.assertFalse(Config._model_provider_mismatch("gemini", "gemini-3.5-flash"))


if __name__ == "__main__":
    unittest.main()
