"""Spotify inside Zenith: the Spotify web player runs in a hidden WebKit view (logged in with your account,
sharing the panel's cookies). Zenith reads your playlists from it, plays them and drives the player card."""
import asyncio
import json
import re

import AppKit
import Foundation
import WebKit
from PyObjCTools import AppHelper

from panel import UA, ZenithPanelDelegate

HOME = "https://open.spotify.com/"

# What the player is doing, read from the web player's own controls.
STATE_JS = r"""(function(){
  var q=function(s){return document.querySelector(s)};
  // the song comes from the media session (what macOS shows in Now Playing), else the now-playing bar
  var md=(navigator.mediaSession&&navigator.mediaSession.metadata)||null;
  var w=q('[data-testid="now-playing-widget"]');
  var te=w&&(w.querySelector('[data-testid="context-item-link"]')||w.querySelector('[data-testid="context-item-info-title"]'));
  var t={textContent: md&&md.title || (te?te.textContent:'')};
  var a=md&&md.artist || (w?[].map.call(w.querySelectorAll('[data-testid="context-item-info-artist"]'),function(e){return e.textContent}).join(', '):'');
  var aw=md&&md.artwork&&md.artwork.length?md.artwork[md.artwork.length-1].src:'';
  var img={src: aw || (w&&w.querySelector('img')?w.querySelector('img').src:'')};
  var pp=q('[data-testid="control-button-playpause"]');
  var lab=pp?(pp.getAttribute('aria-label')||''):'';
  var login=!!q('[data-testid="login-button"]');
  var drm=/protected content|enable.*(DRM|protected)/i.test(document.body?document.body.innerText.slice(0,4000):'');
  var bar=q('[data-testid="playback-progressbar"] input[type=range]');
  return JSON.stringify({ready:!!pp, login:login, loggedIn:!login && !!(q('[data-testid="user-widget-link"]')||pp),
    title:t?t.textContent:'', artist:a, art:img?img.src:'', playing:/pause/i.test(lab),
    pos:(q('[data-testid="playback-position"]')||{}).textContent||'', dur:(q('[data-testid="playback-duration"]')||{}).textContent||'',
    value:bar?+bar.value:0, max:bar?+bar.max:0, drm:drm});
})()"""

# Your library (playlists, albums, Liked Songs) from the web player's sidebar.
LIBRARY_JS = r"""(function(){
  // Spotify's sidebar rows carry the item's URI in their ids: listrow-title-spotify:playlist:<id>
  var seen={}, out=[];
  document.querySelectorAll('[aria-label="Your Library"] p[id^="listrow-title-spotify:"], p[id^="listrow-title-spotify:"]').forEach(function(p){
    var uri=p.id.replace('listrow-title-',''); if(seen[uri])return; seen[uri]=1;
    var parts=uri.split(':');
    var kind=parts[1], id=parts[2];
    var href = kind==='collection' ? '/collection/tracks' : (kind==='user' ? null : '/'+kind+'/'+id);
    if(!href || ['playlist','album','artist','collection','show'].indexOf(kind)<0) return;
    var row=p.closest('[role="row"]')||p.parentNode;
    var img=row.querySelector('img');
    var sub=document.getElementById('listrow-subtitle-'+uri);
    out.push({name:p.textContent.trim(), href:href, kind:kind, art:img?img.src:'', sub:sub?sub.textContent.trim():''});
  });
  return JSON.stringify(out.slice(0,40));
})()"""

DEBUG_JS = r"""(function(){
  var ids=[].slice.call(document.querySelectorAll('[id*="spotify:"],[aria-labelledby*="spotify:"]')).slice(0,6).map(function(e){return e.tagName+'#'+(e.id||e.getAttribute('aria-labelledby'))});
  var lib=document.querySelector('[aria-label="Your Library"]')||document.querySelector('#Desktop_LeftSidebar_Id')||document.querySelector('nav');
  return JSON.stringify({href:location.href, links:document.querySelectorAll('a[href*="/playlist/"]').length, ids:ids,
    lib: lib ? lib.outerHTML.replace(/<svg[\s\S]*?<\/svg>/g,'').replace(/ class="[^"]*"/g,'').slice(0,2200) : 'none'});
})()"""

NP_DEBUG_JS = r"""(function(){var w=document.querySelector('[data-testid="now-playing-widget"]')||document.querySelector('footer');
  return w?w.outerHTML.replace(/<svg[\s\S]*?<\/svg>/g,'').replace(/ class="[^"]*"/g,'').replace(/ style="[^"]*"/g,''):'none'})()"""

PLAY_PAGE_JS = r"""(function(){
  var b=document.querySelector('[data-testid="action-bar-row"] [data-testid="play-button"]')||
        document.querySelector('main [data-testid="play-button"]');
  if(!b)return 'wait';
  var l=b.getAttribute('aria-label')||'';
  if(/pause/i.test(l))return 'playing';
  b.click(); return 'clicked';
})()"""


