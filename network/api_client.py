"""
NovaGhost — Vision API Client & AI Provider Pipeline.
Handles Gemini, OpenAI, OpenRouter, and local Ollama integrations with
structured JSON response schemas, token optimization, robust fallback, and retries.
"""

import json
import logging
import threading
import base64
import io
import re
import time
import requests
from typing import Optional, Dict, Any, Tuple, Union, List
from abc import ABC, abstractmethod
from PIL import Image

from config import Config
from engine.schemas import (
    StructuredAnswer, MultiQuestionResult, QuestionCategory, AssessmentFormat, CodeAnswer
)
from engine.solvers.answer_validator import AnswerValidator
from engine.screenshot_processor import ScreenshotProcessor
from engine.perceptual_cache import get_perceptual_cache
from engine.visual_feature_extractor import VisualFeatureExtractor
from engine.math_engine import SymPyMathEngine
from engine.leetcode_kb import LeetCodeKB, extract_text_winrt_ocr
from network.prompt_engine import PromptEngine
from utils.log import scrub_secrets

logger = logging.getLogger(__name__)

# Generation tuning shared across every provider:
# - temperature 0.0 -> deterministic extraction and stable numeric answers
#   (aptitude solving wants reproducibility, not creativity).
# - 1536 output tokens -> headroom so multi-question JSON is never truncated
#   mid-object (a truncated reply fails JSON parsing and wastes the call).
GEN_TEMPERATURE = 0.0
GEN_MAX_TOKENS = 1536
# DSA solutions (plus Gemini 2.5 thinking tokens) need generous output headroom.
GEN_MAX_TOKENS_DSA = 8192

_FENCE_RE = re.compile(r"^```[\w+-]*\r?\n|\r?\n?```\s*$")
_MAIN_HARNESS_RE = re.compile(
    r"(?:^\s*(?:public\s+static\s+void\s+main\s*\(|(?:int|void)\s+main\s*\(|if\s+__name__\s*==\s*['\"]__main__['\"]\s*:))",
    re.MULTILINE,
)


_PYTHON_LANGS = {"python", "py", "python3"}
_BRACE_LANGS = {
    "c", "cpp", "c++", "cc", "cxx", "java", "javascript", "js",
    "typescript", "ts", "csharp", "cs", "c#", "go", "golang",
    "rust", "rs", "kotlin", "kt", "swift", "php", "scala",
}


def _split_top_level_semicolons(src: str) -> List[str]:
    parts: List[str] = []
    buf: List[str] = []
    depth = 0
    in_str = None
    i, n = 0, len(src)
    while i < n:
        ch = src[i]
        if in_str:
            buf.append(ch)
            if ch == "\\" and i + 1 < n:
                buf.append(src[i + 1])
                i += 2
                continue
            if ch == in_str:
                in_str = None
            i += 1
            continue
        if ch in ("'", '"'):
            in_str = ch
            buf.append(ch)
            i += 1
            continue
        if ch in "([{":
            depth += 1
        elif ch in ")]}" and depth > 0:
            depth -= 1
        elif ch == ";" and depth == 0:
            item = "".join(buf).strip()
            if item:
                parts.append(item)
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def _unflatten_brace_code(src: str) -> str:
    """Formats flattened C++/Java/JS/etc. single-line code into standard 4-space indented lines."""
    lines: List[str] = []
    cur: List[str] = []
    indent = 0
    paren_depth = 0
    in_str = None
    in_line_comment = False
    in_block_comment = False
    n = len(src)
    i = 0

    def _flush(lvl: Optional[int] = None) -> None:
        text = "".join(cur).strip()
        cur.clear()
        if text:
            use_lvl = indent if lvl is None else max(0, lvl)
            lines.append(("    " * use_lvl) + text)

    while i < n:
        ch = src[i]
        nxt = src[i + 1] if i + 1 < n else ""

        if in_line_comment:
            cur.append(ch)
            if ch == "\n":
                _flush()
                in_line_comment = False
            i += 1
            continue

        if in_block_comment:
            cur.append(ch)
            if ch == "*" and nxt == "/":
                cur.append("/")
                _flush()
                in_block_comment = False
                i += 2
                continue
            if ch == "\n":
                _flush()
            i += 1
            continue

        if in_str:
            cur.append(ch)
            if ch == "\\" and i + 1 < n:
                cur.append(src[i + 1])
                i += 2
                continue
            if ch == in_str:
                in_str = None
            i += 1
            continue

        if ch in ('"', "'", "`"):
            in_str = ch
            cur.append(ch)
            i += 1
            continue

        if ch == "/" and nxt == "/":
            cur.append("//")
            in_line_comment = True
            i += 2
            continue

        if ch == "/" and nxt == "*":
            cur.append("/*")
            in_block_comment = True
            i += 2
            continue

        # Handle `#include <...>` / `#define ...` on one flattened line
        if ch == "#" and not "".join(cur).strip():
            j = i
            while j < n and src[j] != "\n":
                if src[j] in (">", '"') and j > i + 6:
                    # `#include <vector>` or `#include "x.h"`
                    rest_header = src[i:j + 1]
                    if rest_header.lstrip().startswith("#include"):
                        cur.append(rest_header)
                        _flush()
                        i = j + 1
                        break
                j += 1
            else:
                cur.append(src[i:j])
                _flush()
                i = j + (1 if j < n and src[j] == "\n" else 0)
            continue

        if ch == "\n":
            _flush()
            i += 1
            continue

        if ch == "(":
            paren_depth += 1
            cur.append(ch)
            i += 1
            continue

        if ch == ")":
            paren_depth = max(0, paren_depth - 1)
            cur.append(ch)
            i += 1
            continue

        if ch == "{":
            # Keep inline empty braces `{}` intact (e.g., `return {};` or `vec = {}`)
            k = i + 1
            while k < n and src[k] in " \t\r\n":
                k += 1
            if k < n and src[k] == "}":
                cur.append("{}")
                i = k + 1
                continue
            cur_text = "".join(cur).rstrip()
            cur.clear()
            prefix = (cur_text + " {") if cur_text else "{"
            lines.append(("    " * indent) + prefix)
            indent += 1
            i += 1
            continue

        if ch == "}":
            _flush()
            indent = max(0, indent - 1)
            k = i + 1
            while k < n and src[k] in " \t\r\n":
                k += 1
            if k < n and src[k] == ";":
                lines.append(("    " * indent) + "};")
                i = k + 1
            else:
                lines.append(("    " * indent) + "}")
                i += 1
            continue

        if ch == ":" and paren_depth == 0:
            cur_tail = "".join(cur).strip()
            if cur_tail in ("public", "private", "protected"):
                cur.clear()
                lines.append(("    " * max(0, indent - 1)) + cur_tail + ":")
                i += 1
                continue

        if ch == ";" and paren_depth == 0:
            cur.append(";")
            _flush()
            i += 1
            continue

        if ch in " \t\r" and not cur:
            i += 1
            continue

        cur.append(ch)
        i += 1

    _flush()
    return "\n".join(lines).strip()


