"""
NovaGhost — Win32 focus-safety & window stealth helpers.

Prevents floating Tk overlays and toasts from ever stealing foreground focus,
appearing in Alt+Tab / taskbar, or showing up in screen-capture APIs.
"""

import ctypes
import logging
import os
import sys
import time
from ctypes import wintypes
from typing import Dict, Optional, Set, Tuple

logger = logging.getLogger(__name__)

IS_WIN32 = sys.platform == "win32"

# Extended window styles
GWL_EXSTYLE = -20
GWLP_WNDPROC = -4
WS_EX_TOPMOST = 0x00000008
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000

# SetWindowDisplayAffinity
WDA_MONITOR = 0x00000001
WDA_EXCLUDEFROMCAPTURE = 0x00000011

# Layered window alpha
LWA_ALPHA = 0x00000002
DEFAULT_OVERLAY_ALPHA = 235

# ShowWindow / SetWindowPos
SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
HWND_TOPMOST = -1
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW = 0x0040
GA_ROOT = 2

# Window messages
WM_ACTIVATE = 0x0006
WM_SETFOCUS = 0x0007
WM_MOUSEACTIVATE = 0x0021
WM_NCDESTROY = 0x0082
WM_NCACTIVATE = 0x0086
WA_INACTIVE = 0
MA_NOACTIVATE = 3

# Clipboard
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002


class ForegroundGuard:
    """Remembers the last external foreground window and restores it if an overlay slips."""

    def __init__(self):
        self._overlay_hwnds: Set[int] = set()
        self._last_external_hwnd: int = 0
        self._own_pid: int = os.getpid()

    def register_overlay(self, hwnd: int) -> None:
        if hwnd:
            self._overlay_hwnds.add(int(hwnd))

    def unregister_overlay(self, hwnd: int) -> None:
        if hwnd:
            self._overlay_hwnds.discard(int(hwnd))

    def is_overlay_hwnd(self, hwnd: int) -> bool:
        return bool(hwnd and int(hwnd) in self._overlay_hwnds)

    def capture_external_foreground(self) -> int:
        if not IS_WIN32:
            return 0
        try:
            user32 = ctypes.windll.user32
            fg = user32.GetForegroundWindow()
            if not fg or self.is_overlay_hwnd(fg):
                return self._last_external_hwnd
            pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(fg, ctypes.byref(pid))
            if pid.value != self._own_pid:
                self._last_external_hwnd = int(fg)
        except Exception as e:
            logger.debug(f"capture_external_foreground failed: {e}")
        return self._last_external_hwnd

    def restore_if_stolen(self, target_hwnd: Optional[int] = None) -> bool:
        if not IS_WIN32 or not self._last_external_hwnd:
            return False
        try:
            user32 = ctypes.windll.user32
            fg = user32.GetForegroundWindow()
            if not fg:
                return False
            stolen = (target_hwnd and int(fg) == int(target_hwnd)) or self.is_overlay_hwnd(fg)
            if stolen and user32.IsWindow(self._last_external_hwnd):
                user32.SetForegroundWindow(self._last_external_hwnd)
                return True
        except Exception as e:
            logger.debug(f"restore_if_stolen failed: {e}")
        return False


_default_guard = ForegroundGuard()

if IS_WIN32:
    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(
        LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
    )
    _user32 = ctypes.windll.user32
    _kernel32 = ctypes.windll.kernel32
    _user32.CallWindowProcW.argtypes = [
        ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
    ]
    _user32.CallWindowProcW.restype = LRESULT
    if hasattr(_user32, "SetWindowLongPtrW"):
        _user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
        _user32.SetWindowLongPtrW.restype = ctypes.c_void_p
        _user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
        _user32.GetWindowLongPtrW.restype = ctypes.c_void_p
    _kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    _kernel32.GlobalAlloc.restype = ctypes.c_void_p
    _kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    _kernel32.GlobalLock.restype = ctypes.c_void_p
    _kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    _kernel32.GlobalUnlock.restype = wintypes.BOOL
    _kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    _kernel32.GlobalFree.restype = ctypes.c_void_p
    _user32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
    _user32.SetClipboardData.restype = ctypes.c_void_p

# Keep strong references to active WNDPROC callbacks so GC never collects them.
_SUBCLASSES: Dict[int, Tuple[int, object]] = {}


def get_default_guard() -> ForegroundGuard:
    return _default_guard


def resolve_root_hwnd(widget) -> int:
    if not IS_WIN32 or widget is None:
        return 0
    try:
        hwnd_raw = int(widget.winfo_id())
        h_root = int(ctypes.windll.user32.GetAncestor(hwnd_raw, GA_ROOT))
        return h_root if h_root else hwnd_raw
    except Exception:
        return 0


