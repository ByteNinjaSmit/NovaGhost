"""
NovaGhost — DSA code overlay.
Persistent, focus-safe, capture-excluded Tk window showing the generated solution code.
Never activates or steals foreground focus on show, recall, hide, scroll, drag, or button click.
"""

from collections import deque
import ctypes
import logging
import sys
import tkinter as tk
from typing import Callable, Optional

from config import Config
from engine.win_stealth import (
    DEFAULT_OVERLAY_ALPHA,
    IS_WIN32,
    apply_stealth_styles,
    bind_no_focus_text,
    copy_to_clipboard_win32,
    cursor_in_window,
    get_default_guard,
    is_window_visible,
    prepare_no_activate_toplevel,
    scrub_tk_focus,
    set_overlay_visible,
    show_no_activate,
    uninstall_subclass,
)

logger = logging.getLogger(__name__)

BG_DARK = "#0E1017"
CARD_BG = "#161922"
ACCENT = "#6366F1"
TEXT_WHITE = "#F3F4F6"
TEXT_DIM = "#9CA3AF"
SUCCESS = "#10B981"

WM_MOUSEWHEEL = 0x020A
WM_MOUSEHWHEEL = 0x020E
VK_SHIFT = 0x10


class CodeOverlayWindow:
    """Persistent singleton code window with Win32 no-activate + capture-exclusion."""

    def __init__(self, config: Config, parent=None, on_clear: Optional[Callable[[], None]] = None):
        self.config = config
        self.parent = parent
        self.on_clear = on_clear
        self.root: Optional[tk.Toplevel] = None
        self._hwnd: int = 0
        self._text: Optional[tk.Text] = None
        self._badge: Optional[tk.Label] = None
        self._copy_btn: Optional[tk.Button] = None
        self._code = ""
        self._language = ""
        self._drag = (0, 0)
        self._resize_origin = (0, 0, 0, 0)
        self._click_through = bool(getattr(config, "CODE_CLICK_THROUGH", False))
        self._visible = False
        self._mapped = False
        self._wheel_listener = None
        self._fg_tick_id = None
        self._scroll_queue = deque()

    def scroll_lines(self, lines: int) -> None:
        self._run(self._window.scroll_lines, lines)

    def prewarm(self) -> None:
        """Creates and maps the overlay once at alpha=0 so later show/hide never calls ShowWindow."""
        if self.root is not None and self.root.winfo_exists():
            return
        self._build()
        if IS_WIN32 and self._hwnd and not self._mapped:
            set_overlay_visible(self._hwnd, False, alpha=self._alpha_byte(), click_through=self._click_through)
            show_no_activate(
                self._hwnd,
                exclude_capture=not self.config.DISABLE_CAPTURE_PROTECTION,
            )
            set_overlay_visible(self._hwnd, False, alpha=self._alpha_byte(), click_through=self._click_through)
            self._mapped = True

    def _alpha_byte(self) -> int:
        opacity = getattr(self.config, "CODE_OVERLAY_OPACITY", 0.50)
        try:
            val = int(round(float(opacity) * 255))
            return max(40, min(255, val))
        except Exception:
            return 128

    def _default_geometry(self) -> str:
        sw = max(1024, self.root.winfo_screenwidth())
        sh = max(720, self.root.winfo_screenheight())
        x = int(getattr(self.config, "INJECT_X", 80))
        y = int(getattr(self.config, "INJECT_Y", 80))
        w = max(720, sw // 2)
        h = max(480, min(int(sh * 0.75), sh - y - 40))
        return f"{w}x{h}+{x}+{y}"

    def has_content(self) -> bool:
        return bool(self._code)

    def _build(self) -> None:
        self.root = tk.Toplevel(self.parent) if self.parent else tk.Tk()
        # Withdraw immediately BEFORE first paint so Tk never flash-activates on creation.
        self.root.withdraw()
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.config(bg=BG_DARK)
        self.root.geometry(self._default_geometry())

        border = tk.Frame(self.root, bg=ACCENT, padx=2, pady=2)
        border.pack(fill="both", expand=True)
        main = tk.Frame(border, bg=BG_DARK, padx=10, pady=8)
        main.pack(fill="both", expand=True)

        header = tk.Frame(main, bg=BG_DARK, cursor="fleur")
        header.pack(fill="x", pady=(0, 6))
        self._badge = tk.Label(header, text="CODE  ⋮⋮", font=("Segoe UI", 9, "bold"), fg=SUCCESS, bg=BG_DARK, cursor="fleur")
        self._badge.pack(side="left")

        btns = tk.Frame(header, bg=BG_DARK)
        btns.pack(side="right")

        def make_btn(label, cmd):
            b = tk.Button(
                btns, text=label, font=("Segoe UI", 8), fg=TEXT_DIM, bg=CARD_BG,
                activebackground=ACCENT, activeforeground="#FFFFFF",
                bd=0, padx=8, pady=1, cursor="hand2", takefocus=0, command=cmd,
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

        # Bottom resize strip + bottom-right corner grip (packed before body so edges stay visible)
        footer = tk.Frame(main, bg=BG_DARK, height=14, cursor="sb_v_double_arrow")
        footer.pack(side="bottom", fill="x", pady=(4, 0))
        footer.pack_propagate(False)
        self._grip = tk.Label(
            footer, text="⌟", font=("Segoe UI", 10, "bold"), fg=ACCENT, bg=BG_DARK,
            cursor="size_nw_se", takefocus=0,
        )
        self._grip.pack(side="right")
        footer.bind("<ButtonPress-1>", lambda e: self._resize_start(e, axis="y"))
        footer.bind("<B1-Motion>", lambda e: self._resize_move(e, axis="y"))
        self._grip.bind("<ButtonPress-1>", lambda e: self._resize_start(e, axis="xy"))
        self._grip.bind("<B1-Motion>", lambda e: self._resize_move(e, axis="xy"))

        right_edge = tk.Frame(main, bg=BG_DARK, width=5, cursor="sb_h_double_arrow")
        right_edge.pack(side="right", fill="y")
        right_edge.pack_propagate(False)
        right_edge.bind("<ButtonPress-1>", lambda e: self._resize_start(e, axis="x"))
        right_edge.bind("<B1-Motion>", lambda e: self._resize_move(e, axis="x"))

        body = tk.Frame(main, bg=CARD_BG)
        body.pack(fill="both", expand=True)
        vbar = tk.Scrollbar(body, orient="vertical", takefocus=0)
        hbar = tk.Scrollbar(body, orient="horizontal", takefocus=0)
        self._text = tk.Text(
            body, font=("Consolas", 11), fg=TEXT_WHITE, bg=CARD_BG, insertbackground=TEXT_WHITE,
            wrap="none", bd=0, padx=8, pady=6, undo=False, takefocus=0,
            highlightthickness=0, cursor="arrow",
            yscrollcommand=vbar.set, xscrollcommand=hbar.set,
        )
        vbar.config(command=self._text.yview)
        hbar.config(command=self._text.xview)
        vbar.pack(side="right", fill="y")
        hbar.pack(side="bottom", fill="x")
        self._text.pack(side="left", fill="both", expand=True)
        self._text.bind("<MouseWheel>", lambda e: self._text.yview_scroll(int(-e.delta / 120), "units") or "break")
        self._text.bind("<Shift-MouseWheel>", lambda e: self._text.xview_scroll(int(-e.delta / 120), "units") or "break")

        bind_no_focus_text(self._text)
        scrub_tk_focus(self.root)

        self._hwnd = prepare_no_activate_toplevel(
            self.root,
            exclude_capture=not self.config.DISABLE_CAPTURE_PROTECTION,
            click_through=self._click_through,
        )
        self._start_wheel_hook()
        self._schedule_fg_tick()

    def _schedule_fg_tick(self) -> None:
        if self.root is None:
            return
        try:
            if not self.root.winfo_exists():
                return
            guard = get_default_guard()
            guard.capture_external_foreground()
            if self._hwnd:
                guard.restore_if_stolen(self._hwnd)
            while self._scroll_queue:
                steps, horiz = self._scroll_queue.popleft()
                self._scroll_units(steps, horiz)
            self._fg_tick_id = self.root.after(30 if self._visible else 250, self._schedule_fg_tick)
        except Exception:
            pass

    def _start_wheel_hook(self) -> None:
        """Scrolls the code box without focus and suppresses wheel leak to the browser underneath."""
        if not IS_WIN32 or not self._hwnd or self._wheel_listener is not None:
            return
        try:
            from pynput import mouse as _ms

            def _filter(msg, data):
                if msg not in (WM_MOUSEWHEEL, WM_MOUSEHWHEEL):
                    return True
                if not self._visible or not self._hwnd or not is_window_visible(self._hwnd):
                    return True
                x, y = int(data.pt.x), int(data.pt.y)
                if not cursor_in_window(self._hwnd, x, y):
                    return True
                raw_delta = ctypes.c_short((data.mouseData >> 16) & 0xFFFF).value
                steps = -3 if raw_delta > 0 else 3
                horiz = (msg == WM_MOUSEHWHEEL) or bool(
                    ctypes.windll.user32.GetAsyncKeyState(VK_SHIFT) & 0x8000
                )
                self._scroll_queue.append((steps, horiz))
                if self._wheel_listener is not None:
                    self._wheel_listener.suppress_event()
                return False

            self._wheel_listener = _ms.Listener(win32_event_filter=_filter)
            self._wheel_listener.daemon = True
            self._wheel_listener.start()
        except Exception as e:
            logger.debug(f"Hover wheel hook unavailable: {e}")
            self._wheel_listener = None

    def _stop_wheel_hook(self) -> None:
        if self._wheel_listener is not None:
            try:
                self._wheel_listener.stop()
            except Exception:
                pass
            self._wheel_listener = None

    def _scroll_units(self, steps: int, horizontal: bool) -> None:
        if self._text is None:
            return
        try:
            if horizontal:
                self._text.xview_scroll(steps, "units")
            else:
                self._text.yview_scroll(steps, "units")
        except Exception:
            pass

    def _drag_start(self, event) -> None:
        get_default_guard().capture_external_foreground()
        self._drag = (event.x_root - self.root.winfo_x(), event.y_root - self.root.winfo_y())

    def _drag_move(self, event) -> None:
        self.root.geometry(f"+{event.x_root - self._drag[0]}+{event.y_root - self._drag[1]}")
        get_default_guard().restore_if_stolen(self._hwnd)

    def _resize_start(self, event, axis: str = "xy") -> None:
        get_default_guard().capture_external_foreground()
        self._resize_origin = (
            event.x_root,
            event.y_root,
            self.root.winfo_width(),
            self.root.winfo_height(),
        )

    def _resize_move(self, event, axis: str = "xy") -> None:
        x0, y0, w0, h0 = self._resize_origin
        new_w = max(380, w0 + (event.x_root - x0)) if "x" in axis else w0
        new_h = max(240, h0 + (event.y_root - y0)) if "y" in axis else h0
        self.root.geometry(f"{new_w}x{new_h}")
        get_default_guard().restore_if_stolen(self._hwnd)

    def copy(self) -> None:
        if not self.has_content():
            return
        self._copy()

    def _copy(self) -> None:
        try:
            get_default_guard().capture_external_foreground()
            if not copy_to_clipboard_win32(self._code) and self.root is not None:
                self.root.clipboard_clear()
                self.root.clipboard_append(self._code)
            if self._copy_btn is not None and self.root is not None:
                self._copy_btn.config(text="Copied", fg=SUCCESS)
                self.root.after(1200, lambda: self._copy_btn.config(text="Copy", fg=TEXT_DIM))
            get_default_guard().restore_if_stolen(self._hwnd)
        except Exception as e:
            logger.debug(f"Copy error: {e}")

    def _show_window(self) -> None:
        if self.root is None:
            return
        self._visible = True
        if IS_WIN32 and self._hwnd:
            guard = get_default_guard()
            guard.capture_external_foreground()
            if not self._mapped:
                show_no_activate(
                    self._hwnd,
                    exclude_capture=not self.config.DISABLE_CAPTURE_PROTECTION,
                )
                self._mapped = True
            set_overlay_visible(
                self._hwnd,
                True,
                alpha=self._alpha_byte(),
                click_through=self._click_through,
            )
            guard.restore_if_stolen(self._hwnd)
        else:
            self.root.deiconify()
        if self._fg_tick_id is not None:
            try:
                self.root.after_cancel(self._fg_tick_id)
            except Exception:
                pass
            self._fg_tick_id = self.root.after(30, self._schedule_fg_tick)

    def set_click_through(self, enabled: bool) -> None:
        self._click_through = bool(enabled)
        if IS_WIN32 and self._hwnd:
            apply_stealth_styles(
                self._hwnd,
                exclude_capture=not self.config.DISABLE_CAPTURE_PROTECTION,
                click_through=self._click_through if self._visible else True,
            )

    def toggle_click_through(self) -> None:
        self.set_click_through(not self._click_through)

    def adjust_opacity(self, delta: float) -> float:
        cur = float(getattr(self.config, "CODE_OVERLAY_OPACITY", 0.50))
        new_op = round(max(0.20, min(1.00, cur + delta)), 2)
        self.config.CODE_OVERLAY_OPACITY = new_op
        if IS_WIN32 and self._hwnd and self._visible:
            set_overlay_visible(
                self._hwnd,
                True,
                alpha=self._alpha_byte(),
                click_through=self._click_through,
            )
            get_default_guard().restore_if_stolen(self._hwnd)
        elif self.root is not None and not IS_WIN32:
            try:
                self.root.attributes("-alpha", new_op)
            except Exception:
                pass
        return new_op

    def show(self, code: str, language: str, badge_hint: str = "") -> None:
        try:
            if self.root is None or not self.root.winfo_exists():
                self._build()
            self._code = code
            self._language = language
            lang_lbl = (language or "code").upper()
            hint_lbl = f" · {badge_hint.upper()}" if badge_hint else ""
            self._badge.config(text=f"{lang_lbl}{hint_lbl}  ⋮⋮")
            self._text.config(state="normal")
            self._text.delete("1.0", "end")
            self._text.insert("1.0", code)
            self._text.config(state="disabled")
            self._show_window()
        except Exception as e:
            logger.error(f"Code overlay show failed: {e}")

    def hide(self) -> None:
        self._visible = False
        if self.root is not None:
            if IS_WIN32 and self._hwnd:
                set_overlay_visible(
                    self._hwnd,
                    False,
                    alpha=self._alpha_byte(),
                    click_through=self._click_through,
                )
                get_default_guard().restore_if_stolen(self._hwnd)
            else:
                self.root.withdraw()

    def recall(self) -> None:
        if self.root is not None and self.has_content():
            self._show_window()

    def is_visible(self) -> bool:
        if self.root is None or not self.has_content() or not self._visible:
            return False
        if IS_WIN32 and self._hwnd:
            return is_window_visible(self._hwnd)
        return self.root.state() != "withdrawn"

    def scroll_lines(self, lines: int) -> None:
        if self._visible and self.has_content():
            self._scroll_units(lines, horizontal=False)
            get_default_guard().restore_if_stolen(self._hwnd)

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

    def destroy(self) -> None:
        self._stop_wheel_hook()
        if self._fg_tick_id and self.root is not None:
            try:
                self.root.after_cancel(self._fg_tick_id)
            except Exception:
                pass
            self._fg_tick_id = None
        if self._hwnd:
            uninstall_subclass(self._hwnd)
            self._hwnd = 0
        if self.root is not None:
            try:
                self.root.destroy()
            except Exception:
                pass
            self.root = None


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

    def show(self, code: str, language: str, badge_hint: str = "") -> None:
        self._run(self._window.show, code, language, badge_hint)

    def hide(self) -> None:
        self._run(self._window.hide)

    def recall(self) -> None:
        self._run(self._window.recall)

    def scroll_lines(self, lines: int) -> None:
        if self._visible and self.has_content():
            self._scroll_units(lines, horizontal=False)
            get_default_guard().restore_if_stolen(self._hwnd)

    def clear(self) -> None:
        self._run(self._window.clear)

    def toggle_hide(self, on_done: Optional[Callable[[str], None]] = None) -> None:
        def _toggle():
            if self._window.is_visible():
                self._window.hide()
                state = "hidden"
            elif self._window.has_content():
                self._window.recall()
                state = "shown"
            else:
                state = "empty"
            if on_done:
                on_done(state)
        self._run(_toggle)

    def toggle_click_through(self, on_done: Optional[Callable[[bool], None]] = None) -> None:
        def _toggle():
            self._window.toggle_click_through()
            if on_done:
                on_done(self._window._click_through)
        self._run(_toggle)

    def adjust_opacity(self, delta: float, on_done: Optional[Callable[[float], None]] = None) -> None:
        def _adjust():
            new_op = self._window.adjust_opacity(delta)
            if on_done:
                on_done(new_op)
        self._run(_adjust)

    def copy(self, on_done: Optional[Callable[[bool], None]] = None) -> None:
        def _do_copy():
            ok = self._window.has_content()
            if ok:
                self._window.copy()
            if on_done:
                on_done(ok)
        self._run(_do_copy)

    def scroll_lines(self, lines: int) -> None:
        self._run(self._window.scroll_lines, lines)

    def prewarm(self) -> None:
        if self.parent:
            self._run(self._window.prewarm)

    def destroy(self) -> None:
        self._run(self._window.destroy)