# The open playlist's songs. Spotify only keeps ~30 rows in the page at a time, so this reads what's there and
# scrolls on; called repeatedly until no new rows appear.
TRACKS_JS = r"""(function(step){
  var rows=document.querySelectorAll('[data-testid="tracklist-row"]'), out=[];
  rows.forEach(function(r){
    var row=r.closest('[aria-rowindex]'); var idx=row?+row.getAttribute('aria-rowindex'):0;
    var t=r.querySelector('[data-testid="internal-track-link"]')||r.querySelector('a[href*="/track/"]');
    var arts=[].map.call(r.querySelectorAll('a[href*="/artist/"]'),function(a){return a.textContent}).join(', ');
    var img=r.querySelector('img');
    var dm=r.textContent.match(/\b\d{1,2}:\d{2}\b/g); var dur=dm?dm[dm.length-1]:'';
    if(t&&idx)out.push({i:idx,title:t.textContent.trim(),artist:arts,art:img?img.src:'',dur:dur});
  });
  var sc=null, e=rows.length?rows[0]:null;
  while(e&&e!==document.body){ if(e.scrollHeight>e.clientHeight+20&&/(auto|scroll)/.test(getComputedStyle(e).overflowY)){sc=e;break} e=e.parentElement }
  if(!sc) sc=document.querySelector('[data-overlayscrollbars-viewport]')||document.scrollingElement;
  if(step==='top') sc.scrollTop=0; else if(step) sc.scrollTop+=step;
  return JSON.stringify(out);
})"""

# Play the song at a row: bring it into view, then press the play button on that row.
PLAY_ROW_JS = r"""(function(idx){
  var row=document.querySelector('[aria-rowindex="'+idx+'"] [data-testid="tracklist-row"]');
  if(!row){
    var any=document.querySelector('[data-testid="tracklist-row"]'), e=any, sc=null;
    while(e&&e!==document.body){ if(e.scrollHeight>e.clientHeight+20&&/(auto|scroll)/.test(getComputedStyle(e).overflowY)){sc=e;break} e=e.parentElement }
    var first=any&&any.closest('[aria-rowindex]'); var fi=first?+first.getAttribute('aria-rowindex'):idx;
    if(sc) sc.scrollTop += (idx-fi)*56;
    return 'scrolled';
  }
  var b=row.querySelector('button[aria-label^="Play"]')||row.querySelector('button');
  if(b){b.click();return 'ok'}
  row.dispatchEvent(new MouseEvent('dblclick',{bubbles:true}));return 'ok';
})"""


def control_js(which):
    tid = {"play": "control-button-playpause", "next": "control-button-skip-forward",
           "prev": "control-button-skip-back"}[which]
    return f"(function(){{var b=document.querySelector('[data-testid=\"{tid}\"]');if(b){{b.click();return 'ok'}}return 'none'}})()"


