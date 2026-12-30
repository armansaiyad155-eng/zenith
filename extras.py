"""Batches B and C: instant local maths, timers and to-dos; routines; calendar (iCal); the pre-built morning
brief; model routing; friendly spoken errors. Pure helpers: app.py and brain.py wire them in."""
import ast
import datetime as dt
import difflib
import json
import operator
import os
import re
import time
import uuid

import brain as brain_mod

# ---------------- numbers ----------------
_UNITS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                                     "fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {w: 10 * (i + 2) for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split())}
_SCALES = {"hundred": 100, "thousand": 1000, "million": 10 ** 6, "billion": 10 ** 9}
_NUMWORD = r"(?:" + "|".join(list(_UNITS) + list(_TENS) + list(_SCALES)) + r")"


def words_to_numbers(t):
    """'twenty five times three hundred' -> '25 times 300'. Digits pass through."""
    def conv(m):
        total, cur = 0, 0
        for w in re.split(r"[\s-]+", m.group(0).strip()):
            if w in _UNITS:
                cur += _UNITS[w]
            elif w in _TENS:
                cur += _TENS[w]
            elif w == "hundred":
                cur = max(cur, 1) * 100
            elif w in _SCALES:
                total += max(cur, 1) * _SCALES[w]
                cur = 0
        return str(total + cur)
    t = re.sub(rf"\b{_NUMWORD}(?:[\s-]+(?:and[\s-]+)?{_NUMWORD})*\b", conv, t)
    return re.sub(r"(?<=\d),(?=\d{3}\b)", "", t)  # 1,000 -> 1000


def say_number(x):
    if isinstance(x, float) and x.is_integer() and abs(x) < 1e15:
        x = int(x)
    if isinstance(x, int):
        return f"{x:,}"
    s = f"{x:,.4f}".rstrip("0").rstrip(".")
    return s if s not in ("-0", "") else "0"


# ---------------- maths (#16) ----------------
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.Mod: operator.mod, ast.USub: operator.neg, ast.UAdd: operator.pos}


def _ev(n):
    if isinstance(n, ast.Expression):
        return _ev(n.body)
    if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
        return n.value
    if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
        a, b = _ev(n.left), _ev(n.right)
        if isinstance(n.op, ast.Pow) and abs(b) > 100:
            raise ValueError("too big")
        return _OPS[type(n.op)](a, b)
    if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
        return _OPS[type(n.op)](_ev(n.operand))
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "sqrt" and len(n.args) == 1:
        v = _ev(n.args[0])
        if v < 0:
            raise ValueError("negative root")
        return v ** 0.5
    raise ValueError("not maths")


_MATH_LEAD = re.compile(r"^(?:what(?:'s| is| are)|whats|calculate|compute|how much is|what do you get (?:for|from|if you)|"
                        r"tell me|work out|solve)\s+", re.I)


def math_answer(text):
    """'what's 23 times 47' -> '23 times 47 is 1,081.' None when it isn't plain arithmetic."""
    t = text.lower().strip().strip("?.!").strip()
    lead = _MATH_LEAD.match(t)
    body = t[lead.end():] if lead else t
    body = words_to_numbers(body)
    spoken = body
    e = " " + body + " "
    reps = [(r"\bsquare root of\s+", " sqrt "), (r"\bto the power of\b|\braised to(?: the power of)?\b|\^", " ** "), (r"\bthe\b", " "), (r"\bpercent of\b|% of\b", " /100* "),
            (r"\bpercent\b|%", " /100 "), (r"\bmultiplied by\b|\btimes\b|\bx\b|×|\binto\b", " * "),
            (r"\bdivided by\b|\bover\b|÷", " / "), (r"\bplus\b|\badd\b", " + "), (r"\bminus\b|\bless\b", " - "),
            (r"\bsquared\b", " ** 2 "),
            (r"\bcubed\b", " ** 3 "), (r"\bmod(?:ulo)?\b", " % "), (r"\bpoint\b", ".")]
    for a, b in reps:
        e = re.sub(a, b, e)
    e = re.sub(r"(\d)\s*\.\s*(\d)", r"\1.\2", e)
    e = re.sub(r"\bsqrt\s+([\d.]+)", r"sqrt(\1)", e)
    e = re.sub(r"\s+", " ", e).strip()
    if not re.search(r"\d", e) or not re.search(r"[-+*/%]|sqrt", e):
        return None
    if re.search(r"[a-z]", e.replace("sqrt", "")):
        return None  # words left over: not plain maths, let Claude answer
    e = re.sub(r"\(\s*([\d.]+)\s*/100\*", r"(\1/100*", e)
    try:
        v = _ev(ast.parse(e, mode="eval"))
    except ZeroDivisionError:
        return "You can't divide by zero."
    except Exception:
        return None
    spoken = re.sub(r"\s+", " ", spoken).strip()
    return f"{spoken[0].upper() + spoken[1:]} is {say_number(v)}."