def _unflatten_python_code(src: str) -> str:
    """Formats flattened single-line Python (semicolon/inline suites) into indented blocks if valid."""
    if "\n" in src.strip():
        return src
    if not any(kw in src for kw in ("def ", "class ", "for ", "while ", "if ", ";")):
        return src

    out_lines: List[str] = []

    def _find_suite_colon(text: str) -> int:
        depth = 0
        in_str = None
        i = 0
        n = len(text)
        while i < n:
            ch = text[i]
            if in_str:
                if ch == "\\" and i + 1 < n:
                    i += 2
                    continue
                if ch == in_str:
                    in_str = None
                i += 1
                continue
            if ch in ("'", '"'):
                in_str = ch
            elif ch in "([{":
                depth += 1
            elif ch in ")]}" and depth > 0:
                depth -= 1
            elif ch == ":" and depth == 0:
                return i
            i += 1
        return -1

    def _emit_suite(chunk: str, indent: int) -> None:
        stripped = chunk.strip()
        if not stripped:
            return
        # `class` and `def` suites span all trailing `;`-separated body statements
        if stripped.startswith(("class ", "def ", "async def ")):
            colon_idx = _find_suite_colon(stripped)
            if colon_idx != -1 and stripped[colon_idx + 1:].strip():
                out_lines.append(("    " * indent) + stripped[:colon_idx + 1].strip())
                _emit_suite(stripped[colon_idx + 1:].strip(), indent + 1)
                return

        for stmt in _split_top_level_semicolons(stripped):
            s = stmt.strip()
            if not s:
                continue
            if s.startswith(("class ", "def ", "async def ", "if ", "elif ", "else:", "for ", "while ", "try:", "except", "finally:", "with ")):
                colon_idx = _find_suite_colon(s)
                if colon_idx != -1 and s[colon_idx + 1:].strip():
                    out_lines.append(("    " * indent) + s[:colon_idx + 1].strip())
                    _emit_suite(s[colon_idx + 1:].strip(), indent + 1)
                    continue
            out_lines.append(("    " * indent) + s)

    _emit_suite(src.strip(), 0)
    formatted = "\n".join(out_lines).strip()
    if not formatted or formatted == src.strip():
        return src
    try:
        compile(formatted, "<dsa_format>", "exec")
        return formatted
    except SyntaxError:
        return src


def format_dsa_code(code: str, language: str = "") -> str:
    """Ensures squashed single-line code is deterministically expanded into readable multi-line formatting."""
    if not code:
        return ""
    non_empty = [ln for ln in code.splitlines() if ln.strip()]
    needs_expand = (
        len(non_empty) == 1 and len(non_empty[0]) >= 55 and any(c in non_empty[0] for c in ("{", ";"))
    ) or (
        len(non_empty) <= 2 and any(len(ln) >= 120 and "{" in ln and ";" in ln for ln in non_empty)
    )
    if not needs_expand:
        return code

    lang = (language or "").strip().lower()
    if lang in _PYTHON_LANGS or (not lang and code.lstrip().startswith(("def ", "class ")) and "{" not in code):
        return _unflatten_python_code(code)
    if lang in _BRACE_LANGS or ("{" in code and ("}" in code or ";" in code)):
        return _unflatten_brace_code(code)
    return code


def sanitize_dsa_code(code: str, language: str = "") -> str:
    """Strips stray markdown fences, unescapes newlines, and expands squashed single-line code."""
    if not code:
        return ""
    cleaned = _FENCE_RE.sub("", code.strip()).strip()
    if "\n" not in cleaned and "\\n" in cleaned:
        cleaned = cleaned.replace("\\r\\n", "\n").replace("\\n", "\n").replace("\\t", "\t")
    elif "\\n" in cleaned:
        # Handle hybrid partial escaping outside quotes (lines starting/ending with literal \n)
        non_empty = [ln for ln in cleaned.splitlines() if ln.strip()]
        if len(non_empty) <= 2 and cleaned.count("\\n") >= 3:
            cleaned = cleaned.replace("\\r\\n", "\n").replace("\\n", "\n").replace("\\t", "\t")
    return format_dsa_code(cleaned, language=language)


def _balanced_brackets(code: str) -> Optional[str]:
    pairs = {"(": ")", "[": "]", "{": "}"}
    closing = {")": "(", "]": "[", "}": "{"}
    stack = []
    i, n = 0, len(code)
    in_str = None
    in_line_comment = False
    in_block_comment = False
    while i < n:
        ch = code[i]
        nxt = code[i + 1] if i + 1 < n else ""
        if in_line_comment:
            if ch == "\n":
                in_line_comment = False
            i += 1
            continue
        if in_block_comment:
            if ch == "*" and nxt == "/":
                in_block_comment = False
                i += 2
                continue
            i += 1
            continue
        if in_str:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == in_str:
                in_str = None
            i += 1
            continue
        if ch == "/" and nxt == "/":
            in_line_comment = True
            i += 2
            continue
        if ch == "/" and nxt == "*":
            in_block_comment = True
            i += 2
            continue
        if ch == "#":
            in_line_comment = True
            i += 1
            continue
        if ch in ("'", '"'):
            in_str = ch
            i += 1
            continue
        if ch in pairs:
            stack.append(ch)
        elif ch in closing:
            if not stack or stack[-1] != closing[ch]:
                return f"Unmatched closing '{ch}'"
            stack.pop()
        i += 1
    if stack:
        return f"Unclosed '{stack[-1]}'"
    return None


def find_dsa_code_issue(code: str, completion_mode: str, language: str) -> Optional[str]:
    """Lightweight structural check to catch truncated output, syntax errors, or leaked main()."""
    if not code or not code.strip():
        return "Empty code"
    mode = (completion_mode or "").strip().lower()
    lang = (language or "").strip().lower()

    if mode in ("marker_body", "function_only") and _MAIN_HARNESS_RE.search(code):
        return f"Unexpected main() driver inside '{mode}' output; return ONLY the required function or marker body."

    if mode in ("function_only", "class_solution", "full_program"):
        if lang in ("python", "py", "python3"):
            try:
                compile(code, "<dsa>", "exec")
            except SyntaxError as e:
                return f"Python SyntaxError at line {e.lineno}: {e.msg}"
        else:
            bal = _balanced_brackets(code)
            if bal:
                return f"Unbalanced syntax ({bal}) — code may be truncated."
    return None


