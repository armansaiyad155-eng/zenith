"""In-app web panel: a native WKWebView laid over Zenith's window, so sites like X open inside Zenith.
Logins persist (WebKit's default data store for Zenith). Gestures reach it through injected JS."""
import collections
import json
import urllib.parse

import AppKit
import Foundation
import objc
import WebKit
from PyObjCTools import AppHelper

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/18.0 Safari/605.1.15")

CLICK_JS = """(function(x,y){var el=document.elementFromPoint(x,y);if(!el)return '';
var o={bubbles:true,cancelable:true,composed:true,clientX:x,clientY:y,view:window,button:0,pointerType:'mouse',isPrimary:true};
['pointerdown','mousedown','pointerup','mouseup'].forEach(function(t){try{el.dispatchEvent(new (t[0]=='p'?PointerEvent:MouseEvent)(t,o))}catch(e){}});
if(el.focus)try{el.focus()}catch(e){}; el.click(); return el.tagName;})(%d,%d)"""

SCROLL_JS = """(function(x,y,dy){var el=document.elementFromPoint(x,y);
while(el&&el!==document.body&&el!==document.documentElement){var s=getComputedStyle(el);
if(/(auto|scroll)/.test(s.overflowY)&&el.scrollHeight>el.clientHeight+4){el.scrollBy({top:dy,behavior:'smooth'});return}
el=el.parentElement}window.scrollBy({top:dy,behavior:'smooth'})})(%d,%d,%d)"""


# Trackpad-style scrolling inside the page: Zenith sends the hand's velocity ~30x a second and this runs its own
# 60 fps loop, easing toward that velocity and gliding to a stop (momentum) when updates end.
SCROLLV_JS = """(function(x,y,v){var S=window.__zenithS;if(!S){S=window.__zenithS={v:0,want:0,el:null,t:0,run:false,last:0};}
function pick(px,py){var el=document.elementFromPoint(px,py);while(el&&el!==document.body&&el!==document.documentElement){
var cs=getComputedStyle(el);if(/(auto|scroll|overlay)/.test(cs.overflowY)&&el.scrollHeight>el.clientHeight+4)return el;el=el.parentElement}
return document.scrollingElement||document.documentElement}
if(x>=0&&(!S.el||!S.run))S.el=pick(x,y);S.want=v;S.t=performance.now();
if(S.run)return;S.run=true;S.last=performance.now();
function step(now){var dt=Math.min(0.05,(now-S.last)/1000);S.last=now;
if(now-S.t<90){S.v+=(S.want-S.v)*0.35}else{S.v*=Math.pow(0.06,dt)}
if(Math.abs(S.v)<8){S.v=0;S.run=false;return}
var el=S.el||document.scrollingElement;el.scrollTop+=S.v*dt;requestAnimationFrame(step)}
requestAnimationFrame(step)})(%d,%d,%d)"""


