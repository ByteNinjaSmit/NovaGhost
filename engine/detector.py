import ctypes
import logging
import sys
import threading
import time
from typing import Callable, Optional

logger = logging.getLogger(__name__)

IS_WIN32 = sys.platform == "win32"

WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_XBUTTONDOWN = 0x020B
WM_XBUTTONUP = 0x020C
LLMHF_INJECTED = 0x01

_MOD_ASYNC_VKS = (
    ("ctrl", (0x11, 0xA2, 0xA3)),
    ("alt", (0x12, 0xA4, 0xA5)),
    ("shift", (0x10, 0xA0, 0xA1)),
)

try:
    from pynput.mouse import Listener
    HAS_PYNPUT = True
except ImportError:
    Listener = None
    HAS_PYNPUT = False
    logger.warning("pynput not installed — mouse gesture listener unavailable.")

try:
    from pynput import keyboard as _kb
except ImportError:
    _kb = None


class InputDetector:
    def __init__(
        self,
        tap_window: float = 0.5,
        detection_radius: int = 50,
        suppress_modifier_clicks: bool = True,
        suppress_xbuttons: bool = True,
    ):
        self.tap_window = tap_window
        self.detection_radius = detection_radius
        self.suppress_modifier_clicks = suppress_modifier_clicks
        self.suppress_xbuttons = suppress_xbuttons
        self.tap_history = []
        self.last_tap_pos = None
        self.gesture_callback: Optional[Callable] = None
        self.xbutton_callback: Optional[Callable[[str], None]] = None
        self.listener = None
        self.key_listener = None
        self._mods = set()
        self._tap_lock = threading.Lock()
        self.running = False

    def set_callback(self, callback: Callable):
        self.gesture_callback = callback

    def set_xbutton_callback(self, callback: Optional[Callable[[str], None]]):
        self.xbutton_callback = callback

    @staticmethod
    def _mod_name(key) -> Optional[str]:
        name = getattr(key, "name", "") or ""
        for mod in ("ctrl", "alt", "shift"):
            if name.startswith(mod):  # ctrl_l, alt_gr, shift_r, ...
                return mod
        return None

    def _on_key_press(self, key):
        mod = self._mod_name(key)
        if mod:
            self._mods.add(mod)

    def _on_key_release(self, key):
        mod = self._mod_name(key)
        if mod:
            self._mods.discard(mod)

    def _async_win32_modifier(self) -> str:
        if not IS_WIN32:
            return "none"
        try:
            user32 = ctypes.windll.user32
            for mod, vks in _MOD_ASYNC_VKS:
                if any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in vks):
                    return mod
        except Exception:
            pass
        return "none"

    def current_modifier(self) -> str:
        """Single active modifier by priority ctrl > alt > shift, else 'none'."""
        for mod in ("ctrl", "alt", "shift"):
            if mod in self._mods:
                return mod
        return self._async_win32_modifier()

    def _record_tap(self, x, y, modifier: Optional[str] = None, async_dispatch: bool = False):
        current_time = time.time()
        mod = modifier if modifier is not None else self.current_modifier()
        fire = False
        with self._tap_lock:
            if self.last_tap_pos:
                dx = x - self.last_tap_pos[0]
                dy = y - self.last_tap_pos[1]
                distance = (dx**2 + dy**2) ** 0.5
                if distance > self.detection_radius:
                    self.tap_history.clear()
            self.tap_history.append((current_time, x, y))
            self.last_tap_pos = (x, y)
            self.tap_history = [
                tap for tap in self.tap_history
                if current_time - tap[0] < self.tap_window
            ]
            if len(self.tap_history) >= 3:
                self.tap_history.clear()
                fire = True
        if fire and self.gesture_callback:
            if async_dispatch:
                threading.Thread(target=self.gesture_callback, args=(mod,), daemon=True).start()
            else:
                self.gesture_callback(mod)

    def _on_click(self, x, y, button, pressed):
        if not pressed:
            return
        self._record_tap(x, y)

    def _make_win32_filter(self):
        suppressed_left = [False]
        suppressed_x = set()

        def _filter(msg, data):
            if getattr(data, "flags", 0) & LLMHF_INJECTED:
                return True

            if msg == WM_LBUTTONDOWN:
                mod = self.current_modifier()
                if self.suppress_modifier_clicks and mod != "none":
                    self._record_tap(int(data.pt.x), int(data.pt.y), modifier=mod, async_dispatch=True)
                    suppressed_left[0] = True
                    if self.listener is not None:
                        self.listener.suppress_event()
                    return False
                suppressed_left[0] = False
                return True

            if msg == WM_LBUTTONUP:
                if suppressed_left[0]:
                    suppressed_left[0] = False
                    if self.listener is not None:
                        self.listener.suppress_event()
                    return False
                return True

            if msg in (WM_XBUTTONDOWN, WM_XBUTTONUP) and self.xbutton_callback is not None:
                xid = (int(data.mouseData) >> 16) & 0xFFFF
                if xid in (1, 2):
                    btn = "xbutton1" if xid == 1 else "xbutton2"
                    if msg == WM_XBUTTONDOWN:
                        threading.Thread(target=self.xbutton_callback, args=(btn,), daemon=True).start()
                        if self.suppress_xbuttons:
                            suppressed_x.add(xid)
                            if self.listener is not None:
                                self.listener.suppress_event()
                            return False
                    elif xid in suppressed_x:
                        suppressed_x.discard(xid)
                        if self.listener is not None:
                            self.listener.suppress_event()
                        return False

            return True

        return _filter

    def start(self):
        self.running = True
        if HAS_PYNPUT and Listener:
            kwargs = {"on_click": self._on_click}
            if IS_WIN32 and (self.suppress_modifier_clicks or self.xbutton_callback is not None):
                kwargs["win32_event_filter"] = self._make_win32_filter()
            self.listener = Listener(**kwargs)
            self.listener.start()
            if _kb is not None:
                self.key_listener = _kb.Listener(
                    on_press=self._on_key_press, on_release=self._on_key_release
                )
                self.key_listener.start()
        else:
            logger.info("InputDetector started in dummy/manual mode (pynput not installed).")

    def stop(self):
        self.running = False
        if self.listener:
            self.listener.stop()
            self.listener = None
        if self.key_listener:
            self.key_listener.stop()
            self.key_listener = None
        self._mods.clear()