def image_to_base64(image: Image.Image, format: str = "PNG") -> str:
    buffered = io.BytesIO()
    # Save as PNG; if mode is RGBA convert to RGB or preserve PNG
    if image.mode not in ("RGB", "RGBA"):
        image = image.convert("RGB")
    image.save(buffered, format=format)
    return base64.b64encode(buffered.getvalue()).decode("utf-8")


def parse_structured_json(raw_text: str) -> Optional[Dict[str, Any]]:
    """
    Robustly extracts and parses JSON from raw LLM output.
    Handles markdown code blocks, preamble, and trailing text.
    """
    if not raw_text or not raw_text.strip():
        return None

    cleaned = raw_text.strip()

    # 1. Try direct JSON parsing
    try:
        return json.loads(cleaned)
    except Exception:
        pass

    # 2. Extract from markdown code fence ```json ... ```
    match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if match:
        try:
            return json.loads(match.group(1))
        except Exception:
            pass

    # 3. Look for the first outer pair of curly braces { ... }
    first_brace = cleaned.find("{")
    last_brace = cleaned.rfind("}")
    if first_brace != -1 and last_brace != -1 and last_brace > first_brace:
        json_candidate = cleaned[first_brace:last_brace + 1]
        try:
            return json.loads(json_candidate)
        except Exception:
            # Try cleaning trailing commas
            cleaned_candidate = re.sub(r",\s*([\]}])", r"\1", json_candidate)
            try:
                return json.loads(cleaned_candidate)
            except Exception:
                pass

    return None


def parse_fallback_text(text: str) -> StructuredAnswer:
    """
    Fallback parser when a model returns non-JSON plain text.
    Extracts option letters, positions, or numerical values.
    """
    raw = text.strip()
    ans = StructuredAnswer(full_answer=raw, raw_response=raw)

    # Check for unclear screenshot
    if "unclear" in raw.lower() or "cannot read" in raw.lower():
        ans.needs_clarification = True
        ans.missing_information = raw
        return ans

    # Check for pure numerical answer
    num_match = re.fullmatch(r"[-+]?\d*\.?\d+", raw)
    if num_match:
        ans.assessment_format = AssessmentFormat.NAT
        ans.numerical_value = num_match.group(0)
        ans.full_answer = num_match.group(0)
        return ans

    # Check for option letter (e.g., "Option C: 125" or "C")
    opt_match = re.search(r"\b(?:Option\s+)?([A-D1-4])\b", raw, re.IGNORECASE)
    if opt_match:
        ans.option_label = opt_match.group(1).upper()
        # Look for the rest of text
        rem = re.sub(r"^(?:Correct\s+Answer|Option|Answer)?[:\s\-\.]*", "", raw, flags=re.IGNORECASE).strip()
        ans.full_answer = rem or ans.option_label

    return ans


class VisionProvider(ABC):
    @abstractmethod
    def analyze_images(self, images: List[Image.Image], api_key: str, model: str, timeout: int,
                       prompt: Optional[str] = None, max_tokens: int = GEN_MAX_TOKENS) -> Optional[str]:
        pass

    def analyze_image(self, image: Image.Image, api_key: str, model: str, timeout: int, prompt: Optional[str] = None) -> Optional[str]:
        return self.analyze_images([image], api_key, model, timeout, prompt=prompt)

    def get_system_prompt(self) -> str:
        return PromptEngine.get_universal_prompt()


class GeminiVisionProvider(VisionProvider):
    def analyze_images(self, images: List[Image.Image], api_key: str, model: str, timeout: int,
                       prompt: Optional[str] = None, max_tokens: int = GEN_MAX_TOKENS) -> Optional[str]:
        self._network_unreachable = False
        if not api_key:
            logger.warning("Gemini: Missing API Key.")
            return None
        try:
            active_prompt = prompt or self.get_system_prompt()
            parts = [{"text": active_prompt}]
            for img in images:
                parts.append({"inlineData": {"mimeType": "image/png", "data": image_to_base64(img)}})
            gen_cfg: Dict[str, Any] = {
                "maxOutputTokens": max_tokens,
                "temperature": GEN_TEMPERATURE,
            }
            if "ONLY raw JSON" in active_prompt or "ONLY a single JSON object" in active_prompt:
                gen_cfg["responseMimeType"] = "application/json"
            payload = {
                "contents": [{"parts": parts}],
                "generationConfig": gen_cfg,
            }
            headers = {
                "Content-Type": "application/json",
                "x-goog-api-key": api_key,
            }
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            response = requests.post(url, json=payload, headers=headers, timeout=timeout)
            if response.status_code == 200:
                data = response.json()
                if "candidates" in data and data["candidates"]:
                    content = data["candidates"][0].get("content", {})
                    raw_parts = content.get("parts") or []
                    text_parts = [
                        p.get("text", "")
                        for p in raw_parts
                        if isinstance(p, dict) and p.get("text") and not p.get("thought")
                    ]
                    if not text_parts:
                        text_parts = [p.get("text", "") for p in raw_parts if isinstance(p, dict) and p.get("text")]
                    reply = "\n".join(text_parts).strip()
                    if reply:
                        return reply
            logger.error(f"Gemini API returned status {response.status_code}: {scrub_secrets(response.text)}")
        except requests.exceptions.ConnectionError as e:
            self._network_unreachable = True
            self._last_error = "No internet connection"
            logger.warning(f"Gemini unreachable (offline): {scrub_secrets(str(e))}")
        except Exception as e:
            logger.error(f"Gemini Vision call failed: {scrub_secrets(str(e))}")
        return None


class OpenAiVisionProvider(VisionProvider):
    def analyze_images(self, images: List[Image.Image], api_key: str, model: str, timeout: int,
                       prompt: Optional[str] = None, max_tokens: int = GEN_MAX_TOKENS) -> Optional[str]:
        self._network_unreachable = False
        if not api_key:
            logger.warning("OpenAI: Missing API Key.")
            return None
        try:
            active_prompt = prompt or self.get_system_prompt()
            content = [{"type": "text", "text": active_prompt}]
            for img in images:
                content.append({
                    "type": "image_url",
                    "image_url": {"url": f"data:image/png;base64,{image_to_base64(img)}", "detail": "high"}
                })
            payload = {
                "model": model,
                "messages": [{"role": "user", "content": content}],
                "max_tokens": max_tokens,
                "temperature": GEN_TEMPERATURE
            }
            headers = {
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json"
            }
            url = "https://api.openai.com/v1/chat/completions"
            response = requests.post(url, json=payload, headers=headers, timeout=timeout)
            if response.status_code == 200:
                data = response.json()
                if "choices" in data and data["choices"]:
                    reply = data["choices"][0]["message"]["content"].strip()
                    if reply:
                        return reply
            logger.error(f"OpenAI API returned status {response.status_code}: {response.text}")
        except requests.exceptions.ConnectionError as e:
            self._network_unreachable = True
            self._last_error = "No internet connection"
            logger.warning(f"OpenAI unreachable (offline): {e}")
        except Exception as e:
            logger.error(f"OpenAI Vision call failed: {e}")
        return None


