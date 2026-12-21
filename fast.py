"""Instant commands: handled on the Mac in milliseconds, with no round trip to Claude.
Anything not matched here goes to Claude as before."""
import re
import subprocess
import time

import brain as brain_mod

SITES = {"google": "https://google.com", "maps": "https://maps.google.com", "amazon": "https://amazon.in",
         "reddit": "https://reddit.com", "wikipedia": "https://wikipedia.org", "perplexity": "https://perplexity.ai"}

NAMES = {"youtube": "YouTube", "whatsapp": "WhatsApp", "github": "GitHub", "x": "X", "twitter": "X",
         "vs code": "VS Code", "vscode": "VS Code", "visual studio code": "VS Code", "code": "VS Code",
         "chatgpt": "ChatGPT", "linkedin": "LinkedIn", "gmail": "Gmail", "mail": "Gmail"}

SEARCH = {"youtube": ("https://www.youtube.com/results?search_query=", "YouTube"),
          "google": ("https://www.google.com/search?q=", "Google"), "amazon": ("https://www.amazon.in/s?k=", "Amazon"),
          "reddit": ("https://www.reddit.com/search/?q=", "Reddit"), "x": ("https://x.com/search?q=", "X"),
          "twitter": ("https://x.com/search?q=", "X")}

_STOP = r"(?:stop|cancel|never ?mind|shut up|be quiet|quiet|enough)"
_ON = r"(?:turn on|enable|switch on|start)"
_OFF = r"(?:turn off|disable|switch off|stop)"


