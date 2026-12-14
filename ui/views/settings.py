import logging
import threading
import customtkinter as ctk
from typing import Callable

from config import config
from engine.ollama_advisor import format_hardware_summary, recommend_ollama_models
from utils.keys import parse_win32_hotkey

logger = logging.getLogger("PreferencesView")

_COLORS = {
    "bg":       "#0A0B10",
    "surface":  "#12141C",
    "border":   "#252838",
    "pass":     "#22C55E",
    "fail":     "#EF4444",
    "text":     "#F3F4F6",
    "muted":    "#9CA3AF",
    "accent":   "#6366F1",
    "accent_hover": "#4F46E5",
}

class PreferencesView(ctk.CTkFrame):
    def __init__(
        self,
        parent,
        on_shortcut_changed: Callable[[str], None],
        on_select_region: Callable[[], None],
        **kwargs
    ):
        super().__init__(parent, fg_color="transparent", **kwargs)
        self.on_shortcut_changed = on_shortcut_changed
        self.on_select_region = on_select_region
        self._build()

    def _build(self) -> None:
        title_lbl = ctk.CTkLabel(
            self,
            text="System Preferences",
            font=ctk.CTkFont(family="Segoe UI Variable", size=24, weight="bold"),
            text_color=_COLORS["text"]
        )
        title_lbl.pack(anchor="w", pady=(10, 2))
        desc_lbl = ctk.CTkLabel(
            self,
            text="Manage visual analysis providers, models, API keys, and hotkeys.",
            text_color=_COLORS["muted"],
            font=ctk.CTkFont(family="Segoe UI Variable", size=13)
        )
        desc_lbl.pack(anchor="w", pady=(0, 15))
        scroll = ctk.CTkScrollableFrame(
            self,
            fg_color=_COLORS["surface"],
            border_width=1,
            border_color=_COLORS["border"],
            corner_radius=16
        )
        scroll.pack(fill="both", expand=True)
        self._grid = ctk.CTkFrame(scroll, fg_color="transparent")
        self._grid.pack(fill="x", padx=20, pady=10)
        self._grid.grid_columnconfigure(0, weight=1)
        self._grid.grid_columnconfigure(1, weight=1)
        row = 0

        # Provider Selection
        ctk.CTkLabel(
            self._grid,
            text="Active Vision Provider:",
            font=ctk.CTkFont(family="Segoe UI Variable", weight="bold", size=12),
            text_color=_COLORS["text"]
        ).grid(row=row, column=0, padx=15, pady=12, sticky="w")
        self._opt_provider = ctk.CTkOptionMenu(
            self._grid,
            values=["gemini", "openrouter", "openai", "ollama"],
            fg_color=_COLORS["bg"],
            button_color=_COLORS["bg"],
            button_hover_color=_COLORS["border"],
            dropdown_fg_color=_COLORS["surface"],
            dropdown_hover_color=_COLORS["border"],
            dropdown_text_color=_COLORS["text"],
            font=ctk.CTkFont(family="Segoe UI Variable", size=12),
            height=32,
            corner_radius=8
        )
        self._opt_provider.set(config.ACTIVE_PROVIDER)
        self._opt_provider.grid(row=row, column=1, padx=15, pady=12, sticky="ew")
        row += 1

        # Cloud provider model (Gemini / OpenAI / OpenRouter)
        ctk.CTkLabel(
            self._grid,
            text="Model (Gemini / OpenAI / OpenRouter):",
            font=ctk.CTkFont(family="Segoe UI Variable", weight="bold", size=12),
            text_color=_COLORS["text"]
        ).grid(row=row, column=0, padx=15, pady=12, sticky="w")
        self._ent_model = ctk.CTkEntry(
            self._grid, font=ctk.CTkFont(family="Consolas"),
            fg_color=_COLORS["bg"], border_color=_COLORS["border"], height=32, corner_radius=8
        )
        cloud_model = config.ACTIVE_MODEL if config.ACTIVE_PROVIDER != "ollama" else "gemini-2.5-flash-lite"
        self._ent_model.insert(0, cloud_model)
        self._ent_model.grid(row=row, column=1, padx=15, pady=12, sticky="ew")
        row += 1

        # Ollama model — fetched from device on demand (synchronous, localhost)
        ctk.CTkLabel(
            self._grid,
            text="Ollama Model:",
            font=ctk.CTkFont(family="Segoe UI Variable", weight="bold", size=12),
            text_color=_COLORS["text"]
        ).grid(row=row, column=0, padx=15, pady=12, sticky="w")
        ollama_model_frm = ctk.CTkFrame(self._grid, fg_color="transparent")
        ollama_model_frm.grid(row=row, column=1, padx=15, pady=12, sticky="ew")
        ollama_model_frm.grid_columnconfigure(0, weight=1)
        _ollama_init = config.ACTIVE_MODEL if config.ACTIVE_PROVIDER == "ollama" else "(click Load)"
        self._opt_ollama_model = ctk.CTkOptionMenu(
            ollama_model_frm,
            values=[_ollama_init],
            fg_color=_COLORS["bg"],
            button_color=_COLORS["bg"],
            button_hover_color=_COLORS["border"],
            dropdown_fg_color=_COLORS["surface"],
            dropdown_hover_color=_COLORS["border"],
            dropdown_text_color=_COLORS["text"],
            font=ctk.CTkFont(family="Consolas", size=12),
            height=32,
            corner_radius=8,
        )
        self._opt_ollama_model.set(_ollama_init)
        self._opt_ollama_model.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        ctk.CTkButton(
            ollama_model_frm,
            text="Load",
            height=32,
            width=60,
            fg_color="#1E1C2E",
            hover_color=_COLORS["border"],
            border_width=1,
            border_color=_COLORS["border"],
            text_color=_COLORS["accent"],
            corner_radius=8,
            command=self._load_ollama_models
        ).grid(row=0, column=1, sticky="e")
        row += 1

        # API Keys Fields
        ctk.CTkLabel(
            self._grid,
            text="Gemini API Key:",
            font=ctk.CTkFont(family="Segoe UI Variable", weight="bold", size=12),
            text_color=_COLORS["text"]
        ).grid(row=row, column=0, padx=15, pady=12, sticky="w")
        self._ent_gemini_key = ctk.CTkEntry(
            self._grid, font=ctk.CTkFont(family="Consolas"),
            placeholder_text="Enter Gemini API Key",
            fg_color=_COLORS["bg"], border_color=_COLORS["border"], height=32, corner_radius=8,
            show="*"
        )
        self._ent_gemini_key.insert(0, config.get_api_key("gemini"))
        self._ent_gemini_key.grid(row=row, column=1, padx=15, pady=12, sticky="ew")
        row += 1

        ctk.CTkLabel(
            self._grid,
            text="OpenAI API Key:",
            font=ctk.CTkFont(family="Segoe UI Variable", weight="bold", size=12),
            text_color=_COLORS["text"]
        ).grid(row=row, column=0, padx=15, pady=12, sticky="w")
        self._ent_openai_key = ctk.CTkEntry(
            self._grid, font=ctk.CTkFont(family="Consolas"),
            placeholder_text="Enter OpenAI API Key",
            fg_color=_COLORS["bg"], border_color=_COLORS["border"], height=32, corner_radius=8,
            show="*"
        )
        self._ent_openai_key.insert(0, config.get_api_key("openai"))
        self._ent_openai_key.grid(row=row, column=1, padx=15, pady=12, sticky="ew")
        row += 1

        ctk.CTkLabel(
            self._grid,
            text="OpenRouter API Key:",
            font=ctk.CTkFont(family="Segoe UI Variable", weight="bold", size=12),
            text_color=_COLORS["text"]
        ).grid(row=row, column=0, padx=15, pady=12, sticky="w")
        self._ent_openrouter_key = ctk.CTkEntry(
            self._grid, font=ctk.CTkFont(family="Consolas"),
            placeholder_text="Enter OpenRouter API Key",
            fg_color=_COLORS["bg"], border_color=_COLORS["border"], height=32, corner_radius=8,
            show="*"
        )
        self._ent_openrouter_key.insert(0, config.get_api_key("openrouter"))
        self._ent_openrouter_key.grid(row=row, column=1, padx=15, pady=12, sticky="ew")
        row += 1

        # Ollama local provider
        ctk.CTkLabel(
            self._grid,
            text="Ollama Base URL:",
            font=ctk.CTkFont(family="Segoe UI Variable", weight="bold", size=12),
            text_color=_COLORS["text"]
        ).grid(row=row, column=0, padx=15, pady=12, sticky="w")
        self._ent_ollama_url = ctk.CTkEntry(
            self._grid, font=ctk.CTkFont(family="Consolas"),
            placeholder_text="http://localhost:11434",
            fg_color=_COLORS["bg"], border_color=_COLORS["border"], height=32, corner_radius=8
        )
        self._ent_ollama_url.insert(0, config.OLLAMA_BASE_URL)
        self._ent_ollama_url.grid(row=row, column=1, padx=15, pady=12, sticky="ew")
        row += 1

        ctk.CTkLabel(
            self._grid,
            text="Install Ollama Model:",
            font=ctk.CTkFont(family="Segoe UI Variable", weight="bold", size=12),
            text_color=_COLORS["text"]
        ).grid(row=row, column=0, padx=15, pady=12, sticky="w")
        ollama_btn_frm = ctk.CTkFrame(self._grid, fg_color="transparent")
        ollama_btn_frm.grid(row=row, column=1, padx=15, pady=12, sticky="ew")
        ollama_btn_frm.grid_columnconfigure(0, weight=1)
        self._ent_ollama_install = ctk.CTkEntry(
            ollama_btn_frm,
            font=ctk.CTkFont(family="Consolas"),
            placeholder_text="e.g. qwen3-vl:8b, qwen2.5vl:7b, qwen2.5-coder:14b",
            fg_color=_COLORS["bg"],
            border_color=_COLORS["border"],
            height=32,
            corner_radius=8
        )
        self._ent_ollama_install.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        btn_install = ctk.CTkButton(
            ollama_btn_frm,
            text="Install",
            height=32,
            width=70,
            fg_color="#1E1C2E",
            hover_color=_COLORS["border"],
            border_width=1,
            border_color=_COLORS["border"],
            text_color=_COLORS["accent"],
            corner_radius=8,
            command=self._install_ollama_model
        )
        btn_install.grid(row=0, column=1, sticky="e")
        row += 1

        # Hardware-recommended offline presets
        rec = recommend_ollama_models()
        self._offline_best_vision = rec["best_vision"]
        preset_labels = [
            f"{spec.model} ({spec.role}, {spec.size_gb:.1f} GB)"
            for spec in rec["recommended"]
        ]
        ctk.CTkLabel(
            self._grid,
            text=f"Offline Presets ({format_hardware_summary(rec['hardware'])}):",
            font=ctk.CTkFont(family="Segoe UI Variable", weight="bold", size=11),
            text_color=_COLORS["muted"],
            wraplength=280,
            justify="left",
        ).grid(row=row, column=0, padx=15, pady=12, sticky="w")
        preset_frm = ctk.CTkFrame(self._grid, fg_color="transparent")
        preset_frm.grid(row=row, column=1, padx=15, pady=12, sticky="ew")
        preset_frm.grid_columnconfigure(0, weight=1)
        self._opt_offline_preset = ctk.CTkOptionMenu(
            preset_frm,
            values=preset_labels,
            fg_color=_COLORS["bg"],
            button_color=_COLORS["bg"],
            button_hover_color=_COLORS["border"],
            dropdown_fg_color=_COLORS["surface"],
            dropdown_hover_color=_COLORS["border"],
            dropdown_text_color=_COLORS["text"],
            font=ctk.CTkFont(family="Consolas", size=11),
            height=32,
            corner_radius=8,
        )
        self._opt_offline_preset.set(preset_labels[0])
        self._opt_offline_preset.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        ctk.CTkButton(
            preset_frm,
            text="Pull Preset",
            height=32,
            width=90,
            fg_color="#1E1C2E",
            hover_color=_COLORS["border"],
            border_width=1,
            border_color=_COLORS["border"],
            text_color=_COLORS["accent"],
            corner_radius=8,
            command=self._pull_selected_preset,
        ).grid(row=0, column=1, sticky="e")
        row += 1

        # Fallback Configurations
        ctk.CTkLabel(
            self._grid,
            text="Enable Provider Fallback:",
            font=ctk.CTkFont(family="Segoe UI Variable", weight="bold", size=12),
            text_color=_COLORS["text"]
        ).grid(row=row, column=0, padx=15, pady=12, sticky="w")
        self._chk_fallback = ctk.CTkCheckBox(
            self._grid,
            text="",
            fg_color=_COLORS["accent"],
            hover_color=_COLORS["accent_hover"],
            corner_radius=4
        )
        if config.FALLBACK_ENABLED:
            self._chk_fallback.select()
        else:
            self._chk_fallback.deselect()
        self._chk_fallback.grid(row=row, column=1, padx=15, pady=12, sticky="w")
        row += 1

        ctk.CTkLabel(
            self._grid,
            text="Fallback Vision Provider:",
            font=ctk.CTkFont(family="Segoe UI Variable", weight="bold", size=12),
            text_color=_COLORS["text"]
        ).grid(row=row, column=0, padx=15, pady=12, sticky="w")
        self._opt_fb_provider = ctk.CTkOptionMenu(
            self._grid,
            values=["gemini", "openrouter", "openai", "ollama"],
            fg_color=_COLORS["bg"],
            button_color=_COLORS["bg"],
            button_hover_color=_COLORS["border"],
            dropdown_fg_color=_COLORS["surface"],
            dropdown_hover_color=_COLORS["border"],
            dropdown_text_color=_COLORS["text"],
            font=ctk.CTkFont(family="Segoe UI Variable", size=12),
            height=32,
            corner_radius=8
        )
        self._opt_fb_provider.set(config.FALLBACK_PROVIDER)
        self._opt_fb_provider.grid(row=row, column=1, padx=15, pady=12, sticky="ew")
        row += 1

        ctk.CTkLabel(
            self._grid,
            text="Fallback Vision Model:",
            font=ctk.CTkFont(family="Segoe UI Variable", weight="bold", size=12),
            text_color=_COLORS["text"]
        ).grid(row=row, column=0, padx=15, pady=12, sticky="w")
        self._ent_fb_model = ctk.CTkEntry(
            self._grid, font=ctk.CTkFont(family="Consolas"),
            fg_color=_COLORS["bg"], border_color=_COLORS["border"], height=32, corner_radius=8
        )
        self._ent_fb_model.insert(0, config.FALLBACK_MODEL)
        self._ent_fb_model.grid(row=row, column=1, padx=15, pady=12, sticky="ew")
        row += 1

        # Overlay settings
        ctk.CTkLabel(
            self._grid,
            text="Answer Overlay Duration (seconds):",
            font=ctk.CTkFont(family="Segoe UI Variable", weight="bold", size=12),
            text_color=_COLORS["text"]
        ).grid(row=row, column=0, padx=15, pady=12, sticky="w")
        self._ent_dur = ctk.CTkEntry(
            self._grid, font=ctk.CTkFont(family="Consolas"),
            fg_color=_COLORS["bg"], border_color=_COLORS["border"], height=32, corner_radius=8
        )
        self._ent_dur.insert(0, str(config.RESPONSE_DURATION))
        self._ent_dur.grid(row=row, column=1, padx=15, pady=12, sticky="ew")
        row += 1

        # Text size setting
        ctk.CTkLabel(
            self._grid,
            text="Answer Text Size (pt):",
            font=ctk.CTkFont(family="Segoe UI Variable", weight="bold", size=12),
            text_color=_COLORS["text"]
        ).grid(row=row, column=0, padx=15, pady=12, sticky="w")
        self._ent_font_size = ctk.CTkEntry(
            self._grid, font=ctk.CTkFont(family="Consolas"),
            fg_color=_COLORS["bg"], border_color=_COLORS["border"], height=32, corner_radius=8
        )
        self._ent_font_size.insert(0, str(config.RESPONSE_FONT_SIZE))
        self._ent_font_size.grid(row=row, column=1, padx=15, pady=12, sticky="ew")
        row += 1

        # Max characters setting
        ctk.CTkLabel(
            self._grid,
            text="Max Characters on Display:",
            font=ctk.CTkFont(family="Segoe UI Variable", weight="bold", size=12),
            text_color=_COLORS["text"]
        ).grid(row=row, column=0, padx=15, pady=12, sticky="w")
        self._ent_max_chars = ctk.CTkEntry(
            self._grid, font=ctk.CTkFont(family="Consolas"),
            fg_color=_COLORS["bg"], border_color=_COLORS["border"], height=32, corner_radius=8
        )
        self._ent_max_chars.insert(0, str(config.MAX_RESPONSE_LENGTH))
        self._ent_max_chars.grid(row=row, column=1, padx=15, pady=12, sticky="ew")
        row += 1

        # Gesture window setting
        ctk.CTkLabel(
            self._grid,
            text="Triple-Tap Detection Window (seconds):",
            font=ctk.CTkFont(family="Segoe UI Variable", weight="bold", size=12),
            text_color=_COLORS["text"]
        ).grid(row=row, column=0, padx=15, pady=12, sticky="w")
        self._ent_tap = ctk.CTkEntry(
            self._grid, font=ctk.CTkFont(family="Consolas"),
            fg_color=_COLORS["bg"], border_color=_COLORS["border"], height=32, corner_radius=8
        )
        self._ent_tap.insert(0, str(config.TRIPLE_TAP_WINDOW))
        self._ent_tap.grid(row=row, column=1, padx=15, pady=12, sticky="ew")
        row += 1

        # Shortcut setting
        ctk.CTkLabel(
            self._grid,
            text="Global Toggle Shortcut (e.g. Ctrl+Shift+S):",
            font=ctk.CTkFont(family="Segoe UI Variable", weight="bold", size=12),
            text_color=_COLORS["text"]
        ).grid(row=row, column=0, padx=15, pady=12, sticky="w")
        self._ent_shortcut = ctk.CTkEntry(
            self._grid, font=ctk.CTkFont(family="Consolas"),
            fg_color=_COLORS["bg"], border_color=_COLORS["border"], height=32, corner_radius=8
        )
        self._ent_shortcut.insert(0, config.GLOBAL_SHORTCUT)
        self._ent_shortcut.grid(row=row, column=1, padx=15, pady=12, sticky="ew")
        row += 1

        # DSA default language
        ctk.CTkLabel(
            self._grid,
            text="Default DSA Language (fallback):",
            font=ctk.CTkFont(family="Segoe UI Variable", weight="bold", size=12),
            text_color=_COLORS["text"]
        ).grid(row=row, column=0, padx=15, pady=12, sticky="w")
        self._ent_dsa_lang = ctk.CTkEntry(
            self._grid, font=ctk.CTkFont(family="Consolas"),
            placeholder_text="e.g. python, cpp, java",
            fg_color=_COLORS["bg"], border_color=_COLORS["border"], height=32, corner_radius=8
        )
        self._ent_dsa_lang.insert(0, config.DEFAULT_DSA_LANGUAGE)
        self._ent_dsa_lang.grid(row=row, column=1, padx=15, pady=12, sticky="ew")
        row += 1

        self._ent_dsa_model, row = self._add_entry_row(
            row, "DSA Coding Model (blank = auto-best):",
            getattr(config, "DSA_MODEL", ""), "e.g. gemini-2.5-pro or qwen2.5-coder:14b"
        )

        # Code overlay hide/recall shortcut
        ctk.CTkLabel(
            self._grid,
            text="Code Overlay Hide/Recall Shortcut:",
            font=ctk.CTkFont(family="Segoe UI Variable", weight="bold", size=12),
            text_color=_COLORS["text"]
        ).grid(row=row, column=0, padx=15, pady=12, sticky="w")
        self._ent_code_hide = ctk.CTkEntry(
            self._grid, font=ctk.CTkFont(family="Consolas"),
            fg_color=_COLORS["bg"], border_color=_COLORS["border"], height=32, corner_radius=8
        )
        self._ent_code_hide.insert(0, config.CODE_HIDE_SHORTCUT)
        self._ent_code_hide.grid(row=row, column=1, padx=15, pady=12, sticky="ew")
        row += 1

        # Code overlay clear shortcut
        ctk.CTkLabel(
            self._grid,
            text="Code Overlay Clear Shortcut:",
            font=ctk.CTkFont(family="Segoe UI Variable", weight="bold", size=12),
            text_color=_COLORS["text"]
        ).grid(row=row, column=0, padx=15, pady=12, sticky="w")
        self._ent_code_clear = ctk.CTkEntry(
            self._grid, font=ctk.CTkFont(family="Consolas"),
            fg_color=_COLORS["bg"], border_color=_COLORS["border"], height=32, corner_radius=8
        )
        self._ent_code_clear.insert(0, config.CODE_CLEAR_SHORTCUT)
        self._ent_code_clear.grid(row=row, column=1, padx=15, pady=12, sticky="ew")
        row += 1

        self._ent_code_copy, row = self._add_entry_row(
            row, "Code Copy Shortcut (blank = off):",
            getattr(config, "CODE_COPY_SHORTCUT", ""), "e.g. Ctrl+Shift+C or F7"
        )
        self._ent_dsa_add, row = self._add_entry_row(
            row, "DSA Add Shot Shortcut (blank = off):",
            getattr(config, "DSA_ADD_SHORTCUT", ""), "e.g. Ctrl+Shift+S or F8"
        )
        self._ent_dsa_solve, row = self._add_entry_row(
            row, "DSA Solve Shortcut (blank = off):",
            getattr(config, "DSA_SOLVE_SHORTCUT", ""), "e.g. Ctrl+Shift+D or F9"
        )
        self._ent_model_cycle, row = self._add_entry_row(
            row, "Model Cycle Shortcut (blank = off):",
            getattr(config, "MODEL_CYCLE_SHORTCUT", ""), "e.g. F10 (optional)"
        )
        self._ent_code_opacity, row = self._add_entry_row(
            row, "Code Overlay Opacity (0.20–1.00):",
            f"{getattr(config, 'CODE_OVERLAY_OPACITY', 0.50):.2f}", "0.50 = 50% transparent"
        )
        self._ent_opacity_up, row = self._add_entry_row(
            row, "Opacity Up Shortcut (blank = off):",
            getattr(config, "CODE_OPACITY_UP_SHORTCUT", ""), "e.g. Ctrl+Shift+Up or F11"
        )
        self._ent_opacity_down, row = self._add_entry_row(
            row, "Opacity Down Shortcut (blank = off):",
            getattr(config, "CODE_OPACITY_DOWN_SHORTCUT", ""), "e.g. Ctrl+Shift+Down or F12"
        )
        self._ent_scroll_up, row = self._add_entry_row(
            row, "Code Scroll Up Shortcut (blank = off):",
            getattr(config, "CODE_SCROLL_UP_SHORTCUT", ""), "e.g. Ctrl+Shift+Page_Up"
        )
        self._ent_scroll_down, row = self._add_entry_row(
            row, "Code Scroll Down Shortcut (blank = off):",
            getattr(config, "CODE_SCROLL_DOWN_SHORTCUT", ""), "e.g. Ctrl+Shift+Page_Down"
        )

        # Mouse side buttons (XButton1 / XButton2)
        xb_choices = ["off", "dsa_add", "dsa_solve", "cycle_model", "mcq"]
        ctk.CTkLabel(
            self._grid,
            text="Mouse Side Buttons (XButton1 / XButton2):",
            font=ctk.CTkFont(family="Segoe UI Variable", weight="bold", size=12),
            text_color=_COLORS["text"]
        ).grid(row=row, column=0, padx=15, pady=12, sticky="w")
        xb_frm = ctk.CTkFrame(self._grid, fg_color="transparent")
        xb_frm.grid(row=row, column=1, padx=15, pady=12, sticky="ew")
        self._opt_xb1 = ctk.CTkOptionMenu(
            xb_frm, values=xb_choices, fg_color=_COLORS["bg"],
            button_color=_COLORS["border"], button_hover_color=_COLORS["accent"],
            height=30, width=130, corner_radius=8
        )
        self._opt_xb1.set((getattr(config, "XBUTTON1_ACTION", "") or "off").lower())
        self._opt_xb1.pack(side="left", padx=(0, 10))
        self._opt_xb2 = ctk.CTkOptionMenu(
            xb_frm, values=xb_choices, fg_color=_COLORS["bg"],
            button_color=_COLORS["border"], button_hover_color=_COLORS["accent"],
            height=30, width=130, corner_radius=8
        )
        self._opt_xb2.set((getattr(config, "XBUTTON2_ACTION", "") or "off").lower())
        self._opt_xb2.pack(side="left")
        row += 1

        # Focus-safety switches
        ctk.CTkLabel(
            self._grid,
            text="Focus-Safety Modes:",
            font=ctk.CTkFont(family="Segoe UI Variable", weight="bold", size=12),
            text_color=_COLORS["text"]
        ).grid(row=row, column=0, padx=15, pady=12, sticky="w")
        safe_frm = ctk.CTkFrame(self._grid, fg_color="transparent")
        safe_frm.grid(row=row, column=1, padx=15, pady=12, sticky="ew")
        self._chk_click_through = ctk.CTkCheckBox(
            safe_frm, text="Click-through code overlay",
            font=ctk.CTkFont(family="Segoe UI Variable", size=12),
            fg_color=_COLORS["accent"], hover_color=_COLORS["accent_hover"]
        )
        if getattr(config, "CODE_CLICK_THROUGH", False):
            self._chk_click_through.select()
        self._chk_click_through.pack(side="left", padx=(0, 16))
        self._chk_lock_dash = ctk.CTkCheckBox(
            safe_frm, text="Lock dashboard hotkey while active",
            font=ctk.CTkFont(family="Segoe UI Variable", size=12),
            fg_color=_COLORS["accent"], hover_color=_COLORS["accent_hover"]
        )
        if getattr(config, "LOCK_DASHBOARD_WHEN_ACTIVE", True):
            self._chk_lock_dash.select()
        self._chk_lock_dash.pack(side="left")
        row += 1

        # Auto-offline failover switch
        ctk.CTkLabel(
            self._grid,
            text="Offline Auto-Failover:",
            font=ctk.CTkFont(family="Segoe UI Variable", weight="bold", size=12),
            text_color=_COLORS["text"]
        ).grid(row=row, column=0, padx=15, pady=12, sticky="w")
        self._chk_auto_offline = ctk.CTkCheckBox(
            self._grid,
            text="Auto-switch to local Ollama when no internet",
            font=ctk.CTkFont(family="Segoe UI Variable", size=12),
            fg_color=_COLORS["accent"], hover_color=_COLORS["accent_hover"]
        )
        if getattr(config, "AUTO_OFFLINE_FALLBACK", True):
            self._chk_auto_offline.select()
        self._chk_auto_offline.grid(row=row, column=1, padx=15, pady=12, sticky="w")
        row += 1

        # Local LeetCode Knowledge Base controls
        ctk.CTkLabel(
            self._grid,
            text="DSA Knowledge Base:",
            font=ctk.CTkFont(family="Segoe UI Variable", weight="bold", size=12),
            text_color=_COLORS["text"]
        ).grid(row=row, column=0, padx=15, pady=12, sticky="w")
        kb_frm = ctk.CTkFrame(self._grid, fg_color="transparent")
        kb_frm.grid(row=row, column=1, padx=15, pady=12, sticky="ew")
        self._chk_dsa_kb = ctk.CTkCheckBox(
            kb_frm, text="Use local LeetCode KB",
            font=ctk.CTkFont(family="Segoe UI Variable", size=12),
            fg_color=_COLORS["accent"], hover_color=_COLORS["accent_hover"]
        )
        if getattr(config, "DSA_KB_ENABLED", True):
            self._chk_dsa_kb.select()
        self._chk_dsa_kb.pack(side="left", padx=(0, 16))
        self._btn_sync_kb = ctk.CTkButton(
            kb_frm,
            text="Sync LeetCode KB",
            width=145,
            height=30,
            font=ctk.CTkFont(family="Segoe UI Variable", weight="bold", size=12),
            fg_color=_COLORS["accent"],
            hover_color=_COLORS["accent_hover"],
            command=self._sync_kb_clicked,
        )
        self._btn_sync_kb.pack(side="left")
        row += 1

        # Coordinates setting
        ctk.CTkLabel(
            self._grid,
            text="Screen Capture Coordinates:",
            font=ctk.CTkFont(family="Segoe UI Variable", weight="bold", size=12),
            text_color=_COLORS["text"]
        ).grid(row=row, column=0, padx=15, pady=12, sticky="w")
        coords_frm = ctk.CTkFrame(self._grid, fg_color="transparent")
        coords_frm.grid(row=row, column=1, padx=15, pady=12, sticky="ew")
        self.lbl_crop_coords = ctk.CTkLabel(
            coords_frm,
            text=f"Current: {config.CROP_BOX if config.CROP_BOX else 'Full Screen'}",
            font=ctk.CTkFont(family="Consolas", size=11),
            text_color=_COLORS["muted"]
        )
        self.lbl_crop_coords.pack(side="left", pady=0)
        btn_select_region = ctk.CTkButton(
            coords_frm,
            text="Redefine",
            height=28,
            width=80,
            fg_color="#1E1C2E",
            hover_color=_COLORS["border"],
            border_width=1,
            border_color=_COLORS["border"],
            text_color=_COLORS["accent"],
            corner_radius=8,
            command=self._on_redefine_clicked
        )
        btn_select_region.pack(side="right", padx=0)
        row += 1

        self._lbl_status = ctk.CTkLabel(
            scroll,
            text="",
            font=ctk.CTkFont(family="Segoe UI Variable", size=12, weight="bold")
        )
        self._lbl_status.pack(pady=(10, 0))
        btn_save = ctk.CTkButton(
            scroll,
            text="Save System Configuration",
            height=40,
            fg_color=_COLORS["accent"],
            hover_color=_COLORS["accent_hover"],
            text_color="#FFFFFF",
            font=ctk.CTkFont(family="Segoe UI Variable", weight="bold", size=13),
            corner_radius=12,
            command=self._save_preferences
        )
        btn_save.pack(pady=20, padx=30, fill="x")

    def _add_entry_row(self, row: int, label: str, initial: str, placeholder: str = ""):
        ctk.CTkLabel(
            self._grid,
            text=label,
            font=ctk.CTkFont(family="Segoe UI Variable", weight="bold", size=12),
            text_color=_COLORS["text"]
        ).grid(row=row, column=0, padx=15, pady=12, sticky="w")
        ent = ctk.CTkEntry(
            self._grid, font=ctk.CTkFont(family="Consolas"),
            placeholder_text=placeholder,
            fg_color=_COLORS["bg"], border_color=_COLORS["border"], height=32, corner_radius=8
        )
        if initial:
            ent.insert(0, initial)
        ent.grid(row=row, column=1, padx=15, pady=12, sticky="ew")
        return ent, row + 1

    def _on_redefine_clicked(self) -> None:
        if self.on_select_region:
            self.on_select_region()
            self.after(500, self._update_coords_display)

    def _update_coords_display(self) -> None:
        box_text = f"Current: {config.CROP_BOX if config.CROP_BOX else 'Full Screen'}"
        self.lbl_crop_coords.configure(text=box_text)

    def _load_ollama_models(self) -> None:
        from network.api_client import get_ollama_provider
        base_url = self._ent_ollama_url.get().strip() or "http://localhost:11434"
        op = get_ollama_provider()
        if not op.is_running(base_url):
            self._set_status("Ollama not running — install from ollama.com")
            return
        models = op.list_models(base_url)
        if not models:
            self._set_status("No models installed. Use Install Model below.", is_error=False)
            return
        self._opt_ollama_model.configure(values=models)
        self._opt_ollama_model.set(models[0])
        self._set_status(f"{len(models)} model(s) found. Select one.", is_error=False)

    def _pull_selected_preset(self) -> None:
        sel = self._opt_offline_preset.get().strip()
        model = sel.split(" (", 1)[0].strip() if sel else ""
        if model:
            self._ent_ollama_install.delete(0, "end")
            self._ent_ollama_install.insert(0, model)
            self._install_ollama_model()

    def _install_ollama_model(self) -> None:
        from network.api_client import get_ollama_provider
        model = self._ent_ollama_install.get().strip()
        if not model:
            self._set_status("Type a model name to install (e.g. qwen3-vl:8b, qwen2.5-coder:14b).")
            return
        base_url = self._ent_ollama_url.get().strip() or "http://localhost:11434"
        op = get_ollama_provider()
        self._set_status(f"Connecting to Ollama at {base_url}...", is_error=False)

        def _run():
            if not op.is_running(base_url):
                self.after(0, lambda: self._set_status(
                    "Ollama not running — install from ollama.com, then restart."
                ))
                return
            if op.is_model_installed(base_url, model):
                self.after(0, lambda: self._set_status(
                    f"✓ {model} already installed.", is_error=False
                ))
                return

            def _cb(msg):
                self.after(0, lambda m=msg: self._set_status(m, is_error=False))

            ok = op.pull_model(base_url, model, _cb)
            if ok:
                self.after(0, lambda: self._set_status(
                    f"✓ {model} installed — ready to use.", is_error=False
                ))
            else:
                self.after(0, lambda: self._set_status(
                    f"Failed to install {model}. Check Ollama is running."
                ))

        threading.Thread(target=_run, daemon=True).start()

    def _set_status(self, text: str, is_error: bool = True) -> None:
        color = _COLORS["fail"] if is_error else _COLORS["pass"]
        self._lbl_status.configure(text=text, text_color=color)

    @staticmethod
    def _shortcut_error(shortcut: str, allow_empty: bool = False, allow_single_fn: bool = True) -> str:
        """Returns a human error string if the shortcut is invalid, else ''."""
        if not shortcut:
            return "" if allow_empty else "Shortcut cannot be empty."
        parts = [p.strip().lower() for p in shortcut.split('+') if p.strip()]
        modifiers = {'ctrl', 'control', 'shift', 'alt'}
        if len(parts) == 1 and allow_single_fn and parts[0] in {f"f{i}" for i in range(1, 13)}:
            return ""
        if len(parts) < 2 or not any(p in modifiers for p in parts):
            return "Use a modifier + key (e.g. Ctrl+Shift+H) or a function key (F1–F12)."
        non_modifiers = [p for p in parts if p not in modifiers]
        if len(non_modifiers) == 0:
            return "Shortcut must end with a non-modifier key (e.g. S, K, F8)."
        if len(non_modifiers) > 1:
            return "Shortcut can only have one non-modifier key."
        if parse_win32_hotkey(shortcut) is None:
            return f"Unsupported key '{non_modifiers[0]}'."
        return ""

    def _save_preferences(self) -> None:
        try:
            shortcut = self._ent_shortcut.get().strip()
            err = self._shortcut_error(shortcut, allow_empty=False, allow_single_fn=False)
            if err:
                self._set_status(f"Global shortcut: {err}")
                return

            code_hide = self._ent_code_hide.get().strip()
            err = self._shortcut_error(code_hide, allow_empty=False, allow_single_fn=True)
            if err:
                self._set_status(f"Code hide/recall shortcut: {err}")
                return

            code_clear = self._ent_code_clear.get().strip()
            err = self._shortcut_error(code_clear, allow_empty=False, allow_single_fn=True)
            if err:
                self._set_status(f"Code clear shortcut: {err}")
                return

            optional_shortcuts = [
                ("Code copy shortcut", self._ent_code_copy.get().strip()),
                ("DSA add shot shortcut", self._ent_dsa_add.get().strip()),
                ("DSA solve shortcut", self._ent_dsa_solve.get().strip()),
                ("Model cycle shortcut", self._ent_model_cycle.get().strip()),
                ("Opacity up shortcut", self._ent_opacity_up.get().strip()),
                ("Opacity down shortcut", self._ent_opacity_down.get().strip()),
                ("Scroll up shortcut", self._ent_scroll_up.get().strip()),
                ("Scroll down shortcut", self._ent_scroll_down.get().strip()),
            ]
            for label, val in optional_shortcuts:
                err = self._shortcut_error(val, allow_empty=True, allow_single_fn=True)
                if err:
                    self._set_status(f"{label}: {err}")
                    return

            dsa_lang = self._ent_dsa_lang.get().strip()
            if not dsa_lang:
                self._set_status("Default DSA language cannot be empty.")
                return

            # Update configurations
            config.ACTIVE_PROVIDER = self._opt_provider.get().strip()
            if config.ACTIVE_PROVIDER == "ollama":
                ollama_sel = self._opt_ollama_model.get().strip()
                skip = {"(click Load)", "(click Refresh)", "(no models installed)", "Ollama not running"}
                default_offline = getattr(self, "_offline_best_vision", "qwen3-vl:8b")
                config.ACTIVE_MODEL = ollama_sel if ollama_sel not in skip else default_offline
            else:
                config.ACTIVE_MODEL = self._ent_model.get().strip()

            # Save API keys
            config.set_api_key("gemini", self._ent_gemini_key.get().strip())
            config.set_api_key("openai", self._ent_openai_key.get().strip())
            config.set_api_key("openrouter", self._ent_openrouter_key.get().strip())

            ollama_url = self._ent_ollama_url.get().strip()
            config.OLLAMA_BASE_URL = ollama_url if ollama_url else "http://localhost:11434"
            
            config.FALLBACK_ENABLED = bool(self._chk_fallback.get())
            config.FALLBACK_PROVIDER = self._opt_fb_provider.get().strip()
            config.FALLBACK_MODEL = self._ent_fb_model.get().strip()

            config.RESPONSE_DURATION = float(self._ent_dur.get().strip())
            font_size = int(self._ent_font_size.get().strip())
            if not (8 <= font_size <= 72):
                self._set_status("Text size must be between 8 and 72.")
                return
            config.RESPONSE_FONT_SIZE = font_size
            max_chars = int(self._ent_max_chars.get().strip())
            if not (50 <= max_chars <= 2000):
                self._set_status("Max characters must be between 50 and 2000.")
                return
            config.MAX_RESPONSE_LENGTH = max_chars
            config.TRIPLE_TAP_WINDOW = float(self._ent_tap.get().strip())
            config.GLOBAL_SHORTCUT = shortcut
            config.DEFAULT_DSA_LANGUAGE = dsa_lang
            config.DSA_MODEL = self._ent_dsa_model.get().strip()
            config.CODE_HIDE_SHORTCUT = code_hide
            config.CODE_CLEAR_SHORTCUT = code_clear
            config.CODE_COPY_SHORTCUT = optional_shortcuts[0][1]
            config.DSA_ADD_SHORTCUT = optional_shortcuts[1][1]
            config.DSA_SOLVE_SHORTCUT = optional_shortcuts[2][1]
            config.MODEL_CYCLE_SHORTCUT = optional_shortcuts[3][1]
            config.CODE_OPACITY_UP_SHORTCUT = optional_shortcuts[4][1]
            config.CODE_OPACITY_DOWN_SHORTCUT = optional_shortcuts[5][1]
            config.CODE_SCROLL_UP_SHORTCUT = optional_shortcuts[6][1]
            config.CODE_SCROLL_DOWN_SHORTCUT = optional_shortcuts[7][1]
            xb1 = self._opt_xb1.get().strip().lower()
            xb2 = self._opt_xb2.get().strip().lower()
            config.XBUTTON1_ACTION = "" if xb1 == "off" else xb1
            config.XBUTTON2_ACTION = "" if xb2 == "off" else xb2
            code_opacity = float(self._ent_code_opacity.get().strip())
            if not (0.20 <= code_opacity <= 1.00):
                self._set_status("Code overlay opacity must be between 0.20 and 1.00.")
                return
            config.CODE_OVERLAY_OPACITY = round(code_opacity, 2)
            config.CODE_CLICK_THROUGH = bool(self._chk_click_through.get())
            config.LOCK_DASHBOARD_WHEN_ACTIVE = bool(self._chk_lock_dash.get())
            config.AUTO_OFFLINE_FALLBACK = bool(self._chk_auto_offline.get())
            config.DSA_KB_ENABLED = bool(self._chk_dsa_kb.get())

            config.save_to_disk()
            if self.on_shortcut_changed:
                self.on_shortcut_changed(config.GLOBAL_SHORTCUT)
            self._set_status("✓ System configuration saved successfully.", False)
            self._update_coords_display()
        except ValueError as e:
            self._set_status(f"Failed to save: Invalid inputs ({e})")
        except Exception as e:
            self._set_status(f"Failed to save: {e}")

    def _sync_kb_clicked(self) -> None:
        """Download and rebuild the local LeetCode FTS5 knowledge base in the background."""
        import threading
        from engine.leetcode_kb import sync_kb_from_github

        self._btn_sync_kb.configure(state="disabled", text="Syncing KB...")
        self._set_status("Downloading LeetCode KB from GitHub...", False)

        def _worker():
            try:
                stats = sync_kb_from_github(
                    progress_cb=lambda msg: self.after(0, lambda m=msg: self._set_status(m, False))
                )
                summary = (
                    f"✓ Synced LeetCode KB: {stats['total_problems']} problems "
                    f"({stats['with_solutions']} solutions)."
                )
                self.after(0, lambda: self._set_status(summary, False))
            except Exception as e:
                self.after(0, lambda err=str(e): self._set_status(f"KB sync failed: {err}"))
            finally:
                self.after(
                    0,
                    lambda: self._btn_sync_kb.configure(state="normal", text="Sync LeetCode KB"),
                )

        threading.Thread(target=_worker, daemon=True).start()