# ---------------- timers and reminders (#16) ----------------
_DUR = re.compile(r"(\d+(?:\.\d+)?|an?|one|half an?|a half|an hour and a half)\s*(seconds?|secs?|minutes?|mins?|hours?|hrs?)\b"
                  r"(?:\s+and a half)?", re.I)


def parse_duration(t):
    t = words_to_numbers(t.lower())
    if "hour and a half" in t:
        return 5400
    total, found = 0.0, False
    for m in _DUR.finditer(t):
        n, unit = m.group(1), m.group(2)
        n = 0.5 if n.startswith("half") else 1 if n in ("a", "an", "one") else float(n)
        if m.group(0).endswith("and a half"):
            n += 0.5
        mult = 3600 if unit.startswith("h") else 60 if unit.startswith("m") else 1
        total += n * mult
        found = True
    return int(total) if found else None


def parse_clock(t):
    """'at 5 pm' / 'at 17:30' -> seconds from now (tomorrow if already past)."""
    m = re.search(r"\bat (\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)?", t.lower())
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2) or 0)
    ap = (m.group(3) or "").replace(".", "")
    if ap == "pm" and h < 12:
        h += 12
    if ap == "am" and h == 12:
        h = 0
    if not ap and h < 12 and dt.datetime.now().hour >= h + 0 and dt.datetime.now().hour >= 12:
        h += 12  # "at 5" said in the afternoon means 5 pm
    if h > 23 or mi > 59:
        return None
    now = dt.datetime.now()
    due = now.replace(hour=h, minute=mi, second=0, microsecond=0)
    if due <= now:
        due += dt.timedelta(days=1)
    return int((due - now).total_seconds())


def say_duration(secs):
    secs = int(round(secs))
    h, rem = divmod(secs, 3600)
    m, s = divmod(rem, 60)
    out = []
    if h:
        out.append(f"{h} hour{'s' * (h != 1)}")
    if m:
        out.append(f"{m} minute{'s' * (m != 1)}")
    if s and not h:
        out.append(f"{s} second{'s' * (s != 1)}")
    return " and ".join(out) or "no time"