ACT_JS = r"""function(a){
  const norm = s => (s||'').replace(/\s+/g,' ').trim().toLowerCase();
  const want = norm(a.target);
  const vis = el => { const r = el.getBoundingClientRect(); const cs = getComputedStyle(el);
    return r.width > 1 && r.height > 1 && cs.visibility !== 'hidden' && cs.display !== 'none'; };
  const label = el => norm([el.innerText, el.value, el.getAttribute('aria-label'), el.getAttribute('placeholder'),
    el.getAttribute('title'), el.getAttribute('name'), el.id,
    el.labels && el.labels[0] && el.labels[0].innerText].filter(Boolean).join(' | '));
  const all = sel => { let out = []; const walk = root => { root.querySelectorAll(sel).forEach(e => out.push(e));
    root.querySelectorAll('*').forEach(e => e.shadowRoot && walk(e.shadowRoot)); }; walk(document);
    document.querySelectorAll('iframe').forEach(f => { try { walk(f.contentDocument); } catch (e) {} }); return out.filter(vis); };
  const best = (els) => { if (!want) return els[0]; let m = els.filter(e => label(e) === want);
    if (!m.length) m = els.filter(e => label(e).startsWith(want)); if (!m.length) m = els.filter(e => label(e).includes(want));
    m.sort((x, y) => label(x).length - label(y).length); return m[0]; };
  if (a.action === 'click') {
    const el = best(all('button,a,[role=button],[role=link],[role=tab],[role=menuitem],[role=option],[role=checkbox],input[type=submit],input[type=button],input[type=checkbox],label,summary,[onclick],[tabindex]'));
    if (!el) return 'NOT FOUND: no clickable element matching "' + a.target + '"';
    el.scrollIntoView({block: 'center'});
    const r = el.getBoundingClientRect(), o = {bubbles: true, cancelable: true, view: window, clientX: r.x + r.width/2, clientY: r.y + r.height/2};
    ['pointerdown','mousedown','pointerup','mouseup'].forEach(t => el.dispatchEvent(new (t.startsWith('pointer') ? PointerEvent : MouseEvent)(t, o)));
    el.click();
    return 'clicked: ' + label(el).slice(0, 80);
  }
  if (a.action === 'type') {
    const fields = all('input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=submit]),textarea,[contenteditable=true],[contenteditable=""],[role=textbox]');
    let el = want ? best(fields) : (document.activeElement && fields.includes(document.activeElement) ? document.activeElement : fields[0]);
    if (!el) return 'NOT FOUND: no text field matching "' + a.target + '"';
    el.scrollIntoView({block: 'center'}); el.focus();
    if (el.isContentEditable) {
      document.execCommand('selectAll', false); document.execCommand('insertText', false, a.text);
    } else {
      const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, a.text);
      el.dispatchEvent(new InputEvent('input', {bubbles: true, data: a.text, inputType: 'insertText'}));
      el.dispatchEvent(new Event('change', {bubbles: true}));
    }
    if (a.submit) {
      const k = {key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true};
      el.dispatchEvent(new KeyboardEvent('keydown', k)); el.dispatchEvent(new KeyboardEvent('keypress', k)); el.dispatchEvent(new KeyboardEvent('keyup', k));
      if (el.form) { el.form.requestSubmit ? el.form.requestSubmit() : el.form.submit(); }
    }
    return 'typed into: ' + label(el).slice(0, 80) + (a.submit ? ' (submitted)' : '');
  }
  if (a.action === 'list') {
    const items = all('button,a,[role=button],input,textarea,select,[contenteditable=true]').slice(0, 120)
      .map(e => e.tagName.toLowerCase() + ': ' + label(e).slice(0, 60)).filter(x => !x.endsWith(': '));
    return items.join('\n');
  }
  return 'unknown action';
}"""


class ZenithPanelDelegate(AppKit.NSObject):
    # links that want a new window (target=_blank) open in the panel instead
    def webView_createWebViewWithConfiguration_forNavigationAction_windowFeatures_(self, wv, cfg, action, feats):
        wv.loadRequest_(action.request())
        return None


def keep_awake(wv):
    """Stop macOS/WebKit from freezing a web view while Zenith's window is in the background or covered.
    Without this, commands sent while Zenith is hidden only run once the window comes back to the front."""
    for sel, val in (("_setWindowOcclusionDetectionEnabled:", False),):
        try:
            if wv.respondsToSelector_(sel):
                getattr(wv, sel.replace(":", "_"))(val)
        except Exception:
            pass
    try:
        p = wv.configuration().preferences()
        for sel in ("_setHiddenPageDOMTimerThrottlingEnabled:", "_setPageVisibilityBasedProcessSuppressionEnabled:",
                    "_setHiddenPageDOMTimerThrottlingAutoIncreases:"):
            if p.respondsToSelector_(sel):
                getattr(p, sel.replace(":", "_"))(False)
    except Exception:
        pass


