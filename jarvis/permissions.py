"""macOS privacy permission requests and links to their settings pages."""


def permission_checkup(preferences, microphone_running=False):
    """Report observed access without requesting permission."""
    results = {key: "Enabled in Jarvis · system status unknown" if enabled else "Disabled in Jarvis"
               for key, enabled in preferences.items()}
    if preferences.get("microphone", True):
        results["microphone"] = "Input stream running" if microphone_running else "Input stream unavailable · check microphone settings"
    if platform.system() == "Darwin":
        try:
            import AVFoundation
            for key, media in (("microphone", AVFoundation.AVMediaTypeAudio),
                               ("camera", AVFoundation.AVMediaTypeVideo)):
                if preferences.get(key, True):
                    status = AVFoundation.AVCaptureDevice.authorizationStatusForMediaType_(media)
                    if status != 3:
                        results[key] = {0: "Not yet requested", 1: "Restricted by macOS", 2: "Access denied"}.get(status, "Unknown") + " · review in macOS Settings"
                    elif key == "camera":
                        results[key] = "Access granted"
        except (ImportError, AttributeError):
            pass
        if preferences.get("screen_recording", True):
            try:
                import Quartz
                results["screen_recording"] = ("Access granted" if Quartz.CGPreflightScreenCaptureAccess()
                                               else "Access unavailable · review in macOS Settings")
            except (ImportError, AttributeError):
                pass
    return results

import ctypes
import platform
import subprocess
import threading
import time
import tkinter as tk
from tkinter import ttk

from jarvis.system_control import request_accessibility_permission


PRIVACY_PANELS = {
    "accessibility": ("Accessibility", "Privacy_Accessibility"),
    "automation": ("Automation", "Privacy_Automation"),
    "screen_recording": ("Screen Recording", "Privacy_ScreenCapture"),
    "microphone": ("Microphone", "Privacy_Microphone"),
    "camera": ("Camera", "Privacy_Camera"),
    "files": ("Full Disk Access", "Privacy_AllFiles"),
}


def open_privacy_settings(permission: str) -> bool:
    if platform.system() != "Darwin" or permission not in PRIVACY_PANELS:
        return False
    _, pane = PRIVACY_PANELS[permission]
    try:
        subprocess.Popen([
            "open",
            f"x-apple.systempreferences:com.apple.preference.security?{pane}",
        ])
        return True
    except OSError:
        return False


def request_screen_recording_permission() -> bool | None:
    if platform.system() != "Darwin":
        return True
    try:
        framework = ctypes.CDLL(
            "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics"
        )
        request = framework.CGRequestScreenCaptureAccess
        request.argtypes = []
        request.restype = ctypes.c_bool
        return bool(request())
    except (AttributeError, OSError):
        return None


def request_media_permission(media_type: str, on_result=None) -> bool | None:
    """Request macOS microphone or camera access without blocking the UI."""
    if platform.system() != "Darwin":
        return True
    try:
        import AVFoundation

        device = AVFoundation.AVCaptureDevice
        status = device.authorizationStatusForMediaType_(media_type)
        if status != 0:
            granted = status == 3
            if on_result:
                on_result(granted)
            return granted

        def complete(granted):
            if on_result:
                on_result(bool(granted))

        device.requestAccessForMediaType_completionHandler_(media_type, complete)
        return None
    except (ImportError, AttributeError, OSError):
        return None


def request_automation_permission() -> bool | None:
    """Trigger macOS's Automation prompt for System Events."""
    if platform.system() != "Darwin":
        return True
    try:
        subprocess.run(["open", "-a", "System Events"], check=False, timeout=10)
        time.sleep(0.5)

        class AEDesc(ctypes.Structure):
            _fields_ = [("descriptor_type", ctypes.c_uint32), ("data_handle", ctypes.c_void_p)]

        core_services = ctypes.CDLL(
            "/System/Library/Frameworks/CoreServices.framework/CoreServices"
        )
        create_desc = core_services.AECreateDesc
        create_desc.argtypes = [
            ctypes.c_uint32, ctypes.c_void_p, ctypes.c_long, ctypes.POINTER(AEDesc)
        ]
        create_desc.restype = ctypes.c_int32
        dispose_desc = core_services.AEDisposeDesc
        dispose_desc.argtypes = [ctypes.POINTER(AEDesc)]
        determine = core_services.AEDeterminePermissionToAutomateTarget
        determine.argtypes = [
            ctypes.POINTER(AEDesc), ctypes.c_uint32, ctypes.c_uint32, ctypes.c_ubyte
        ]
        determine.restype = ctypes.c_int32

        target = AEDesc()
        bundle_id = ctypes.create_string_buffer(b"com.apple.systemevents")
        status = create_desc(
            int.from_bytes(b"bund", "big"), ctypes.cast(bundle_id, ctypes.c_void_p),
            len(bundle_id.value), ctypes.byref(target),
        )
        if status != 0:
            return False

        result = {}
        finished = threading.Event()

        def ask_for_access():
            try:
                result["status"] = determine(
                    ctypes.byref(target), int.from_bytes(b"core", "big"),
                    int.from_bytes(b"getd", "big"), 1,
                )
            except (AttributeError, OSError):
                result["status"] = -1
            finally:
                finished.set()

        threading.Thread(target=ask_for_access, daemon=True).start()
        finished.wait()
        dispose_desc(ctypes.byref(target))
        return result.get("status") == 0
    except (AttributeError, OSError, subprocess.SubprocessError):
        return False