def timer_command(text):
    """-> ('timer', secs, label) | ('timer_cancel', label) | ('timer_left',) | None"""
    t = text.lower().strip().strip("?.!")
    if re.fullmatch(r"(?:cancel|stop|delete|remove|clear|kill)(?: (?:the|my|all(?: the)?|all my))? ?(.*?)\s*(?:timers?|reminders?|alarms?)", t):
        lab = re.fullmatch(r"(?:cancel|stop|delete|remove|clear|kill)(?: (?:the|my|all(?: the)?|all my))? ?(.*?)\s*(?:timers?|reminders?|alarms?)", t).group(1)
        return ("timer_cancel", lab.strip())
    if re.fullmatch(r"(?:how (?:much|long)(?: time)? (?:is )?left(?: on (?:the|my) (?:timer|reminder))?|"
                    r"how long (?:until|till) (?:the|my) (?:timer|reminder)(?: (?:is done|goes off|ends))?|"
                    r"(?:what|which) timers?(?: (?:do i have|are running|is running))?|time left|check (?:the|my) timers?)", t):
        return ("timer_left",)
    if re.search(r"\btimers?\b", t) and not t.startswith(("what", "how", "is ", "are ")):
        secs = parse_duration(t)
        if secs:
            body = re.sub(r"^(?:please )?(?:set|start|make|put on|create)?\s*(?:me )?(?:a |an |the )?", "", t)
            lab = re.search(r"\b(?:called|named|labelled|labeled) (.+)$", body)
            label = lab.group(1) if lab else ""
            if not label:
                pre = re.match(r"(.+?)\s+timer", body)
                if pre and not re.search(r"\d|minute|second|hour|half", pre.group(1)):
                    label = pre.group(1)
            if not label:
                post = re.search(r"\bfor (?:the |my )?([a-z][a-z ]+)$", body)
                if post and not re.search(r"minute|second|hour|half", post.group(1)):
                    label = post.group(1)
            label = (label or "Timer").strip()
            return ("timer", secs, label[:1].upper() + label[1:])
    m = re.fullmatch(r"(?:remind|wake|ping|tell) me (?:in|after) (.+?)(?: (?:to|that|about) (.+))?", t) \
        or re.fullmatch(r"(?:remind|ping|tell) me (?:to|that|about) (.+?) (?:in|after) (.+)", t)
    if m:
        a, b = m.groups()
        dur, what = (a, b) if parse_duration(a or "") else (b, a)
        secs = parse_duration(dur or "")
        if secs:
            return ("timer", secs, (what or "Reminder").strip().capitalize())
    m = re.fullmatch(r"(?:remind|wake|ping) me (?:at .+?)(?: (?:to|that|about) (.+))?|(?:remind|ping) me (?:to|that|about) (.+?) (?=at )at .+", t)
    if m:
        secs = parse_clock(t)
        if secs:
            what = m.group(1) or m.group(2) or "Reminder"
            return ("timer", secs, what.strip().capitalize())
    return None


# ---------------- to-dos (#16) ----------------
_LIST = r"(?:to-?do|to do|todo|task|tasks|shopping|grocery)?\s*(?:list|tasks|to-?dos|to dos|todos)"


def todo_command(text):
    """-> ('todo_add', text) | ('todo_done', text) | ('todo_undone', text) | ('todo_remove', text) | ('todo_read',) | None"""
    t = text.strip().strip("?.!").strip()
    t = re.sub(r"^(?:hey |ok |okay )?(?:zenith[, ]+)?(?:please |can you |could you )?", "", t, flags=re.I)
    m = re.fullmatch(rf"(?:add|put|write(?: down)?|stick) (.+?) (?:to|on|onto|in) (?:my |the )?{_LIST}", t, re.I) \
        or re.fullmatch(r"(?:add|create|make|new)(?: a| another)? (?:to-?do|to do|todo|task)(?: item)?(?: to| called| that says|:)? (.+)", t, re.I) \
        or re.fullmatch(r"remind me to (.+)", t, re.I)
    if m:
        item = m.group(1).strip()
        if re.search(r"\b(?:in|after) \d|\bat \d|\btomorrow\b", item):
            return None  # has a time: a reminder (timer_command) or Claude
        return ("todo_add", item[:1].upper() + item[1:])
    m = re.fullmatch(r"(?:mark|tick|check|cross)(?: off)? (.+?)(?: as)? (?:done|complete|completed|finished|off)", t, re.I) \
        or re.fullmatch(r"(?:tick|check|cross) off (.+)", t, re.I) \
        or re.fullmatch(r"i(?: have|'ve)? (?:finished|done|did|completed) (?:the )?(.+?)(?: task| to-?do)?", t, re.I) \
        or re.fullmatch(r"(?:complete|finish) (?:the )?(.+?) (?:task|to-?do)", t, re.I)
    if m:
        return ("todo_done", m.group(1).strip())
    m = re.fullmatch(r"(?:mark|set) (.+?) (?:as )?(?:not done|undone|incomplete|open)", t, re.I)
    if m:
        return ("todo_undone", m.group(1).strip())
    m = re.fullmatch(rf"(?:remove|delete|drop|take off|scratch) (.+?) (?:from|off) (?:my |the )?{_LIST}", t, re.I) \
        or re.fullmatch(r"(?:remove|delete) (?:the )?(.+?) (?:task|to-?do)", t, re.I)
    if m:
        return ("todo_remove", m.group(1).strip())
    if re.fullmatch(rf"(?:what(?:'s| is| do i have)|whats|read(?: me)?|tell me|list|show me|go through)(?: out)? (?:on |in )?(?:my |the )?{_LIST}(?: for today| today)?|"
                    r"what(?:'s| is) (?:left )?on my (?:plate|list)|what do i (?:have|need) to do(?: today)?|what are my tasks(?: today)?", t, re.I):
        return ("todo_read",)
    return None