class Spotify:
    def __init__(self, host_getter):
        self.host_getter = host_getter
        self.view = None
        self.delegate = ZenithPanelDelegate.alloc().init()
        self.playlists = []

    # -- main-thread helpers --
    def _ensure(self):
        if self.view is not None:
            return
        host = self.host_getter()
        if host is None:
            return
        cfg = WebKit.WKWebViewConfiguration.alloc().init()
        cfg.setWebsiteDataStore_(WebKit.WKWebsiteDataStore.defaultDataStore())
        try:
            cfg.setMediaTypesRequiringUserActionForPlayback_(0)  # let Zenith start playback without a click
        except Exception:
            pass
        v = WebKit.WKWebView.alloc().initWithFrame_configuration_(Foundation.NSMakeRect(0, 0, 1100, 760), cfg)
        v.setCustomUserAgent_(UA)
        v.setUIDelegate_(self.delegate)
        v.setAlphaValue_(0.0)  # invisible but "on screen", so WebKit doesn't pause it
        cont = host.window().contentView()
        cont.addSubview_positioned_relativeTo_(v, AppKit.NSWindowBelow, host)
        v.loadRequest_(Foundation.NSURLRequest.requestWithURL_(Foundation.NSURL.URLWithString_(HOME)))
        self.view = v

    def _load(self, url):
        self._ensure()
        if self.view is not None:
            self.view.loadRequest_(Foundation.NSURLRequest.requestWithURL_(Foundation.NSURL.URLWithString_(url)))

    def reload_soon(self):
        """After you log in via the panel, reload the hidden player so it picks up the login."""
        async def later():
            for _ in range(30):  # for up to 10 minutes, while you log in
                await asyncio.sleep(20)
                if self.view is not None and self.view.isLoading():
                    continue
                st = await self.state()
                if st.get("loggedIn"):
                    self.playlists = []
                    return
                AppHelper.callAfter(self._load, HOME)
        asyncio.get_running_loop().create_task(later())

    # -- thread-safe API (returns asyncio futures / coroutines) --
    def js(self, loop, code):
        fut = loop.create_future()

        def done(result, error):
            val = str(result) if result is not None else json.dumps({"error": str(error)})
            loop.call_soon_threadsafe(lambda: fut.done() or fut.set_result(val))

        def go():
            self._ensure()
            if self.view is None:
                loop.call_soon_threadsafe(lambda: fut.done() or fut.set_result('{"error":"no window"}'))
            else:
                self.view.evaluateJavaScript_completionHandler_(code, done)
        AppHelper.callAfter(go)
        return fut

    def start(self):
        AppHelper.callAfter(self._ensure)

    async def diag(self, log):
        """Logs how the hidden player loads (and whether WebKit can play Spotify's DRM-protected audio)."""
        loop = asyncio.get_running_loop()
        for k in range(14):
            await asyncio.sleep(5)
            st = await self.state()
            log(f"spotify t+{5 * k + 5}s loading={self.view.isLoading() if self.view else None} "
                f"progress={self.view.estimatedProgress() if self.view else 0:.2f} ready={st.get('ready')} login={st.get('login')}")
            if st.get("ready"):
                break
        log("spotify DRM:", await self.js(loop, "String(WebKitMediaKeys.isTypeSupported('com.apple.fps.1_0','audio/mp4'))"))

    playing = False  # as last seen: is music coming out of the speakers?

    async def state(self):
        loop = asyncio.get_running_loop()
        try:
            st = json.loads(await asyncio.wait_for(self.js(loop, STATE_JS), 3))
            self.playing = bool(st.get("playing"))
            return st
        except Exception:
            return {"ready": False}

    async def wait_ready(self, secs=15):
        for _ in range(int(secs * 4)):
            s = await self.state()
            if s.get("ready") or s.get("login"):
                return s
            await asyncio.sleep(0.25)
        return await self.state()

    async def library(self):
        loop = asyncio.get_running_loop()
        if (await self.wait_ready()).get("login"):
            return []
        items = []
        for _ in range(16):  # the sidebar fills in a moment after the page loads
            try:
                items = json.loads(await asyncio.wait_for(self.js(loop, LIBRARY_JS), 3))
            except Exception:
                items = []
            if items:
                break
            await asyncio.sleep(0.5)
        self.playlists = items
        if not items:
            try:
                dbg = await asyncio.wait_for(self.js(loop, DEBUG_JS), 3)
            except Exception as e:
                dbg = repr(e)
            print("spotify library empty; page:", dbg[:3000], flush=True)

        return items

    async def play(self, href):
        loop = asyncio.get_running_loop()
        url = href if href.startswith("http") else "https://open.spotify.com" + href
        AppHelper.callAfter(self._load, url)
        await asyncio.sleep(1.2)
        for _ in range(40):  # wait for the playlist page's big green play button
            try:
                r = await asyncio.wait_for(self.js(loop, PLAY_PAGE_JS), 3)
            except Exception:
                r = "wait"
            if r in ("clicked", "playing"):
                return True
            await asyncio.sleep(0.3)
        return False

    async def tracks(self, href=None, limit=150):
        """Songs of the playlist that's playing (read from its page in the hidden player)."""
        loop = asyncio.get_running_loop()
        got = {}
        if not href:  # don't know what's playing: use the playlist page the hidden player is on, if any
            try:
                path = await asyncio.wait_for(self.js(loop, "location.pathname"), 3)
                href = path if re.match(r"^/(playlist|album|collection)/", path) else None
            except Exception:
                href = None
        if href:  # show that playlist's page without reloading (a reload would stop the music)
            await self.js(loop, "(function(h){if(location.pathname!==h){history.pushState({},'',h);"
                                "dispatchEvent(new PopStateEvent('popstate',{state:{}}))}return 1})(%s)" % json.dumps(href))
            for _ in range(20):
                await asyncio.sleep(0.25)
                if await self.js(loop, "String(!!document.querySelector('[data-testid=\"tracklist-row\"]'))") == "true":
                    break
        try:
            await asyncio.wait_for(self.js(loop, TRACKS_JS + "('top')"), 3)
            await asyncio.sleep(0.4)
            stale = 0
            while len(got) < limit and stale < 3:
                rows = json.loads(await asyncio.wait_for(self.js(loop, TRACKS_JS + "(1400)"), 3))
                n = len(got)
                for r in rows:
                    got[r["i"]] = r
                stale = stale + 1 if len(got) == n else 0
                await asyncio.sleep(0.35)
            await asyncio.wait_for(self.js(loop, TRACKS_JS + "('top')"), 3)
        except Exception as e:
            print("spotify tracks", e, flush=True)
        return [got[k] for k in sorted(got)][:limit]

    async def play_track(self, idx):
        loop = asyncio.get_running_loop()
        for _ in range(12):
            try:
                r = await asyncio.wait_for(self.js(loop, PLAY_ROW_JS + f"({int(idx)})"), 3)
            except Exception:
                r = "err"
            if r == "ok":
                return True
            await asyncio.sleep(0.35)
        return False

    async def control(self, which):
        loop = asyncio.get_running_loop()
        try:
            r = await asyncio.wait_for(self.js(loop, control_js(which)), 3)
            if r == "ok":
                self.playing = not self.playing if which == "play" else True
            return r
        except Exception:
            return "none"
