import sys
import os
import logging

if sys.platform == "win32" and os.getenv("HIDE_CONSOLE", "true").lower() == "true":
    try:
        import ctypes
        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if hwnd != 0:
            ctypes.windll.user32.ShowWindow(hwnd, 0)
    except Exception:
        pass

# Make the process DPI aware BEFORE any Tk/ctk window is created. Without this,
# on high-resolution / scaled displays (e.g. 3200x2000 at 150-200% scaling)
# Windows virtualizes coordinates: Tk reports logical pixels while screen
# capture returns physical pixels, so the selected region and the captured
# region no longer line up and the full panel resolution is unreachable.
if sys.platform == "win32":
    try:
        import ctypes
        # PROCESS_PER_MONITOR_DPI_AWARE = 2 (Windows 8.1+). Falls back to the
        # legacy system-DPI-aware call on older builds.
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

from core.guard import acquire, release, show_already_running_dialog, focus_existing_instance

if not acquire():
    action = show_already_running_dialog()
    if action == "focus":
        focus_existing_instance()
    sys.exit(0)

from config import config
from utils.log import setup_logger, configure_crash_hook, add_recent_event

setup_logger(config.LOG_FILE, debug_mode=config.DEBUG_MODE)
configure_crash_hook(config.CRASH_LOG_FILE, config.CURRENT_VERSION)

logger = logging.getLogger("Main")
add_recent_event("Application entry point reached")

from core.boot import BootSequence
import core.safe as safe_mode

seq = BootSequence(config.CURRENT_VERSION)

seq.begin("Configuration")
try:
    config.validate()
    seq.ok(f"Version {config.CURRENT_VERSION} | Debug: {config.DEBUG_MODE}")
except ValueError as e:
    seq.warn(str(e))
except Exception as e:
    seq.fail("Configuration load failed", e)

seq.begin("Storage")
try:
    config.LOG_DIR.mkdir(parents=True, exist_ok=True)
    test_path = config.LOG_DIR / ".init_test"
    test_path.write_text("ok")
    test_path.unlink()
    seq.ok(f"Log directory: {config.LOG_DIR}")
except Exception as e:
    seq.fail("Log directory not writable", e)

seq.begin("Security")
try:
    from network.security import SecurityManager
    security = SecurityManager(config.LOG_DIR)
    if security.check_clock_rollback():
        seq.fail("Clock rollback detected — possible tampering attempt")
    elif not security.verify_config_integrity():
        seq.fail("Configuration file integrity check failed — file may be corrupted")
    else:
        security.save_security_metadata(int(__import__("time").time()))
        seq.ok("Clock and config integrity verified")
except Exception as e:
    seq.fail("Security check error", e)

seq.begin("Process Stealth")
try:
    from engine.hider import ProcessHider
    if config.HIDE_CONSOLE:
        ProcessHider.hide_console()
    seq.ok("Console hidden" if config.HIDE_CONSOLE else "Console visible (HIDE_CONSOLE=false)")
except Exception as e:
    seq.warn(f"Stealth config skipped: {e}")

seq.summary()
add_recent_event("Startup sequence complete")

if not seq.is_healthy():
    failed_phases = seq.get_failed_phases()
    reasons = [f"{p['phase']}: {p.get('message', p.get('error', 'Unknown'))}" for p in failed_phases]
    logger.warning(f"Startup failures detected. Launching in Safe Mode. Reasons: {reasons}")
    safe_mode.enable(reasons)

from ui.window import ActivationWindow
from ui.tray import StealthTray

_engine_instance = None
_tray_icon = None
_hotkey_manager = None
_code_hotkey_manager = None

def on_ready():
    logger.info("Application ready: local session established.")
    add_recent_event("Application ready")
    _start_hotkey()
    _start_tray()
    app_window.after(5000, verify_hotkey_alive)

