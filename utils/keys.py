import logging

logger = logging.getLogger("HotkeyManager")

try:
    from pynput import keyboard
    HAS_PYNPUT = True
except ImportError:
    keyboard = None
    HAS_PYNPUT = False
    logger.warning("pynput not installed — global hotkey listener disabled until pynput is installed.")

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
            if part == 'ctrl':
                pynput_parts.append('<ctrl>')
            elif part == 'shift':
                pynput_parts.append('<shift>')
            elif part == 'alt':
                pynput_parts.append('<alt>')
            else:
                pynput_parts.append(part)
        return '+'.join(pynput_parts)
