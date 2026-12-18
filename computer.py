"""Computer use for Zenith: screenshots, mouse and keyboard through macOS Quartz events."""
import base64
import io
import subprocess
import tempfile
import time

from PIL import Image
import Quartz as Q

MAX_W = 1366  # screenshots are scaled to this width before Claude sees them

_scale = 1.0  # screenshot px -> screen points, set by the last screenshot


def can_see():
    """Screen Recording permission (without it, screenshots show only the wallpaper)."""
    return bool(Q.CGPreflightScreenCaptureAccess())


def _hiservices():
    import ctypes
    lib = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
    lib.AXIsProcessTrusted.restype = ctypes.c_bool
    return lib


def can_control():
    """Accessibility permission (without it, clicks and typing are silently dropped)."""
    return bool(_hiservices().AXIsProcessTrusted())


def ask_permission(kind):
    """Show macOS's prompt and open the right Settings pane."""
    pane = {"screen": "Privacy_ScreenCapture", "control": "Privacy_Accessibility"}[kind]
    try:
        if kind == "screen":
            Q.CGRequestScreenCaptureAccess()
        else:
            import Foundation
            import objc
            lib = _hiservices()
            import ctypes
            lib.AXIsProcessTrustedWithOptions.restype = ctypes.c_bool
            lib.AXIsProcessTrustedWithOptions.argtypes = [ctypes.c_void_p]
            opts = Foundation.NSDictionary.dictionaryWithObject_forKey_(True, "AXTrustedCheckOptionPrompt")
            lib.AXIsProcessTrustedWithOptions(objc.pyobjc_id(opts))
    except Exception:
        pass
    subprocess.run(["open", f"x-apple.systempreferences:com.apple.preference.security?{pane}"])


def _screen_points():
    b = Q.CGDisplayBounds(Q.CGMainDisplayID())
    return b.size.width, b.size.height


def screenshot_b64():
    """Main display as JPEG (base64), scaled to MAX_W wide. Returns (b64, w, h)."""
    global _scale
    with tempfile.NamedTemporaryFile(suffix=".png") as f:
        subprocess.run(["screencapture", "-x", "-C", "-t", "png", f.name], check=True)
        img = Image.open(f.name).convert("RGB")
    pw, ph = _screen_points()
    w = min(MAX_W, int(pw))
    h = int(ph * w / pw)
    img = img.resize((w, h), Image.LANCZOS)
    _scale = pw / w
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=82, optimize=True)  # ~5x smaller than PNG, still sharp for reading text
    return base64.b64encode(buf.getvalue()).decode(), w, h


def _pt(x, y):
    return Q.CGPointMake(float(x) * _scale, float(y) * _scale)


def _post(e):
    Q.CGEventPost(Q.kCGHIDEventTap, e)


def move(x, y):
    _post(Q.CGEventCreateMouseEvent(None, Q.kCGEventMouseMoved, _pt(x, y), Q.kCGMouseButtonLeft))


def click(x, y, button="left", count=1):
    p = _pt(x, y)
    if button == "right":
        down, up, btn = Q.kCGEventRightMouseDown, Q.kCGEventRightMouseUp, Q.kCGMouseButtonRight
    else:
        down, up, btn = Q.kCGEventLeftMouseDown, Q.kCGEventLeftMouseUp, Q.kCGMouseButtonLeft
    _post(Q.CGEventCreateMouseEvent(None, Q.kCGEventMouseMoved, p, btn))
    time.sleep(0.05)
    for i in range(1, count + 1):
        for kind in (down, up):
            e = Q.CGEventCreateMouseEvent(None, kind, p, btn)
            Q.CGEventSetIntegerValueField(e, Q.kCGMouseEventClickState, i)
            _post(e)
            time.sleep(0.02)


def drag(x1, y1, x2, y2):
    a, b = _pt(x1, y1), _pt(x2, y2)
    _post(Q.CGEventCreateMouseEvent(None, Q.kCGEventLeftMouseDown, a, Q.kCGMouseButtonLeft))
    steps = 20
    for i in range(1, steps + 1):
        p = Q.CGPointMake(a.x + (b.x - a.x) * i / steps, a.y + (b.y - a.y) * i / steps)
        _post(Q.CGEventCreateMouseEvent(None, Q.kCGEventLeftMouseDragged, p, Q.kCGMouseButtonLeft))
        time.sleep(0.01)
    _post(Q.CGEventCreateMouseEvent(None, Q.kCGEventLeftMouseUp, b, Q.kCGMouseButtonLeft))


def scroll(x, y, dy=0, dx=0):
    move(x, y)
    _post(Q.CGEventCreateScrollWheelEvent(None, Q.kCGScrollEventUnitLine, 2, int(dy), int(dx)))


def type_text(text):
    for i in range(0, len(text), 16):
        chunk = text[i:i + 16]
        for down in (True, False):
            e = Q.CGEventCreateKeyboardEvent(None, 0, down)
            Q.CGEventKeyboardSetUnicodeString(e, len(chunk), chunk)
            _post(e)
        time.sleep(0.01)


KEYS = {
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9, "b": 11, "q": 12,
    "w": 13, "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23,
    "=": 24, "9": 25, "7": 26, "-": 27, "8": 28, "0": 29, "]": 30, "o": 31, "u": 32, "[": 33, "i": 34,
    "p": 35, "l": 37, "j": 38, "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43, "/": 44, "n": 45, "m": 46,
    ".": 47, "`": 50, "return": 36, "enter": 36, "tab": 48, "space": 49, "delete": 51, "backspace": 51,
    "escape": 53, "esc": 53, "forwarddelete": 117, "home": 115, "end": 119, "pageup": 116,
    "pagedown": 121, "left": 123, "right": 124, "down": 125, "up": 126,
    "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98, "f8": 100,
}
MODS = {
    "cmd": Q.kCGEventFlagMaskCommand, "command": Q.kCGEventFlagMaskCommand,
    "shift": Q.kCGEventFlagMaskShift, "alt": Q.kCGEventFlagMaskAlternate,
    "option": Q.kCGEventFlagMaskAlternate, "ctrl": Q.kCGEventFlagMaskControl,
    "control": Q.kCGEventFlagMaskControl, "fn": Q.kCGEventFlagMaskSecondaryFn,
}


def key(combo):
    """combo like 'cmd+t', 'shift+cmd+4', 'return'."""
    parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
    flags = 0
    for p in parts[:-1]:
        if p not in MODS:
            raise ValueError(f"unknown modifier {p}")
        flags |= MODS[p]
    k = parts[-1]
    if k not in KEYS:
        raise ValueError(f"unknown key {k}")
    for down in (True, False):
        e = Q.CGEventCreateKeyboardEvent(None, KEYS[k], down)
        Q.CGEventSetFlags(e, flags)
        _post(e)
        time.sleep(0.02)


def osascript(script, timeout=30):
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=timeout)
    return (r.stdout or r.stderr).strip()
