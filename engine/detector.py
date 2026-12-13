import time
import logging
from typing import Callable, Optional

logger = logging.getLogger(__name__)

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
    def __init__(self, tap_window: float = 0.5, detection_radius: int = 50):
        self.tap_window = tap_window
        self.detection_radius = detection_radius
        self.tap_history = []
        self.last_tap_pos = None
        self.gesture_callback: Optional[Callable] = None
        self.listener = None
        self.key_listener = None
        self._mods = set()
        self.running = False

    def set_callback(self, callback: Callable):
        self.gesture_callback = callback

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

    def current_modifier(self) -> str:
        """Single active modifier by priority ctrl > alt > shift, else 'none'."""
        for mod in ("ctrl", "alt", "shift"):
            if mod in self._mods:
                return mod
        return "none"

    def _on_click(self, x, y, button, pressed):
        if not pressed:
            return
        current_time = time.time()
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
            if self.gesture_callback:
                self.gesture_callback(self.current_modifier())
            self.tap_history.clear()

    def start(self):
        self.running = True
        if HAS_PYNPUT and Listener:
            self.listener = Listener(on_click=self._on_click)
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