def toggle_dashboard():
    def _toggle():
        try:
            is_visible_and_active = False
            if app_window.state() == "normal" and app_window.winfo_viewable():
                if sys.platform == "win32":
                    import ctypes
                    hwnd = app_window.winfo_id()
                    fg_hwnd = ctypes.windll.user32.GetForegroundWindow()
                    if fg_hwnd == hwnd:
                        is_visible_and_active = True
                    else:
                        curr = fg_hwnd
                        while curr:
                            if curr == hwnd:
                                is_visible_and_active = True
                                break
                            curr = ctypes.windll.user32.GetParent(curr)
                else:
                    is_visible_and_active = True
            if is_visible_and_active:
                app_window.withdraw()
                logger.info("Dashboard hidden via global shortcut.")
            else:
                if _engine_instance is not None and getattr(config, "LOCK_DASHBOARD_WHEN_ACTIVE", True):
                    logger.info(
                        "Dashboard restore via shortcut skipped while engine is active "
                        "(prevents browser focus loss; use tray icon to open)."
                    )
                    return
                app_window.deiconify()
                app_window.focus_force()
                if sys.platform == "win32":
                    import ctypes
                    hwnd = app_window.winfo_id()
                    ctypes.windll.user32.ShowWindow(hwnd, 9)
                    ctypes.windll.user32.SetForegroundWindow(hwnd)
                logger.info("Dashboard restored and focused via global shortcut.")
        except Exception as e:
            logger.error(f"Error toggling dashboard visibility: {e}")
    app_window.after(0, _toggle)

def _dashboard_hotkey_paused() -> bool:
    if _engine_instance is None:
        return False
    if getattr(config, "LOCK_DASHBOARD_WHEN_ACTIVE", True):
        return True
    active_dsa = {
        s.strip().lower()
        for s in (
            config.CODE_HIDE_SHORTCUT,
            config.CODE_CLEAR_SHORTCUT,
            getattr(config, "CODE_CLICK_THROUGH_SHORTCUT", ""),
            getattr(config, "CODE_OPACITY_UP_SHORTCUT", ""),
            getattr(config, "CODE_OPACITY_DOWN_SHORTCUT", ""),
            getattr(config, "CODE_SCROLL_UP_SHORTCUT", ""),
            getattr(config, "CODE_SCROLL_DOWN_SHORTCUT", ""),
            getattr(config, "DSA_ADD_SHORTCUT", ""),
            getattr(config, "DSA_SOLVE_SHORTCUT", ""),
            getattr(config, "MODEL_CYCLE_SHORTCUT", ""),
        )
        if s
    }
    return (config.GLOBAL_SHORTCUT or "").strip().lower() in active_dsa

def verify_hotkey_alive():
    global _hotkey_manager
    if config.GLOBAL_SHORTCUT and not safe_mode.is_active() and not _dashboard_hotkey_paused():
        if _hotkey_manager is None or not _hotkey_manager.is_alive():
            logger.warning("Global hotkey listener was found dead or uninitialized. Restarting...")
            _start_hotkey()
    try:
        app_window.after(5000, verify_hotkey_alive)
    except Exception:
        pass

def on_start_engine():
    global _engine_instance
    if safe_mode.is_active():
        logger.warning("Engine start blocked — Safe Mode is active.")
        return
    try:
        from engine.processor import StealthSystem
        _engine_instance = StealthSystem(config, parent=app_window)
        _engine_instance.start()
        if _dashboard_hotkey_paused():
            _stop_hotkey()
        _start_code_hotkeys()
        logger.info("Scanning engine started.")
        add_recent_event("Scanning engine started")
        app_window.after(150, lambda: app_window.withdraw())
        if _tray_icon:
            _tray_icon.update_status("Active")
    except Exception as e:
        logger.error(f"Engine start failed: {e}", exc_info=True)
        add_recent_event(f"Engine start FAILED: {e}")

def on_stop_engine():
    global _engine_instance
    _stop_code_hotkeys()
    if _engine_instance:
        try:
            _engine_instance.shutdown()
        except Exception as e:
            logger.warning(f"Engine shutdown error: {e}")
        _engine_instance = None
    _start_hotkey()
    try:
        app_window.after(0, lambda: app_window.deiconify())
    except Exception:
        pass
    if _tray_icon:
        _tray_icon.update_status("Standby")
    logger.info("Scanning engine stopped.")
    add_recent_event("Scanning engine stopped")

def _start_hotkey():
    global _hotkey_manager
    _stop_hotkey()
    if not config.GLOBAL_SHORTCUT:
        return
    try:
        from utils.keys import GlobalHotkeyManager
        _hotkey_manager = GlobalHotkeyManager(
            config.GLOBAL_SHORTCUT,
            toggle_dashboard
        )
        _hotkey_manager.start()
    except Exception as e:
        logger.warning(f"Hotkey registration failed for shortcut '{config.GLOBAL_SHORTCUT}': {e}")

def _stop_hotkey():
    global _hotkey_manager
    if _hotkey_manager:
        try:
            _hotkey_manager.stop()
        except Exception:
            pass
        _hotkey_manager = None

