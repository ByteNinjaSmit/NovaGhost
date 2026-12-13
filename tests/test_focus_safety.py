"""
Tests for Win32 focus-safety, click-through LWA_ALPHA overlays,
browser-suppressed hotkeys, and modifier/XButton mouse suppression.
"""

import ctypes
import sys
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from config import Config
from engine.code_overlay import CodeOverlayWindow
from engine.detector import InputDetector, WM_LBUTTONDOWN, WM_LBUTTONUP, WM_XBUTTONDOWN, WM_XBUTTONUP
from engine.overlay import ModernOverlayWindow
from engine.win_stealth import (
    GWL_EXSTYLE,
    WS_EX_APPWINDOW,
    WS_EX_NOACTIVATE,
    WS_EX_TOOLWINDOW,
    WS_EX_TRANSPARENT,
    ForegroundGuard,
    bind_no_focus_text,
    get_overlay_alpha,
)
from utils.keys import GlobalHotkeyManager, parse_win32_hotkey


class TestHotkeyParsing(unittest.TestCase):
    def test_parses_standard_and_single_function_shortcuts(self):
        self.assertEqual(parse_win32_hotkey("Ctrl+Shift+H"), (frozenset({"ctrl", "shift"}), ord("H")))
        self.assertEqual(parse_win32_hotkey("Ctrl+Shift+X"), (frozenset({"ctrl", "shift"}), ord("X")))
        self.assertEqual(parse_win32_hotkey("Ctrl+Shift+C"), (frozenset({"ctrl", "shift"}), ord("C")))
        self.assertEqual(parse_win32_hotkey("Ctrl+Shift+S"), (frozenset({"ctrl", "shift"}), ord("S")))
        self.assertEqual(parse_win32_hotkey("Ctrl+Shift+D"), (frozenset({"ctrl", "shift"}), ord("D")))
        self.assertEqual(parse_win32_hotkey("F8"), (frozenset(), 0x77))
        self.assertEqual(parse_win32_hotkey("F9"), (frozenset(), 0x78))
        self.assertEqual(parse_win32_hotkey("F10"), (frozenset(), 0x79))
        self.assertEqual(parse_win32_hotkey("Alt+F4"), (frozenset({"alt"}), 0x73))
        self.assertIsNone(parse_win32_hotkey(""))
        self.assertIsNone(parse_win32_hotkey("Ctrl+"))

        mgr = GlobalHotkeyManager("F8", lambda: None)
        self.assertEqual(mgr._to_pynput("F8"), "<f8>")


class TestMouseSuppression(unittest.TestCase):
    def test_modifier_clicks_are_suppressed_and_counted(self):
        det = InputDetector(tap_window=5, suppress_modifier_clicks=True)
        got = []
        det.set_callback(got.append)
        det.listener = MagicMock()
        det._on_key_press(SimpleNamespace(name="shift"))

        flt = det._make_win32_filter()
        pt = SimpleNamespace(x=100, y=200)
        for _ in range(3):
            res_down = flt(WM_LBUTTONDOWN, SimpleNamespace(flags=0, pt=pt))
            res_up = flt(WM_LBUTTONUP, SimpleNamespace(flags=0, pt=pt))
            self.assertFalse(res_down)
            self.assertFalse(res_up)

        # Plain click without modifier passes through untouched
        det._on_key_release(SimpleNamespace(name="shift"))
        with patch.object(det, "_async_win32_modifier", return_value="none"):
            self.assertTrue(flt(WM_LBUTTONDOWN, SimpleNamespace(flags=0, pt=pt)))
            self.assertTrue(flt(WM_LBUTTONUP, SimpleNamespace(flags=0, pt=pt)))

        # Wait briefly for async daemon callback
        import time
        for _ in range(20):
            if got:
                break
            time.sleep(0.01)
        self.assertEqual(got, ["shift"])
        self.assertEqual(det.listener.suppress_event.call_count, 6)

    def test_xbuttons_are_suppressed_and_routed(self):
        det = InputDetector(suppress_xbuttons=True)
        got = []
        det.set_xbutton_callback(got.append)
        det.listener = MagicMock()

        flt = det._make_win32_filter()
        self.assertFalse(flt(WM_XBUTTONDOWN, SimpleNamespace(flags=0, mouseData=(1 << 16))))
        self.assertFalse(flt(WM_XBUTTONUP, SimpleNamespace(flags=0, mouseData=(1 << 16))))
        self.assertFalse(flt(WM_XBUTTONDOWN, SimpleNamespace(flags=0, mouseData=(2 << 16))))
        self.assertFalse(flt(WM_XBUTTONUP, SimpleNamespace(flags=0, mouseData=(2 << 16))))

        import time
        for _ in range(20):
            if len(got) == 2:
                break
            time.sleep(0.01)
        self.assertEqual(sorted(got), ["xbutton1", "xbutton2"])


