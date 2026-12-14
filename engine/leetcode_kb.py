"""
NovaGhost — Local LeetCode Problem & Solution Knowledge Base (SQLite FTS5).

Downloads and indexes thousands of LeetCode problems + optimal Python/C++/Java
solutions from open GitHub datasets into ~/.novaghost/kb/leetcode.db, extracts
text from DSA screenshots via Windows built-in OCR (WinRT), and provides fast
grounded algorithmic references to query_dsa().
"""

import json
import logging
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from PIL import Image

logger = logging.getLogger(__name__)

MERGED_PROBLEMS_URL = "https://raw.githubusercontent.com/neenza/leetcode-problems/master/merged_problems.json"
WALKCCC_ZIP_URL = "https://github.com/walkccc/LeetCode/archive/refs/heads/main.zip"
DEFAULT_KB_PATH = Path.home() / ".novaghost" / "kb" / "leetcode.db"

_DIR_RE = re.compile(r"^[^/]+/solutions/(\d+)\.\s*(.+?)/\1\.(py|cpp|java)$")
_TITLE_NUM_RE = re.compile(r"(?:^|\n)\s*(\d{1,4})\s*\.\s*([A-Za-z0-9][^\n]{2,80})")
_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9]{2,}")

_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "are", "you", "your",
    "return", "given", "integer", "integers", "array", "string", "class",
    "solution", "public", "static", "void", "int", "def", "self", "const",
    "vector", "list", "example", "output", "input", "constraints", "explanation",
    "write", "code", "here", "solve", "problem", "test", "case", "cases",
    "true", "false", "null", "none", "each", "all", "one", "two", "such",
    "can", "will", "not", "but", "have", "has", "may", "only", "where",
}


@dataclass
class KBMatch:
    problem_id: int
    title: str
    slug: str
    difficulty: str
    topics: str
    description: str
    constraints_text: str
    code: str
    code_language: str
    score: float


def resolve_kb_path(custom_path: Optional[Path] = None) -> Path:
    if custom_path:
        return Path(custom_path)
    if DEFAULT_KB_PATH.exists():
        return DEFAULT_KB_PATH
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        bundled = Path(meipass) / "data" / "leetcode.db"
        if bundled.exists():
            return bundled
    local_data = Path(__file__).resolve().parent.parent / "data" / "leetcode.db"
    if local_data.exists():
        return local_data
    return DEFAULT_KB_PATH


def _clean_text(val) -> str:
    if val is None:
        return ""
    if isinstance(val, list):
        return "\n".join(str(x) for x in val if x)
    txt = str(val).replace("\xa0", " ")
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = re.sub(r"[ \t]+", " ", txt)
    txt = re.sub(r"\n{3,}", "\n\n", txt)
    return txt.strip()


