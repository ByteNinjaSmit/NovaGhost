import logging
from typing import Optional
import tkinter as tk
from engine.win_stealth import (
    IS_WIN32,
    prepare_no_activate_toplevel,
    scrub_tk_focus,
    set_overlay_visible,
    show_no_activate,
    uninstall_subclass,
)

logger = logging.getLogger("Notifications")

class CustomToast(tk.Toplevel):
    def __init__(self, title: str, message: str, duration_ms: int = 2500):
        super().__init__()
        self.withdraw()
        self._hwnd = 0
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.attributes("-alpha", 0.0)
        self.configure(bg="#111115")
        try:
            self.scaling_factor = self.winfo_fpixels('1i') / 96.0
        except Exception:
            self.scaling_factor = 1.0
        self.width = int(320 * self.scaling_factor)
        self.height = int(75 * self.scaling_factor)
        self.screen_width = self.winfo_screenwidth()
        self.target_x = self.screen_width - self.width - int(25 * self.scaling_factor)
        self.start_x = self.screen_width
        self.y = int(35 * self.scaling_factor)
        self.geometry(f"{self.width}x{self.height}+{self.start_x}+{self.y}")
        border_frame = tk.Frame(self, bg="#111115", highlightbackground="#BF5AF2", highlightthickness=1)
        border_frame.pack(fill="both", expand=True)
        lbl_title = tk.Label(
            border_frame, 
            text=f"✦ {title}", 
            font=("Segoe UI", int(11 * min(1.2, self.scaling_factor)), "bold") if self.scaling_factor > 1 else ("Segoe UI", 11, "bold"), 
            fg="#30D158", 
            bg="#111115", 
            anchor="w"
        )
        lbl_title.pack(fill="x", padx=int(15 * self.scaling_factor), pady=(int(8 * self.scaling_factor), 1))
        lbl_msg = tk.Label(
            border_frame, 
            text=message, 
            font=("Segoe UI", int(9 * min(1.2, self.scaling_factor))) if self.scaling_factor > 1 else ("Segoe UI", 9), 
            fg="#E5E5EA", 
            bg="#111115", 
            anchor="w",
            justify="left",
            wraplength=int(290 * self.scaling_factor)
        )
        lbl_msg.pack(fill="x", padx=int(15 * self.scaling_factor), pady=(0, int(8 * self.scaling_factor)))
        self.current_x = self.start_x
        self.alpha = 0.0
        scrub_tk_focus(self)
        if IS_WIN32:
            self._hwnd = prepare_no_activate_toplevel(self, exclude_capture=True, click_through=True)
            show_no_activate(self._hwnd, exclude_capture=True)
        else:
            self.deiconify()
        self._animate_in()
        self.after(duration_ms, self._animate_out)

    def _animate_in(self):
        step_x = max(1, (self.current_x - self.target_x) // 3)
        self.current_x -= step_x
        if self.current_x < self.target_x:
            self.current_x = self.target_x
        if self.alpha < 0.95:
            self.alpha += 0.15
            if self.alpha > 0.95:
                self.alpha = 0.95
        self.attributes("-alpha", self.alpha)
        self.geometry(f"{self.width}x{self.height}+{self.current_x}+{self.y}")
        if self.current_x > self.target_x or self.alpha < 0.95:
            self.after(15, self._animate_in)

    def _animate_out(self):
        if self.alpha > 0.0:
            self.alpha -= 0.15
            if self.alpha < 0.0:
                self.alpha = 0.0
            self.current_x += int(15 * self.scaling_factor)
            self.attributes("-alpha", self.alpha)
            self.geometry(f"{self.width}x{self.height}+{self.current_x}+{self.y}")
            self.after(15, self._animate_out)
        else:
            if self._hwnd:
                uninstall_subclass(self._hwnd)
                self._hwnd = 0
            self.destroy()

class NotificationManager:
    def __init__(self, app_name: str = "NovaGhost"):
        self.app_name = app_name

    def send_notification(self, title: str, message: str, icon_path: Optional[str] = None):
        logger.info(f"[Notification] {title}: {message}")
        try:
            if tk._default_root is not None:
                tk._default_root.after(0, lambda: CustomToast(title, message))
                return
        except Exception as e:
            logger.debug(f"Could not spawn custom Tkinter toast: {e}")
        print(f"\n*** ALERT ({title}) ***: {message}\n")


_TOAST_DOT_COLORS = {
    "info": "#10B981",
    "warn": "#F59E0B",
    "error": "#EF4444",
}


class StealthToastWindow:
    """
    Tiny prewarmed, click-through, capture-excluded status pill.
    Toggles via LWA_ALPHA (0 <-> 195) so action confirmations never steal focus,
    trigger ShowWindow, or cause browser mouseleave.
    """

    def __init__(self, config, parent=None):
        self.config = config
        self.parent = parent
        self._win: Optional[tk.Toplevel] = None
        self._hwnd: int = 0
        self._dot: Optional[tk.Label] = None
        self._lbl: Optional[tk.Label] = None
        self._hide_timer = None
        self._mapped = False
        self._visible = False

    def _build(self) -> None:
        self._win = tk.Toplevel(self.parent) if self.parent else tk.Tk()
        self._win.withdraw()
        self._win.overrideredirect(True)
        self._win.attributes("-topmost", True)
        self._win.configure(bg="#0E1017")

        border = tk.Frame(self._win, bg="#6366F1", padx=1, pady=1)
        border.pack(fill="both", expand=True)
        inner = tk.Frame(border, bg="#0E1017", padx=12, pady=6)
        inner.pack(fill="both", expand=True)

        self._dot = tk.Label(inner, text="●", font=("Segoe UI", 9, "bold"), fg="#10B981", bg="#0E1017")
        self._dot.pack(side="left", padx=(0, 8))
        self._lbl = tk.Label(
            inner, text="", font=("Segoe UI", 9, "bold"), fg="#F3F4F6", bg="#0E1017", anchor="w"
        )
        self._lbl.pack(side="left", fill="x", expand=True)

        scrub_tk_focus(self._win)
        exclude = not getattr(self.config, "DISABLE_CAPTURE_PROTECTION", False)
        self._hwnd = prepare_no_activate_toplevel(self._win, exclude_capture=exclude, click_through=True)

    def prewarm(self) -> None:
        if self._win is not None and self._win.winfo_exists():
            return
        self._build()
        if IS_WIN32 and self._hwnd and not self._mapped:
            exclude = not getattr(self.config, "DISABLE_CAPTURE_PROTECTION", False)
            set_overlay_visible(self._hwnd, False, alpha=195, click_through=True)
            show_no_activate(self._hwnd, exclude_capture=exclude)
            set_overlay_visible(self._hwnd, False, alpha=195, click_through=True)
            self._mapped = True

    def show(self, message: str, level: str = "info", duration_ms: int = 1400) -> None:
        try:
            if self._win is None or not self._win.winfo_exists():
                self.prewarm()
            if self._hide_timer and self._win is not None:
                try:
                    self._win.after_cancel(self._hide_timer)
                except Exception:
                    pass
                self._hide_timer = None

            color = _TOAST_DOT_COLORS.get(level, _TOAST_DOT_COLORS["info"])
            self._dot.configure(fg=color)
            self._lbl.configure(text=message)

            sw = max(800, self._win.winfo_screenwidth())
            w = min(400, max(210, len(message) * 8 + 52))
            h = 34
            x = sw - w - 24
            y = 24
            self._win.geometry(f"{w}x{h}+{x}+{y}")

            self._visible = True
            if IS_WIN32 and self._hwnd:
                if not self._mapped:
                    exclude = not getattr(self.config, "DISABLE_CAPTURE_PROTECTION", False)
                    show_no_activate(self._hwnd, exclude_capture=exclude)
                    self._mapped = True
                set_overlay_visible(self._hwnd, True, alpha=195, click_through=True)
            else:
                self._win.deiconify()

            self._hide_timer = self._win.after(max(400, int(duration_ms)), self.hide)
        except Exception as e:
            logger.debug(f"StealthToast show failed: {e}")

    def hide(self) -> None:
        self._visible = False
        self._hide_timer = None
        if self._win is None:
            return
        if IS_WIN32 and self._hwnd:
            set_overlay_visible(self._hwnd, False, alpha=195, click_through=True)
        else:
            try:
                self._win.withdraw()
            except Exception:
                pass

    def destroy(self) -> None:
        if self._hide_timer and self._win is not None:
            try:
                self._win.after_cancel(self._hide_timer)
            except Exception:
                pass
            self._hide_timer = None
        if self._hwnd:
            uninstall_subclass(self._hwnd)
            self._hwnd = 0
        if self._win is not None:
            try:
                self._win.destroy()
            except Exception:
                pass
            self._win = None


class StealthToastController:
    """Thread-safe facade for firing stealth action toasts from worker/hook threads."""

    def __init__(self, config, parent=None):
        self.config = config
        self.parent = parent
        self._window = StealthToastWindow(config, parent=parent)

    def _run(self, fn, *args) -> None:
        try:
            if self.parent:
                self.parent.after(0, lambda: fn(*args))
        except Exception as e:
            logger.debug(f"StealthToast dispatch failed: {e}")

    def prewarm(self) -> None:
        self._run(self._window.prewarm)

    def show(self, message: str, level: str = "info", duration_ms: int = 1400) -> None:
        if not getattr(self.config, "STEALTH_TOAST_ENABLED", True):
            return
        logger.info(f"[StealthToast:{level}] {message}")
        self._run(self._window.show, message, level, duration_ms)

    def hide(self) -> None:
        self._run(self._window.hide)

    def destroy(self) -> None:
        self._run(self._window.destroy)

    def notify_activation_success(self, username: str):
        self.send_notification(
            title="Activation Success",
            message=f"Welcome back, {username}! Portal system is active."
        )

    def notify_license_expiry_warning(self, remaining_days: int):
        self.send_notification(
            title="License Expiration Notice",
            message=f"Your software license expires in {remaining_days} days. Please renew to preserve access."
        )

    def notify_update_available(self, new_version: str):
        self.send_notification(
            title="System Update Available",
            message=f"Version {new_version} is available. Go to dashboard to download."
        )

    def notify_connection_issue(self, error: str):
        self.send_notification(
            title="Network Connection Issue",
            message=f"Could not connect to licensing servers: {error}"
        )
