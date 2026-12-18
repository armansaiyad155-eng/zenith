"""Show-me-how: a see-through layer over the whole screen where Zenith rings the exact button to press,
captions the step, and waits for your click before the next one. Clicks pass straight through it."""
import asyncio

import AppKit
import Foundation
import Quartz
from PyObjCTools import AppHelper

CYAN = (0.47, 1.0, 0.89)


def _cg(r, g, b, a=1.0):
    return Quartz.CGColorCreateGenericRGB(r, g, b, a)


class Overlay:
    def __init__(self):
        self.win = None
        self.ring = None
        self.label = None
        self.h = 0

    # ---- main thread ----
    def _ensure(self):
        if self.win is not None:
            return
        scr = AppKit.NSScreen.screens()[0]
        f = scr.frame()
        self.h = f.size.height
        w = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            f, AppKit.NSWindowStyleMaskBorderless, AppKit.NSBackingStoreBuffered, False)
        w.setOpaque_(False)
        w.setBackgroundColor_(AppKit.NSColor.clearColor())
        w.setIgnoresMouseEvents_(True)
        w.setHasShadow_(False)
        w.setLevel_(AppKit.NSScreenSaverWindowLevel)
        w.setCollectionBehavior_(AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
                                 | AppKit.NSWindowCollectionBehaviorStationary
                                 | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary)
        w.setSharingType_(AppKit.NSWindowSharingNone)  # never in Zenith's own screenshots
        v = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, f.size.width, f.size.height))
        v.setWantsLayer_(True)
        w.setContentView_(v)
        ring = Quartz.CAShapeLayer.layer()
        ring.setFillColor_(_cg(*CYAN, 0.10))
        ring.setStrokeColor_(_cg(*CYAN, 1.0))
        ring.setLineWidth_(4.0)
        ring.setShadowColor_(_cg(*CYAN, 1.0))
        ring.setShadowOpacity_(0.9)
        ring.setShadowRadius_(12.0)
        ring.setShadowOffset_(Quartz.CGSizeMake(0, 0))
        ring.setHidden_(True)
        v.layer().addSublayer_(ring)
        lab = Quartz.CATextLayer.layer()
        lab.setFontSize_(17.0)
        lab.setForegroundColor_(_cg(1, 1, 1, 1))
        lab.setBackgroundColor_(_cg(0.04, 0.06, 0.08, 0.88))
        lab.setBorderColor_(_cg(*CYAN, 0.7))
        lab.setBorderWidth_(1.0)
        lab.setCornerRadius_(12.0)
        lab.setWrapped_(True)
        lab.setAlignmentMode_(Quartz.kCAAlignmentCenter)
        lab.setContentsScale_(scr.backingScaleFactor())
        lab.setHidden_(True)
        v.layer().addSublayer_(lab)
        self.win, self.ring, self.label = w, ring, lab
        w.orderFrontRegardless()

    def _show(self, x, y, r, text):
        self._ensure()
        self.win.orderFrontRegardless()
        cx, cy = x, self.h - y  # top-left points -> layer coordinates
        Quartz.CATransaction.begin()
        Quartz.CATransaction.setDisableActions_(True)
        self.ring.setFrame_(Quartz.CGRectMake(cx - r, cy - r, 2 * r, 2 * r))
        self.ring.setPath_(Quartz.CGPathCreateWithEllipseInRect(Quartz.CGRectMake(0, 0, 2 * r, 2 * r), None))
        self.ring.setHidden_(False)
        if text:
            width = min(420.0, max(180.0, len(text) * 8.6 + 36))
            lines = max(1, int(len(text) * 8.6 / (width - 36)) + 1)
            hgt = 22.0 * lines + 18
            lx = max(10, min(cx - width / 2, self.win.frame().size.width - width - 10))
            ly = cy - r - 18 - hgt if cy - r - 18 - hgt > 10 else cy + r + 18
            self.label.setString_(text)
            self.label.setFrame_(Quartz.CGRectMake(lx, ly, width, hgt))
            self.label.setHidden_(False)
        else:
            self.label.setHidden_(True)
        Quartz.CATransaction.commit()
        pulse = Quartz.CABasicAnimation.animationWithKeyPath_("transform.scale")
        pulse.setFromValue_(1.0)
        pulse.setToValue_(1.18)
        pulse.setDuration_(0.7)
        pulse.setAutoreverses_(True)
        pulse.setRepeatCount_(1e9)
        self.ring.removeAllAnimations()
        self.ring.addAnimation_forKey_(pulse, "pulse")

    def _clear(self):
        if self.ring is not None:
            self.ring.removeAllAnimations()
            self.ring.setHidden_(True)
            self.label.setHidden_(True)

    # ---- any thread ----
    def show(self, x, y, r, text):
        AppHelper.callAfter(self._show, float(x), float(y), float(r), text)

    def clear(self):
        AppHelper.callAfter(self._clear)

    def wait_click(self, loop, timeout):
        """Resolves with the (x, y) of your next left click anywhere (top-left screen points), or None."""
        fut = loop.create_future()
        mons = []

        def got(_event):
            p = AppKit.NSEvent.mouseLocation()
            loop.call_soon_threadsafe(lambda: fut.done() or fut.set_result((p.x, self.h - p.y)))
            return _event

        def install():
            mask = AppKit.NSEventMaskLeftMouseDown
            mons.append(AppKit.NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(mask, got))
            mons.append(AppKit.NSEvent.addLocalMonitorForEventsMatchingMask_handler_(mask, got))

        def remove():
            for m in mons:
                if m is not None:
                    AppKit.NSEvent.removeMonitor_(m)
        AppHelper.callAfter(install)

        async def run():
            try:
                return await asyncio.wait_for(fut, timeout)
            except asyncio.TimeoutError:
                return None
            finally:
                AppHelper.callAfter(remove)
        return run()
