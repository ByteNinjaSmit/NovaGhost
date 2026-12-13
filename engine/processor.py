"""
NovaGhost — Pipeline Manager & Execution Engine.
Coordinates triple-tap input gestures, screen capture, image preprocessing,
structured AI analysis, answer validation, and modern overlay rendering.

Triple-tap modifiers: none = aptitude MCQ, shift = add DSA shot,
alt = solve DSA from buffered shots, ctrl = cycle model.
"""

import logging
import threading
import queue
import time
from config import Config
from engine.detector import InputDetector
from engine.capture import ScreenCaptureManager
from network.api_client import ApiClient
from engine.overlay import OverlayController
from engine.code_overlay import CodeOverlayController
from engine.dsa_buffer import DsaBuffer
from engine.hider import VisibilityController
from engine.win_stealth import get_default_guard
from utils.log import log_exception, add_recent_event

logger = logging.getLogger(__name__)


class PipelineManager:
    def __init__(self, config: Config, parent=None):
        self.config = config
        self.parent = parent
        self.gesture_detector = InputDetector(
            config.TRIPLE_TAP_WINDOW,
            config.TAP_DETECTION_RADIUS,
            suppress_modifier_clicks=getattr(config, "SUPPRESS_MODIFIER_CLICKS", True),
            suppress_xbuttons=True,
        )
        self.capture_manager = ScreenCaptureManager(config, parent=parent)
        if not self.config.CROP_BOX:
            self.capture_manager.request_screen_selection(parent=parent)
        self.api_handler = ApiClient(config)
        self.injection = OverlayController(config, parent=parent)
        self.dsa_buffer = DsaBuffer()
        self.code_overlay = CodeOverlayController(config, parent=parent, on_clear=self.dsa_buffer.clear)
        self.task_queue = queue.Queue()
        self.processing = False
        self._state_lock = threading.Lock()
        self.running = True
        self._last_request_time: float = 0.0
        self._request_cooldown: float = 1.5  # Responsive cooldown
        if config.HIDE_PROCESS:
            VisibilityController.hide_console()
            VisibilityController.hide_from_taskbar()

    def _is_processing(self) -> bool:
        with self._state_lock:
            return self.processing

    def _process_pipeline(self) -> None:
        while self.running:
            try:
                task = self.task_queue.get(timeout=1)
            except queue.Empty:
                continue

            # Atomically claim the pipeline; drop this trigger if a run is active.
            with self._state_lock:
                if self.processing:
                    continue
                self.processing = True

            # From here the flag is owned by this iteration; the finally block
            # guarantees it is always cleared, even on display/capture errors.
            try:
                kind = task[0] if isinstance(task, tuple) and task else "mcq"
                if kind == "dsa":
                    self._run_dsa_task()
                else:
                    self._run_mcq_task()
            except Exception as e:
                log_exception(logger, "PipelineManager", "_process_pipeline", e)
                self.injection.display_response(f"System Error:\n\n{e}")
            finally:
                with self._state_lock:
                    self.processing = False

    def _run_mcq_task(self) -> None:
        self._last_request_time = time.time()
        add_recent_event("Pipeline trigger received")

        # Show transient status indicator
        self.injection.display_response("⚡ Analyzing question...")

        screenshot = self.capture_manager.capture_screen()
        if not screenshot:
            self.injection.display_response("SCREENSHOT FAILED\n\nREQUEST: Try capturing the region again.")
            return

        add_recent_event("Screen region captured")

        # Query structured answer
        response_text, structured_ans = self.api_handler.query_structured(screenshot)
        if not response_text:
            err = getattr(self.api_handler, "_last_error", "") or "Check API key or network connection"
            self.injection.display_response(f"API Error:\n\n{err}")
            return

        add_recent_event(f"Query returned formatted answer: {len(response_text)} chars")
        self.injection.display_response(response_text, multi_res=structured_ans)

    def _run_dsa_task(self) -> None:
        images = self.dsa_buffer.snapshot()
        if not images:
            self.injection.display_response("No shots")
            return
        self._last_request_time = time.time()
        add_recent_event(f"DSA solve requested ({len(images)} shots)")
        self.injection.display_response("Solving DSA...")

        answer = self.api_handler.query_dsa(images)
        if answer is None:
            err = getattr(self.api_handler, "_last_error", "") or "Check API key or network connection"
            self.injection.display_response(f"API Error:\n\n{err}")
            return
        if answer.needs_clarification or not answer.code.strip():
            missing = answer.missing_information or "Problem unreadable"
            self.injection.display_response(f"SCREENSHOT UNCLEAR\n\n{missing}")
            return

        self.code_overlay.show(answer.to_display(), answer.language)
        self.dsa_buffer.clear()
        add_recent_event(f"DSA solution shown: {len(answer.code)} chars")

    def trigger_manual_analysis(self) -> None:
        """Allows direct programmatic or hotkey-based trigger without mouse triple-tap."""
        if not self._is_processing():
            add_recent_event("Manual trigger requested")
            self.task_queue.put(("mcq",))

    def _on_gesture_detected(self, modifier: str = "none") -> None:
        """Routes a triple-tap by held modifier: none/shift/alt/ctrl."""
        get_default_guard().capture_external_foreground()
        if modifier == "ctrl":
            self._cycle_model()
            return
        if modifier == "shift":
            self._add_dsa_shot()
            return
        if self._is_processing():
            return
        if modifier == "alt":
            self.solve_dsa()
            return

        now = time.time()
        elapsed = now - self._last_request_time
        if elapsed < self._request_cooldown:
            remaining = round(self._request_cooldown - elapsed, 1)
            self.injection.display_response(f"Wait {remaining}s")
            return
        add_recent_event("Triple-tap gesture detected")
        self.task_queue.put(("mcq",))

    def _add_dsa_shot(self) -> None:
        try:
            shot = self.capture_manager.capture_screen()
            if not shot:
                self.injection.display_response("SCREENSHOT FAILED")
                return
            count = self.dsa_buffer.add(shot)
            self.injection.display_response(f"Shot {count} added")
        except Exception as e:
            log_exception(logger, "PipelineManager", "_add_dsa_shot", e)

    def _cycle_model(self) -> None:
        """Rotates ACTIVE_PROVIDER/ACTIVE_MODEL through config.MODEL_RING."""
        ring = [m for m in (self.config.MODEL_RING or []) if m.get("provider") and m.get("model")]
        if not ring:
            self.injection.display_response("No model ring")
            return
        cur = {"provider": self.config.ACTIVE_PROVIDER, "model": self.config.ACTIVE_MODEL}
        idx = next((i for i, m in enumerate(ring)
                    if m["provider"].lower() == cur["provider"].lower() and m["model"] == cur["model"]), -1)
        nxt = ring[(idx + 1) % len(ring)]
        self.config.ACTIVE_PROVIDER = nxt["provider"]
        self.config.ACTIVE_MODEL = nxt["model"]
        self.config.save_to_disk()
        add_recent_event(f"Model switched: {nxt['provider']}/{nxt['model']}")
        self.injection.display_response(f"Model: {nxt['model']}")

    # --- Code overlay & keyboard-only DSA controls (hotkeys) ---
    def add_dsa_shot(self) -> None:
        get_default_guard().capture_external_foreground()
        self._add_dsa_shot()

    def solve_dsa(self) -> None:
        get_default_guard().capture_external_foreground()
        if self._is_processing():
            return
        if self.dsa_buffer.count() == 0:
            self.injection.display_response("No shots")
            return
        add_recent_event("DSA solve requested")
        self.task_queue.put(("dsa",))

    def cycle_model(self) -> None:
        get_default_guard().capture_external_foreground()
        self._cycle_model()

    def hide_code_overlay(self) -> None:
        self.code_overlay.hide()

    def recall_code_overlay(self) -> None:
        self.code_overlay.recall()

    def toggle_code_overlay(self) -> None:
        get_default_guard().capture_external_foreground()
        self.code_overlay.toggle_hide()

    def toggle_code_click_through(self) -> None:
        self.code_overlay.toggle_click_through()

    def copy_code_overlay(self) -> None:
        get_default_guard().capture_external_foreground()
        self.code_overlay.copy()

    def clear_code_overlay(self) -> None:
        get_default_guard().capture_external_foreground()
        self.code_overlay.clear()
        self.dsa_buffer.clear()

    def _on_xbutton(self, button_name: str) -> None:
        action = ""
        if button_name == "xbutton1":
            action = (getattr(self.config, "XBUTTON1_ACTION", "") or "").strip().lower()
        elif button_name == "xbutton2":
            action = (getattr(self.config, "XBUTTON2_ACTION", "") or "").strip().lower()
        if action == "dsa_add":
            self.add_dsa_shot()
        elif action == "dsa_solve":
            self.solve_dsa()
        elif action == "cycle_model":
            self.cycle_model()
        elif action == "mcq":
            self.trigger_manual_analysis()

    def start(self) -> None:
        self.code_overlay.prewarm()
        self.gesture_detector.set_callback(self._on_gesture_detected)
        if getattr(self.config, "XBUTTON1_ACTION", "") or getattr(self.config, "XBUTTON2_ACTION", ""):
            self.gesture_detector.set_xbutton_callback(self._on_xbutton)
        processor = threading.Thread(
            target=self._process_pipeline,
            daemon=True,
            name="PipelineProcessor"
        )
        processor.start()
        gesture_thread = threading.Thread(
            target=self.gesture_detector.start,
            daemon=True,
            name="GestureListener"
        )
        gesture_thread.start()

    def shutdown(self) -> None:
        self.running = False
        self.gesture_detector.stop()


class StealthSystem(PipelineManager):
    pass