def find_todo(items, phrase):
    """The to-do a spoken phrase means (fuzzy): 'groceries' finds 'Buy groceries'."""
    p = phrase.lower().strip()
    p = re.sub(r"^(?:the|my) ", "", p)
    best, score = None, 0.0
    for it in items:
        txt = it["text"].lower()
        s = 1.0 if p == txt else 0.9 if p in txt or txt in p else difflib.SequenceMatcher(None, p, txt).ratio()
        if s > score:
            best, score = it, s
    return best if score >= 0.55 else None


def spoken_list(xs):
    xs = [x for x in xs if x]
    if len(xs) <= 1:
        return "".join(xs)
    return ", ".join(xs[:-1]) + " and " + xs[-1]


# ---------------- routines (#26) ----------------
ROUTINES = os.path.join(brain_mod.DATA, "routines.json")
DEFAULT_ROUTINES = [
    {"id": "morning", "name": "Morning", "phrases": ["good morning", "start my day"], "steps": ["brief me"],
     "at": "", "days": [], "enabled": True},
    {"id": "focus", "name": "Focus", "phrases": ["focus mode", "time to focus", "deep work"],
     "steps": ["close everything", "set a 25 minute timer called focus", "say Focus mode on. I'll keep quiet for 25 minutes."],
     "at": "", "days": [], "enabled": True},
    {"id": "night", "name": "Wind down", "phrases": ["good night", "wind down"],
     "steps": ["pause the music", "what's on my to-do list", "say Good night. I'll be here in the morning."],
     "at": "", "days": [], "enabled": True},
]


def load_routines():
    try:
        with open(ROUTINES) as f:
            r = json.load(f)
            if isinstance(r, list):
                return r
    except (FileNotFoundError, json.JSONDecodeError):
        pass
    save_routines(DEFAULT_ROUTINES)
    return [dict(x) for x in DEFAULT_ROUTINES]


def save_routines(items):
    clean = []
    for r in items:
        clean.append({"id": r.get("id") or uuid.uuid4().hex[:6], "name": (r.get("name") or "Routine").strip()[:40],
                      "phrases": [p.strip().lower() for p in (r.get("phrases") or []) if p.strip()][:8],
                      "steps": [s.strip() for s in (r.get("steps") or []) if s.strip()][:20],
                      "at": (r.get("at") or "").strip()[:5], "days": [int(d) for d in (r.get("days") or []) if str(d).isdigit()],
                      "enabled": r.get("enabled", True) is not False})
    with open(ROUTINES, "w") as f:
        json.dump(clean, f, indent=2)
    return clean


def _norm(t):
    t = re.sub(r"[^a-z0-9' ]", " ", t.lower())
    t = re.sub(r"^(?:hey |ok |okay )?(?:zenith )?(?:please )?", "", re.sub(r"\s+", " ", t).strip())
    return re.sub(r"\s+(?:please|zenith|now)$", "", t).strip()


def routine_for(text):
    t = _norm(text)
    if not t:
        return None
    for r in load_routines():
        if not r.get("enabled", True):
            continue
        name = r["name"].lower()
        if t in r.get("phrases", []) or re.fullmatch(rf"(?:run|start|do|begin|activate|launch)(?: the| my)? {re.escape(name)}(?: routine| mode)?|"
                                                     rf"{re.escape(name)} (?:routine|mode)", t):
            return r
    return None


# ---------------- calendar (#21): your Google Calendar's secret iCal address ----------------
def _ics_lines(text):
    out = []
    for line in text.replace("\r\n", "\n").split("\n"):
        if line.startswith((" ", "\t")) and out:
            out[-1] += line[1:]
        else:
            out.append(line)
    return out