class OpenRouterVisionProvider(VisionProvider):
    def analyze_images(self, images: List[Image.Image], api_key: str, model: str, timeout: int,
                       prompt: Optional[str] = None, max_tokens: int = GEN_MAX_TOKENS) -> Optional[str]:
        self._network_unreachable = False
        if not api_key:
            logger.warning("OpenRouter: Missing API Key.")
            return None
        try:
            active_prompt = prompt or self.get_system_prompt()
            content = [{"type": "text", "text": active_prompt}]
            for img in images:
                content.append({
                    "type": "image_url",
                    "image_url": {"url": f"data:image/png;base64,{image_to_base64(img)}", "detail": "high"}
                })
            payload = {
                "model": model,
                "messages": [{"role": "user", "content": content}],
                "max_tokens": max_tokens,
                "temperature": GEN_TEMPERATURE
            }
            headers = {
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "HTTP-Referer": "https://visualanalysis.local",
                "X-Title": "NovaGhost"
            }
            url = "https://openrouter.ai/api/v1/chat/completions"
            response = requests.post(url, json=payload, headers=headers, timeout=timeout)
            if response.status_code == 200:
                data = response.json()
                if "choices" in data and data["choices"]:
                    reply = data["choices"][0]["message"]["content"].strip()
                    if reply:
                        return reply
            logger.error(f"OpenRouter API returned status {response.status_code}: {response.text}")
        except requests.exceptions.ConnectionError as e:
            self._network_unreachable = True
            self._last_error = "No internet connection"
            logger.warning(f"OpenRouter unreachable (offline): {e}")
        except Exception as e:
            logger.error(f"OpenRouter Vision call failed: {e}")
        return None


class OllamaVisionProvider(VisionProvider):
    _TEXT_ONLY_HINTS = (
        "qwen2.5-coder", "qwen3-coder", "deepseek-r1", "deepseek-coder",
        "codellama", "starcoder", "codegemma", "codestral",
    )
    _VISION_HINTS = (
        "-vl", "vl:", "llava", "moondream", "minicpm-v", "gemma3",
        "vision", "bakllava", "pixtral", "granite3.2-vision",
    )

    def __init__(self):
        self._pull_threads: dict = {}
        self._pull_status: dict = {}
        self._capabilities_cache: dict = {}
        self._thinking_cache: dict = {}
        self._last_error: str = ""

    @staticmethod
    def _strip_thinking_tags(text: str) -> str:
        cleaned = re.sub(r"<think>.*?</think>", "", text or "", flags=re.DOTALL | re.IGNORECASE)
        return cleaned.strip()

    def _inspect_model_caps(self, base_url: str, model: str) -> Tuple[Optional[bool], Optional[bool]]:
        try:
            r = requests.post(f"{base_url}/api/show", json={"name": model}, timeout=3)
            if r.status_code == 200:
                data = r.json()
                caps = [str(c).lower() for c in (data.get("capabilities") or [])]
                has_thinking = ("thinking" in caps) if caps else None
                if caps:
                    has_vision: Optional[bool] = "vision" in caps
                else:
                    model_info = data.get("model_info") or {}
                    has_vision = True if any(
                        "vision" in str(k).lower() or "projector" in str(k).lower()
                        for k in model_info.keys()
                    ) else None
                if has_thinking is not None:
                    self._thinking_cache[model] = has_thinking
                if has_vision is not None:
                    self._capabilities_cache[model] = has_vision
                return has_vision, has_thinking
        except Exception:
            pass
        return None, None

    def _is_thinking_model(self, base_url: str, model: str) -> bool:
        if model in self._thinking_cache:
            return self._thinking_cache[model]
        _, has_thinking = self._inspect_model_caps(base_url, model)
        if has_thinking is not None:
            return has_thinking
        lower = (model or "").lower()
        inferred = any(h in lower for h in ("-thinking", "deepseek-r1", "qwen3-vl", "qwen3:"))
        self._thinking_cache[model] = inferred
        return inferred

    def _is_vision_model(self, base_url: str, model: str) -> bool:
        if model in self._capabilities_cache:
            return self._capabilities_cache[model]

        has_vision, _ = self._inspect_model_caps(base_url, model)
        if has_vision is not None:
            return has_vision

        lower = (model or "").lower()
        if any(h in lower for h in self._VISION_HINTS):
            return True
        if any(h in lower for h in self._TEXT_ONLY_HINTS):
            self._capabilities_cache[model] = False
            return False
        return True

    def is_running(self, base_url: str) -> bool:
        try:
            r = requests.get(f"{base_url}/api/tags", timeout=3)
            return r.status_code == 200
        except Exception:
            return False

    def list_models(self, base_url: str) -> list:
        try:
            r = requests.get(f"{base_url}/api/tags", timeout=5)
            if r.status_code == 200:
                return [m["name"] for m in r.json().get("models", [])]
        except Exception:
            pass
        return []

    def is_model_installed(self, base_url: str, model: str) -> bool:
        installed = self.list_models(base_url)
        model_base = model.split(":")[0]
        return any(m == model or m.startswith(model_base + ":") for m in installed)

    def pull_model(self, base_url: str, model: str, status_callback=None) -> bool:
        try:
            r = requests.post(
                f"{base_url}/api/pull",
                json={"name": model, "stream": True},
                stream=True,
                timeout=600
            )
            for line in r.iter_lines():
                if not line:
                    continue
                try:
                    data = json.loads(line)
                except Exception:
                    continue
                status = data.get("status", "")
                completed = data.get("completed", 0)
                total = data.get("total", 0)
                if total and completed:
                    pct = int(completed * 100 / total)
                    msg = f"Installing {model}: {pct}%"
                else:
                    msg = f"Installing {model}: {status}"
                if status_callback:
                    status_callback(msg)
                if status == "success":
                    return True
            return True
        except Exception as e:
            logger.error(f"Ollama pull failed: {e}")
            if status_callback:
                status_callback(f"Install failed: {e}")
            return False

    def _start_pull_background(self, base_url: str, model: str) -> None:
        if model in self._pull_threads and self._pull_threads[model].is_alive():
            return
        self._pull_status[model] = f"Installing {model}..."

        def _pull():
            def _cb(msg):
                self._pull_status[model] = msg
            ok = self.pull_model(base_url, model, _cb)
            self._pull_status[model] = "done" if ok else "failed"

        t = threading.Thread(target=_pull, daemon=True)
        self._pull_threads[model] = t
        t.start()

    def analyze_images(self, images: List[Image.Image], api_key: str, model: str, timeout: int,
                       prompt: Optional[str] = None, max_tokens: int = GEN_MAX_TOKENS) -> Optional[str]:
        from config import config as _cfg
        base_url = getattr(_cfg, "OLLAMA_BASE_URL", "http://localhost:11434")

        if not self.is_running(base_url):
            self._last_error = "Ollama not running — install from ollama.com"
            logger.error(self._last_error)
            return None

        pull_st = self._pull_status.get(model, "")
        if pull_st and pull_st not in ("done", "failed"):
            self._last_error = pull_st
            return None

        if not self.is_model_installed(base_url, model):
            self._start_pull_background(base_url, model)
            self._last_error = f"Installing {model}... (first use — triple-tap again when ready)"
            return None

        self._last_error = ""
        req_timeout = max(int(timeout or 60), 120 if max_tokens > 2048 else 90)
        active_prompt = prompt or self.get_system_prompt()
        wants_json = any(
            marker in active_prompt
            for marker in ("ONLY raw JSON", "ONLY a single JSON object", "ONLY the raw JSON")
        )

        def _build_payload(with_vision: bool) -> Optional[dict]:
            if with_vision:
                msg = {
                    "role": "user",
                    "content": active_prompt,
                    "images": [image_to_base64(img) for img in images],
                }
            else:
                ocr_text = (extract_text_winrt_ocr(images) or "").strip()
                if not ocr_text:
                    self._last_error = f"{model} needs vision or OCR text (none extracted)"
                    return None
                msg = {
                    "role": "user",
                    "content": (
                        "[OCR EXTRACTED SCREEN CONTENT — USE THIS AS THE PROBLEM INPUT]\n"
                        f"{ocr_text}\n\n{active_prompt}"
                    ),
                }
            is_thinking = self._is_thinking_model(base_url, model)
            body: Dict[str, Any] = {
                "model": model,
                "messages": [msg],
                "stream": False,
                "keep_alive": "15m",
                "options": {
                    "temperature": GEN_TEMPERATURE,
                    "num_predict": max_tokens,
                    "num_ctx": 6144 if max_tokens > 2048 else 4096,
                },
            }
            if is_thinking:
                # Disable chain-of-thought flood on Qwen3-VL / R1, and avoid format="json" deadlock
                body["think"] = False
            elif wants_json:
                body["format"] = "json"
            return body

        try:
            use_vision = self._is_vision_model(base_url, model)
            payload = _build_payload(use_vision)
            if payload is None:
                return None

            r = requests.post(f"{base_url}/api/chat", json=payload, timeout=req_timeout)
            if (
                r.status_code == 400
                and use_vision
                and any(tok in r.text.lower() for tok in ("vision", "image", "does not support", "missing data"))
            ):
                self._capabilities_cache[model] = False
                payload = _build_payload(False)
                if payload is None:
                    return None
                r = requests.post(f"{base_url}/api/chat", json=payload, timeout=req_timeout)

            if r.status_code == 200:
                msg_data = r.json().get("message", {}) or {}
                content = self._strip_thinking_tags(msg_data.get("content", ""))
                if content:
                    return content
            self._last_error = f"Ollama HTTP {r.status_code}"
            logger.error(f"Ollama API returned {r.status_code}: {r.text[:200]}")
        except Exception as e:
            self._last_error = f"Ollama error: {e}"
            logger.error(f"Ollama Vision call failed: {e}")
        return None