def apply_capture_exclusion(hwnd: int) -> None:
    if not IS_WIN32 or not hwnd:
        return
    try:
        user32 = ctypes.windll.user32
        if not user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE):
            user32.SetWindowDisplayAffinity(hwnd, WDA_MONITOR)
    except Exception as e:
        logger.debug(f"SetWindowDisplayAffinity failed: {e}")


def apply_stealth_styles(
    hwnd: int,
    exclude_capture: bool = True,
    click_through: bool = False,
) -> None:
    if not IS_WIN32 or not hwnd:
        return
    try:
        user32 = ctypes.windll.user32
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        new_style = (
            style
            | WS_EX_NOACTIVATE
            | WS_EX_TOOLWINDOW
            | WS_EX_TOPMOST
            | WS_EX_LAYERED
        ) & ~WS_EX_APPWINDOW
        if click_through:
            new_style |= WS_EX_TRANSPARENT
        else:
            new_style &= ~WS_EX_TRANSPARENT
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, new_style)
        user32.SetWindowPos(
            hwnd,
            HWND_TOPMOST,
            0, 0, 0, 0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED,
        )
        if exclude_capture:
            apply_capture_exclusion(hwnd)
    except Exception as e:
        logger.debug(f"apply_stealth_styles failed: {e}")


def set_click_through(hwnd: int, enabled: bool) -> None:
    if not IS_WIN32 or not hwnd:
        return
    try:
        user32 = ctypes.windll.user32
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        new_style = (style | WS_EX_TRANSPARENT) if enabled else (style & ~WS_EX_TRANSPARENT)
        if new_style != style:
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, new_style)
            user32.SetWindowPos(
                hwnd,
                HWND_TOPMOST,
                0, 0, 0, 0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED,
            )
    except Exception as e:
        logger.debug(f"set_click_through failed: {e}")


def set_overlay_visible(
    hwnd: int,
    visible: bool,
    alpha: int = DEFAULT_OVERLAY_ALPHA,
    click_through: bool = False,
) -> None:
    """
    Toggles overlay visibility via SetLayeredWindowAttributes (LWA_ALPHA)
    without stealing focus or triggering Win32 show/hide activation.
    When hidden (alpha=0), also enables WS_EX_TRANSPARENT so clicks pass through.
    """
    if not IS_WIN32 or not hwnd:
        return
    try:
        user32 = ctypes.windll.user32
        target_alpha = max(0, min(255, int(alpha))) if visible else 0
        # Hidden overlay must never intercept mouse clicks.
        set_click_through(hwnd, True if not visible else bool(click_through))
        user32.SetLayeredWindowAttributes(hwnd, 0, target_alpha, LWA_ALPHA)
    except Exception as e:
        logger.debug(f"set_overlay_visible failed: {e}")


def get_overlay_alpha(hwnd: int) -> Optional[int]:
    if not IS_WIN32 or not hwnd:
        return None
    try:
        cr_key = wintypes.COLORREF(0)
        b_alpha = ctypes.c_ubyte(0)
        flags = wintypes.DWORD(0)
        if ctypes.windll.user32.GetLayeredWindowAttributes(
            hwnd, ctypes.byref(cr_key), ctypes.byref(b_alpha), ctypes.byref(flags)
        ):
            return int(b_alpha.value)
    except Exception:
        pass
    return None


def _set_wndproc(hwnd: int, proc_ptr) -> int:
    user32 = ctypes.windll.user32
    if hasattr(user32, "SetWindowLongPtrW"):
        return int(user32.SetWindowLongPtrW(hwnd, GWLP_WNDPROC, proc_ptr) or 0)
    return int(user32.SetWindowLongW(hwnd, GWLP_WNDPROC, proc_ptr) or 0)


def install_no_activate_subclass(hwnd: int, guard: Optional[ForegroundGuard] = None) -> None:
    if not IS_WIN32 or not hwnd or hwnd in _SUBCLASSES:
        return
    fg_guard = guard or _default_guard
    try:
        orig_holder = [0]

        def _wndproc(h, msg, wparam, lparam):
            if msg == WM_MOUSEACTIVATE:
                return MA_NOACTIVATE
            if msg == WM_NCACTIVATE and wparam != 0:
                wparam = 0
            elif msg == WM_ACTIVATE and (wparam & 0xFFFF) != WA_INACTIVE:
                fg_guard.restore_if_stolen(h)
                return 0
            elif msg == WM_SETFOCUS:
                fg_guard.restore_if_stolen(h)
                return 0
            elif msg == WM_NCDESTROY:
                uninstall_subclass(h, fg_guard)
            orig = orig_holder[0]
            if orig:
                return ctypes.windll.user32.CallWindowProcW(orig, h, msg, wparam, lparam)
            return ctypes.windll.user32.DefWindowProcW(h, msg, wparam, lparam)

        cb = WNDPROC(_wndproc)
        orig_proc = _set_wndproc(hwnd, cb)
        if orig_proc:
            orig_holder[0] = orig_proc
            _SUBCLASSES[hwnd] = (orig_proc, cb)
    except Exception as e:
        logger.debug(f"install_no_activate_subclass failed: {e}")