def _ics_time(prop, val):
    """-> (datetime in local time, all_day)"""
    from zoneinfo import ZoneInfo
    params = dict(p.split("=", 1) for p in prop.split(";")[1:] if "=" in p)
    if params.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", val):
        return dt.datetime.strptime(val[:8], "%Y%m%d"), True
    v = dt.datetime.strptime(val[:15], "%Y%m%dT%H%M%S")
    if val.endswith("Z"):
        v = v.replace(tzinfo=dt.timezone.utc)
    elif params.get("TZID"):
        try:
            v = v.replace(tzinfo=ZoneInfo(params["TZID"]))
        except Exception:
            return v, False
    else:
        return v, False
    return v.astimezone().replace(tzinfo=None), False


_DAYS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]


def events_on(ics_text, day):
    """Events of one calendar day (a date), sorted: [{'title', 'start': datetime, 'all_day', 'end'}].
    Handles one-off events and DAILY/WEEKLY/MONTHLY/YEARLY repeats (INTERVAL, BYDAY, UNTIL, COUNT, EXDATE)."""
    events, cur = [], None
    for line in _ics_lines(ics_text):
        if line == "BEGIN:VEVENT":
            cur = {"ex": set()}
        elif line == "END:VEVENT" and cur is not None:
            events.append(cur)
            cur = None
        elif cur is not None and ":" in line:
            prop, val = line.split(":", 1)
            name = prop.split(";")[0]
            try:
                if name == "DTSTART":
                    cur["start"], cur["all_day"] = _ics_time(prop, val)
                elif name == "DTEND":
                    cur["end"], _ = _ics_time(prop, val)
                elif name == "SUMMARY":
                    cur["title"] = val.replace("\\,", ",").replace("\\;", ";").replace("\\n", " ").strip()
                elif name == "RRULE":
                    cur["rrule"] = dict(p.split("=", 1) for p in val.split(";") if "=" in p)
                elif name == "EXDATE":
                    for v in val.split(","):
                        cur["ex"].add(_ics_time(prop, v)[0].date())
                elif name == "STATUS":
                    cur["status"] = val
                elif name == "RECURRENCE-ID":
                    cur["recur_id"] = _ics_time(prop, val)[0]
            except Exception:
                pass
    out = []
    moved = {(e.get("title"), e["recur_id"].date()) for e in events if e.get("recur_id") and "start" in e}
    for e in events:
        if "start" not in e or e.get("status") == "CANCELLED":
            continue
        s = e["start"]
        dur = (e.get("end") - s) if e.get("end") else dt.timedelta(hours=1)
        hit = None
        if e.get("recur_id"):
            hit = s if s.date() == day else None
        elif "rrule" not in e:
            if s.date() == day or (e.get("all_day") and s.date() <= day < (s + dur).date()):
                hit = s
        else:
            r = e["rrule"]
            freq, iv = r.get("FREQ"), int(r.get("INTERVAL", 1) or 1)
            until = None
            if r.get("UNTIL"):
                try:
                    until = _ics_time("UNTIL", r["UNTIL"])[0].date()
                except Exception:
                    until = None
            if day < s.date() or (until and day > until) or day in e["ex"] or (e.get("title"), day) in moved:
                continue
            delta = (day - s.date()).days
            ok = False
            if freq == "DAILY":
                ok = delta % iv == 0
            elif freq == "WEEKLY":
                byday = [d[-2:] for d in r.get("BYDAY", _DAYS[s.weekday()]).split(",")]
                weeks = (delta + s.weekday() - day.weekday()) // 7
                ok = _DAYS[day.weekday()] in byday and weeks % iv == 0
            elif freq == "MONTHLY":
                months = (day.year - s.year) * 12 + day.month - s.month
                ok = months % iv == 0 and day.day == s.day
            elif freq == "YEARLY":
                ok = day.month == s.month and day.day == s.day and (day.year - s.year) % iv == 0
            if ok and r.get("COUNT"):  # rough COUNT: only exact for daily/weekly-single
                n = delta // (7 * iv if freq == "WEEKLY" else iv) if freq in ("DAILY", "WEEKLY") else 0
                ok = n < int(r["COUNT"])
            if ok:
                hit = dt.datetime.combine(day, s.time())
        if hit:
            out.append({"title": e.get("title") or "Busy", "start": hit, "all_day": bool(e.get("all_day")), "end": hit + dur})
    out.sort(key=lambda x: (not x["all_day"], x["start"]))
    return out