_ollama_provider_singleton: Optional[OllamaVisionProvider] = None

def get_ollama_provider() -> OllamaVisionProvider:
    global _ollama_provider_singleton
    if _ollama_provider_singleton is None:
        _ollama_provider_singleton = OllamaVisionProvider()
    return _ollama_provider_singleton


class ApiClient:
    """Manages AI requests, JSON parsing, validation, and strict answer formatting."""

    def __init__(self, config: Config):
        self.config = config
        self.providers = {
            "gemini": GeminiVisionProvider(),
            "openai": OpenAiVisionProvider(),
            "openrouter": OpenRouterVisionProvider(),
            "ollama": get_ollama_provider()
        }
        self._last_error: str = ""
        self._last_structured_answer: Optional[StructuredAnswer] = None
        self.leetcode_kb = LeetCodeKB()

    def query_structured(self, image: Image.Image) -> Tuple[Optional[str], Optional[Union[StructuredAnswer, MultiQuestionResult]]]:
        """
        Executes query pipeline:
        1. Fast Perceptual Cache lookup (<10ms).
        2. Non-destructive image enhancement (contrast, sharpness, resolution).
        3. Deterministic OpenCV visual contour feature extraction.
        4. Structured query to active vision provider (with retry and fallback).
        5. Deterministic SymPy mathematical verification and auto-correction.
        6. Multi-question parsing and AnswerValidator refinement.
        7. Strict format generation and cache storage.
        """
        # 1. Zero-latency perceptual cache check
        cache = get_perceptual_cache()
        cached_hit = cache.lookup(image)
        if cached_hit:
            formatted_text, cached_data = cached_hit
            if "questions" in cached_data and isinstance(cached_data["questions"], list):
                q_list = [self._dict_to_structured_answer(q) for q in cached_data["questions"]]
                multi_res = MultiQuestionResult(questions=q_list, is_cached=True)
            else:
                ans = self._dict_to_structured_answer(cached_data)
                multi_res = MultiQuestionResult(questions=[ans], is_cached=True)
            self._last_structured_answer = multi_res.get_active_answer()
            logger.info("Serving answer from zero-latency perceptual cache (<10ms).")
            return formatted_text, multi_res

        errors = []
        quality = ScreenshotProcessor.assess_image_quality(image)
        enhanced_image = ScreenshotProcessor.enhance_image(image)

        # 2. Geometric contour & layout feature extraction
        layout = ScreenshotProcessor.detect_layout_and_options(enhanced_image)
        visual_features = VisualFeatureExtractor.extract_contour_features(
            enhanced_image, layout.get("detected_options")
        )
        custom_prompt = PromptEngine.get_universal_prompt(
            visual_features.get("summary") if visual_features.get("available") else None
        )

        provider_name = self.config.ACTIVE_PROVIDER.lower()
        model = self.config.ACTIVE_MODEL
        api_key = self.config.get_api_key(provider_name)

        raw_reply = None
        cloud_network_down = False
        if not api_key:
            errors.append(f"No {provider_name} key")
        else:
            provider = self.providers.get(provider_name)
            if provider:
                logger.info(f"Querying primary provider '{provider_name}' model '{model}'")
                max_attempts = 3
                for attempt in range(max_attempts):
                    raw_reply = provider.analyze_image(
                        enhanced_image, api_key, model, self.config.API_TIMEOUT, prompt=custom_prompt
                    )
                    if raw_reply:
                        break
                    if getattr(provider, "_network_unreachable", False) and provider_name != "ollama":
                        cloud_network_down = True
                        break
                    if attempt < max_attempts - 1:
                        # Exponential backoff: 0.5s, 1.0s
                        time.sleep(0.5 * (2 ** attempt))
                if not raw_reply:
                    detail = getattr(provider, "_last_error", "")
                    errors.append(detail if detail else f"{provider_name}/{model} failed")

        # Fallback provider if primary failed
        if not raw_reply and self.config.FALLBACK_ENABLED:
            fb_name = self.config.FALLBACK_PROVIDER.lower()
            fb_model = self.config.FALLBACK_MODEL
            if cloud_network_down and fb_name != "ollama":
                errors.append(f"Skipped offline {fb_name} fallback")
            else:
                fb_key = self.config.get_api_key(fb_name)
                if not fb_key:
                    errors.append(f"No {fb_name} fallback key")
                else:
                    fb_provider = self.providers.get(fb_name)
                    if fb_provider:
                        logger.warning(f"Using fallback provider: '{fb_name}' model '{fb_model}'")
                        raw_reply = fb_provider.analyze_image(
                            enhanced_image, fb_key, fb_model, self.config.API_TIMEOUT, prompt=custom_prompt
                        )
                        if not raw_reply:
                            detail = getattr(fb_provider, "_last_error", "")
                            errors.append(detail if detail else f"{fb_name}/{fb_model} failed")

        # Automatic local Ollama failover when internet or cloud providers fail
        if not raw_reply:
            skip_models = []
            if provider_name == "ollama":
                skip_models.append(model)
            if self.config.FALLBACK_ENABLED and self.config.FALLBACK_PROVIDER.lower() == "ollama":
                skip_models.append(self.config.FALLBACK_MODEL)
            offline_reply, _, _, offline_model = self._try_offline_ollama(
                [enhanced_image], custom_prompt, self.config.API_TIMEOUT,
                max_tokens=GEN_MAX_TOKENS, for_dsa=False, exclude_models=skip_models,
            )
            if offline_reply:
                raw_reply = offline_reply
                logger.info(f"Served aptitude response via offline local Ollama '{offline_model}'.")

        if not raw_reply:
            self._last_error = " | ".join(errors)
            logger.error(f"All providers failed: {self._last_error}")
            return None, None

        # Parse reply
        parsed_json = parse_structured_json(raw_reply)

        # 3. Multi-Question Detection and Parsing
        if parsed_json and "questions" in parsed_json and isinstance(parsed_json["questions"], list):
            sub_q_list = []
            for q_data in parsed_json["questions"]:
                ans = self._build_answer_from_dict(q_data, raw_reply)
                self._apply_sympy_correction(ans)
                validated_ans = AnswerValidator.validate_and_refine(ans, quality_metadata=quality)
                sub_q_list.append(validated_ans)

            multi_res = MultiQuestionResult(questions=sub_q_list)
            self._last_structured_answer = multi_res.get_active_answer()
            strict_text = multi_res.to_strict_format()

            # Store in perceptual cache
            cache.store(image, strict_text, {"questions": [q.__dict__ for q in sub_q_list]})
            return strict_text, multi_res

        # 4. Single-Question Parsing
        if parsed_json:
            ans = self._build_answer_from_dict(parsed_json, raw_reply)
        else:
            logger.warning("Model did not return JSON — falling back to text parsing.")
            ans = parse_fallback_text(raw_reply)

        self._apply_sympy_correction(ans)

        # Validate and refine answer
        validated_ans = AnswerValidator.validate_and_refine(ans, quality_metadata=quality)
        self._last_structured_answer = validated_ans
        multi_res = MultiQuestionResult(questions=[validated_ans])

        # Generate strict format text and cache
        strict_text = validated_ans.to_strict_format()
        cache.store(image, strict_text, validated_ans.__dict__)
        return strict_text, multi_res

    def _dsa_candidates(self) -> List[Tuple[str, str]]:
        """Ordered (provider, model) list for DSA coding, upgrading lite models automatically."""
        raw_dsa_prov = (getattr(self.config, "DSA_PROVIDER", "") or "").strip().lower()
        dsa_model = (getattr(self.config, "DSA_MODEL", "") or self.config.ACTIVE_MODEL).strip()
        if "/" in dsa_model and not raw_dsa_prov:
            maybe_prov, rest = dsa_model.split("/", 1)
            if maybe_prov.lower() in {"gemini", "openai", "openrouter", "ollama"} and rest.strip():
                raw_dsa_prov = maybe_prov.lower()
                dsa_model = rest.strip()
        if not raw_dsa_prov and ":" in dsa_model and self.config.ACTIVE_PROVIDER.lower() != "openrouter":
            dsa_prov = "ollama"
        else:
            dsa_prov = raw_dsa_prov or self.config.ACTIVE_PROVIDER.lower()
        candidates: List[Tuple[str, str]] = []

        if not getattr(self.config, "DSA_MODEL", "") and dsa_prov == "gemini" and "lite" in dsa_model.lower():
            candidates.append(("gemini", "gemini-2.5-pro"))
            candidates.append(("gemini", "gemini-2.5-flash"))

        candidates.append((dsa_prov, dsa_model))

        if self.config.FALLBACK_ENABLED:
            candidates.append((self.config.FALLBACK_PROVIDER.lower(), self.config.FALLBACK_MODEL))

        seen = set()
        ordered: List[Tuple[str, str]] = []
        for item in candidates:
            if item[0] and item[1] and item not in seen:
                seen.add(item)
                ordered.append(item)
        return ordered

    def _parse_dsa_reply(self, raw_reply: str) -> CodeAnswer:
        parsed = parse_structured_json(raw_reply)
        if isinstance(parsed, dict) and "code" in parsed:
            lang = str(parsed.get("language") or self.config.DEFAULT_DSA_LANGUAGE)
            return CodeAnswer(
                language=lang,
                code=sanitize_dsa_code(str(parsed.get("code") or ""), language=lang),
                completion_mode=str(parsed.get("completion_mode") or ""),
                detected_signature=str(parsed.get("detected_signature") or ""),
                needs_clarification=bool(parsed.get("needs_clarification", False)),
                missing_information=parsed.get("missing_information"),
            )
        logger.warning("DSA reply was not JSON — treating whole reply as code.")
        return CodeAnswer(
            language=self.config.DEFAULT_DSA_LANGUAGE,
            code=sanitize_dsa_code(raw_reply, language=self.config.DEFAULT_DSA_LANGUAGE),
        )

    def _try_offline_ollama(
        self,
        images: List[Image.Image],
        prompt: str,
        timeout: int,
        max_tokens: int = GEN_MAX_TOKENS,
        for_dsa: bool = False,
        exclude_models: Optional[List[str]] = None,
    ) -> Tuple[Optional[str], Optional[VisionProvider], str, str]:
        """Auto-failover to best locally installed Ollama model when cloud/internet is unavailable."""
        if not getattr(self.config, "AUTO_OFFLINE_FALLBACK", True):
            return None, None, "", ""
        ollama = self.providers.get("ollama")
        if not isinstance(ollama, OllamaVisionProvider) or not hasattr(ollama, "list_models"):
            return None, None, "", ""
        base_url = getattr(self.config, "OLLAMA_BASE_URL", "http://localhost:11434")
        if not ollama.is_running(base_url):
            return None, None, "", ""
        installed = ollama.list_models(base_url) or []
        if not installed:
            return None, None, "", ""

        preferred_order = (
            [
                "qwen2.5-coder:14b", "qwen2.5-coder:7b", "qwen3-vl:8b", "qwen2.5vl:7b",
                "qwen3:8b", "deepseek-r1:8b", "qwen3-vl:4b", "gemma3:4b",
            ]
            if for_dsa
            else [
                "qwen3-vl:8b", "qwen2.5vl:7b", "qwen3-vl:4b", "gemma3:4b",
                "minicpm-v", "llava", "moondream",
            ]
        )
        fb_model = getattr(self.config, "FALLBACK_MODEL", "").strip()
        if not for_dsa and getattr(self.config, "FALLBACK_PROVIDER", "").lower() == "ollama" and fb_model:
            preferred_order = [fb_model] + preferred_order

        chosen: List[str] = []
        seen = set(exclude_models or [])
        for pref in preferred_order:
            pref_base = pref.split(":")[0]
            for inst in installed:
                if (inst == pref or inst.startswith(pref_base + ":")) and inst not in seen:
                    seen.add(inst)
                    chosen.append(inst)
        for inst in installed:
            if inst not in seen and (for_dsa or ollama._is_vision_model(base_url, inst)):
                seen.add(inst)
                chosen.append(inst)

        for cand_model in chosen:
            logger.warning(f"Auto offline failover -> Ollama '{cand_model}'")
            reply = ollama.analyze_images(
                images, "local", cand_model, timeout, prompt=prompt, max_tokens=max_tokens
            )
            if reply:
                return reply, ollama, "local", cand_model
        return None, None, "", ""

    def query_dsa(self, images: List[Image.Image]) -> Optional[CodeAnswer]:
        """Solves a DSA problem spanning one or more screenshots; None on total failure."""
        if not images:
            self._last_error = "No images"
            return None
        enhanced_images = [ScreenshotProcessor.enhance_for_code(img) for img in images]

        kb_match = None
        if (
            getattr(self.config, "DSA_KB_ENABLED", True)
            and self.leetcode_kb.is_available()
            and any(im.size[0] >= 32 and im.size[1] >= 32 for im in enhanced_images)
        ):
            ocr_text = extract_text_winrt_ocr(enhanced_images)
            if ocr_text:
                kb_match = self.leetcode_kb.find_best_match(
                    ocr_text, language=self.config.DEFAULT_DSA_LANGUAGE
                )
                if kb_match:
                    logger.info(
                        f"LeetCodeKB matched #{kb_match.problem_id} {kb_match.title} "
                        f"(score={kb_match.score:.2f})"
                    )

        prompt = PromptEngine.get_dsa_prompt(
            len(enhanced_images),
            self.config.DEFAULT_DSA_LANGUAGE,
            kb_reference=kb_match,
        )
        timeout = max(int(getattr(self.config, "DSA_TIMEOUT", 60) or 60), int(self.config.API_TIMEOUT))
        errors = []
        raw_reply = None
        winning_provider = None
        winning_key = ""
        winning_model = ""
        cloud_network_down = False

        tried_ollama_models: List[str] = []
        for idx, (prov_name, model) in enumerate(self._dsa_candidates()):
            if cloud_network_down and prov_name != "ollama":
                errors.append(f"Skipped offline {prov_name}/{model}")
                continue
            api_key = self.config.get_api_key(prov_name)
            if not api_key:
                errors.append(f"No {prov_name} key")
                continue
            provider = self.providers.get(prov_name)
            if not provider:
                continue
            logger.info(f"DSA query: provider '{prov_name}' model '{model}' ({len(enhanced_images)} images)")
            max_attempts = 3 if idx == 0 else 1
            for attempt in range(max_attempts):
                raw_reply = provider.analyze_images(
                    enhanced_images, api_key, model, timeout,
                    prompt=prompt, max_tokens=GEN_MAX_TOKENS_DSA
                )
                if raw_reply:
                    winning_provider, winning_key, winning_model = provider, api_key, model
                    break
                if getattr(provider, "_network_unreachable", False) and prov_name != "ollama":
                    cloud_network_down = True
                    break
                if attempt < max_attempts - 1:
                    time.sleep(0.5 * (2 ** attempt))
            if raw_reply:
                break
            if prov_name == "ollama":
                tried_ollama_models.append(model)
            detail = getattr(provider, "_last_error", "")
            errors.append(detail if detail else f"{prov_name}/{model} failed")

        if not raw_reply:
            offline_reply, off_prov, off_key, off_model = self._try_offline_ollama(
                enhanced_images, prompt, timeout,
                max_tokens=GEN_MAX_TOKENS_DSA, for_dsa=True, exclude_models=tried_ollama_models,
            )
            if offline_reply:
                raw_reply = offline_reply
                winning_provider, winning_key, winning_model = off_prov, off_key, off_model
                logger.info(f"DSA solved via offline local Ollama '{off_model}'.")

        if not raw_reply:
            if kb_match is not None and kb_match.score >= 2.0 and kb_match.code:
                logger.warning(
                    f"All providers failed; serving offline LeetCodeKB match #{kb_match.problem_id}."
                )
                return CodeAnswer(
                    language=kb_match.code_language or self.config.DEFAULT_DSA_LANGUAGE,
                    code=sanitize_dsa_code(kb_match.code),
                    completion_mode="kb_offline",
                    detected_signature=f"#{kb_match.problem_id} {kb_match.title}",
                )
            self._last_error = " | ".join(errors)
            logger.error(f"DSA: all providers failed: {self._last_error}")
            return None

        ans = self._parse_dsa_reply(raw_reply)
        if not ans.needs_clarification and ans.code.strip() and winning_provider is not None:
            issue = find_dsa_code_issue(ans.code, ans.completion_mode, ans.language)
            if issue:
                logger.warning(f"DSA structural check triggered repair ({issue})")
                repair_prompt = PromptEngine.get_dsa_repair_prompt(
                    len(enhanced_images),
                    ans.language or self.config.DEFAULT_DSA_LANGUAGE,
                    issue,
                    completion_mode=ans.completion_mode,
                    detected_signature=ans.detected_signature,
                )
                repaired_raw = winning_provider.analyze_images(
                    enhanced_images, winning_key, winning_model, timeout,
                    prompt=repair_prompt, max_tokens=GEN_MAX_TOKENS_DSA,
                )
                if repaired_raw:
                    repaired = self._parse_dsa_reply(repaired_raw)
                    if repaired.code.strip() and not find_dsa_code_issue(
                        repaired.code, repaired.completion_mode or ans.completion_mode, repaired.language or ans.language
                    ):
                        return repaired
        return ans

    def _dict_to_structured_answer(self, d: Dict[str, Any]) -> StructuredAnswer:
        """Reconstructs StructuredAnswer from dictionary cleanly."""
        return StructuredAnswer(
            question_category=QuestionCategory(d.get("question_category", QuestionCategory.NUMERICAL_APTITUDE)),
            subcategory=str(d.get("subcategory", "General")),
            assessment_format=AssessmentFormat(d.get("assessment_format", AssessmentFormat.MCQ)),
            is_image_options=bool(d.get("is_image_options", False)),
            option_label=d.get("option_label"),
            option_index=d.get("option_index"),
            total_options=int(d.get("total_options", 4)),
            selected_options=d.get("selected_options", []),
            numerical_value=d.get("numerical_value"),
            full_answer=str(d.get("full_answer", "")),
            question_text=str(d.get("question_text", "")),
            orientation=str(d.get("orientation", "horizontal")),
            position_from_left=d.get("position_from_left"),
            position_from_right=d.get("position_from_right"),
            grid_row=d.get("grid_row"),
            grid_col=d.get("grid_col"),
            confidence=float(d.get("confidence", 0.95)),
            needs_clarification=bool(d.get("needs_clarification", False)),
            missing_information=d.get("missing_information")
        )

    def query_image(self, image: Image.Image) -> Optional[str]:
        """Backward-compatible query returning formatted answer string."""
        formatted_text, _ = self.query_structured(image)
        return formatted_text

    def query(self, image: Image.Image) -> Optional[str]:
        return self.query_image(image)

    def _apply_sympy_correction(self, ans: StructuredAnswer) -> None:
        """
        Deterministic SymPy cross-check for numerical aptitude answers.
        Overrides the model's value ONLY when a deterministic relationship is
        detected in the question text AND it yields a value that differs from
        what the model returned — and logs every such override. The model's
        answer is left untouched in all other cases, so a correct answer is
        never silently replaced by a guess.
        """
        if ans.question_category != QuestionCategory.NUMERICAL_APTITUDE or not ans.full_answer:
            return
        current = ans.numerical_value or ans.full_answer
        problem_text = ans.question_text or ans.full_answer
        corrected_val, was_corrected = SymPyMathEngine.verify_and_correct(problem_text, current)
        if was_corrected and corrected_val and str(corrected_val).strip() != str(current).strip():
            logger.info(f"SymPy deterministic override: '{current}' -> '{corrected_val}'")
            ans.numerical_value = corrected_val

    def _build_answer_from_dict(self, data: Dict[str, Any], raw_text: str) -> StructuredAnswer:
        from engine.schemas import QuestionCategory, AssessmentFormat
        cat_str = str(data.get("question_category", "")).lower()
        if "data" in cat_str or "chart" in cat_str or "graph" in cat_str:
            category = QuestionCategory.DATA_INTERPRETATION
        elif "non_verbal" in cat_str or "figure" in cat_str or "matrix" in cat_str:
            category = QuestionCategory.NON_VERBAL_REASONING
        elif "logic" in cat_str:
            category = QuestionCategory.LOGICAL_REASONING
        elif "verbal" in cat_str or "english" in cat_str:
            category = QuestionCategory.ENGLISH_VERBAL
        elif "tech" in cat_str or "computer" in cat_str:
            category = QuestionCategory.TECHNICAL_KNOWLEDGE
        else:
            category = QuestionCategory.NUMERICAL_APTITUDE

        fmt_str = str(data.get("assessment_format", "MCQ")).upper()
        if fmt_str == "NAT":
            fmt = AssessmentFormat.NAT
        elif fmt_str == "MSQ":
            fmt = AssessmentFormat.MSQ
        elif fmt_str == "IMAGE_OPTIONS" or data.get("is_image_options"):
            fmt = AssessmentFormat.IMAGE_OPTIONS
        else:
            fmt = AssessmentFormat.MCQ

        ans = StructuredAnswer(
            question_category=category,
            subcategory=str(data.get("subcategory", "General")),
            assessment_format=fmt,
            is_image_options=bool(data.get("is_image_options", fmt == AssessmentFormat.IMAGE_OPTIONS)),
            option_label=str(data["option_label"]).strip() if data.get("option_label") is not None else None,
            option_index=int(data["option_index"]) if data.get("option_index") is not None else None,
            total_options=int(data.get("total_options") or 4),
            selected_options=data.get("selected_options") or [],
            numerical_value=str(data["numerical_value"]).strip() if data.get("numerical_value") is not None else None,
            full_answer=str(data.get("full_answer") or data.get("numerical_value") or data.get("option_label") or "").strip(),
            question_text=str(data.get("question_text") or "").strip(),
            orientation=str(data.get("orientation", "horizontal")),
            position_from_left=data.get("position_from_left"),
            position_from_right=data.get("position_from_right"),
            grid_row=data.get("grid_row"),
            grid_col=data.get("grid_col"),
            confidence=float(data.get("confidence", 0.95)),
            needs_clarification=bool(data.get("needs_clarification", False)),
            missing_information=data.get("missing_information"),
            raw_response=raw_text
        )
        return ans

    def _clean_response(self, ai_response: str) -> str:
        """Deprecated legacy cleaner kept for backward compatibility."""
        return ai_response.strip()


APIHandler = ApiClient
