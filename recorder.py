"""Screen recording: runs the native recorder (rec/zenith-rec) and shows a small floating "● 0:12 Stop" pill in its own
window, which is left out of the video."""
import asyncio
import os
import subprocess
import threading
import time

import AppKit
import Foundation
from PyObjCTools import AppHelper

BIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rec", "zenith-rec")
FOLDER = os.path.expanduser("~/Movies/Zenith")


class ZenithRecTarget(AppKit.NSObject):
    def stop_(self, _):
        if self.cb:
            self.cb()

    def tick_(self, _):
        if self.on_tick:
            self.on_tick()


class Pill:
    """All methods run on the main thread."""

    def __init__(self, on_stop):
        self.win = self.btn = self.timer = None
        self.t0 = 0.0
        self.target = ZenithRecTarget.alloc().init()
        self.target.cb = on_stop
        self.target.on_tick = self.tick

    def make(self):
        if self.win is not None:
            return
        f = AppKit.NSScreen.screens()[0].visibleFrame()
        w, h = 132, 34
        rect = Foundation.NSMakeRect(f.origin.x + (f.size.width - w) / 2, f.origin.y + f.size.height - h - 6, w, h)
        win = AppKit.NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            rect, AppKit.NSWindowStyleMaskBorderless | AppKit.NSWindowStyleMaskNonactivatingPanel,
            AppKit.NSBackingStoreBuffered, False)
        win.setOpaque_(False)
        win.setBackgroundColor_(AppKit.NSColor.clearColor())
        win.setLevel_(AppKit.NSStatusWindowLevel)
        win.setHidesOnDeactivate_(False)
        win.setReleasedWhenClosed_(False)
        win.setMovableByWindowBackground_(True)
        win.setCollectionBehavior_(AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
                                   | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary)
        b = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, w, h))
        b.setBordered_(False)
        b.setWantsLayer_(True)
        b.layer().setCornerRadius_(h / 2)
        b.layer().setBackgroundColor_(AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(0.78, 0.13, 0.16, 0.95).CGColor())
        b.setTarget_(self.target)
        b.setAction_("stop:")
        b.setToolTip_("Stop recording")
        win.setContentView_(b)
        self.win, self.btn = win, b

    def text(self, s):
        self.btn.setAttributedTitle_(AppKit.NSAttributedString.alloc().initWithString_attributes_(s, {
            AppKit.NSForegroundColorAttributeName: AppKit.NSColor.whiteColor(),
            AppKit.NSFontAttributeName: AppKit.NSFont.monospacedDigitSystemFontOfSize_weight_(13, AppKit.NSFontWeightSemibold)}))

    def tick(self):
        s = int(time.time() - self.t0)
        self.text(f"● {s // 60}:{s % 60:02d}   Stop")

    def show(self):
        self.make()
        self.t0 = time.time()
        self.tick()
        self.win.orderFrontRegardless()
        self.timer = Foundation.NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            0.5, self.target, "tick:", None, True)

    def saving(self):
        if self.timer:
            self.timer.invalidate()
            self.timer = None
        if self.win:
            self.text("Saving…")

    def hide(self):
        self.saving()
        if self.win:
            self.win.orderOut_(None)


class Recorder:
    def __init__(self, on_event, log):
        """on_event(kind, detail): 'started' | 'saved' (path) | 'error' (why). Called on the event loop."""
        self.on_event, self.log = on_event, log
        self.proc = None
        self.path = ""
        self.loop = None
        self.pill = None

    def active(self):
        return self.proc is not None

    def start(self, area, mic, window_fn):
        """area: 'window' or 'screen'. window_fn() -> Zenith's NSWindow (asked on the main thread)."""
        if self.active():
            return
        self.loop = asyncio.get_running_loop()
        os.makedirs(FOLDER, exist_ok=True)
        self.path = os.path.join(FOLDER, time.strftime("Zenith %Y-%m-%d at %H.%M.%S.mp4"))
        self.proc = "starting"

        def go():
            try:
                if self.pill is None:
                    self.pill = Pill(self.stop)
                self.pill.make()
                wid = window_fn().windowNumber() if area == "window" else self.pill.win.windowNumber()
                self.proc = subprocess.Popen([BIN, self.path, area, str(max(0, int(wid))), "mic" if mic else "nomic"],
                                             stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                             stderr=subprocess.STDOUT, text=True)
                threading.Thread(target=self._watch, args=(self.proc,), daemon=True).start()
            except Exception as e:
                self.proc = None
                self._send("error", repr(e))
        AppHelper.callAfter(go)

    def _send(self, kind, detail=""):
        self.log("recording", kind, detail)
        asyncio.run_coroutine_threadsafe(self.on_event(kind, detail), self.loop)

    def _watch(self, p):
        end = None
        for line in p.stdout:
            line = line.strip()
            if line == "STARTED":
                AppHelper.callAfter(self.pill.show)
                self._send("started")
            elif line == "SAVED":
                end = ("saved", self.path)
            elif line.startswith("ERROR"):
                end = ("error", line[6:])
            elif line:
                self.log("recorder:", line[:300])
        p.wait()
        self.proc = None
        AppHelper.callAfter(self.pill.hide)
        self._send(*(end or ("error", f"the recorder stopped unexpectedly (exit {p.returncode})")))

    def stop(self):
        p = self.proc
        if p is None or p == "starting":
            return
        AppHelper.callAfter(self.pill.saving)
        try:
            p.stdin.write("stop\n")
            p.stdin.close()
        except (OSError, ValueError):
            pass  # already stopping


def recent(n=5):
    try:
        fs = [f for f in os.listdir(FOLDER) if f.endswith(".mp4") and not f.endswith(".part.mp4")]
    except OSError:
        return []
    fs = sorted(((os.path.getmtime(os.path.join(FOLDER, f)), f) for f in fs), reverse=True)[:n]
    return [{"name": f, "mb": round(os.path.getsize(os.path.join(FOLDER, f)) / 1e6, 1)} for _, f in fs]


def reveal(name):
    path = os.path.join(FOLDER, os.path.basename(name or ""))
    subprocess.Popen(["open", "-R", path] if name and os.path.exists(path) else ["open", FOLDER])