def say_clock(d):
    s = d.strftime("%-I:%M %p").replace(":00", "")
    return s.replace("AM", "a.m.").replace("PM", "p.m.")


_ICS_CACHE = {"url": "", "at": 0.0, "text": ""}


async def calendar_text(force=False):
    """The iCal file from settings (cached 10 minutes). '' when none is set up."""
    url = (brain_mod.settings().get("calendar_ics") or "").strip()
    if not url:
        return ""
    if url.startswith("webcal://"):
        url = "https://" + url[len("webcal://"):]
    if not force and _ICS_CACHE["url"] == url and time.time() - _ICS_CACHE["at"] < 600:
        return _ICS_CACHE["text"]
    import aiohttp, ssl, certifi
    conn = aiohttp.TCPConnector(ssl=ssl.create_default_context(cafile=certifi.where()))
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10), connector=conn) as http:
        async with http.get(url, headers={"User-Agent": "Zenith/1.0"}) as r:
            text = await r.text()
    if "BEGIN:VCALENDAR" not in text:
        raise RuntimeError("that address didn't return a calendar")
    _ICS_CACHE.update(url=url, at=time.time(), text=text)
    return text


async def calendar_day(offset=0):
    """(events, error). error is 'none' when no calendar is connected."""
    try:
        text = await calendar_text()
    except Exception as e:
        return [], f"calendar fetch failed: {e}"
    if not text:
        return [], "none"
    return events_on(text, dt.date.today() + dt.timedelta(days=offset)), ""


def say_events(evs, when="today"):
    if not evs:
        return f"Nothing on your calendar {when}."
    now = dt.datetime.now()
    if when == "today":
        left = [e for e in evs if e["all_day"] or e["end"] > now]
        if not left:
            return "Your calendar is clear for the rest of today."
        evs = left
    parts = [(e["title"] + " all day") if e["all_day"] else f"{e['title']} at {say_clock(e['start'])}" for e in evs[:5]]
    more = f", plus {len(evs) - 5} more" if len(evs) > 5 else ""
    n = len(evs)
    return f"{'You have' if when == 'today' else 'Tomorrow you have'} {n} thing{'s' * (n != 1)}: {spoken_list(parts)}{more}."


# ---------------- morning brief (#19), built ahead of time ----------------
BRIEF = {"weather": None, "at": 0.0}


async def fetch_weather():
    import aiohttp, ssl, certifi
    conn = aiohttp.TCPConnector(ssl=ssl.create_default_context(cafile=certifi.where()))
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8), connector=conn) as http:
        async with http.get("https://wttr.in/", params={"format": "j1"}, headers={"User-Agent": "curl/8"}) as r:
            d = await r.json(content_type=None)
    c = d["current_condition"][0]
    area = d.get("nearest_area", [{}])[0]
    day = d["weather"][0]
    rain = max(int(h.get("chanceofrain", 0)) for h in day.get("hourly", [{"chanceofrain": 0}]))
    return {"type": "weather", "place": area.get("areaName", [{}])[0].get("value", "Here"), "temp": c["temp_C"],
            "feels": c["FeelsLikeC"], "desc": c["weatherDesc"][0]["value"], "high": day["maxtempC"],
            "low": day["mintempC"], "rain": rain, "humidity": c["humidity"], "wind": c["windspeedKmph"]}


async def refresh_brief():
    try:
        BRIEF["weather"] = await fetch_weather()
    except Exception as e:
        print("brief weather", e, flush=True)
    try:
        await calendar_text(force=True)
    except Exception as e:
        print("brief calendar", e, flush=True)
    BRIEF["at"] = time.time()


