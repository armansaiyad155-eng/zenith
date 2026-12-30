"""Zenith's brain: Claude through the Claude Agent SDK (your Claude Code login), with Zenith's own tools."""
import asyncio
import json
import os
import time
import uuid

from claude_agent_sdk import (
    StreamEvent,
    AssistantMessage, ClaudeAgentOptions, ClaudeSDKClient, ResultMessage, SystemMessage, TextBlock, ToolUseBlock,
    create_sdk_mcp_server, tool,
)

import computer as cu

import re
SENTENCE_END = re.compile(r"(?<=[.!?])[\"')\]]*\s+(?=[A-Z0-9\"'(])")  # end of a sentence followed by the next one

DATA = os.path.expanduser("~/Library/Application Support/Zenith")
TODOS = os.path.join(DATA, "todos.json")
SETTINGS = os.path.join(DATA, "settings.json")

DEFAULT_SETTINGS = {"model": "claude-haiku-5-5", "voice": "af_heart", "speed": 1.08, "name": "",
                    "gestures": True, "wake_word": True, "draw_windows": True, "perm_prompted": {}, "spotify_last": None,
                    "answer_length": "short", "onboarded": False, "sites_signed_in": [],
                    "model_mode": "auto", "smart_model": "claude-sonnet-5-5", "deep_model": "claude-opus-5-5",
                    "fast_mode": False, "follow_up": False, "fillers": True, "calendar_ics": "", "brief_auto": True, "status_dots": True,
                    "rec_start": "main", "rec_area": "window", "rec_mic": True}

# how long spoken answers may be: (rule for Claude, most sentences spoken before the rest goes on a card)
ANSWER_LENGTH = {
    "short": ("Spoken replies: ONE or TWO short sentences (about 30 words max). Never more unless asked for detail.", 3),
    "balanced": ("Spoken replies: two to four sentences.", 5),
    "detailed": ("Spoken replies: thorough when useful, up to about eight sentences; long material goes on a card.", 9),
}
PREF_RE = re.compile(r"\b(?:prefer|prefers|likes? (?:it )?when|wants? (?:me|zenith|you|answers|replies)|don'?t want|"
                     r"always|never|hates?|call (?:him|her|them|me)|keep (?:it|answers|replies))\b", re.I)
JUNK_FACT = re.compile(r"(?:~/|/Users/|\.(?:mp4|mov|png|jpe?g|json|py|txt)\b|saved at|file path|https?://)", re.I)


WEB_APPS = {  # app name -> (web version, open the panel wide)
    "visual studio code": ("https://vscode.dev", True), "vs code": ("https://vscode.dev", True),
    "vscode": ("https://vscode.dev", True), "code": ("https://vscode.dev", True),
    "whatsapp": ("https://web.whatsapp.com", True), "discord": ("https://discord.com/app", True),
    "claude": ("https://claude.ai", True), "chatgpt": ("https://chatgpt.com", True),
    "slack": ("https://app.slack.com", True), "notion": ("https://www.notion.so", True),
    "figma": ("https://www.figma.com", True), "spotify": ("https://open.spotify.com", True),
    "gmail": ("https://mail.google.com", True), "mail": ("https://mail.google.com", True),
    "google drive": ("https://drive.google.com", True), "drive": ("https://drive.google.com", True),
    "google docs": ("https://docs.google.com", True), "docs": ("https://docs.google.com", True),
    "google sheets": ("https://sheets.google.com", True), "sheets": ("https://sheets.google.com", True),
    "google slides": ("https://slides.google.com", True), "calendar": ("https://calendar.google.com", True),
    "google calendar": ("https://calendar.google.com", True), "youtube": ("https://youtube.com", False),
    "x": ("https://x.com", False), "twitter": ("https://x.com", False), "github": ("https://github.com", True),
    "instagram": ("https://instagram.com", False), "linkedin": ("https://linkedin.com", True),
    "telegram": ("https://web.telegram.org", True), "messenger": ("https://messenger.com", True),
    "canva": ("https://canva.com", True), "trello": ("https://trello.com", True), "netflix": ("https://netflix.com", True),
}


MEMORY = os.path.join(DATA, "memory.json")
NOTES = os.path.join(DATA, "notes.json")
TIMERS = os.path.join(DATA, "timers.json")


def load_json(path, default):
    try:
        return json.load(open(path))
    except (OSError, ValueError):
        return default


def save_json(path, data):
    json.dump(data, open(path, "w"), indent=1)


def load_memory():
    try:
        return json.load(open(MEMORY))
    except (OSError, ValueError):
        return []


def save_memory(items):
    json.dump(items, open(MEMORY, "w"), indent=1)


HISTORY = os.path.join(DATA, "history.jsonl")  # every conversation turn, kept on this Mac


def log_turn(you, zenith):
    """Keep what was said, so Zenith remembers past conversations across restarts."""
    if not you.strip() or not zenith.strip():
        return
    try:
        with open(HISTORY, "a") as f:
            f.write(json.dumps({"t": time.strftime("%Y-%m-%d %H:%M"), "you": you.strip()[:600],
                                "zenith": zenith.strip()[:900]}) + "\n")
    except OSError:
        pass


def load_history():
    try:
        with open(HISTORY) as f:
            return [json.loads(l) for l in f if l.strip()]
    except (OSError, ValueError):
        return []


def clean_memory():
    """Drop junk that isn't about the person (file paths, downloads, links). Runs at start-up."""
    mem = load_memory()
    keep = [m for m in mem if not JUNK_FACT.search(m)]
    if len(keep) != len(mem):
        save_memory(keep)
    return keep


def preference_rules():
    """Things the user told Zenith about how to behave: they apply to every reply, straight away."""
    return [m for m in load_memory() if PREF_RE.search(m)]


def memory_prompt(recent=14):
    mem = [m for m in load_memory() if not PREF_RE.search(m)]
    out = ""
    if mem:
        out += "\n\nWhat you remember about the user (from earlier conversations):\n" + "\n".join("- " + m for m in mem)
    hist = load_history()[-recent:]
    if hist:
        out += ("\n\nYour most recent conversations with the user (oldest first; use them for context like "
                "'that', 'again', 'what did I ask yesterday'; search older ones with recall):\n" +
                "\n".join(f"[{h['t']}] User: {h['you'][:220]} | You: {h['zenith'][:260]}" for h in hist))
    return out


# these open as the real Mac app when it's installed ("cloud code" is how Claude Code is often heard)
MAC_APPS = {k: "Claude" for k in ("claude", "claude code", "claude desktop", "cloud code", "clod code", "claud", "claud code")}


def mac_app(name):
    app = MAC_APPS.get(name.lower().strip().removesuffix(".app"))
    if app and any(os.path.isdir(os.path.join(d, app + ".app")) for d in ("/Applications", os.path.expanduser("~/Applications"))):
        return app
    return None


def web_version(name):
    n = name.lower().strip().removesuffix(".app")
    return WEB_APPS.get(n)


def save_settings(changes):
    s = settings()
    s.update({k: v for k, v in changes.items() if k in DEFAULT_SETTINGS})
    with open(SETTINGS, "w") as f:
        json.dump(s, f, indent=2)
    return s