def uninstall_subclass(hwnd: int, guard: Optional[ForegroundGuard] = None) -> None:
    if not hwnd:
        return
    (guard or _default_guard).unregister_overlay(hwnd)
    entry = _SUBCLASSES.pop(hwnd, None)
    if IS_WIN32 and entry:
        orig_proc, _ = entry
        try:
            _set_wndproc(hwnd, orig_proc)
        except Exception:
            pass


def prepare_no_activate_toplevel(
    root,
    exclude_capture: bool = True,
    click_through: bool = False,
    guard: Optional[ForegroundGuard] = None,
) -> int:
    """
    Configures a withdrawn Tk Toplevel/Tk window BEFORE its first visible paint:
    sets WS_EX_NOACTIVATE + WS_EX_TOOLWINDOW, strips WS_EX_APPWINDOW,
    installs WM_MOUSEACTIVATE subclass, and applies WDA_EXCLUDEFROMCAPTURE.
    """
    fg_guard = guard or _default_guard
    fg_guard.capture_external_foreground()
    root.update_idletasks()
    hwnd = resolve_root_hwnd(root)
    if hwnd:
        fg_guard.register_overlay(hwnd)
        apply_stealth_styles(hwnd, exclude_capture=exclude_capture, click_through=click_through)
        install_no_activate_subclass(hwnd, guard=fg_guard)
    return hwnd


def show_no_activate(
    hwnd: int,
    exclude_capture: bool = True,
    guard: Optional[ForegroundGuard] = None,
) -> None:
    if not IS_WIN32 or not hwnd:
        return
    fg_guard = guard or _default_guard
    fg_guard.capture_external_foreground()
    try:
        user32 = ctypes.windll.user32
        user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
        user32.SetWindowPos(
            hwnd,
            HWND_TOPMOST,
            0, 0, 0, 0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
        )
        if exclude_capture:
            apply_capture_exclusion(hwnd)
        fg_guard.restore_if_stolen(hwnd)
    except Exception as e:
        logger.debug(f"show_no_activate failed: {e}")


def hide_no_activate(hwnd: int, guard: Optional[ForegroundGuard] = None) -> None:
    if not IS_WIN32 or not hwnd:
        return
    fg_guard = guard or _default_guard
    try:
        ctypes.windll.user32.ShowWindow(hwnd, SW_HIDE)
        fg_guard.restore_if_stolen(hwnd)
    except Exception as e:
        logger.debug(f"hide_no_activate failed: {e}")


def is_window_visible(hwnd: int) -> bool:
    if not IS_WIN32 or not hwnd:
        return False
    try:
        return bool(ctypes.windll.user32.IsWindowVisible(hwnd))
    except Exception:
        return False


def cursor_in_window(hwnd: int, x: int, y: int) -> bool:
    if not IS_WIN32 or not hwnd:
        return False
    try:
        rect = wintypes.RECT()
        if not ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return False
        return rect.left <= x <= rect.right and rect.top <= y <= rect.bottom
    except Exception:
        return False


def copy_to_clipboard_win32(text: str) -> bool:
    """Writes Unicode text directly via Win32 clipboard without touching Tk focus."""
    if not IS_WIN32:
        return False
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    data = (text + "\x00").encode("utf-16-le")
    for _ in range(3):
        if user32.OpenClipboard(0):
            hmem = None
            try:
                user32.EmptyClipboard()
                hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
                if not hmem:
                    return False
                ptr = kernel32.GlobalLock(hmem)
                if not ptr:
                    kernel32.GlobalFree(hmem)
                    return False
                try:
                    ctypes.memmove(ptr, data, len(data))
                finally:
                    kernel32.GlobalUnlock(hmem)
                if not user32.SetClipboardData(CF_UNICODETEXT, hmem):
                    kernel32.GlobalFree(hmem)
                    return False
                hmem = None  # Owned by Windows after SetClipboardData succeeds
                return True
            finally:
                user32.CloseClipboard()
        time.sleep(0.01)
    return False


def scrub_tk_focus(widget) -> None:
    """Sets takefocus=0 across a widget subtree so Tk never moves focus into it."""
    if widget is None:
        return
    try:
        widget.configure(takefocus=0)
    except Exception:
        pass
    try:
        for child in widget.winfo_children():
            scrub_tk_focus(child)
    except Exception:
        pass


def bind_no_focus_text(text_widget) -> None:
    """Blocks Tk Text class click bindings that call Tcl `focus %W`."""
    if text_widget is None:
        return
    for seq in ("<Button-1>", "<Double-Button-1>", "<Triple-Button-1>", "<B1-Motion>"):
        text_widget.bind(seq, lambda e: "break")