def compose_brief(name, timers):
    """The spoken brief, from data already fetched: instant."""
    now = dt.datetime.now()
    hi = "Good morning" if now.hour < 12 else "Good afternoon" if now.hour < 17 else "Good evening"
    out = [f"{hi}{', ' + name if name else ''}. It's {now.strftime('%A, %-d %B')}, {say_clock(now).rstrip('.')}."]
    w = BRIEF.get("weather")
    if w:
        rain = f", with a {w['rain']} percent chance of rain" if int(w["rain"]) >= 40 else ""
        trend = f", heading for {w['high']}" if int(w["high"]) > int(w["temp"]) + 1 else ""
        out.append(f"It's {w['temp']} degrees and {w['desc'].lower().strip()} out{trend}{rain}.")
    if _ICS_CACHE["text"]:
        try:
            evs = events_on(_ICS_CACHE["text"], dt.date.today())
            out.append(say_events(evs))
        except Exception:
            pass
    todos = [t["text"] for t in brain_mod.load_todos() if not t.get("done")]
    if todos:
        n = len(todos)
        out.append(f"On your list: {spoken_list(todos[:3])}" + (f", and {n - 3} more." if n > 3 else "."))
    else:
        out.append("Your to-do list is clear.")
    if timers:
        out.append(f"{len(timers)} timer{'s are' if len(timers) > 1 else ' is'} running.")
    return " ".join(out)


BRIEF_RE = re.compile(r"(?:brief me|(?:give me |what's |whats )?(?:my |the |a )?(?:morning |daily )?(?:brief|briefing|rundown)|"
                      r"what(?:'s|s| is| does) (?:my day|today) look(?:ing)? like|how(?:'s| is| does) my day look(?:ing)?(?: like)?|"
                      r"what(?:'s| is) (?:on )?(?:for )?today|what have i got today|catch me up)", re.I)


def calendar_command(text):
    t = _norm(text)
    if re.fullmatch(r"(?:what(?:'s| is| do i have)|whats|show me|read me|check)(?: on)? (?:my |the )?(?:calendar|schedule|agenda|meetings|events)(?: for)?(?: today)?|"
                    r"(?:do i have|any) (?:any )?(?:meetings|events|plans)(?: today)?|what's my schedule(?: today)?|what's next on my calendar", t):
        return 0
    if re.fullmatch(r"(?:what(?:'s| is| do i have)|whats|show me|check)(?: on)? (?:my |the )?(?:calendar|schedule|agenda|meetings|events)? ?(?:for )?tomorrow|"
                    r"(?:do i have|any) (?:any )?(?:meetings|events|plans) tomorrow|what's on tomorrow", t):
        return 1
    return None


# ---------------- models (#17, model selector) ----------------
MODELS = {"fast": ("claude-haiku-5-5", "Haiku", "Fastest. Everyday questions and commands."),
          "smart": ("claude-sonnet-5-5", "Sonnet", "Sharper reasoning, writing and computer use."),
          "deep": ("claude-opus-5-5", "Opus", "Deepest thinking. Slower; for hard problems.")}
HARD = re.compile(r"\b(?:explain (?:in detail|how|why|the difference)|in depth|step by step|compare|analy[sz]e|analysis|"
                  r"plan (?:out |my |a )|strategy|research|write (?:me )?(?:a |an |the )?(?:essay|email|letter|story|poem|script|"
                  r"code|function|program|article|post|report|proposal)|code|debug|fix (?:my|this|the) |why (?:does|do|is|are|did)|"
                  r"think (?:through|about it|carefully)|pros and cons|help me (?:decide|understand|figure|plan|write)|"
                  r"summari[sz]e (?:this|the|that|it)|teach me|walk me through|click|type (?:in|into)|in (?:vs code|the browser|finder)|"
                  r"fill (?:in|out)|book |find (?:me )?(?:the best|a good|cheap)|review)\b", re.I)


def model_for(text, s=None):
    """The model for one request: the user's fixed choice, or in auto mode Haiku for quick things and Sonnet for
    harder ones (reasoning, writing, code, computer use)."""
    s = s or brain_mod.settings()
    mode = s.get("model_mode", "auto")
    if s.get("fast_mode") and text.startswith("[LIVE"):  # the camera asks again and again: never on paid fast mode
        return s.get("model") or MODELS["fast"][0]
    if mode in MODELS:
        return MODELS[mode][0] if mode != "fast" else s.get("model") or MODELS["fast"][0]
    if text.startswith("[LIVE"):
        return s.get("model") or MODELS["fast"][0]
    words = len(text.split())
    if words > 28 or HARD.search(text):
        if s.get("fast_mode"):  # only Opus has a fast mode
            return s.get("deep_model") or MODELS["deep"][0]
        return s.get("smart_model") or MODELS["smart"][0]
    return s.get("model") or MODELS["fast"][0]