def _start_code_hotkeys():
    """Registers DSA code-overlay hotkeys bound to the running engine."""
    global _code_hotkey_manager
    _stop_code_hotkeys()
    engine = _engine_instance
    if engine is None:
        return
    bindings = {}
    if config.CODE_HIDE_SHORTCUT:
        bindings[config.CODE_HIDE_SHORTCUT] = engine.toggle_code_overlay
    if config.CODE_CLEAR_SHORTCUT:
        bindings[config.CODE_CLEAR_SHORTCUT] = engine.clear_code_overlay
    if getattr(config, "CODE_COPY_SHORTCUT", ""):
        bindings[config.CODE_COPY_SHORTCUT] = engine.copy_code_overlay
    if getattr(config, "CODE_CLICK_THROUGH_SHORTCUT", ""):
        bindings[config.CODE_CLICK_THROUGH_SHORTCUT] = engine.toggle_code_click_through
    if getattr(config, "CODE_OPACITY_UP_SHORTCUT", ""):
        bindings[config.CODE_OPACITY_UP_SHORTCUT] = engine.increase_code_opacity
    if getattr(config, "CODE_OPACITY_DOWN_SHORTCUT", ""):
        bindings[config.CODE_OPACITY_DOWN_SHORTCUT] = engine.decrease_code_opacity
    if getattr(config, "CODE_SCROLL_UP_SHORTCUT", ""):
        bindings[config.CODE_SCROLL_UP_SHORTCUT] = engine.scroll_code_up
    if getattr(config, "CODE_SCROLL_DOWN_SHORTCUT", ""):
        bindings[config.CODE_SCROLL_DOWN_SHORTCUT] = engine.scroll_code_down
    if getattr(config, "DSA_ADD_SHORTCUT", ""):
        bindings[config.DSA_ADD_SHORTCUT] = engine.add_dsa_shot
    if getattr(config, "DSA_SOLVE_SHORTCUT", ""):
        bindings[config.DSA_SOLVE_SHORTCUT] = engine.solve_dsa
    if getattr(config, "MODEL_CYCLE_SHORTCUT", ""):
        bindings[config.MODEL_CYCLE_SHORTCUT] = engine.cycle_model
    if not bindings:
        return
    try:
        from utils.keys import GlobalHotkeyManager
        _code_hotkey_manager = GlobalHotkeyManager(bindings)
        _code_hotkey_manager.start()
    except Exception as e:
        logger.warning(f"Code overlay hotkey registration failed: {e}")

def _stop_code_hotkeys():
    global _code_hotkey_manager
    if _code_hotkey_manager:
        try:
            _code_hotkey_manager.stop()
        except Exception:
            pass
        _code_hotkey_manager = None

def on_shortcut_changed(new_shortcut: str):
    config.GLOBAL_SHORTCUT = new_shortcut
    config.save_to_disk()
    _start_hotkey()

def _start_tray():
    global _tray_icon
    if _tray_icon is not None:
        return
    try:
        _tray_icon = StealthTray(
            on_show_dashboard=lambda: app_window.after(0, lambda: [app_window.deiconify(), app_window.focus_force()]),
            on_show_settings=lambda: app_window.after(0, lambda: app_window._navigate_to("pref")),
            on_restart_engine=lambda: app_window.after(0, on_start_engine),
            on_exit_app=lambda: app_window.after(0, app_window._on_close)
        )
        _tray_icon.start()
        logger.info("System tray icon daemon started.")
    except Exception as e:
        logger.error(f"Failed to start system tray icon: {e}")

def _stop_tray():
    global _tray_icon
    if _tray_icon:
        try:
            _tray_icon.stop()
        except Exception as e:
            logger.warning(f"Error stopping tray icon: {e}")
        _tray_icon = None

try:
    app_window = ActivationWindow(
        on_ready=on_ready,
        on_start_engine=on_start_engine,
        on_stop_engine=on_stop_engine,
        on_shortcut_changed=on_shortcut_changed,
    )
    add_recent_event("UI window created")
    logger.info("UI launched. Entering main loop.")
    app_window.mainloop()
except Exception as e:
    logger.critical(f"Fatal UI error: {e}", exc_info=True)
    from utils.log import write_crash_report
    write_crash_report(
        crash_log_file=config.CRASH_LOG_FILE,
        version=config.CURRENT_VERSION,
        module="Main",
        function="mainloop",
        error=e,
    )
finally:
    release()
    on_stop_engine()
    if _tray_icon:
        try:
            _tray_icon.stop()
        except Exception:
            pass
    logger.info("Application exited cleanly.")