class TestForegroundGuard(unittest.TestCase):
    def test_register_and_restore_when_stolen(self):
        guard = ForegroundGuard()
        guard._last_external_hwnd = 9999
        guard.register_overlay(1234)
        self.assertTrue(guard.is_overlay_hwnd(1234))

        with patch("engine.win_stealth.IS_WIN32", True), patch("engine.win_stealth.ctypes") as mock_ct:
            u32 = mock_ct.windll.user32
            u32.GetForegroundWindow.return_value = 1234
            u32.IsWindow.return_value = 1
            restored = guard.restore_if_stolen(1234)
            self.assertTrue(restored)
            u32.SetForegroundWindow.assert_called_once_with(9999)

        guard.unregister_overlay(1234)
        self.assertFalse(guard.is_overlay_hwnd(1234))


@unittest.skipUnless(sys.platform == "win32", "Win32 HWND style tests require Windows")
class TestOverlayFocusSafetyWin32(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
            self.root.withdraw()
        except tk.TclError as e:
            self.skipTest(f"Tk unavailable: {e}")
        self.cfg = Config()
        self.cfg.DISABLE_CAPTURE_PROTECTION = True
        self.cfg.CODE_CLICK_THROUGH = True

    def tearDown(self):
        try:
            self.root.destroy()
        except Exception:
            pass

    def test_code_overlay_prewarm_click_through_alpha_and_copy(self):
        win = CodeOverlayWindow(self.cfg, parent=self.root)
        try:
            win.prewarm()
            self.root.update()
            self.assertTrue(win._hwnd)
            self.assertTrue(win._mapped)
            self.assertFalse(win.is_visible())
            self.assertEqual(get_overlay_alpha(win._hwnd), 0)

            style = ctypes.windll.user32.GetWindowLongW(win._hwnd, GWL_EXSTYLE)
            self.assertTrue(style & WS_EX_NOACTIVATE)
            self.assertTrue(style & WS_EX_TOOLWINDOW)
            self.assertTrue(style & WS_EX_TRANSPARENT)
            self.assertFalse(style & WS_EX_APPWINDOW)
            self.assertNotEqual(ctypes.windll.user32.GetForegroundWindow(), win._hwnd)

            win.show("def solve():\n    return 42", "python")
            self.root.update()
            self.assertTrue(win.is_visible())
            self.assertEqual(get_overlay_alpha(win._hwnd), win._alpha_byte())
            self.assertTrue(ctypes.windll.user32.GetWindowLongW(win._hwnd, GWL_EXSTYLE) & WS_EX_TRANSPARENT)

            self.assertEqual(str(win._copy_btn.cget("takefocus")), "0")
            self.assertEqual(str(win._text.cget("takefocus")), "0")
            self.assertNotEqual(ctypes.windll.user32.GetForegroundWindow(), win._hwnd)

            win.hide()
            self.root.update()
            self.assertFalse(win.is_visible())
            self.assertTrue(win.has_content())
            self.assertEqual(get_overlay_alpha(win._hwnd), 0)
            self.assertTrue(ctypes.windll.user32.GetWindowLongW(win._hwnd, GWL_EXSTYLE) & WS_EX_TRANSPARENT)

            win.recall()
            self.root.update()
            self.assertTrue(win.is_visible())
            self.assertEqual(get_overlay_alpha(win._hwnd), win._alpha_byte())

            win.set_click_through(False)
            self.root.update()
            self.assertFalse(ctypes.windll.user32.GetWindowLongW(win._hwnd, GWL_EXSTYLE) & WS_EX_TRANSPARENT)

            win.copy()
            self.root.update()
            self.assertNotEqual(ctypes.windll.user32.GetForegroundWindow(), win._hwnd)

            win.clear()
            self.root.update()
            self.assertFalse(win.is_visible())
            self.assertFalse(win.has_content())
        finally:
            win.destroy()

    def test_modern_overlay_applies_no_activate_before_show(self):
        ov = ModernOverlayWindow(self.cfg, parent=self.root)
        try:
            ov.show("Shot 1 added")
            self.root.update()
            self.assertTrue(ov._hwnd)
            style = ctypes.windll.user32.GetWindowLongW(ov._hwnd, GWL_EXSTYLE)
            self.assertTrue(style & WS_EX_NOACTIVATE)
            self.assertTrue(style & WS_EX_TOOLWINDOW)
            self.assertNotEqual(ctypes.windll.user32.GetForegroundWindow(), ov._hwnd)
        finally:
            ov._destroy_existing()

    def test_bind_no_focus_text_blocks_button1(self):
        txt = tk.Text(self.root)
        bind_no_focus_text(txt)
        self.assertTrue(txt.bind("<Button-1>"))


if __name__ == "__main__":
    unittest.main()