def set_fast_mode(on):
    """Claude's fast mode (Opus up to 2.5x faster, paid from usage credits). It does nothing on Haiku or Sonnet, so
    switching it on from those moves to Auto: Haiku for quick things, fast Opus for harder ones."""
    ch = {"fast_mode": bool(on)}
    if on and brain_mod.settings().get("model_mode", "auto") in ("fast", "smart"):
        ch["model_mode"] = "auto"
    return brain_mod.save_settings(ch)


def fast_mode_command(text):
    """True / False for "turn fast mode on / off", None for anything else."""
    t = _norm(text)
    m = re.fullmatch(r"(?:turn|switch) (on|off) (?:the |claude(?:'s)? )?fast mode|(?:turn |switch |set )?(?:the |claude(?:'s)? )?fast mode (?:to )?(on|off)|"
                     r"(enable|disable|start|stop) (?:the |claude(?:'s)? )?fast mode", t)
    if not m:
        return True if re.fullmatch(r"(?:switch to |use |go to |go into )?(?:the |claude(?:'s)? )?fast mode", t) else None
    return next(g for g in m.groups() if g) in ("on", "enable", "start")


def model_command(text):
    t = _norm(text)
    m = re.fullmatch(r"(?:switch|change|go|swap|set)(?: (?:the|your))?(?: model| brain)?(?: (?:to|over to|into))? (?:the )?(.+?)(?: model| mode| brain)?|"
                     r"use (?:the )?(.+?)(?: model| mode| brain)?|(.+?) mode(?: on)?", t)
    if not m:
        return None
    w = next(g for g in m.groups() if g)
    pick = {"haiku": "fast", "fast": "fast", "fastest": "fast", "quick": "fast", "speed": "fast",
            "sonnet": "smart", "smart": "smart", "smarter": "smart", "balanced": "smart",
            "opus": "deep", "deep": "deep", "deepest": "deep", "smartest": "deep", "genius": "deep",
            "auto": "auto", "automatic": "auto", "adaptive": "auto"}.get(w.strip())
    return pick


def model_label(s=None):
    s = s or brain_mod.settings()
    mode = s.get("model_mode", "auto")
    return "Auto" if mode == "auto" else MODELS.get(mode, MODELS["fast"])[1]


def drop_name(text, name):
    """'It's at 50 percent, Boss.' -> 'It's at 50 percent.' Only when it addresses you ("ask your boss" stays)."""
    if not name.strip():
        return text
    n = re.escape(name.strip())
    out = re.sub(rf"\s*,\s*{n}(?=\s*(?:[.!?,;:…—–]|$))", "", text, flags=re.I)
    out = re.sub(rf"^((?:\w|')+(?: (?:\w|')+){{0,2}}) {n}(?=[.!?,]|$)", r"\1", out)  # "Got it Boss."
    out = re.sub(rf"(^|[.!?]\s+){n}\s*[,!.:—–]\s*(\w?)", lambda m: m.group(1) + m.group(2).upper(), out)
    return out


# ---------------- spoken errors (#28) ----------------
def friendly_error(text):
    t = (text or "").lower()
    if re.search(r"auth|401|403|api key|oauth|log ?in|logged|credential|token (?:expired|invalid)|unauthori", t):
        return "I've lost my sign-in to Claude. Open Terminal and run claude auth login, then I'm back."
    if re.search(r"rate|429|usage limit|limit reached|quota|overloaded|529|capacity", t):
        return "Claude is overloaded or I've hit the usage limit. Give it a minute and ask me again."
    if re.search(r"network|connect|getaddrinfo|resolve|offline|unreachable|ssl|timed out|timeout", t):
        return "I can't reach Claude right now. Check the internet connection and try again."
    if "stopped responding" in t:
        return "Claude went quiet, so I reset. Please ask again."
    if re.search(r"not found|no such|unknown model|invalid model|model", t):
        return "That model isn't available to you. I'll use Haiku instead; open settings to pick another."
    return "Something went wrong there. Please try that again."


def is_transient(text):
    return bool(re.search(r"overloaded|529|stopped responding|connection (?:reset|closed|aborted)|broken pipe|"
                          r"processtransport|cli(?:connection)?error|server error|500|502|503", (text or "").lower()))
