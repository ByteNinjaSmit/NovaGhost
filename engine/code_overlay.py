"""
NovaGhost — DSA code overlay.
Plain, persistent, visible Tk window showing the generated solution code.
No auto-close timer; stays until hidden or cleared.
"""

import logging
import tkinter as tk
from typing import Callable, Optional
from config import Config

logger = logging.getLogger(__name__)

BG_DARK = "#0E1017"
CARD_BG = "#161922"
ACCENT = "#6366F1"
TEXT_WHITE = "#F3F4F6"
TEXT_DIM = "#9CA3AF"
SUCCESS = "#10B981"


class CodeOverlayWindow:
    """Persistent singleton code window (normal topmost Toplevel)."""

    def __init__(self, config: Config, parent=None, on_clear: Optional[Callable[[], None]] = None):
        self.config = config
        self.parent = parent
        self.on_clear = on_clear
        self.root: Optional[tk.Toplevel] = None
        self._text: Optional[tk.Text] = None
        self._badge: Optional[tk.Label] = None
        self._copy_btn: Optional[tk.Button] = None
        self._code = ""
        self._language = ""
        self._drag = (0, 0)

    def has_content(self) -> bool:
        return bool(self._code)

    def _build(self) -> None:
        self.root = tk.Toplevel(self.parent) if self.parent else tk.Tk()
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.config(bg=BG_DARK)
        self.root.geometry(f"720x480+{self.config.INJECT_X}+{self.config.INJECT_Y}")

        border = tk.Frame(self.root, bg=ACCENT, padx=1, pady=1)
        border.pack(fill="both", expand=True)
        main = tk.Frame(border, bg=BG_DARK, padx=10, pady=8)
        main.pack(fill="both", expand=True)

        header = tk.Frame(main, bg=BG_DARK)
        header.pack(fill="x", pady=(0, 6))
        self._badge = tk.Label(header, text="CODE", font=("Segoe UI", 9, "bold"), fg=SUCCESS, bg=BG_DARK)
        self._badge.pack(side="left")

        btns = tk.Frame(header, bg=BG_DARK)
        btns.pack(side="right")

        def make_btn(label, cmd):
            b = tk.Button(
                btns, text=label, font=("Segoe UI", 8), fg=TEXT_DIM, bg=CARD_BG,
                activebackground=ACCENT, activeforeground="#FFFFFF",
                bd=0, padx=8, pady=1, cursor="hand2", command=cmd,
            )
            b.pack(side="left", padx=(6, 0))
            return b

        self._copy_btn = make_btn("Copy", self._copy)
        make_btn("Hide", self.hide)
        make_btn("Clear", self.clear)

        # Drag via header
        for w in (header, self._badge):
            w.bind("<ButtonPress-1>", self._drag_start)
            w.bind("<B1-Motion>", self._drag_move)

        body = tk.Frame(main, bg=CARD_BG)
        body.pack(fill="both", expand=True)
        vbar = tk.Scrollbar(body, orient="vertical")
        hbar = tk.Scrollbar(body, orient="horizontal")
        self._text = tk.Text(
            body, font=("Consolas", 11), fg=TEXT_WHITE, bg=CARD_BG, insertbackground=TEXT_WHITE,
            wrap="none", bd=0, padx=8, pady=6, undo=False,
            yscrollcommand=vbar.set, xscrollcommand=hbar.set,
        )
        vbar.config(command=self._text.yview)
        hbar.config(command=self._text.xview)
        vbar.pack(side="right", fill="y")
        hbar.pack(side="bottom", fill="x")
        self._text.pack(side="left", fill="both", expand=True)
        self._text.bind("<MouseWheel>", lambda e: self._text.yview_scroll(int(-e.delta / 120), "units") or "break")
        self._text.bind("<Shift-MouseWheel>", lambda e: self._text.xview_scroll(int(-e.delta / 120), "units") or "break")

    def _drag_start(self, event) -> None:
        self._drag = (event.x_root - self.root.winfo_x(), event.y_root - self.root.winfo_y())

    def _drag_move(self, event) -> None:
        self.root.geometry(f"+{event.x_root - self._drag[0]}+{event.y_root - self._drag[1]}")

    def _copy(self) -> None:
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(self._code)
            self._copy_btn.config(text="Copied", fg=SUCCESS)
            self.root.after(1200, lambda: self._copy_btn.config(text="Copy", fg=TEXT_DIM))
        except Exception as e:
            logger.debug(f"Copy error: {e}")

    def show(self, code: str, language: str) -> None:
        try:
            if self.root is None or not self.root.winfo_exists():
                self._build()
            self._code = code
            self._language = language
            self._badge.config(text=(language or "code").upper())
            self._text.config(state="normal")
            self._text.delete("1.0", "end")
            self._text.insert("1.0", code)
            self._text.config(state="disabled")
            self.root.deiconify()
        except Exception as e:
            logger.error(f"Code overlay show failed: {e}")

    def hide(self) -> None:
        if self.root is not None:
            self.root.withdraw()

    def recall(self) -> None:
        if self.root is not None and self.has_content():
            self.root.deiconify()

    def is_visible(self) -> bool:
        return self.root is not None and self.has_content() and self.root.state() != "withdrawn"

    def clear(self) -> None:
        self._code = ""
        self._language = ""
        if self._text is not None:
            self._text.config(state="normal")
            self._text.delete("1.0", "end")
            self._text.config(state="disabled")
        self.hide()
        if self.on_clear:
            try:
                self.on_clear()
            except Exception as e:
                logger.debug(f"on_clear callback error: {e}")


class CodeOverlayController:
    """Thread-safe facade; marshals calls to the Tk thread via parent.after."""

    def __init__(self, config: Config, parent=None, on_clear: Optional[Callable[[], None]] = None):
        self.config = config
        self.parent = parent
        self._window = CodeOverlayWindow(config, parent=parent, on_clear=on_clear)

    def _run(self, fn, *args) -> None:
        try:
            if self.parent:
                self.parent.after(0, lambda: fn(*args))
            else:
                fn(*args)
        except Exception as e:
            logger.error(f"Code overlay dispatch failed: {e}")

    def show(self, code: str, language: str) -> None:
        self._run(self._window.show, code, language)

    def hide(self) -> None:
        self._run(self._window.hide)

    def recall(self) -> None:
        self._run(self._window.recall)

    def clear(self) -> None:
        self._run(self._window.clear)

    def toggle_hide(self) -> None:
        def _toggle():
            if self._window.is_visible():
                self._window.hide()
            else:
                self._window.recall()
        self._run(_toggle)
