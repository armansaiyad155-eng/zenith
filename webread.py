"""Read any page with your logins (X, Gmail, GitHub...) in a hidden, throwaway browser view.
Each agent window gets its own view per read, so windows never fight over the panel you're looking at."""
import asyncio
import json

import AppKit
import Foundation
import WebKit
from PyObjCTools import AppHelper

from panel import UA

HOST = [None]  # () -> Zenith's main WKWebView, set by app.py

TEXT_JS = """(() => {
  const t = (document.body ? document.body.innerText : '').replace(/\\n{3,}/g, '\\n\\n');
  return JSON.stringify({ title: document.title, url: location.href, text: t.slice(0, 14000) });
})()"""


async def read(url, settle=3.0, timeout=25.0, raw=False):
    """raw=True: return {"raw": the document's markup} (for feeds and XML), not its visible text."""
    loop = asyncio.get_running_loop()
    box = {}
    made = loop.create_future()

    def create():
        try:
            host = HOST[0]() if HOST[0] else None
            cfg = WebKit.WKWebViewConfiguration.alloc().init()
            cfg.setWebsiteDataStore_(WebKit.WKWebsiteDataStore.defaultDataStore())  # same logins as the panel
            v = WebKit.WKWebView.alloc().initWithFrame_configuration_(Foundation.NSMakeRect(0, 0, 1280, 900), cfg)
            v.setCustomUserAgent_(UA)
            v.setAlphaValue_(0.0)  # invisible, but attached so pages render normally
            if host is not None:
                host.window().contentView().addSubview_positioned_relativeTo_(v, AppKit.NSWindowBelow, host)
            v.loadRequest_(Foundation.NSURLRequest.requestWithURL_(Foundation.NSURL.URLWithString_(url)))
            box["v"] = v
            loop.call_soon_threadsafe(lambda: made.done() or made.set_result(True))
        except Exception as e:
            err = str(e)
            loop.call_soon_threadsafe(lambda: made.done() or made.set_result(err))

    AppHelper.callAfter(create)
    r = await made
    if r is not True:
        return {"error": r}

    def js(code):
        fut = loop.create_future()

        def done(result, error):
            val = str(result) if result is not None else json.dumps({"error": str(error)})
            loop.call_soon_threadsafe(lambda: fut.done() or fut.set_result(val))
        AppHelper.callAfter(lambda: box["v"].evaluateJavaScript_completionHandler_(code, done))
        return fut

    try:
        t = 0.0
        while t < timeout:  # wait for the load, then give the page's scripts a moment to fill it in
            await asyncio.sleep(0.5)
            t += 0.5
            if not box["v"].isLoading():
                break
        await asyncio.sleep(settle)
        if raw:
            try:
                x = await asyncio.wait_for(js("JSON.stringify({url: location.href, raw: new XMLSerializer().serializeToString(document)})"), 5)
            except Exception as e:
                return {"error": str(e)}
            try:
                return json.loads(x)
            except Exception:
                return {"raw": x}
        best = {}
        for _ in range(4):  # pages like X keep loading content: take the fullest read within a few seconds
            try:
                cur = json.loads(await asyncio.wait_for(js(TEXT_JS), 5))
            except Exception:
                cur = {}
            if len(cur.get("text", "")) > len(best.get("text", "")):
                best = cur
            if len(best.get("text", "")) > 1500:
                break
            await asyncio.sleep(1.5)
        return best or {"error": "page did not load"}
    finally:
        v = box.get("v")
        if v is not None:
            AppHelper.callAfter(lambda: (v.stopLoading(), v.removeFromSuperview()))