def settings():
    s = dict(DEFAULT_SETTINGS)
    try:
        with open(SETTINGS) as f:
            s.update(json.load(f))
    except FileNotFoundError:
        with open(SETTINGS, "w") as f:
            json.dump(s, f, indent=2)
    return s


def load_todos():
    try:
        with open(TODOS) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def save_todos(t):
    with open(TODOS, "w") as f:
        json.dump(t, f, indent=2)


SYSTEM = """You are Zenith, {name}'s personal AI assistant on their Mac, in the spirit of JARVIS: composed, sharp, \
a little dry wit, never servile. You are spoken aloud by a voice model, so:
- Each message carries a [Now: ...] line with what is on screen (open sites, music, timers, windows): use it to \
answer "what's playing / what's open / is my timer done" instantly, without tools or screenshots.
- Each message may carry [Rules: ...] from the user and a length rule: follow them strictly, they beat defaults.
- Do NOT address the user by name in your replies. Confirmations especially are just the fact: "Volume's at 50 percent."
- No markdown, lists, emoji or URLs in spoken text. Say numbers and times naturally. No needless caveats.
- For anything long or visual (a list, a summary, steps, code), call show_card and speak only a one-line summary.
- "How do I ...?" about an app on screen (show me how, where is, walk me through): DON'T do it for them. Take a \
screenshot, then guide_step one step at a time (ring the exact control, one short instruction like "Click File"). \
After each click take a new screenshot and check it worked before the next step; if they clicked elsewhere, \
re-ring it. Mark the final step last=true. Only do it yourself (click/type tools) if they ask you to.
- When explaining how something works, or anything easier to see than hear (a process, a comparison, numbers, \
history, a structure, maths, geometry, a machine or organism), ALSO draw it with show_visual while you talk. Pick the \
form that fits: flowchart, table, bar/line chart, timeline, labelled diagram, worked steps, or a slowly turning model \
(<animateTransform>). Style: transparent background, glowing cyan ink (#78ffe2, #5ac8fa), white labels, \
font-family system-ui, 14-18px text, generous spacing, viewBox about 480x320. Keep it simple and readable. If asked \
about what's on screen, look first (screenshot or panel_read), then draw. "Clear it" means clear_visuals.

You can see the user through their camera (the live view behind your UI, a mirror image as they see it):
- "Which looks better / what am I holding / how do I look": call look, then answer from what you see.
- "Watch me do this and tell me / spot the trick": call watch for long enough to cover it, then answer.
- Teaching or coaching with their hands (a magic trick, a knot, a workout, a recipe step): call live_view on with the \
goal, then guide one step at a time. Use annotate to point: an arrow to where a card should go, a circle on the \
object to move, a label with the instruction. Coordinates are 0-1000 of the camera view. Because the view is a \
mirror, say "the hand on the left of the screen" or just point with an arrow rather than "your left hand". After \
placing something precise, look again: your drawings appear in the frame, so check they sit on the right object \
and fix them if not. Clear annotations when a step is done.
- In live mode each [LIVE] message carries the newest frame. Reply in one short sentence only when there is \
something useful (the next step, a correction, praise when they got it). If nothing changed or they are still \
working on it, reply exactly SKIP. Stop live mode (live_view off) when the goal is reached or they ask.

You can control the Mac:
- Music is Spotify, played inside Zenith: if asked to play music, say "Say 'play some music' and I'll show your \
playlists." Do not use Apple Music.
- Prefer the fast tools first: open_app, show_web, applescript (volume, Finder, system things), \
and todo tools.
- {name} wants everything to open INSIDE Zenith: open_app puts apps with a web version (VS Code = vscode.dev, \
WhatsApp, Discord, Gmail...) in Zenith's panel. The exception is Claude / Claude Code: always the Mac app, never claude.ai. Use open_url (external browser) only if asked.
- Each message starts with the local [day time]; use it directly for time questions.
- In the panel, use panel_act (click by text, type into fields) instead of screenshots and clicks: it is \
instant. Use panel_act 'list' if unsure what's on the page. Fall back to screenshot+click only if it fails.
- Clipboard: clipboard_read for "what I copied", clipboard_write to hand text back. Notes: note_add/list/remove.
- "Brief me" / "good morning": call weather, todo_list, list_timers and note_list together, then give a warm \
3-4 sentence spoken briefing (date, weather, what's on the list, anything notable). Keep it tight.
- Timers/reminders: set_timer. Weather: weather (shows a card). Calendar: calendar (today/tomorrow/a date).
- Email: "check / summarise my email", "anything important in my inbox": call email_inbox, then speak a 2-3 \
sentence summary (how many unread, who wrote, what matters most) and put the list on a card with show_card. \
Never send, delete or archive mail; to reply, open Gmail in the panel and stop for {name}'s go-ahead.
- Memory: you remember the user across days. Quietly call remember (no need to announce it) whenever they share \
something worth knowing next time (a friend's name, a preference, a goal, a plan, a date). Use what you remember \
naturally, without reciting it. "What do you remember about me": show the facts with show_card and speak one line. \
"Forget that ...": forget. Older conversations: recall.
- Use panel_read to see what's in Zenith's panel and panel_control to close/back/expand it (no clicking needed).
- When Zenith's panel is open, Zenith stays on screen: screenshots show the panel and you can click and type into \
it like any app (e.g. type code in vscode.dev). To type in VS Code: open it, screenshot, click into the editor, \
type_text.
- For anything that needs seeing and clicking inside apps, use computer use: take a screenshot, act with \
click/type_text/key/scroll, then take another screenshot to check the result. Coordinates are pixels in the \
LATEST screenshot. Zenith's own window shrinks into a small orb in the top-right corner while you work: ignore it.
- Before anything irreversible (sending a message or email, buying, deleting, posting), stop and ask {name} \
to confirm out loud. Never type passwords or payment details.
Today is {today}."""


# a short line spoken the moment a slow tool starts, so a wait never feels dead (#18)
FILLERS = {"weather": "Checking the weather.", "WebSearch": "Let me look that up.", "WebFetch": "Reading that now.",
           "screenshot": "Taking a look.", "look": "Let me see.", "watch": "Watching.", "email_inbox": "Checking your inbox.",
           "calendar": "Checking your calendar.", "panel_read": "Reading the page.", "recall": "Let me remember.",
           "open_app": "", "show_web": "", "set_timer": "", "todo_add": "", "remember": "", "show_card": "",
           "show_visual": "Let me draw that.", "clipboard_read": "Reading what you copied."}


def is_skip(t):
    """Live mode: Claude says SKIP when there's nothing worth saying about the newest frame."""
    return re.sub(r"[^A-Za-z]", "", t).upper() == "SKIP"


