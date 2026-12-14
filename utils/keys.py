import ctypes
import logging
import sys
import threading

logger = logging.getLogger("HotkeyManager")

try:
    from pynput import keyboard
    HAS_PYNPUT = True
except ImportError:
    keyboard = None
    HAS_PYNPUT = False
    logger.warning("pynput not installed — global hotkey listener disabled until pynput is installed.")

IS_WIN32 = sys.platform == "win32"

WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
LLKHF_INJECTED = 0x10

_MOD_VKS = {
    "ctrl": (0x11, 0xA2, 0xA3),
    "shift": (0x10, 0xA0, 0xA1),
    "alt": (0x12, 0xA4, 0xA5),
}

_SPECIAL_VKS = {
    "space": 0x20,
    "tab": 0x09,
    "enter": 0x0D,
    "return": 0x0D,
    "esc": 0x1B,
    "escape": 0x1B,
    "backspace": 0x08,
    "delete": 0x2E,
    "del": 0x2E,
    "insert": 0x2D,
    "home": 0x24,
    "end": 0x23,
    "page_up": 0x21,
    "pageup": 0x21,
    "pgup": 0x21,
    "page_down": 0x22,
    "pagedown": 0x22,
    "pgdn": 0x22,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "plus": 0xBB,
    "equal": 0xBB,
    "=": 0xBB,
    "minus": 0xBD,
    "-": 0xBD,
    **{f"f{i}": 0x6F + i for i in range(1, 13)},
}


def parse_win32_hotkey(shortcut_str: str):
    """
    Parses a shortcut like 'Ctrl+Shift+H' into (frozenset_of_mods, vk_code).
    Returns None if the key cannot be mapped cleanly to a Win32 virtual key.
    """
    if not shortcut_str:
        return None
    mods = set()
    trigger_vk = None
    for raw in shortcut_str.lower().split("+"):
        part = raw.strip()
        if not part:
            continue
        if part in ("ctrl", "control"):
            mods.add("ctrl")
        elif part == "shift":
            mods.add("shift")
        elif part == "alt":
            mods.add("alt")
        elif len(part) == 1 and ("a" <= part <= "z" or "0" <= part <= "9"):
            trigger_vk = ord(part.upper())
        elif part in _SPECIAL_VKS:
            trigger_vk = _SPECIAL_VKS[part]
        else:
            return None
    if trigger_vk is None:
        return None
    return (frozenset(mods), trigger_vk)


class GlobalHotkeyManager:
    def __init__(self, shortcut, callback: callable = None):
        """`shortcut` is a single shortcut string (with `callback`) or a {shortcut: callback} dict."""
        if isinstance(shortcut, dict):
            self.bindings = dict(shortcut)
            self.shortcut = ", ".join(self.bindings)
            self.callback = None
        else:
            self.bindings = {shortcut: callback}
            self.shortcut = shortcut
            self.callback = callback
        self.hotkey_listener = None

    def is_alive(self) -> bool:
        return self.hotkey_listener is not None and self.hotkey_listener.is_alive()

    def start(self):
        self.stop()
        if not HAS_PYNPUT or not keyboard:
            logger.warning("Cannot start hotkey listener: pynput is not installed.")
            return

        if IS_WIN32 and self._start_win32_suppressed():
            return

        hotkey_dict = {}
        for shortcut, callback in self.bindings.items():
            if shortcut and callback:
                hotkey_dict.update(self._expand(shortcut, callback))
        try:
            self.hotkey_listener = keyboard.GlobalHotKeys(hotkey_dict)
            self.hotkey_listener.start()
            logger.info(f"Global hotkey listener started for shortcut: {self.shortcut}")
        except Exception as e:
            logger.error(f"Failed to start global hotkey listener for shortcut '{self.shortcut}': {e}")

    def _start_win32_suppressed(self) -> bool:
        """
        Starts a Win32 keyboard hook that suppresses matched hotkeys so the
        foreground browser never receives Ctrl+Shift+H/X/S or triggers shortcuts.
        """
        specs = {}
        for shortcut, callback in self.bindings.items():
            if not (shortcut and callback):
                continue
            parsed = parse_win32_hotkey(shortcut)
            if parsed is None:
                return False
            specs[parsed] = callback

        if not specs:
            return False

        user32 = ctypes.windll.user32
        active_triggers = set()
        suppressed_vks = set()
        listener_ref = [None]

        def _current_mods() -> frozenset:
            held = set()
            for name, vks in _MOD_VKS.items():
                if any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in vks):
                    held.add(name)
            return frozenset(held)

        def _filter(msg, data):
            if data.flags & LLKHF_INJECTED:
                return True
            vk = int(data.vkCode)
            if msg in (WM_KEYDOWN, WM_SYSKEYDOWN):
                combo = (_current_mods(), vk)
                cb = specs.get(combo)
                if cb is not None:
                    if vk not in active_triggers:
                        active_triggers.add(vk)
                        threading.Thread(target=cb, daemon=True).start()
                    suppressed_vks.add(vk)
                    if listener_ref[0] is not None:
                        listener_ref[0].suppress_event()
                    return False
            elif msg in (WM_KEYUP, WM_SYSKEYUP):
                active_triggers.discard(vk)
                if vk in suppressed_vks:
                    suppressed_vks.discard(vk)
                    if listener_ref[0] is not None:
                        listener_ref[0].suppress_event()
                    return False
            return True

        try:
            listener = keyboard.Listener(win32_event_filter=_filter)
            listener_ref[0] = listener
            listener.start()
            self.hotkey_listener = listener
            logger.info(f"Global hotkey listener (browser-suppressed) started for: {self.shortcut}")
            return True
        except Exception as e:
            logger.warning(f"Suppressed hotkey listener failed, falling back: {e}")
            return False

    def _expand(self, shortcut: str, callback: callable) -> dict:
        """Maps a shortcut to pynput form, adding the opposite-case letter variant."""
        pynput_shortcut = self._to_pynput(shortcut)
        convert = str.upper if "<shift>" in pynput_shortcut else str.lower
        alt_shortcut = '+'.join(
            convert(p) if len(p) == 1 and p.isalpha() else p
            for p in pynput_shortcut.split('+')
        )
        result = {pynput_shortcut: callback}
        if alt_shortcut != pynput_shortcut:
            result[alt_shortcut] = callback
        return result

    def stop(self):
        if self.hotkey_listener:
            try:
                self.hotkey_listener.stop()
            except Exception as e:
                logger.error(f"Error while stopping global hotkey listener: {e}")
            self.hotkey_listener = None
            logger.info("Global hotkey listener stopped.")

    def update_shortcut(self, new_shortcut: str):
        self.shortcut = new_shortcut
        self.bindings = {new_shortcut: self.callback}
        self.start()

    def _to_pynput(self, shortcut_str: str) -> str:
        parts = shortcut_str.lower().split('+')
        pynput_parts = []
        for part in parts:
            part = part.strip()
            if part in ('ctrl', 'control'):
                pynput_parts.append('<ctrl>')
            elif part == 'shift':
                pynput_parts.append('<shift>')
            elif part == 'alt':
                pynput_parts.append('<alt>')
            elif part in _SPECIAL_VKS:
                pynput_parts.append(f'<{part}>')
            else:
                pynput_parts.append(part)
        return '+'.join(pynput_parts)