def show_startup_permission_guide(parent, preferences):
    """Show manual grant steps for permissions macOS cannot prompt for directly."""
    if platform.system() != "Darwin":
        return
    manual = [
        key for key in ("automation", "files")
        if preferences.get(key, True)
    ]
    if not manual:
        return

    window = tk.Toplevel(parent)
    window.title("Jarvis permissions")
    window.configure(bg="#101720")
    window.resizable(False, False)
    window.transient(parent)
    window.grab_set()
    content = tk.Frame(window, bg="#101720", padx=22, pady=18)
    content.pack(fill="both", expand=True)
    tk.Label(content, text="Device access", font=("Helvetica Neue", 15, "bold"),
             fg="#E4EDF2", bg="#101720").pack(anchor="w")
    tk.Label(content, text=(
        "macOS asks you to enable some access in System Settings. "
        "Choose a permission to review it; you can change these choices later in Jarvis Settings."
    ), wraplength=430, justify="left", font=("Helvetica Neue", 10),
        fg="#A8C9D8", bg="#101720").pack(anchor="w", pady=(7, 14))
    for key in manual:
        label = PRIVACY_PANELS[key][0]
        tk.Button(content, text=f"Review {label}",
                  command=lambda item=key: open_privacy_settings(item),
                  font=("Helvetica Neue", 10), bg="#1B2835", fg="#72C8D2",
                  activebackground="#293A48", relief="flat", padx=10, pady=6,
                  cursor="hand2").pack(fill="x", pady=3)
    ttk.Button(content, text="Continue", command=window.destroy).pack(anchor="e", pady=(15, 0))
    window.update_idletasks()
    x = parent.winfo_rootx() + max(0, (parent.winfo_width() - window.winfo_width()) // 2)
    y = parent.winfo_rooty() + max(0, (parent.winfo_height() - window.winfo_height()) // 2)
    window.geometry(f"+{x}+{y}")
    window.wait_window()


def request_startup_permissions(parent, preferences):
    """Request permissions once; later changes are managed in macOS Settings."""
    if platform.system() != "Darwin":
        return

    from jarvis.config import load_config, save_config
    config = load_config()
    if config.get("startup_permissions_requested", False):
        return
    config["startup_permissions_requested"] = True
    save_config(config)

    if preferences.get("accessibility", True):
        if not request_accessibility_permission():
            open_privacy_settings("accessibility")
    if preferences.get("automation", True):
        if not request_automation_permission():
            open_privacy_settings("automation")
    if preferences.get("screen_recording", True):
        granted = request_screen_recording_permission()
        if granted is False:
            open_privacy_settings("screen_recording")
    try:
        import AVFoundation
    except ImportError:
        AVFoundation = None
    if AVFoundation:
        media_requests = [
            ("microphone", AVFoundation.AVMediaTypeAudio),
            ("camera", AVFoundation.AVMediaTypeVideo),
        ]
        media_requests = [
            (key, media_type) for key, media_type in media_requests
            if preferences.get(key, True)
        ]

        def request_next_media(index=0):
            if index >= len(media_requests):
                return
            key, media_type = media_requests[index]

            def handle_result(granted):
                def continue_requests():
                    if not granted:
                        open_privacy_settings(key)
                    request_next_media(index + 1)

                parent.after(0, continue_requests)

            request_media_permission(media_type, on_result=handle_result)

        request_next_media()
    show_startup_permission_guide(parent, preferences)