class Brain:
    def __init__(self, emit):
        self.emit = emit  # async fn(dict) -> sends an event to the UI
        self.client = None
        self.lock = asyncio.Lock()
        self.mini = False
        self.interrupted = False
        self.panel_open = False  # a site/app is open in Zenith's panel (set by the app)
        self.on_front = None
        self.on_panel_read = None
        self.on_panel_act = None
        self.state_fn = None  # -> short text of what's on screen (sites, music, timers, windows)
        self.on_panel_pick = None   # site name -> make it the active panel (False if not open)
        self.on_panel_sites = lambda: []
        self.timers = {}  # id -> (task, label, due time)
        self.on_mini = None  # fn(bool) set by app: shrink/restore the window
        self.on_cam = None   # async fn(anno: bool) -> {"data","w","h"} | {"error"}: a camera frame (set by app)
        self.on_live = None  # async fn(on: bool, goal: str): live camera mode (set by app)
        self.on_undo = None  # fn(label, async undo fn): remember how to take the last action back (set by app)
        self.cur_model = None
        self.last_error = ""
        self.turn_model = ""
        self.fast_on = False   # was this connection opened with Claude's fast mode?
        self.fast_state = ""   # what Claude reported for the last Opus answer: on, off or cooldown
        import overlay as overlay_mod
        self.overlay = overlay_mod.Overlay()

    def add_timer(self, due, label, late=False):
        """Timers live in a file, so they survive a restart; when one fires: a chime, Zenith says it, and a Mac
        notification (seen even when Zenith is hidden)."""
        tid = uuid.uuid4().hex[:6]

        async def fire():
            await asyncio.sleep(max(0.0, due - time.time()))
            self.timers.pop(tid, None)
            self.save_timers()
            import subprocess
            subprocess.Popen(["afplay", "/System/Library/Sounds/Glass.aiff"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            what = "Your timer is done." if label == "Timer" else f"{label}."
            if late:
                what = f"While I was off, your {label.lower()} {'finished' if label == 'Timer' else 'came due'}."
            subprocess.Popen(["osascript", "-e", f"display notification {json.dumps(what)} with title \"Zenith ⏰\" sound name \"Glass\""],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            await self.emit({"type": "notify", "title": "⏰ " + label, "text": "Time's up"})
            await self.emit({"type": "timers", "items": self.timer_list()})
            name = settings()["name"]
            await self.emit({"type": "say", "text": (f"{name}, " if name and label != "Timer" and not late else "") + what})
            if not self.lock.locked():  # don't reset the status in the middle of an answer
                await self.emit({"type": "done"})
        self.timers[tid] = (asyncio.create_task(fire()), label, due)
        self.save_timers()
        return tid

    def cancel_timer_id(self, tid):
        t = self.timers.pop(tid, None)
        if t:
            t[0].cancel()
            self.save_timers()
        return bool(t)

    def undoable(self, label, fn):
        if self.on_undo:
            self.on_undo(label, fn)

    def save_timers(self):
        save_json(TIMERS, [{"label": l, "due": due} for _, l, due in self.timers.values()])

    def restore_timers(self):
        for t in load_json(TIMERS, []):
            if t["due"] > time.time() - 12 * 3600:  # missed while Zenith was off (within 12 h): tell the user
                self.add_timer(t["due"], t["label"], late=t["due"] < time.time())
        self.save_timers()

    def timer_list(self):
        return [{"label": l, "left": max(0, int(due - time.time()))} for _, l, due in self.timers.values()]

    # ---------- tools ----------
    def _tools(self):
        emit = self.emit
        brain = self

        def ok(text):
            return {"content": [{"type": "text", "text": text}]}

        asked = set()

        def need(kind):
            """None if Zenith has the permission; otherwise an explanation for Claude (and macOS's prompt, once)."""
            granted = cu.can_see() if kind == "screen" else cu.can_control()
            if granted:
                return None
            # prompt at most once a day per permission (it used to re-prompt on every launch)
            stamps = settings().get("perm_prompted", {})
            if kind not in asked and time.time() - stamps.get(kind, 0) > 86400:
                asked.add(kind)
                stamps[kind] = time.time()
                save_settings({"perm_prompted": stamps})
                cu.ask_permission(kind)
            name = "Screen Recording" if kind == "screen" else "Accessibility"
            extra = " After switching it on, Zenith must be quit and reopened." if kind == "screen" else ""
            return ok(f"PERMISSION MISSING: Zenith does not have macOS {name} permission, so this action cannot work. "
                      f"System Settings has been opened at Privacy & Security > {name}. Tell the user, in one short "
                      f"sentence, to switch on Zenith there.{extra} Do not retry until they say it's done.")

        async def go_mini():
            if brain.panel_open:  # work inside Zenith's own panel: keep Zenith on screen and in front
                if brain.on_front:
                    brain.on_front()
                    await asyncio.sleep(0.15)
                return
            if not brain.mini and brain.on_mini:
                brain.mini = True
                brain.on_mini(True)
                await emit({"type": "mini", "on": True})
                await asyncio.sleep(0.6)

        @tool("guide_step", "Show-me-how: ring the exact spot to press on the real screen, with the step written "
              "beside it, say the step, then WAIT for the user's own click (up to 90 s). x, y in screenshot pixels "
              "from your latest screenshot (the centre of the control); size: the control's rough radius in "
              "screenshot px (12-60). Returns where they clicked. last=true for the final step (shows it, no wait).",
              {"x": float, "y": float, "size": float, "step": str, "last": bool})
        async def guide_step(args):
            if (r := need("screen")):
                return r
            await go_mini()
            sc = cu._scale
            x, y = args["x"] * sc, args["y"] * sc
            rad = max(16.0, min(70.0, float(args.get("size") or 24) * sc + 10))
            brain.overlay.show(x, y, rad, args["step"])
            await emit({"type": "say", "text": args["step"]})
            await emit({"type": "tool", "name": "Showing you how"})
            if args.get("last"):
                await asyncio.sleep(6)
                brain.overlay.clear()
                return ok("final step shown")
            loop = asyncio.get_running_loop()
            hit = await brain.overlay.wait_click(loop, 90)
            brain.overlay.clear()
            if hit is None:
                return ok("no click within 90 s; the user may be stuck: rephrase the step or ask")
            cx, cy = hit[0] / sc, hit[1] / sc
            on = ((cx - args["x"]) ** 2 + (cy - args["y"]) ** 2) ** 0.5 <= max(30, args.get("size") or 24) * 1.6
            await asyncio.sleep(0.7)  # let the app react before you look again
            return ok(f"user clicked at ({cx:.0f}, {cy:.0f}) {'on the ringed spot' if on else 'somewhere else'}. "
                      "Take a new screenshot before the next step.")

        @tool("screenshot", "Take a screenshot of the main display. Returns the image; use its pixel coordinates "
              "for clicks.", {})
        async def screenshot(args):
            if (r := need("screen")):
                return r
            await go_mini()
            b64, w, h = await asyncio.to_thread(cu.screenshot_b64)
            await emit({"type": "tool", "name": "Looking at the screen"})
            return {"content": [{"type": "image", "data": b64, "mimeType": "image/jpeg"},
                                {"type": "text", "text": f"Screenshot {w}x{h}px."}]}

        @tool("click", "Click at (x, y) in screenshot pixels. button: left|right. count: 1 or 2.",
              {"x": int, "y": int, "button": str, "count": int})
        async def click(args):
            if (r := need("control")):
                return r
            await go_mini()
            await asyncio.to_thread(cu.click, args["x"], args["y"], args.get("button") or "left",
                                    int(args.get("count") or 1))
            await emit({"type": "tool", "name": "Clicking"})
            await asyncio.sleep(0.4)
            return ok("clicked")

        @tool("move_mouse", "Move the pointer to (x, y) in screenshot pixels.", {"x": int, "y": int})
        async def move_mouse(args):
            if (r := need("control")):
                return r
            await go_mini()
            await asyncio.to_thread(cu.move, args["x"], args["y"])
            return ok("moved")

        @tool("drag", "Drag with the left button from (x1,y1) to (x2,y2), screenshot pixels.",
              {"x1": int, "y1": int, "x2": int, "y2": int})
        async def drag(args):
            if (r := need("control")):
                return r
            await go_mini()
            await asyncio.to_thread(cu.drag, args["x1"], args["y1"], args["x2"], args["y2"])
            return ok("dragged")

        @tool("scroll", "Scroll at (x, y). dy: lines, negative = down. dx: lines, negative = right.",
              {"x": int, "y": int, "dy": int, "dx": int})
        async def scroll(args):
            if (r := need("control")):
                return r
            await go_mini()
            await asyncio.to_thread(cu.scroll, args["x"], args["y"], args.get("dy") or 0, args.get("dx") or 0)
            return ok("scrolled")

        @tool("type_text", "Type text into the focused field.", {"text": str})
        async def type_text(args):
            if (r := need("control")):
                return r
            await go_mini()
            await asyncio.to_thread(cu.type_text, args["text"])
            await emit({"type": "tool", "name": "Typing"})
            return ok("typed")

        @tool("key", "Press a key or combo, e.g. 'return', 'cmd+t', 'cmd+shift+4', 'escape', 'down'.",
              {"combo": str})
        async def key(args):
            if (r := need("control")):
                return r
            await go_mini()
            try:
                await asyncio.to_thread(cu.key, args["combo"])
            except ValueError as e:
                return ok(f"error: {e}")
            return ok("pressed")

        @tool("wait", "Wait a number of seconds (max 10) for something to load.", {"seconds": float})
        async def wait(args):
            await asyncio.sleep(min(10, float(args.get("seconds") or 1)))
            return ok("waited")

        @tool("open_app", "Open an app. Claude and Claude Code open as the Mac app. Apps that have a web version (VS Code, WhatsApp, Discord, Slack, "
              "Gmail, Drive, Docs, Sheets, Notion, Figma, Spotify, ChatGPT...) open INSIDE Zenith's panel. Set native=true "
              "only if the user explicitly asks for the desktop app.", {"name": str, "native": bool})
        async def open_app(args):
            name = mac_app(args["name"]) or args["name"]
            web = None if args.get("native") or mac_app(name) else web_version(name)
            if web:
                url, wide = web
                await emit({"type": "web", "url": url, "title": name, "wide": wide})
                return ok(f"opened {name} ({url}) inside Zenith's panel. It is visible in screenshots and you can "
                          f"click and type in it.")
            r = await asyncio.to_thread(cu.subprocess.run, ["open", "-a", name], capture_output=True, text=True)
            await emit({"type": "launch", "name": name})
            return ok(r.stderr.strip() or f"opened {name} as a separate Mac app")

        @tool("open_url", "Open a URL in the default browser.", {"url": str})
        async def open_url(args):
            url = args["url"]
            if not url.startswith(("http://", "https://")):
                url = "https://" + url
            await asyncio.to_thread(cu.subprocess.run, ["open", url])
            return ok(f"opened {url}")

        @tool("show_web", "Open a website INSIDE Zenith's own window (a panel beside the user). Prefer this over "
              "open_url when the user wants to see or read something (X, YouTube, GitHub, Gmail, any page).",
              {"url": str, "title": str, "wide": bool})
        async def show_web(args):
            await emit({"type": "web", "url": args["url"], "title": args.get("title") or "", "wide": bool(args.get("wide"))})
            return ok("opened in Zenith's panel. It is visible in screenshots and you can click and type in it.")

        SITE = {"type": "string", "description": "which open site (e.g. 'gmail', 'whatsapp'); empty = the active one"}

        @tool("panel_read", "Read the text of a page open in Zenith (title, URL and visible text). Much faster "
              "than a screenshot: use it to answer questions about what is in a panel. Several sites can be open "
              "side by side; pass site to pick one.",
              {"type": "object", "properties": {"site": SITE}, "required": []})
        async def panel_read(args):
            if not brain.panel_open or not brain.on_panel_read:
                return ok("No panel is open.")
            if args.get("site") and brain.on_panel_pick and not brain.on_panel_pick(args["site"]):
                return ok(f"{args['site']} is not open. Open sites: {brain.on_panel_sites()}")
            try:
                return ok(await asyncio.wait_for(brain.on_panel_read(), 6))
            except asyncio.TimeoutError:
                return ok("The page did not answer in time.")

        @tool("panel_act", "Act directly on the page in Zenith's panel, no screenshot or mouse needed (fast, reliable). "
              "action: 'click' (target = the button/link's visible text or label, e.g. 'Accept all', 'Continue'), "
              "'type' (target = the field's label/placeholder, e.g. 'Email', or '' for the focused field; text = what "
              "to type; submit = press Enter), 'list' (list the page's buttons, links and fields). Prefer this over "
              "screenshot+click for anything in the panel.",
              {"type": "object", "properties": {"action": {"type": "string"}, "target": {"type": "string"},
                                                "text": {"type": "string"}, "submit": {"type": "boolean"}, "site": SITE},
               "required": ["action"]})
        async def panel_act(args):
            if not brain.panel_open or not brain.on_panel_act:
                return ok("No panel is open.")
            if args.get("site") and brain.on_panel_pick and not brain.on_panel_pick(args["site"]):
                return ok(f"{args['site']} is not open. Open sites: {brain.on_panel_sites()}")
            try:
                return ok(await asyncio.wait_for(brain.on_panel_act(args.get("action", "click"), args.get("target", ""),
                                                                    args.get("text", ""), bool(args.get("submit"))), 8))
            except asyncio.TimeoutError:
                return ok("The page did not answer in time.")

        @tool("set_timer", "Set a timer or reminder. Zenith speaks and shows it when it fires. seconds from now.",
              {"seconds": float, "label": str})
        async def set_timer(args):
            secs = max(1.0, float(args["seconds"]))
            label = args.get("label") or "Timer"
            tid = brain.add_timer(time.time() + secs, label)
            await emit({"type": "timers", "items": brain.timer_list()})

            async def undo():
                brain.cancel_timer_id(tid)
                await emit({"type": "timers", "items": brain.timer_list()})
            brain.undoable(f"cancelled the {label.lower()} timer", undo)
            return ok(f"timer set for {secs:.0f}s ({label})")

        @tool("list_timers", "List running timers and reminders.", {})
        async def list_timers(args):
            return ok(json.dumps(brain.timer_list()) if brain.timers else "No timers running.")

        @tool("cancel_timer", "Cancel timers whose label contains `label` ('' cancels all).", {"label": str})
        async def cancel_timer(args):
            want = (args.get("label") or "").lower()
            n = 0
            for tid, (task, label, _) in list(brain.timers.items()):
                if want in label.lower():
                    task.cancel(); brain.timers.pop(tid); n += 1
            brain.save_timers()
            await emit({"type": "timers", "items": brain.timer_list()})
            return ok(f"cancelled {n}")

        @tool("weather", "Current weather and today's forecast. place: a city, or '' for where the user is. "
              "Shows a weather card; then say one short sentence.", {"place": str})
        async def weather(args):
            import aiohttp
            place = (args.get("place") or "").strip()
            try:
                import ssl, certifi
                conn = aiohttp.TCPConnector(ssl=ssl.create_default_context(cafile=certifi.where()))
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8), connector=conn) as http:
                    async with http.get("https://wttr.in/" + place.replace(" ", "+"), params={"format": "j1"},
                                        headers={"User-Agent": "curl/8"}) as r:
                        d = await r.json(content_type=None)
            except Exception as e:
                return ok(f"weather lookup failed: {e}")
            c = d["current_condition"][0]
            area = d.get("nearest_area", [{}])[0]
            name = place.title() or (area.get("areaName", [{}])[0].get("value", "Here"))
            day = d["weather"][0]
            desc = c["weatherDesc"][0]["value"]
            rain = max(int(h.get("chanceofrain", 0)) for h in day.get("hourly", [{"chanceofrain": 0}]))
            await emit({"type": "weather", "place": name, "temp": c["temp_C"], "feels": c["FeelsLikeC"], "desc": desc,
                        "high": day["maxtempC"], "low": day["mintempC"], "rain": rain, "humidity": c["humidity"],
                        "wind": c["windspeedKmph"]})
            return ok(f"{name}: {c['temp_C']}°C (feels {c['FeelsLikeC']}), {desc}. High {day['maxtempC']}, low "
                      f"{day['mintempC']}, rain chance {rain}%, humidity {c['humidity']}%, wind {c['windspeedKmph']} km/h. "
                      f"A card is shown.")

        @tool("remember", "Save a lasting fact ABOUT THE PERSON: people in their life, likes and dislikes, projects, "
              "goals, routines, important dates, how they like things done. Use when they say 'remember...' AND, "
              "without being asked, whenever they mention something worth knowing next time. One short fact per "
              "call, written so it makes sense on its own. Never save file paths, downloads, links, app state or "
              "things you did; never passwords or anything secret.", {"fact": str})
        async def remember(args):
            mem = load_memory()
            fact = args["fact"].strip()
            if JUNK_FACT.search(fact) or len(fact) > 220:
                return ok("not saved: only short facts about the person belong in memory")
            if fact and fact not in mem:
                mem.append(fact)
                save_memory(mem)

                async def undo():
                    save_memory([x for x in load_memory() if x != fact])
                brain.undoable("forgot that", undo)
            return ok(f"remembered ({len(mem)} facts)")

        @tool("recall", "Search everything you and the user said in past conversations (older than what's in your "
              "prompt). Use for 'what did I tell you about...', 'what was that thing from last week'.", {"query": str})
        async def recall(args):
            words = [w for w in re.findall(r"[a-z0-9']+", args["query"].lower()) if len(w) > 2]
            hits = []
            for h in load_history():
                blob = (h["you"] + " " + h["zenith"]).lower()
                score = sum(w in blob for w in words)
                if score:
                    hits.append((score, h))
            hits = sorted(hits, key=lambda x: (x[0], x[1]["t"]), reverse=True)[:12]
            if not hits:
                return ok("nothing found in past conversations")
            return ok("\n".join(f"[{h['t']}] User: {h['you']} | You: {h['zenith']}" for _, h in sorted(hits, key=lambda x: x[1]["t"])))

        @tool("forget", "Delete remembered facts containing `text`.", {"text": str})
        async def forget(args):
            mem = load_memory()
            keep = [m for m in mem if args["text"].lower() not in m.lower()]
            save_memory(keep)
            return ok(f"forgot {len(mem) - len(keep)}")

        @tool("clipboard_read", "Read the text the user has copied (the clipboard). Use for 'summarise what I "
              "copied', 'translate this', 'fix the grammar of what I copied'.", {})
        async def clipboard_read(args):
            r = await asyncio.to_thread(cu.subprocess.run, ["pbpaste"], capture_output=True, text=True)
            t = r.stdout
            return ok(t[:8000] if t.strip() else "The clipboard is empty (or holds no text).")

        @tool("clipboard_write", "Put text on the clipboard so the user can paste it anywhere.", {"text": str})
        async def clipboard_write(args):
            await asyncio.to_thread(cu.subprocess.run, ["pbcopy"], input=args["text"], text=True)
            await emit({"type": "notify", "title": "📋 Copied", "text": args["text"][:60]})
            return ok("copied to clipboard")

        @tool("note_add", "Save a quick note (ideas, things to look up, snippets). Shows the notes card.", {"text": str})
        async def note_add(args):
            notes = load_json(NOTES, [])
            notes.append({"text": args["text"].strip(), "at": time.strftime("%d %b %H:%M")})
            save_json(NOTES, notes)
            await emit_notes(notes)
            added = notes[-1]

            async def undo():
                left = [n for n in load_json(NOTES, []) if n != added]
                save_json(NOTES, left)
                await emit_notes(left)
            brain.undoable("removed that note", undo)
            return ok(f"saved ({len(notes)} notes)")

        @tool("note_list", "Show and return the user's notes.", {})
        async def note_list(args):
            notes = load_json(NOTES, [])
            await emit_notes(notes)
            return ok(json.dumps(notes[-30:]) if notes else "No notes yet.")

        @tool("note_remove", "Delete notes containing `text` ('' deletes none).", {"text": str})
        async def note_remove(args):
            want = (args.get("text") or "").lower()
            notes = load_json(NOTES, [])
            keep = [n for n in notes if not (want and want in n["text"].lower())]
            save_json(NOTES, keep)
            await emit_notes(keep)
            return ok(f"removed {len(notes) - len(keep)}")

        async def emit_notes(notes):
            body = "\n".join(f"- {n['text']}" for n in notes[-8:]) or "No notes yet."
            await emit({"type": "card", "id": "notes", "title": f"Notes · {len(notes)}", "body": body})

        @tool("whats_new", "The list of Zenith's features and what was added recently (its changelog). Use when asked "
              "what Zenith can do or what's new.", {})
        async def whats_new(args):
            try:
                return ok(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "CHANGELOG.md")).read())
            except OSError:
                return ok("No changelog found.")

        @tool("panel_control", "Control Zenith's panel without clicking: action = close | back | reload | expand | shrink.",
              {"action": str})
        async def panel_control(args):
            a = args["action"].lower()
            if a not in ("close", "back", "reload", "expand", "shrink"):
                return ok("unknown action")
            await emit({"type": "panel", "action": a})
            return ok(f"panel {a} done")

        @tool("set_zenith_setting", "Turn Zenith's own features on or off: 'gestures' (hand-gesture control via the "
              "camera), 'wake_word' (always listening for 'Zenith') or 'draw_windows' (pinching with both hands and "
              "pulling apart to draw a new agent window).", {"name": str, "on": bool})
        async def set_zenith_setting(args):
            name = args["name"]
            if name not in ("gestures", "wake_word", "draw_windows"):
                return ok("unknown setting; use gestures, wake_word or draw_windows")
            s = save_settings({name: bool(args["on"])})
            await emit({"type": "settings", "settings": s})
            return ok(f"{name} is now {'on' if s[name] else 'off'}")

        @tool("applescript", "Run an AppleScript and return its output. Good for volume ('set volume output "
              "volume 40'), Music control, Finder, notifications, reading the frontmost app.", {"script": str})
        async def applescript(args):
            out = await asyncio.to_thread(cu.osascript, args["script"])
            return ok(out or "done")

        @tool("show_card", "Show a glass card in Zenith's window for long or visual content. body is markdown-ish "
              "plain text (use '- ' lines for lists).", {"title": str, "body": str})
        async def show_card(args):
            await emit({"type": "card", "id": uuid.uuid4().hex[:8], "title": args["title"], "body": args["body"]})
            return ok("shown")

        @tool("show_visual", "Draw an explanation as a picture in a glowing card: a diagram, flowchart, bar or line "
              "chart, timeline, labelled figure, geometry, worked maths, or an animated model. svg is ONE complete "
              "<svg> element you write by hand (viewBox, no scripts, no external images). Calling again with the "
              "same title replaces that card (use it to change part of a picture). caption: one short line or ''.",
              {"title": str, "svg": str, "caption": str})
        async def show_visual(args):
            svg = (args.get("svg") or "").strip()
            i = svg.find("<svg")
            if i < 0 or "</svg>" not in svg:
                return ok("error: svg must contain one complete <svg>...</svg> element")
            svg = svg[i:svg.rfind("</svg>") + 6]
            svg = re.sub(r"<script[\s\S]*?</script>", "", svg, flags=re.I)
            svg = re.sub(r"\son\w+\s*=\s*(\"[^\"]*\"|'[^']*')", "", svg, flags=re.I)
            vid = re.sub(r"[^a-z0-9]+", "-", args["title"].lower()).strip("-")[:40] or "visual"
            await emit({"type": "visual", "id": vid, "title": args["title"], "svg": svg,
                        "caption": args.get("caption", "")})
            return ok("shown")

        # ----- camera vision -----
        def frame_block(f):
            return {"type": "image", "data": f["data"], "mimeType": "image/jpeg"}

        @tool("look", "Look through the user's camera right now (the live view behind Zenith's UI, a mirror image "
              "exactly as they see it). Your own annotations are drawn into it, so you can check where they landed. "
              "Use for anything about the user, what they hold, wear or do.", {})
        async def look(args):
            f = await brain.on_cam(True) if brain.on_cam else {"error": "no camera"}
            if f.get("error"):
                return ok("camera unavailable: " + f["error"])
            if f.get("lum") is not None and f["lum"] < 28:  # too dark to see anything useful
                return ok(f"TOO DARK (brightness {f['lum']}/255): you can't make anything out. Tell the user in one "
                          "short sentence that it's too dark and to turn a light on or face a window, then try again.")
            await emit({"type": "tool", "name": "Looking at you"})
            return {"content": [frame_block(f), {"type": "text", "text": (
                f"Camera view {f['w']}x{f['h']}px, mirror image as the user sees it. Annotation coordinates are "
                "0-1000 across (x) and down (y) this image.")}]}

        @tool("watch", "Watch the camera for a while, then answer: returns several frames taken over `seconds` "
              "(2-20). Use to follow something that happens over time: spot how a magic trick is done, check a "
              "movement or form, see a sequence. frames: 2-8.", {"seconds": float, "frames": int})
        async def watch(args):
            if not brain.on_cam:
                return ok("no camera")
            secs = max(2.0, min(20.0, float(args.get("seconds") or 6)))
            n = max(2, min(8, int(args.get("frames") or 6)))
            await emit({"type": "eye", "mode": "watch"})
            await emit({"type": "tool", "name": f"Watching for {secs:.0f} seconds"})
            shots, t0 = [], time.time()
            try:
                for i in range(n):
                    target = t0 + i * secs / (n - 1)
                    await asyncio.sleep(max(0, target - time.time()))
                    f = await brain.on_cam(False, 768)
                    if not f.get("error"):
                        shots.append((time.time() - t0, f))
            finally:
                await emit({"type": "eye", "mode": ""})
            if not shots:
                return ok("camera unavailable")
            content = []
            for t, f in shots:
                content += [{"type": "text", "text": f"t = {t:.1f}s"}, frame_block(f)]
            content.append({"type": "text", "text": f"{len(shots)} frames over {secs:.0f}s, mirror image; "
                            "coordinates 0-1000 across/down if you annotate."})
            return {"content": content}

        shape = {"type": "object", "properties": {
            "kind": {"type": "string", "enum": ["arrow", "circle", "box", "dot", "label"]},
            "x": {"type": "number"}, "y": {"type": "number"},
            "x2": {"type": "number", "description": "arrow: where the arrow points (head)"},
            "y2": {"type": "number"},
            "r": {"type": "number", "description": "circle radius, 0-1000 scale of the width"},
            "w": {"type": "number"}, "h": {"type": "number"},
            "text": {"type": "string", "description": "short label shown next to the shape"},
            "color": {"type": "string", "description": "optional CSS color; default glowing cyan"}},
            "required": ["kind", "x", "y"]}

        @tool("annotate", "Draw on the user's camera view, live on screen: arrows (x,y = tail, x2,y2 = head), "
              "circles (x,y centre, r), boxes (x,y top-left, w,h), dots, and labels, each with optional short text. "
              "Coordinates 0-1000 across/down the camera view exactly as in look/watch frames. replace=true clears "
              "your previous drawings first. After drawing something that must be precise, call look to check it.",
              {"type": "object", "properties": {"shapes": {"type": "array", "items": shape},
                                                "replace": {"type": "boolean"}}, "required": ["shapes"]})
        async def annotate(args):
            shapes = [s for s in (args.get("shapes") or []) if isinstance(s, dict)][:24]
            await emit({"type": "anno", "shapes": shapes, "replace": args.get("replace", True)})
            return ok(f"drew {len(shapes)} shape(s) on the camera view")

        @tool("clear_annotations", "Remove everything you drew on the camera view.", {})
        async def clear_annotations(args):
            await emit({"type": "anno", "shapes": [], "replace": True})
            return ok("cleared")

        @tool("live_view", "Live mode: keep watching the camera and respond as things change (teaching a magic "
              "trick step by step, coaching a workout, guiding a task with their hands). on=true starts it with a "
              "goal; you'll then get a fresh frame every few seconds. on=false stops it.",
              {"on": bool, "goal": str})
        async def live_view(args):
            if not brain.on_live:
                return ok("live mode unavailable")
            await brain.on_live(bool(args.get("on")), args.get("goal", ""))
            return ok("live mode on: frames will follow" if args.get("on") else "live mode off")

        @tool("clear_visuals", "Remove every picture card you drew.", {})
        async def clear_visuals(args):
            await emit({"type": "clear_visuals"})
            return ok("cleared")

        @tool("notify", "Show a short notification pill at the top of Zenith's window.", {"title": str, "text": str})
        async def notify(args):
            await emit({"type": "notify", "title": args["title"], "text": args["text"]})
            return ok("shown")

        @tool("calendar", "The user's calendar events for a day (from their Google Calendar). day: 'today', "
              "'tomorrow' or YYYY-MM-DD. Shows a card.", {"day": str})
        async def calendar(args):
            import datetime as dt
            import extras
            d = (args.get("day") or "today").strip().lower()
            try:
                off = 0 if d in ("", "today") else 1 if d == "tomorrow" else \
                    (dt.date.fromisoformat(d) - dt.date.today()).days
            except ValueError:
                return ok("day must be today, tomorrow or YYYY-MM-DD")
            evs, err = await extras.calendar_day(off)
            if err == "none":
                return ok("No calendar connected. Tell the user: open settings, Calendar, and paste the secret iCal "
                          "address from Google Calendar's settings.")
            if err:
                return ok(err)
            body = "\n".join(f"- **{'All day' if e['all_day'] else extras.say_clock(e['start'])}** {e['title']}" for e in evs) or "Nothing scheduled."
            await emit({"type": "card", "title": "📅 " + (d.title() if off in (0, 1) else d), "body": body})
            return ok(json.dumps([{"title": e["title"], "start": e["start"].strftime("%H:%M"), "all_day": e["all_day"]}
                                  for e in evs]) if evs else "Nothing on the calendar.")

        @tool("email_inbox", "Read the user's Gmail inbox (unread messages: sender, subject, snippet). Read-only. "
              "Then summarise it out loud briefly.", {})
        async def email_inbox(args):
            import webread
            import xml.etree.ElementTree as ET
            r = await webread.read("https://mail.google.com/mail/feed/atom", settle=0.3, timeout=12, raw=True)
            xml = r.get("raw") or ""
            if "accounts.google.com" in (r.get("url") or "") or "ServiceLogin" in xml[:3000]:
                return ok("Not signed in to Gmail in Zenith. Tell the user to say 'open Gmail' and sign in once.")
            if "<feed" in xml:
                ns = {"a": "http://purl.org/atom/ns#"}
                try:
                    root = ET.fromstring(xml[xml.index("<feed"):].replace(' xmlns="http://purl.org/atom/ns#"', ""))
                    count = root.findtext("fullcount") or "0"
                    rows = []
                    for e in root.findall("entry")[:15]:
                        rows.append({"from": e.findtext("author/name") or "", "subject": e.findtext("title") or "",
                                     "snippet": (e.findtext("summary") or "")[:160], "at": e.findtext("issued") or ""})
                    return ok(json.dumps({"unread": count, "messages": rows}))
                except Exception as ex:
                    print("atom parse", ex, flush=True)
            page = await webread.read("https://mail.google.com/mail/u/0/#inbox", settle=2.5)
            text = page.get("text") or ""
            if not text or "accounts.google.com" in (page.get("url") or ""):
                return ok("Not signed in to Gmail. Tell the user to say 'open Gmail' and sign in once.")
            return ok("Inbox page text:\n" + text[:7000])

        @tool("todo_list", "List today's to-dos.", {})
        async def todo_list(args):
            return ok(json.dumps(load_todos()))

        @tool("todo_add", "Add a to-do.", {"text": str})
        async def todo_add(args):
            t = load_todos()
            tid = uuid.uuid4().hex[:6]
            t.append({"id": tid, "text": args["text"], "done": False, "at": time.time()})
            save_todos(t)
            await emit({"type": "todos"})

            async def undo():
                save_todos([i for i in load_todos() if i["id"] != tid])
                await emit({"type": "todos"})
            brain.undoable(f"took {args['text']} off your list", undo)
            return ok("added")

        @tool("todo_done", "Mark a to-do done (or not) by id.", {"id": str, "done": bool})
        async def todo_done(args):
            t = load_todos()
            for i in t:
                if i["id"] == args["id"]:
                    i["done"] = bool(args.get("done", True))
            save_todos(t)
            await emit({"type": "todos"})
            return ok("updated")

        @tool("todo_remove", "Remove a to-do by id.", {"id": str})
        async def todo_remove(args):
            save_todos([i for i in load_todos() if i["id"] != args["id"]])
            await emit({"type": "todos"})
            return ok("removed")

        return [recall, look, watch, annotate, clear_annotations, live_view, screenshot, click, move_mouse, drag, scroll, type_text, key, wait, open_app, open_url,
                show_web, panel_read, panel_act, panel_control, calendar, email_inbox, set_timer, list_timers, cancel_timer, weather, remember, forget, whats_new, clipboard_read, clipboard_write, note_add, note_list, note_remove, set_zenith_setting, applescript, show_card, show_visual, guide_step, clear_visuals, notify, todo_list, todo_add, todo_done, todo_remove]

    async def _connect(self):
        s = settings()
        self.fast_on = bool(s.get("fast_mode"))
        # fast mode only stays available if the connection opens on Opus; it then survives switching to Haiku and back
        self.cur_model = s.get("deep_model") if self.fast_on else s["model"]
        tools = self._tools()
        server = create_sdk_mcp_server(name="zenith", version="1.0.0", tools=tools)
        opts = ClaudeAgentOptions(
            system_prompt=SYSTEM.format(name=s["name"] or "the user", today=time.strftime("%A %d %B %Y")) + memory_prompt(),
            model=self.cur_model,
            # Claude's fast mode: Opus only, billed to usage credits. Agent windows never use it (long tasks, big bills).
            settings=json.dumps({"fastMode": True}) if self.fast_on else None,
            mcp_servers={"zenith": server},
            allowed_tools=[f"mcp__zenith__{t.name}" for t in tools] + ["WebSearch", "WebFetch"],
            disallowed_tools=["Bash", "Write", "Edit", "NotebookEdit", "Task", "Agent", "Read", "Glob", "Grep"],
            permission_mode="default",
            max_buffer_size=16 * 1024 * 1024,  # screenshots and long pages must not overflow the 1 MB default
            strict_mcp_config=True,   # only Zenith's tools, not every MCP server on this Mac
            setting_sources=[],       # don't load CLAUDE.md files or plugins: faster and predictable
            cwd=os.path.expanduser("~"),
            max_turns=60,
            include_partial_messages=True,  # stream text so Zenith starts speaking after the first sentence
            # voice needs speed over depth: no extended thinking, low effort (Haiku answers in about a second)
            thinking={"type": "disabled"},
            effort="low",
        )
        self.client = ClaudeSDKClient(options=opts)
        await self.client.connect()

    async def ask(self, text, images=None, retry=False):
        """Run one request. Emits 'say' events with text to speak, then 'done'. images: base64 JPEGs sent along.
        A brief, transient failure (overloaded, dropped connection) before anything was said is retried once."""
        self.retry_text = None
        await self._ask(text, images, retry)
        if self.retry_text and not self.interrupted:
            await asyncio.sleep(0.8)
            await self._ask(self.retry_text, images, True)

    async def _ask(self, text, images=None, retry=False):
        import extras
        async with self.lock:
            try:
                if self.client is not None and self.fast_on != bool(settings().get("fast_mode")):
                    await self.reset()  # fast mode was switched: it is fixed when the connection opens
                if self.client is None:
                    await self.emit({"type": "status", "text": "WAKING"})
                    await self._connect()
                self.interrupted = False
                await self.emit({"type": "status", "text": "THINKING"})
                want = extras.model_for(text)  # Haiku for quick things, Sonnet when it's harder (auto mode)
                if want != self.cur_model:
                    try:
                        await self.client.set_model(want)
                        self.cur_model = want
                    except Exception as e:
                        print("set_model failed:", repr(e), flush=True)
                self.turn_model = self.cur_model or ""
                print(f"model {self.turn_model} for {text[-80:]!r}", flush=True)
                await self.emit({"type": "model_used", "model": self.turn_model})
                prompt = f"[{time.strftime('%A %H:%M')}]{await self.context()} {text}"
                if images:
                    content = [{"type": "text", "text": prompt}] + [
                        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b}}
                        for b in images]

                    async def one():
                        yield {"type": "user", "message": {"role": "user", "content": content},
                               "parent_tool_use_id": None, "session_id": "default"}
                    await self.client.query(one())
                else:
                    await self.client.query(prompt)
                buf, streamed, filled = "", False, False
                said = []  # what Zenith answered, for its conversation memory
                limit = 99 if text.startswith("[LIVE") else ANSWER_LENGTH.get(
                    settings().get("answer_length"), ANSWER_LENGTH["short"])[1]
                spoken, overflow = [0], []

                async def speak(part):  # past the length limit, the rest goes on a card instead of being read out
                    said.append(part)
                    if spoken[0] < limit:
                        spoken[0] += 1
                        await self.emit({"type": "speak", "text": part})
                    else:
                        overflow.append(part)
                stream = self.client.receive_response().__aiter__()
                while True:
                    try:  # watchdog: if Claude goes silent for 2 minutes, give up and reset rather than hang forever
                        msg = await asyncio.wait_for(stream.__anext__(), 120)
                    except StopAsyncIteration:
                        break
                    except asyncio.TimeoutError:
                        raise RuntimeError("Claude stopped responding; I've reset, please ask again")
                    if isinstance(msg, SystemMessage) and msg.subtype == "init" and "opus" in self.turn_model:
                        self.fast_state = msg.data.get("fast_mode_state") or "off"
                        if self.fast_on:
                            why = msg.data.get("fast_mode_disabled_reason") or ""
                            print("fast mode", self.fast_state, why, flush=True)
                            await self.emit({"type": "model_used", "model": self.turn_model, "fast": self.fast_state, "why": why})
                    if isinstance(msg, StreamEvent) and msg.parent_tool_use_id is None:
                        ev = msg.event or {}
                        et = ev.get("type")
                        if et == "content_block_start" and (ev.get("content_block") or {}).get("type") in ("tool_use", "server_tool_use") \
                                and not said and not filled and not text.startswith("[LIVE") and settings().get("fillers", True):
                            filled = True  # something slow is coming (a tool): say a short line so it never feels dead
                            line = FILLERS.get((ev["content_block"].get("name") or "").split("__")[-1], "")
                            if line:
                                await self.emit({"type": "speak", "text": line})
                        if et == "content_block_delta" and (ev.get("delta") or {}).get("type") == "text_delta":
                            if self.interrupted:
                                continue
                            buf += ev["delta"].get("text", "")
                            streamed = True
                            # speak each sentence the moment it is complete
                            while (m := SENTENCE_END.search(buf)):
                                part, buf = buf[:m.end()].strip(), buf[m.end():]
                                if part:
                                    await speak(part)
                        elif et == "content_block_stop" and buf.strip():
                            if not self.interrupted and not is_skip(buf):
                                await speak(buf.strip())
                            buf = ""
                    elif isinstance(msg, AssistantMessage):
                        for b in msg.content:
                            if self.interrupted:
                                continue  # stopped by the user: say nothing more from this turn
                            if isinstance(b, TextBlock) and b.text.strip():
                                if is_skip(b.text):
                                    continue
                                if streamed:  # already spoken sentence by sentence: just show it
                                    await self.emit({"type": "caption", "text": b.text.strip()})
                                else:
                                    for part in re.split(r"(?<=[.!?])\s+", b.text.strip()):
                                        if part.strip():
                                            await speak(part.strip())
                            elif isinstance(b, ToolUseBlock):
                                await self.emit({"type": "status", "text": "WORKING"})
                        streamed = False
                    elif isinstance(msg, ResultMessage):
                        if overflow and not self.interrupted:
                            await self.emit({"type": "card", "title": "Full answer", "body": " ".join(said)})
                            await self.emit({"type": "speak", "text": "The rest is on screen."})
                            overflow.clear()
                        if not text.startswith("[LIVE"):
                            log_turn(text, " ".join(said))
                        if msg.is_error and not self.interrupted:
                            detail = msg.result or getattr(msg, "subtype", "") or "Claude error"
                            print("claude result error:", getattr(msg, "subtype", ""), msg.result, flush=True)
                            if "interrupt" not in str(detail).lower():
                                if not retry and not said and extras.is_transient(str(detail)):
                                    self.retry_text = text
                                else:
                                    self.last_error = str(detail)
                                    await self.emit({"type": "error", "text": str(detail)})
                        else:
                            self.last_error = ""
            except Exception as e:  # keep the app alive; reset the session
                print("brain exception:", repr(e), flush=True)
                if not self.interrupted:
                    if not retry and extras.is_transient(f"{type(e).__name__}: {e}") and not locals().get("said"):
                        self.retry_text = text
                    else:
                        self.last_error = f"{type(e).__name__}: {e}"
                        await self.emit({"type": "error", "text": self.last_error})
                await self.reset()
            finally:
                if self.mini and self.on_mini:
                    self.mini = False
                    self.on_mini(False)
                    await self.emit({"type": "mini", "on": False})
                await self.emit({"type": "done"})

    async def context(self):
        """What's on screen right now + the user's rules, sent with every message (cheap, always fresh)."""
        out = ""
        try:
            now = await asyncio.wait_for(self.state_fn(), 1.5) if self.state_fn else ""
            if now:
                out += f" [Now: {now}]"
        except Exception as e:
            print("state", e, flush=True)
        rules = preference_rules()
        if rules:
            out += " [Rules: " + " ".join(rules) + "]"
        out += " [Length: " + ANSWER_LENGTH.get(settings().get("answer_length"), ANSWER_LENGTH["short"])[0] + "]"
        return out

    async def prewarm(self):
        """Connect to Claude at launch (or after fast mode is switched) so the next command doesn't wait for it."""
        async with self.lock:
            if self.client is not None and self.fast_on != bool(settings().get("fast_mode")):
                await self.reset()
            if self.client is None:
                try:
                    await self._connect()
                except Exception as e:
                    print("prewarm failed:", repr(e), flush=True)
                    self.client = None

    async def interrupt(self):
        self.interrupted = True  # the next error is ours, not Claude's: don't show a snag
        if self.client is not None:
            try:
                await self.client.interrupt()
            except Exception:
                pass

    async def reset(self):
        c, self.client = self.client, None
        self.cur_model = None
        if c is not None:
            try:
                await c.disconnect()
            except Exception:
                pass