def _osa(script):
    subprocess.Popen(["osascript", "-e", script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


SPOKEN = {"what's app": "whatsapp", "whats app": "whatsapp", "what's up": "whatsapp", "what's that": "whatsapp",
          "you tube": "youtube", "you to": "youtube", "get hub": "github", "git hub": "github", "g mail": "gmail",
          "chat gpt": "chatgpt", "chat g p t": "chatgpt", "cloud": "claude", "clod": "claude", "claud": "claude",
          "v s code": "vs code", "vs coat": "vs code", "visual studio": "vs code", "spot if i": "spotify",
          "this cord": "discord", "notion app": "notion", "twitter": "x", "ex": "x"}


def fuzzy_app(name):
    """Map how a name is often misheard to the app ("what's app" -> whatsapp), then fuzzy-match known apps."""
    import difflib
    n = name.lower().strip()
    if n in SPOKEN:
        return SPOKEN[n]
    known = list(brain_mod.WEB_APPS) + list(SITES)
    if n in known:
        return n
    squashed = n.replace(" ", "").replace("'", "")
    for k in known:
        if squashed == k.replace(" ", ""):
            return k
    close = difflib.get_close_matches(squashed, [k.replace(" ", "") for k in known], n=1, cutoff=0.8)
    if close:
        return next(k for k in known if k.replace(" ", "") == close[0])
    return n


OPEN_SITES = lambda: []  # hosts of the sites open in Zenith (set by the app)


def site_open(name):
    """Is the site you named (gmail, whatsapp, x...) one of the open panels?"""
    web = brain_mod.web_version(name)
    url = web[0] if web else SITES.get(name, name)
    host = re.sub(r"^https?://(?:www\.)?", "", url).split("/")[0]
    squashed = name.replace(" ", "")
    return any(h == host or squashed in h for h in OPEN_SITES())


def match(text, panel_open):
    """Returns a list of actions, or None to let Claude handle it.
    Actions: ("ui", event) send to the page, ("say", text), ("stop",), ("setting", key, value)."""
    t = text.lower().strip().strip(".!?").strip()
    t = re.sub(r"^(?:hey |ok |okay )?(?:zenith[, ]+)?(?:please |can you |could you |would you )?", "", t).strip()
    t = re.sub(r"\s+(?:please|for me|now)$", "", t).strip()
    if not t:
        return None
    if re.fullmatch(r"(?:show|open|bring up|bring back|bring|pull up|where is|wheres|get)(?: me)? (?:the |my )?"
                    r"(?:spotify |music )?(?:song |music )?player(?: back| up)?(?: again)?", t):
        return [("spotify", "show")]

    if re.fullmatch(r"(?:switch|change|pick|choose|swap)(?: the| a| my)? (?:playlist|music)s?|(?:another|a different|other) playlist|"
                    r"(?:show|open|list)(?: me)? (?:my )?playlists|which playlists(?: do i have)?", t):
        return [("spotify", "choose")]
    if re.fullmatch(r"what do you (?:know|remember) about me|(?:show|open)(?: me)? (?:my |your )?memor(?:y|ies)|"
                    r"what(?:'s| is) in your memory|what have you remembered", t):
        return [("memory",)]
    if re.fullmatch(r"(?:run|redo|restart|start|open|show)(?: the)? (?:setup|set up|onboarding|welcome)(?: again)?", t):
        return [("ui", {"type": "onboard"})]
    if re.fullmatch(_STOP, t):
        return [("stop",)]

    # search a site directly: one load, straight to the results (no home page first)
    m = (re.fullmatch(r"(?:open |go to )?(youtube|google|amazon|reddit|x|twitter)(?:,)? (?:and |then )?(?:search|look up|find)(?: for)? (.+)", t)
         or re.fullmatch(r"(?:search|look up|find)(?: for)? (.+?) on (youtube|google|amazon|reddit|x|twitter)", t)
         or re.fullmatch(r"(?:search|look up)(?: on)? (youtube|google|amazon|reddit|x|twitter) for (.+)", t))
    if m:
        a, b = m.group(1), m.group(2)
        site, q = (a, b) if a in SEARCH else (b, a)
        import urllib.parse
        url, title = SEARCH[site]
        return [("ui", {"type": "web", "url": url + urllib.parse.quote_plus(q.strip()), "title": title})]

    # open <app or site>
    m = re.fullmatch(r"(?:open|launch|show|go to|pull up|bring up|start)(?: up)? (?:the |my )?(.+?)(?: app| website| site)?", t)
    if m:
        name = m.group(1).strip()
        if name in ("today", "to-do list", "to do list", "todo list", "todos", "to-dos", "tasks", "list"):
            return [("ui", {"type": "todos"})]
        if name in ("music", "music player", "spotify player", "player", "song player"):
            return [("spotify", "show")]
        full = re.sub(r"^(?:open|launch|show|go to|pull up|bring up|start)(?: up)? (?:the |my )?", "", t).strip()
        name = fuzzy_app(full) if fuzzy_app(full) != full else fuzzy_app(name)
        web = brain_mod.web_version(name)
        url = web[0] if web else SITES.get(name)
        if not url and re.fullmatch(r"[a-z0-9-]+\.(?:com|in|org|net|io|ai|dev|app|co)(?:/\S*)?", name):
            url = "https://" + name
        if url:
            nice = NAMES.get(name) or re.sub(r"\.[a-z]+(?:/.*)?$", "", name).title()
            return [("ui", {"type": "web", "url": url, "title": nice,
                            "wide": bool(web and web[1])})]
        return None  # a Mac app or something vaguer: Claude decides

    # the panel (sites open inside Zenith)
    if panel_open:
        m = re.fullmatch(r"(?:close|hide|dismiss|exit|quit)(?: the| my)? (.+?)(?: panel| page| window| tab| app| website| site)?", t)
        if m and m.group(1) not in ("panel", "page", "window", "tab", "it", "this", "that", "everything", "all", "cards",
                                    "the cards", "all cards", "all the cards", "music", "song", "spotify", "player"):
            if re.fullmatch(r"(?:all|both|every)(?: the)? (?:sites|panels|pages|tabs|windows)", m.group(1)):
                return [("ui", {"type": "panel", "action": "close_all"})]
            name = fuzzy_app(m.group(1))
            if site_open(name):
                return [("ui", {"type": "panel", "action": "close", "name": NAMES.get(name, name)})]
        if re.fullmatch(r"(?:close|hide|dismiss|exit|quit)(?: the)?(?: panel| page| window| tab| it| this| that)?", t):
            return [("ui", {"type": "panel", "action": "close"})]
        if re.fullmatch(r"(?:go )?back", t):
            return [("ui", {"type": "panel", "action": "back"})]
        if re.fullmatch(r"(?:reload|refresh)(?: the)?(?: page| panel| it)?", t):
            return [("ui", {"type": "panel", "action": "reload"})]
        if re.fullmatch(r"(?:expand|maximi[sz]e|make it (?:bigger|full ?screen|full))(?: the)?(?: panel| page| it)?", t):
            return [("ui", {"type": "panel", "action": "expand"})]
        if re.fullmatch(r"(?:shrink|minimi[sz]e|make it smaller)(?: the)?(?: panel| page| it)?", t):
            return [("ui", {"type": "panel", "action": "shrink"})]
        m = re.fullmatch(r"scroll (up|down)(?: a bit| more| a lot)?", t)
        if m:
            return [("ui", {"type": "panel_scroll_cmd", "dy": 500 if m.group(1) == "down" else -500})]
    if re.fullmatch(r"(?:close|clear|hide) (?:everything|all|all (?:the )?cards|the cards|cards)", t):
        return [("ui", {"type": "close_all"})]

    # Zenith's own switches
    m = re.fullmatch(rf"({_ON}|{_OFF}) (?:the )?(hand ?gestures?|gestures?|wake ?word|voice (?:activation|command))", t)
    if m:
        on = not re.fullmatch(_OFF, m.group(1))
        key = "gestures" if "gesture" in m.group(2) else "wake_word"
        return [("setting", key, on), ("say", f"{'Gestures' if key == 'gestures' else 'Wake word'} {'on' if on else 'off'}.")]

    # two-hand window drawing on/off ("turn off the window making feature", "disable two hand windows")
    W = r"(?:the )?(?:two[- ]hand(?:ed)? |2 hand )?(?:window|agent window|windows|agent windows)(?: (?:making|drawing|creation|creating))?(?: (?:feature|gesture|mode))?|(?:the )?(?:drawing|making) (?:of )?windows(?: (?:feature|gesture))?|(?:the )?two[- ]hand (?:gesture|feature)"
    m = re.fullmatch(rf"({_ON}|{_OFF}) (?:{W})", t) or re.fullmatch(rf"(turn|switch) (?:{W}) (on|off)", t)
    if m:
        on = (m.group(2) == "on") if m.lastindex == 2 else not re.fullmatch(_OFF, m.group(1))
        return [("setting", "draw_windows", on), ("say", f"Two-hand windows {'on' if on else 'off'}.")]

    # music and volume
    if re.fullmatch(r"(?:play|plays|played|place|put on|start)(?: me)? (?:some |sum |in |my |the )?(?:music|songs?|spotify|a playlist|playlists?)"
                    r"(?: on spotify)?|(?:open |show )?(?:my )?(?:spotify|playlists)|music", t):
        return [("spotify", "pick")]
    if re.fullmatch(r"resume(?: (?:the )?music)?|play", t):
        return [("spotify", "play")]
    if re.fullmatch(r"(?:pause|stop)(?: the)? (?:music|song|spotify)|pause(?: it)?", t):
        return [("spotify", "pause")]
    if re.fullmatch(r"(?:next|skip)(?: (?:song|track))?|skip (?:this|it)(?: song)?|next one", t):
        return [("spotify", "next")]
    if re.fullmatch(r"(?:previous|last|go back a)(?: (?:song|track))?", t):
        return [("spotify", "prev")]
    m = re.fullmatch(r"play (?:my |the )?(.+?)(?: playlist| album)?(?: on spotify)?", t)
    if m and m.group(1) not in ("it", "that", "this", "something"):
        return [("spotify", "play_name", m.group(1))]
    m = re.fullmatch(r"(?:turn (?:the )?volume (up|down)|volume (up|down)|(louder)|(quieter|softer))", t)
    if m:
        up = bool(m.group(1) == "up" or m.group(2) == "up" or m.group(3))
        return [("osa", f"set volume output volume ((output volume of (get volume settings)) {'+' if up else '-'} 15)")]
    m = re.fullmatch(r"(?:set (?:the )?)?volume (?:to )?(\d{1,3})(?: percent|%)?", t)
    if m:
        return [("osa", f"set volume output volume {min(100, int(m.group(1)))}")]
    if re.fullmatch(r"(?:mute|unmute)(?: (?:the )?(?:sound|volume|mac))?", t):
        return [("osa", f"set volume output muted {'true' if t.startswith('mute') else 'false'}")]

    # time and date
    if re.fullmatch(r"what(?:'s| is) the time|what time is it|time", t):
        return [("say", time.strftime("It's %-I:%M %p").replace("AM", "a.m.").replace("PM", "p.m."))]
    if re.fullmatch(r"what(?:'s| is) (?:the )?(?:date|day)(?: today)?|what day is it(?: today)?|what's today", t):
        return [("say", time.strftime("It's %A, %-d %B."))]
    return None


def run_osa(script):
    _osa(script)
