import customtkinter as ctk

from config import config

_COLORS = {
    "bg":       "#0A0B10",
    "surface":  "#12141C",
    "border":   "#252838",
    "text":     "#F3F4F6",
    "muted":    "#9CA3AF",
    "accent":   "#6366F1",
    "green":    "#10B981",
}


class ControlsView(ctk.CTkFrame):
    """Reference card for every gesture and hotkey the engine responds to."""

    def __init__(self, parent, handler=None, **kwargs):
        super().__init__(parent, fg_color="transparent", **kwargs)
        self.handler = handler
        self._rows = []
        self._build()

    def _build(self) -> None:
        ctk.CTkLabel(
            self,
            text="Controls",
            font=ctk.CTkFont(family="Segoe UI Variable", size=24, weight="bold"),
            text_color=_COLORS["text"],
        ).pack(anchor="w", pady=(10, 2))
        ctk.CTkLabel(
            self,
            text="Mouse gestures and keyboard shortcuts for aptitude and DSA modes.",
            text_color=_COLORS["muted"],
            font=ctk.CTkFont(family="Segoe UI Variable", size=13),
        ).pack(anchor="w", pady=(0, 15))

        scroll = ctk.CTkScrollableFrame(
            self,
            fg_color=_COLORS["surface"],
            border_width=1,
            border_color=_COLORS["border"],
            corner_radius=16,
        )
        scroll.pack(fill="both", expand=True)

        self._section(scroll, "APTITUDE")
        self._row(scroll, "Triple-tap", "Solve aptitude MCQ in the selected region")

        self._section(scroll, "DSA CODING  (hold the modifier, then triple-tap)")
        self._row(scroll, "Shift + triple-tap", "Add the current region as a screenshot to the buffer")
        self._row(scroll, "Alt + triple-tap", "Solve from all buffered screenshots, show code overlay")
        self._row(scroll, "Ctrl + triple-tap", "Cycle the active AI model (toast shows the new model)")

        self._section(scroll, "CODE OVERLAY  (keyboard — browser-suppressed)")
        self._row(scroll, config.CODE_HIDE_SHORTCUT, "Hide / recall the code overlay (keeps the answer)")
        self._row(scroll, config.CODE_CLEAR_SHORTCUT, "Clear the overlay and empty the screenshot buffer")
        if getattr(config, "CODE_COPY_SHORTCUT", ""):
            self._row(scroll, config.CODE_COPY_SHORTCUT, "Copy code to clipboard (works while click-through)")
        if getattr(config, "DSA_ADD_SHORTCUT", ""):
            self._row(scroll, config.DSA_ADD_SHORTCUT, "Add DSA screenshot to buffer (no mouse click needed)")
        if getattr(config, "DSA_SOLVE_SHORTCUT", ""):
            self._row(scroll, config.DSA_SOLVE_SHORTCUT, "Solve DSA from buffered screenshots (no Alt+click)")
        if getattr(config, "XBUTTON1_ACTION", "") or getattr(config, "XBUTTON2_ACTION", ""):
            self._row(scroll, "Mouse Side Buttons", "Suppressed XButton1 = add shot, XButton2 = solve DSA")

        self._section(scroll, "WINDOW")
        self._row(scroll, config.GLOBAL_SHORTCUT, "Show / hide this dashboard")

        self._section(scroll, "NOTES")
        for note in [
            f"Default DSA language when none is detected: {config.DEFAULT_DSA_LANGUAGE}",
            "Buffer clears automatically after a successful DSA solve.",
            "Code overlay scrolls with the mouse wheel (Shift+wheel = horizontal); it never auto-closes.",
            "Overlay is click-through (WS_EX_TRANSPARENT) & alpha-toggled so clicks/hide never steal focus.",
            "Single-key suppressed shortcuts (e.g. F8 / F9 / F10) are supported in settings.json.",
            "Shift / Ctrl triple-taps skip the solve cooldown; the plain aptitude tap uses it.",
            "Shortcuts are editable in Preferences / settings.json.",
        ]:
            self._note(scroll, note)

    def _section(self, parent, title: str) -> None:
        ctk.CTkLabel(
            parent,
            text=title,
            font=ctk.CTkFont(family="Segoe UI Variable", size=11, weight="bold"),
            text_color=_COLORS["accent"],
            anchor="w",
        ).pack(fill="x", padx=18, pady=(16, 4))

    def _row(self, parent, keys: str, desc: str) -> None:
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=2)
        ctk.CTkLabel(
            row,
            text=keys,
            font=ctk.CTkFont(family="Consolas", size=12, weight="bold"),
            text_color=_COLORS["green"],
            fg_color="#0A0B10",
            corner_radius=6,
            width=190,
            height=28,
            anchor="w",
        ).pack(side="left", padx=(0, 12), ipadx=8)
        ctk.CTkLabel(
            row,
            text=desc,
            font=ctk.CTkFont(family="Segoe UI Variable", size=12),
            text_color=_COLORS["text"],
            justify="left",
            anchor="w",
            wraplength=480,
        ).pack(side="left", fill="x", expand=True)

    def _note(self, parent, text: str) -> None:
        ctk.CTkLabel(
            parent,
            text=f"•  {text}",
            font=ctk.CTkFont(family="Segoe UI Variable", size=12),
            text_color=_COLORS["muted"],
            justify="left",
            anchor="w",
            wraplength=640,
        ).pack(anchor="w", padx=18, pady=2, fill="x")