class Panel:
    """Several sites side by side, each a native WKWebView over its own card (wid = the card's id).
    The 'active' one (last opened, touched or pointed at) is the one Claude reads and acts on."""
    def __init__(self, host_getter):
        self.host_getter = host_getter  # returns the main WKWebView to attach to
        self.slots = {}  # wid -> {"view", "site", "rect"}
        self.active = None
        self.cache = collections.OrderedDict()  # site -> parked WKWebView (closed recently: reopens instantly)
        self.dot = None
        self.delegate = ZenithPanelDelegate.alloc().init()

    @property
    def view(self):
        s = self.slots.get(self.active)
        return s and s["view"]

    @property
    def rect(self):
        s = self.slots.get(self.active)
        return s and s["rect"]

    def pick(self, name):
        n = name.lower().replace(" ", "").removeprefix("www.")
        alias = {"gmail": "mail.google", "whatsapp": "whatsapp", "x": "x.com", "twitter": "x.com", "calendar": "calendar.google",
                 "drive": "drive.google", "youtube": "youtube"}.get(n, n)
        for w, s in self.slots.items():
            if alias in s["site"]:
                self.active = w
                return True
        return False

    def sites(self):
        return {w: s["site"] for w, s in self.slots.items()}

    # all public methods are safe to call from any thread
    def open(self, wid, url, rect):
        AppHelper.callAfter(self._open, wid, url, rect)

    def set_rect(self, wid, rect):
        AppHelper.callAfter(self._set_rect, wid, rect)

    def close(self, wid=None):
        AppHelper.callAfter(self._close, wid)

    def focus(self, wid):
        if wid in self.slots:
            self.active = wid

    def hide(self, hidden, wid=None):
        AppHelper.callAfter(self._hide, hidden, wid)

    def back(self, wid=None):
        AppHelper.callAfter(lambda: self._v(wid) and self._v(wid).goBack())

    def reload(self, wid=None):
        AppHelper.callAfter(lambda: self._v(wid) and self._v(wid).reload())

    def click(self, x, y, wid=None):
        AppHelper.callAfter(self._js, CLICK_JS % (int(x), int(y)), wid)

    def scroll(self, x, y, dy, wid=None):
        AppHelper.callAfter(self._js, SCROLL_JS % (int(x), int(y), int(dy)), wid)

    def scroll_v(self, x, y, v, wid=None):
        AppHelper.callAfter(self._js, SCROLLV_JS % (int(x), int(y), int(v)), wid)

    def read(self, loop, max_chars=6000):
        """Visible text of the active site (title, URL, text). Returns an asyncio future."""
        js = ("(function(){var t=document.body?document.body.innerText:'';"
              "return JSON.stringify({title:document.title,url:location.href,text:t.slice(0,%d)})})()" % max_chars)
        return self.run_js(loop, js)

    def act(self, loop, action, target="", text="", submit=False):
        """Click an element by its visible text, or type into a field, directly in the page (no mouse needed)."""
        args = json.dumps({"action": action, "target": target, "text": text, "submit": submit})
        return self.run_js(loop, "(" + ACT_JS + ")(" + args + ")")

    def run_js(self, loop, js):
        fut = loop.create_future()

        def done(result, error):
            val = str(result) if result is not None else json.dumps({"error": str(error)})
            loop.call_soon_threadsafe(lambda: fut.done() or fut.set_result(val))

        def go():
            if self.view is None:
                loop.call_soon_threadsafe(lambda: fut.done() or fut.set_result(json.dumps({"error": "no panel open"})))
            else:
                self.view.evaluateJavaScript_completionHandler_(js, done)
        AppHelper.callAfter(go)
        return fut

    def cookies(self, loop):
        """Every cookie in Zenith's web data (shared by all its sites): [(domain, name)]. To see which sites you're
        signed in to. Only names are read, never values."""
        fut = loop.create_future()

        def got(cks):
            out = [(str(c.domain()), str(c.name())) for c in (cks or [])]
            loop.call_soon_threadsafe(lambda: fut.done() or fut.set_result(out))

        def go():
            WebKit.WKWebsiteDataStore.defaultDataStore().httpCookieStore().getAllCookies_(got)
        AppHelper.callAfter(go)
        return fut

    def cursor(self, x, y, on, pinch=False, wid=None):
        if wid in self.slots:
            self.active = wid
        AppHelper.callAfter(self._cursor, x, y, on, pinch)

    # ---- main thread ----
    def _v(self, wid):
        s = self.slots.get(wid or self.active)
        return s and s["view"]

    def _frame(self, r):
        """Page (CSS px, top-left origin) -> a frame in the window's content view."""
        host = self.host_getter()
        rect = Foundation.NSMakeRect(r["x"], r["y"], r["w"], r["h"])
        if host is None:
            return rect
        return host.convertRect_toView_(rect, host.window().contentView())

    def _container(self):
        host = self.host_getter()
        return host.window().contentView() if host is not None else None

    def _make_view(self, rect, host):
        cfg = WebKit.WKWebViewConfiguration.alloc().init()
        cfg.setWebsiteDataStore_(WebKit.WKWebsiteDataStore.defaultDataStore())
        v = WebKit.WKWebView.alloc().initWithFrame_configuration_(self._frame(rect), cfg)
        v.setCustomUserAgent_(UA)
        v.setUIDelegate_(self.delegate)
        v.setAllowsBackForwardNavigationGestures_(True)
        v.setWantsLayer_(True)
        v.layer().setCornerRadius_(16.0)
        v.layer().setMasksToBounds_(True)
        keep_awake(v)
        # NOT inside the page's WKWebView: subviews there break how WebKit draws the camera video
        self._container().addSubview_positioned_relativeTo_(v, AppKit.NSWindowAbove, host)
        return v

    def _ensure_dot(self):
        if self.dot is not None:
            self.dot.removeFromSuperview()
        else:
            d = AppKit.NSView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 16, 16))
            d.setWantsLayer_(True)
            d.layer().setBackgroundColor_(AppKit.NSColor.whiteColor().CGColor())
            d.layer().setCornerRadius_(8.0)
            d.layer().setShadowColor_(AppKit.NSColor.whiteColor().CGColor())
            d.layer().setShadowOpacity_(0.9)
            d.layer().setShadowRadius_(8.0)
            d.layer().setBorderColor_(AppKit.NSColor.colorWithWhite_alpha_(0, 0.25).CGColor())
            d.layer().setBorderWidth_(1.0)
            self.dot = d
        self.dot.setHidden_(True)
        self.dot_over = self.view
        if self.view is not None:
            self._container().addSubview_positioned_relativeTo_(self.dot, AppKit.NSWindowAbove, self.view)

    def _open(self, wid, url, rect):
        host = self.host_getter()
        if host is None:
            return
        url = url if url.startswith(("http://", "https://")) else "https://" + url
        site = urllib.parse.urlsplit(url).netloc.lower().removeprefix("www.")
        req = Foundation.NSURLRequest.requestWithURL_(Foundation.NSURL.URLWithString_(url))
        slot = self.slots.get(wid)
        cached = None
        if slot is not None and slot["site"] == site:  # same card, same site: just go to the page
            slot["view"].loadRequest_(req)
        else:
            if slot is not None:  # this card switches site: park the old one
                self._park(slot["view"], slot["site"])
            cached = self.cache.pop(site, None)
            if cached is not None:  # reopened a recent site: show it as you left it, instantly
                v = cached
                v.setHidden_(False)
                if urllib.parse.urlsplit(url).path.strip("/"):  # a specific page was asked for: go there
                    v.loadRequest_(req)
            else:
                v = self._make_view(rect, host)
                v.loadRequest_(req)
            slot = self.slots[wid] = {"view": v, "site": site, "rect": rect}
        slot["rect"] = rect
        slot["view"].setFrame_(self._frame(rect))
        slot["view"].setHidden_(False)
        self.active = wid
        self._ensure_dot()
        print("panel open", wid, url, "(cached)" if cached is not None else "", flush=True)

    def _park(self, v, site):
        """Hide a site but keep it alive (logged in, scrolled, mid-chat) for an instant reopen."""
        if v is None:
            return
        v.evaluateJavaScript_completionHandler_(
            "document.querySelectorAll('video,audio').forEach(function(m){try{m.pause()}catch(e){}})", None)
        v.setHidden_(True)
        old = self.cache.pop(site, None)
        if old is not None and old is not v:
            old.removeFromSuperview()
        self.cache[site] = v
        while len(self.cache) > 4:  # keep the 4 most recent; drop the oldest
            _, o = self.cache.popitem(last=False)
            o.removeFromSuperview()

    def _set_rect(self, wid, rect):
        s = self.slots.get(wid)
        if s is not None:
            s["rect"] = rect
            s["view"].setFrame_(self._frame(rect))

    def _close(self, wid):
        for w in ([wid] if wid else list(self.slots)):
            s = self.slots.pop(w, None)
            if s is not None:
                self._park(s["view"], s["site"])
        if self.active not in self.slots:
            self.active = next(reversed(self.slots), None) if self.slots else None
        if self.dot is not None:
            self.dot.setHidden_(True)

    def _hide(self, hidden, wid):
        for w, s in self.slots.items():
            if wid is None or w == wid:
                s["view"].setHidden_(hidden)
        if self.dot is not None and hidden:
            self.dot.setHidden_(True)

    def _js(self, code, wid=None):
        v = self._v(wid)
        if v is not None:
            v.evaluateJavaScript_completionHandler_(code, None)

    def _cursor(self, x, y, on, pinch):
        r = self.rect
        if self.dot is None or r is None:
            return
        if not on:
            self.dot.setHidden_(True)
            return
        if self.view is not None and getattr(self, "dot_over", None) is not self.view:  # pointing at another site
            self.dot_over = self.view
            self.dot.removeFromSuperview()
            self._container().addSubview_positioned_relativeTo_(self.dot, AppKit.NSWindowAbove, self.view)
        s = 10.0 if pinch else 16.0
        self.dot.setFrame_(self._frame({"x": r["x"] + x - s / 2, "y": r["y"] + y - s / 2, "w": s, "h": s}))
        self.dot.layer().setCornerRadius_(s / 2)
        self.dot.setHidden_(False)
