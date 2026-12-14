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

_XBTN_LABELS = {
    "dsa_add": "add DSA shot",
    "dsa_solve": "solve DSA",
    "cycle_model": "cycle AI model",
    "mcq": "solve MCQ",
}


class ControlsView(ctk.CTkFrame):
    """Reference card for every gesture and hotkey the engine responds to."""

    def __init__(self, parent, handler=None, **kwargs):
        super().__init__(parent, fg_color="transparent", **kwargs)
        self.handler = handler
        self._rows = []
        self._build()

    def on_show(self) -> None:
        """Rebuilds the card on tab focus so edits saved in Preferences show immediately."""
        for child in self.winfo_children():
            child.destroy()
        self._rows.clear()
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

        self._section(scroll, "CODE OVERLAY & DSA  (keyboard — browser-suppressed)")
        self._row(scroll, config.CODE_HIDE_SHORTCUT, "Hide / recall the code overlay (keeps the answer)")
        self._row(scroll, config.CODE_CLEAR_SHORTCUT, "Clear the overlay and empty the screenshot buffer")
        if getattr(config, "CODE_COPY_SHORTCUT", ""):
            self._row(scroll, config.CODE_COPY_SHORTCUT, "Copy code to clipboard (works while click-through)")
        if getattr(config, "DSA_ADD_SHORTCUT", ""):
            self._row(scroll, config.DSA_ADD_SHORTCUT, "Add DSA screenshot to buffer (no mouse click needed)")
        if getattr(config, "DSA_SOLVE_SHORTCUT", ""):
            self._row(scroll, config.DSA_SOLVE_SHORTCUT, "Solve DSA from buffered screenshots (no Alt+click)")
        if getattr(config, "MODEL_CYCLE_SHORTCUT", ""):
            self._row(scroll, config.MODEL_CYCLE_SHORTCUT, "Cycle the active AI model via keyboard")
        if getattr(config, "CODE_CLICK_THROUGH_SHORTCUT", ""):
            self._row(scroll, config.CODE_CLICK_THROUGH_SHORTCUT, "Toggle code overlay click-through mode")
        if getattr(config, "CODE_OPACITY_UP_SHORTCUT", ""):
            self._row(scroll, config.CODE_OPACITY_UP_SHORTCUT, "Increase code overlay opacity (+10%, less transparent)")
        if getattr(config, "CODE_OPACITY_DOWN_SHORTCUT", ""):
            self._row(scroll, config.CODE_OPACITY_DOWN_SHORTCUT, "Decrease code overlay opacity (-10%, more transparent)")
        if getattr(config, "CODE_SCROLL_UP_SHORTCUT", ""):
            self._row(scroll, config.CODE_SCROLL_UP_SHORTCUT, "Scroll code overlay up (keyboard — no mouse needed)")
        if getattr(config, "CODE_SCROLL_DOWN_SHORTCUT", ""):
            self._row(scroll, config.CODE_SCROLL_DOWN_SHORTCUT, "Scroll code overlay down (keyboard — no mouse needed)")

        xb1 = (getattr(config, "XBUTTON1_ACTION", "") or "").strip().lower()
        xb2 = (getattr(config, "XBUTTON2_ACTION", "") or "").strip().lower()
        xb_parts = []
        if xb1 in _XBTN_LABELS:
            xb_parts.append(f"XButton1 = {_XBTN_LABELS[xb1]}")
        if xb2 in _XBTN_LABELS:
            xb_parts.append(f"XButton2 = {_XBTN_LABELS[xb2]}")
        if xb_parts:
            self._row(scroll, "Mouse Side Buttons", "Suppressed " + ", ".join(xb_parts))

        self._section(scroll, "WINDOW")
        if getattr(config, "LOCK_DASHBOARD_WHEN_ACTIVE", True):
            dash_desc = "Show / hide dashboard on standby (locked while engine is active; use Tray icon)"
        else:
            dash_desc = "Show / hide this dashboard"
        self._row(scroll, config.GLOBAL_SHORTCUT, dash_desc)

        self._section(scroll, "NOTES")
        ct_state = "enabled (clicks pass through)" if getattr(config, "CODE_CLICK_THROUGH", False) else "disabled (drag header to move, drag right/bottom edge or ⌟ corner to resize)"
        op_pct = int(round(float(getattr(config, "CODE_OVERLAY_OPACITY", 0.50)) * 100))
        from engine.leetcode_kb import LeetCodeKB
        kb_cnt = LeetCodeKB().count()
        kb_lbl = f"{kb_cnt} LeetCode problems indexed" if kb_cnt else "Not synced (sync in Preferences)"
        dsa_model_lbl = getattr(config, "DSA_MODEL", "") or "Auto-best (upgrades lite models to Pro/Flash for DSA)"
        offline_lbl = (
            "enabled (auto-switches to local Ollama + LeetCode KB if offline)"
            if getattr(config, "AUTO_OFFLINE_FALLBACK", True)
            else "disabled"
        )
        fb_lbl = (
            f"{config.FALLBACK_PROVIDER}/{config.FALLBACK_MODEL}"
            if getattr(config, "FALLBACK_ENABLED", True)
            else "off"
        )
        for note in [
            f"Active provider: {config.ACTIVE_PROVIDER}/{config.ACTIVE_MODEL} | Fallback: {fb_lbl} | Offline failover: {offline_lbl}.",
            f"Default DSA language when none is detected: {config.DEFAULT_DSA_LANGUAGE} | DSA model: {dsa_model_lbl}",
            f"Local DSA Knowledge Base: {kb_lbl}.",
            "Buffer clears automatically after a successful DSA solve.",
            f"Code overlay opens at half-screen width and {op_pct}% opacity; scrolls with mouse wheel or keyboard shortcuts and never auto-closes.",
            f"Click-through (WS_EX_TRANSPARENT) is {ct_state}; hide/recall toggles alpha (0 <-> {op_pct}%) with zero ShowWindow focus change.",
            "Single-key suppressed shortcuts (e.g. F8 / F9 / F10) and modifier combos are configurable in Preferences / settings.json.",
            "Shift / Ctrl triple-taps skip the solve cooldown; the plain aptitude tap uses it.",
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