def build_kb_from_archives(
    problems_json_path: Path,
    walkccc_zip_path: Path,
    output_db_path: Optional[Path] = None,
) -> Dict[str, int]:
    """Builds an indexed SQLite FTS5 knowledge base from merged_problems.json + walkccc.zip."""
    out_path = Path(output_db_path or DEFAULT_KB_PATH)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_suffix(".db.tmp")
    if tmp_path.exists():
        tmp_path.unlink()

    records: Dict[int, Dict[str, str]] = {}

    if problems_json_path.exists():
        raw = json.loads(problems_json_path.read_text(encoding="utf-8"))
        questions = raw.get("questions", raw) if isinstance(raw, dict) else raw
        if isinstance(questions, list):
            for q in questions:
                if not isinstance(q, dict):
                    continue
                fid = q.get("frontend_id") or q.get("problem_id")
                try:
                    pid = int(fid)
                except (TypeError, ValueError):
                    continue
                topics = q.get("topics") or []
                topics_str = ", ".join(str(t) for t in topics) if isinstance(topics, list) else str(topics)
                records[pid] = {
                    "id": pid,
                    "slug": str(q.get("problem_slug") or "").strip(),
                    "title": str(q.get("title") or "").strip(),
                    "difficulty": str(q.get("difficulty") or "").strip(),
                    "topics": topics_str,
                    "description": _clean_text(q.get("description")),
                    "constraints_text": _clean_text(q.get("constraints")),
                    "py_code": "",
                    "cpp_code": "",
                    "java_code": "",
                }

    with zipfile.ZipFile(walkccc_zip_path, "r") as zf:
        for name in zf.namelist():
            m = _DIR_RE.match(name)
            if not m:
                continue
            pid = int(m.group(1))
            dir_title = m.group(2).strip()
            ext = m.group(3)
            code = zf.read(name).decode("utf-8", errors="replace").strip()
            rec = records.setdefault(pid, {
                "id": pid,
                "slug": re.sub(r"[^a-z0-9]+", "-", dir_title.lower()).strip("-"),
                "title": dir_title,
                "difficulty": "",
                "topics": "",
                "description": "",
                "constraints_text": "",
                "py_code": "",
                "cpp_code": "",
                "java_code": "",
            })
            if not rec["title"]:
                rec["title"] = dir_title
            rec[f"{ext}_code"] = code

    conn = sqlite3.connect(str(tmp_path))
    try:
        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE problems (
                id INTEGER PRIMARY KEY,
                slug TEXT NOT NULL,
                title TEXT NOT NULL,
                difficulty TEXT NOT NULL,
                topics TEXT NOT NULL,
                description TEXT NOT NULL,
                constraints_text TEXT NOT NULL,
                py_code TEXT NOT NULL,
                cpp_code TEXT NOT NULL,
                java_code TEXT NOT NULL
            )
        """)
        cur.execute("""
            CREATE VIRTUAL TABLE problems_fts USING fts5(
                id UNINDEXED,
                title,
                slug,
                topics,
                description,
                tokenize='porter unicode61'
            )
        """)

        rows = []
        fts_rows = []
        with_solutions = 0
        for pid in sorted(records):
            r = records[pid]
            if r["py_code"] or r["cpp_code"] or r["java_code"]:
                with_solutions += 1
            rows.append((
                pid, r["slug"], r["title"], r["difficulty"], r["topics"],
                r["description"], r["constraints_text"],
                r["py_code"], r["cpp_code"], r["java_code"],
            ))
            fts_rows.append((pid, r["title"], r["slug"].replace("-", " "), r["topics"], r["description"]))

        cur.executemany(
            "INSERT INTO problems VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            rows,
        )
        cur.executemany(
            "INSERT INTO problems_fts (id, title, slug, topics, description) VALUES (?, ?, ?, ?, ?)",
            fts_rows,
        )
        conn.commit()
        cur.execute("INSERT INTO problems_fts(problems_fts) VALUES('optimize')")
        conn.commit()
        cur.execute("VACUUM")
        conn.commit()
    finally:
        conn.close()

    os.replace(tmp_path, out_path)
    return {
        "total_problems": len(records),
        "with_solutions": with_solutions,
        "db_bytes": out_path.stat().st_size,
    }


def sync_kb_from_github(
    output_db_path: Optional[Path] = None,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> Dict[str, int]:
    """Downloads LeetCode problems & multi-language solutions from GitHub and builds leetcode.db."""
    import requests

    def _emit(msg: str) -> None:
        logger.info(msg)
        if progress_cb:
            progress_cb(msg)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        p_json = tmp_dir / "merged_problems.json"
        w_zip = tmp_dir / "walkccc.zip"

        _emit("Downloading LeetCode problem statements...")
        r1 = requests.get(MERGED_PROBLEMS_URL, timeout=60)
        r1.raise_for_status()
        p_json.write_bytes(r1.content)

        _emit("Downloading LeetCode Python/C++/Java solutions...")
        r2 = requests.get(WALKCCC_ZIP_URL, timeout=120)
        r2.raise_for_status()
        w_zip.write_bytes(r2.content)

        _emit("Indexing SQLite FTS5 knowledge base...")
        stats = build_kb_from_archives(p_json, w_zip, output_db_path=output_db_path)
        _emit(
            f"KB ready: {stats['total_problems']} problems "
            f"({stats['with_solutions']} with solutions)"
        )
        return stats


def extract_text_winrt_ocr(images: List[Image.Image], timeout: float = 4.0) -> str:
    """Uses Windows built-in WinRT OCR to extract problem/editor text with zero pip dependencies."""
    if sys.platform != "win32" or not images:
        return ""
    valid_imgs = [im for im in images[:2] if im is not None and im.size[0] >= 32 and im.size[1] >= 32]
    if not valid_imgs:
        return ""

    try:
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for idx, im in enumerate(valid_imgs):
                p = Path(tmp) / f"shot_{idx}.png"
                rgb = im.convert("RGB") if im.mode != "RGB" else im
                rgb.save(p, format="PNG")
                paths.append(str(p))

            ps_paths = "@(" + ",".join("'" + p.replace("'", "''") + "'" for p in paths) + ")"
            ps_script = (
                "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
                "Add-Type -AssemblyName System.Runtime.WindowsRuntime; "
                "$assem = ([System.WindowsRuntimeSystemExtensions].GetMethods() | "
                "Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and "
                "$_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]; "
                "function Await($op, $t) { "
                "$m = $assem.MakeGenericMethod($t); "
                "$task = $m.Invoke($null, @($op)); $task.Wait(); return $task.Result }; "
                "[void][Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]; "
                "[void][Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]; "
                "[void][Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]; "
                "[void][Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime]; "
                "$ocr = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new('en-US')); "
                "if (-not $ocr) { exit 0 }; "
                f"foreach ($p in {ps_paths}) {{ "
                "$f = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($p)) ([Windows.Storage.StorageFile]); "
                "$s = Await ($f.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream]); "
                "$dec = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($s)) ([Windows.Graphics.Imaging.BitmapDecoder]); "
                "$bmp = Await ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap]); "
                "$res = Await ($ocr.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult]); "
                "Write-Output $res.Text; "
                "$s.Dispose() }"
            )
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                creationflags=creationflags,
            )
            if proc.returncode == 0 and proc.stdout:
                return proc.stdout.strip()
    except Exception as e:
        logger.debug(f"WinRT OCR skipped: {e}")
    return ""


class LeetCodeKB:
    """Fast read-only SQLite FTS5 lookup for LeetCode problem statements & reference solutions."""

    def __init__(self, db_path: Optional[Path] = None):
        self.db_path = resolve_kb_path(db_path)

    def is_available(self) -> bool:
        return self.db_path.exists() and self.db_path.stat().st_size > 0

    @staticmethod
    def _pick_code(row: Tuple[str, str, str], language: str) -> Tuple[str, str]:
        py_code, cpp_code, java_code = row
        lang = (language or "").strip().lower()
        if lang in ("cpp", "c++", "c") and cpp_code:
            return cpp_code, "cpp"
        if lang == "java" and java_code:
            return java_code, "java"
        if lang in ("python", "python3", "py") and py_code:
            return py_code, "python"
        if py_code:
            return py_code, "python"
        if cpp_code:
            return cpp_code, "cpp"
        if java_code:
            return java_code, "java"
        return "", ""

    @staticmethod
    def _extract_query_terms(text: str) -> List[str]:
        words = [w.lower() for w in _WORD_RE.findall(text or "")]
        seen = set()
        terms = []
        for w in words:
            if w in _STOPWORDS or w in seen:
                continue
            seen.add(w)
            terms.append(w)
            if len(terms) >= 14:
                break
        return terms

    def count(self) -> int:
        if not self.is_available():
            return 0
        try:
            conn = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True)
            try:
                return int(conn.execute("SELECT COUNT(*) FROM problems").fetchone()[0])
            finally:
                conn.close()
        except Exception:
            return 0

    def find_best_match(self, text: str, language: str = "python") -> Optional[KBMatch]:
        if not text or not text.strip() or not self.is_available():
            return None
        try:
            conn = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True)
        except Exception:
            return None

        try:
            cur = conn.cursor()
            text_lower = text.lower()
            candidates: Dict[int, float] = {}

            # 1. Exact "<num>. <title>" match from screenshot header
            for m in _TITLE_NUM_RE.finditer(text):
                pid = int(m.group(1))
                guessed_title = m.group(2).strip().lower()
                row = cur.execute("SELECT title FROM problems WHERE id = ?", (pid,)).fetchone()
                if row and row[0]:
                    t_low = row[0].lower()
                    if t_low in guessed_title or guessed_title in t_low or t_low in text_lower:
                        candidates[pid] = max(candidates.get(pid, 0.0), 10.0)

            # 2. FTS5 search using sanitized tokens
            terms = self._extract_query_terms(text)
            if terms:
                fts_q = " OR ".join(f'"{t}"' for t in terms)
                rows = cur.execute(
                    "SELECT id, title, description, bm25(problems_fts, 4.0, 2.0, 1.0, 1.0) "
                    "FROM problems_fts WHERE problems_fts MATCH ? ORDER BY bm25(problems_fts) LIMIT 8",
                    (fts_q,),
                ).fetchall()
                term_set = set(terms)
                for pid, title, desc, _bm25 in rows:
                    t_low = (title or "").lower()
                    doc_words = set(_WORD_RE.findall((title or "") + " " + (desc or "").lower()))
                    overlap = len(term_set & doc_words) / max(1, min(len(term_set), 10))
                    title_bonus = 3.0 if (len(t_low) >= 4 and t_low in text_lower) else 0.0
                    score = overlap * 2.0 + title_bonus
                    candidates[int(pid)] = max(candidates.get(int(pid), 0.0), score)

            if not candidates:
                return None

            best_pid, best_score = max(candidates.items(), key=lambda kv: kv[1])
            if best_score < 1.2:
                return None

            row = cur.execute(
                "SELECT id, slug, title, difficulty, topics, description, constraints_text, "
                "py_code, cpp_code, java_code FROM problems WHERE id = ?",
                (best_pid,),
            ).fetchone()
            if not row:
                return None

            code, code_lang = self._pick_code((row[7], row[8], row[9]), language)
            if not code:
                return None

            return KBMatch(
                problem_id=row[0],
                slug=row[1],
                title=row[2],
                difficulty=row[3],
                topics=row[4],
                description=row[5],
                constraints_text=row[6],
                code=code,
                code_language=code_lang,
                score=best_score,
            )
        except Exception as e:
            logger.debug(f"LeetCodeKB lookup failed: {e}")
            return None
        finally:
            conn.close()
