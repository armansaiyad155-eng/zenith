"""Zenith: a JARVIS-style Mac assistant. Local web server + native window."""
import asyncio
import json
import os
import socket
import sys
import threading
import re
import time
import uuid

import numpy as np

from aiohttp import web, WSMsgType

HERE = os.path.dirname(os.path.abspath(__file__))
if os.environ.get("ZENITH_SITE"):  # started by the native launcher in Zenith.app
    import site
    site.addsitedir(os.environ["ZENITH_SITE"])
    _d = os.path.expanduser("~/Library/Application Support/Zenith")
    os.makedirs(_d, exist_ok=True)
    sys.stdout = sys.stderr = open(os.path.join(_d, "zenith.log"), "a", buffering=1)  # catch startup errors too
sys.path.insert(0, HERE)

import brain as brain_mod
import fast  # noqa: E402
import extras  # noqa: E402
import recorder as recorder_mod  # noqa: E402
import agents as agents_mod
import spotify as spotify_mod
import stt_apple
import wakeword
import computer as cu  # noqa: E402
import voice  # noqa: E402
import audio as audio_mod  # noqa: E402

WEB = os.path.join(HERE, "web")
MODELS = voice.MODELS
LOG = os.path.join(brain_mod.DATA, "zenith.log")

sockets = set()
loop = None
window = None
say_q = None


def log(*a):
    with open(LOG, "a") as f:
        f.write(time.strftime("%H:%M:%S ") + " ".join(str(x) for x in a) + "\n")


async def send(ev):
    data = json.dumps(ev)
    for ws in list(sockets):
        try:
            await ws.send_str(data)
        except Exception:
            sockets.discard(ws)


NAME_AT = [0.0]  # when Claude's answers last used your name


def less_name(text, may_keep):
    """Your name at the end of every sentence gets awkward: Claude's answers may use it once in 20 minutes."""
    out = extras.drop_name(text, brain_mod.settings().get("name") or "")
    if out == text:
        return text
    if may_keep and time.time() - NAME_AT[0] > 20 * 60:
        NAME_AT[0] = time.time()
        return text
    return out


async def emit(ev):
    """Events from the brain. Speech is queued so audio plays in order."""
    t = ev["type"]
    if t in ("speak", "caption", "agent_say"):
        ev = dict(ev, text=less_name(ev["text"], t == "speak"))
        if not ev["text"]:
            return
    if t in ("speak", "say") and LIVE["task"]:
        LIVE["said"] = (LIVE.get("said", []) + [ev["text"]])[-6:]  # recap for when the live session refreshes
    if t == "agent_say":  # a window wants to talk: wait until Zenith is free, never talk over the conversation
        asyncio.create_task(agent_say(ev))
        return
    if t == "speak":  # a streamed sentence: voice it now, the caption comes with the full text
        await say_q.put((GEN, {"type": "say", "text": ev["text"]}))
    elif t == "caption":
        await send({"type": "text", "text": ev["text"]})
    elif t in ("say", "done"):
        if t == "say":
            await send({"type": "text", "text": ev["text"]})
        await say_q.put((GEN, ev))
    else:
        if ev["type"] == "model_used":
            log("model", ev["model"])
        if ev["type"] == "error":
            log("error", ev["text"])
            line = extras.friendly_error(ev["text"])  # say what went wrong, in plain words (#28)
            ev = dict(ev, friendly=line)
            await send(ev)
            await say_q.put((GEN, {"type": "say", "text": line}))
            return
        await send(ev)


def first_sentence(text, words=16):
    s = re.split(r"(?<=[.!?])\s+", re.sub(r"[*_#`]", "", text.strip()))[0]
    w = s.split()
    return " ".join(w[:words]) + ("…" if len(w) > words else "")


async def agent_say(ev):
    """Windows speak only in the gaps: after Zenith finishes talking or thinking (up to a minute), in one line."""
    for _ in range(600):
        if not BRAIN.lock.locked() and not PLAYER.busy() and not LISTENER.active and not LISTEN_BUSY:
            await asyncio.sleep(0.5)
            if not BRAIN.lock.locked() and not PLAYER.busy() and not LISTENER.active:
                break
        await asyncio.sleep(0.1)
    text = ev["text"] if ev.get("question") else first_sentence(ev["text"])
    await say_q.put((GEN, {"type": "say", "text": text}))


GEN = 0  # bumped on stop: queued speech from before is dropped


async def speaker():
    while True:
        gen, ev = await say_q.get()
        if gen != GEN:
            continue
        if ev["type"] == "done":
            await send({"type": "done"})
            continue
        s = brain_mod.settings()
        for part in voice.sentences(ev["text"]):
            if gen != GEN:
                break
            try:
                samples, sr = await asyncio.to_thread(voice.speak, part, ev.get("voice") or s["voice"], s["speed"])
                LAST_SAID.append(part)
                del LAST_SAID[:-12]
                if gen == GEN:
                    PLAYER.add(samples, sr)
            except Exception as e:
                log("tts", e)


async def meter():
    """Streams loudness to the UI for the waveform, and the speaking state."""
    was = False
    while True:
        await asyncio.sleep(0.06)
        speaking = PLAYER.busy()
        if speaking:
            LAST_SPOKE[0] = time.time()
        if speaking != was:
            was = speaking
            if speaking:  # the always-on mic must not hear Zenith's own voice: cut its clip where Zenith starts
                WAKE.finish()
            elif FOLLOW["armed"]:  # done talking: start a clean round so a follow-up is heard on its own
                asyncio.get_running_loop().call_later(0.7, WAKE.finish)
            await send({"type": "speaking", "on": speaking})
        if LISTENER.active or speaking:
            await send({"type": "level", "v": LISTENER.level if LISTENER.active else PLAYER.level})


# ---------------- camera vision ----------------
CAM_WAIT = {}


async def cam_frame(anno=True, max_w=1024):
    """A frame of the camera view exactly as on screen (from the UI), as {"data","w","h"} or {"error"}."""
    rid = uuid.uuid4().hex[:8]
    fut = asyncio.get_running_loop().create_future()
    CAM_WAIT[rid] = fut
    try:
        await send({"type": "cam_snap", "id": rid, "anno": anno, "maxW": max_w})
        return await asyncio.wait_for(fut, 4)
    except asyncio.TimeoutError:
        return {"error": "the camera view did not answer (is Zenith's window open?)"}
    finally:
        CAM_WAIT.pop(rid, None)


LIVE = {"goal": "", "task": None, "ticks": 0}


async def live_set(on, goal=""):
    t = LIVE["task"]
    if t and not t.done() and t is not asyncio.current_task():
        t.cancel()
    LIVE["task"] = None
    if on:
        LIVE.update(goal=goal or LIVE["goal"] or "help the user with what they are doing", ticks=0)
        LIVE["task"] = asyncio.create_task(live_loop())
        await send({"type": "eye", "mode": "live"})
        log("live on:", LIVE["goal"])
    else:
        await send({"type": "eye", "mode": ""})
        log("live off")


async def live_loop():
    """Look, answer, look, answer: a fresh frame goes to Claude whenever Zenith is free (not thinking, talking or
    listening to you). Claude replies SKIP when nothing is worth saying, so it only speaks when it helps."""
    await asyncio.sleep(1.0)
    while True:
        while BRAIN.lock.locked() or PLAYER.busy() or LISTEN_BUSY or LISTENER.active:
            await asyncio.sleep(0.25)
        await asyncio.sleep(1.2)  # a beat after it last spoke, so you can act on what it said
        if BRAIN.lock.locked() or PLAYER.busy() or LISTEN_BUSY or LISTENER.active:
            continue
        f = await cam_frame(True, 896)
        if f.get("error"):
            await asyncio.sleep(2)
            continue
        LIVE["ticks"] += 1
        if LIVE["ticks"] > 150:  # about ten minutes: don't run up a bill if it's forgotten
            await emit({"type": "say", "text": "I'll stop watching now. Ask me again anytime."})
            await live_set(False)
            return
        recap = ""
        if LIVE["ticks"] % 40 == 0:  # every 40 frames start a fresh session (images pile up), keeping a recap
            await BRAIN.reset()
            recap = (" You were just saying: " + " ".join(LIVE.get("said", []))[-600:]) if LIVE.get("said") else ""
            recap += " Live mode is still on (stop it with live_view off)."
        await BRAIN.ask(f"[LIVE frame {LIVE['ticks']}]{recap} Goal: {LIVE['goal']}. Newest camera frame attached (your "
                        "annotations drawn in). One short sentence if useful, otherwise exactly SKIP.", images=[f["data"]])


async def stop_all():
    global GEN
    GEN += 1
    PLAYER.stop()
    LISTENER.stop()
    await BRAIN.interrupt()


LAST_SAID = []  # recent things Zenith said, to drop transcripts of its own voice


def said_by_zenith(text):
    """Zenith said its own name just now (e.g. "Zenith's panel is open"): hearing that is not you calling it."""
    if time.time() - LAST_SPOKE[0] > 4:
        return False
    t = re.sub(r"[^a-z ]", "", text.lower())
    return any(len(t) > 6 and (t in re.sub(r"[^a-z ]", "", s.lower())) for s in LAST_SAID[-4:])


def is_echo(text):
    """Did the mic just hear Zenith's own voice? Only counts while Zenith is speaking or just stopped (3 s), and
    a command you give (like "play some music") is never an echo, even if Zenith said those words earlier."""
    import difflib
    if time.time() - LAST_SPOKE[0] > 3:
        return False
    t = text.lower().strip(" .!?")
    try:
        if fast.match(text, False):
            return False
    except Exception:
        pass
    return any(difflib.SequenceMatcher(None, t, s.lower()).ratio() > 0.6 or (len(t) > 12 and t in s.lower())
               for s in LAST_SAID)


LAST_SPOKE = [0.0]

# ---------------- undo (#25): the last few things Zenith did, and how to take each back ----------------
UNDO = []  # (time, label, async fn)


def push_undo(label, fn):
    UNDO.append((time.time(), label, fn))
    del UNDO[:-10]


async def do_undo():
    while UNDO:
        at, label, fn = UNDO.pop()
        if time.time() - at > 15 * 60:
            continue
        try:
            await fn()
        except Exception as e:
            log("undo failed", repr(e))
            await emit({"type": "say", "text": "I couldn't undo that one."})
            return
        await send({"type": "ack", "icon": "↶", "text": "Undone"})
        await emit({"type": "say", "text": f"Undone. I {label}."})
        return
    await emit({"type": "say", "text": "There's nothing recent to undo."})


# ---------------- follow-up mode (#23): after an answer, keep listening a few seconds without the name ----------------
FOLLOW = {"armed": 0.0, "shown": False}
FOLLOW_S = 8.0
NOT_A_FOLLOWUP = re.compile(r"^\W*(?:thanks?|thank you|thx|ok(?:ay)?|cool|great|nice|got it|alright|all right|perfect|awesome|"
                            r"good|fine|sure|hmm+|uh+|um+|wow|right|yeah|yep)(?: (?:you|zenith|thanks|thank you|so much|man))*\W*$", re.I)


def echo_like(text):
    """Mostly Zenith's own recent words (its voice heard back through the mic, even garbled)?"""
    words = re.findall(r"[a-z']+", (text or "").lower())
    if not words:
        return True
    mine = set(re.findall(r"[a-z']+", " ".join(LAST_SAID[-6:]).lower()))
    return sum(w in mine for w in words) / len(words) >= 0.5


def follow_open():
    if not FOLLOW["armed"] or PLAYER.busy() or LISTENER.active or (BRAIN and BRAIN.lock.locked()) \
            or (SPOTIFY and SPOTIFY.playing) or not brain_mod.settings().get("follow_up", False):
        return False
    return time.time() - max(LAST_SPOKE[0], FOLLOW["armed"]) < FOLLOW_S


async def follow_loop():
    """Tells the UI while a follow-up can be spoken without the name."""
    while True:
        await asyncio.sleep(0.25)
        on = follow_open()
        if on != FOLLOW["shown"]:
            FOLLOW["shown"] = on
            if not on and FOLLOW["armed"] and time.time() - max(LAST_SPOKE[0], FOLLOW["armed"]) >= FOLLOW_S:
                FOLLOW["armed"] = 0.0
            await send({"type": "follow", "on": on, "secs": FOLLOW_S})


WAKE_RE = None
START_RE = re.compile(r"^\W*(?:he's\s+in\s+it|(?:hey|hi|ok|okay)[\s,]+in\s+it)\b[\s,.!?:-]*|^\W*(?:(?:hey|hi|ok|okay)[\s,]+)?(?:seen\s+it|scene\s+it|seenith|seen\s+if|sin\s+it|zen|zane\s+it|senate|xena|zenna|seneth)\b[\s,.!?:-]*", re.I)


def wake_match(text):
    """The name can be anywhere: 'Zenith, open YouTube' / 'open YouTube, Zenith' / 'can you, Zenith, open YouTube'
    -> 'open YouTube' (name and a leading 'hey' dropped); 'Zenith.' -> ''; no name said -> None.
    Speech engines sometimes hear the name as zenit/xenith/senith, so those count too."""
    import re
    global WAKE_RE
    if WAKE_RE is None:
        # forgiving on purpose: any z/s/x + e + n + vowel + t/th sound (zenith, zenit, senith, xeneth, zeenath,
        # zennith...), "zen it(h)", "the nith", "zenix". Real words like "sent" or "senate" don't match.
        WAKE_RE = re.compile(r"(?:\b(?:hey|hi|ok|okay|yo|oh|a)[\s,]+)?\b(?:[zsx]h?e{1,2}n{1,2}[aeiouy][tθ]h?|zen[\s-]+(?:it|ith|eth|ath)|the\s+nith|zenix|zenif)(?:'s|s)?\b[\s,.!?:-]*"
                             r"|(?:\b(?:hey|hi|ok|okay)[\s,]+)?\b(?:zen[a-z]{1,4}|xen[a-z]{1,3})\b[\s,.!?:-]*"
                             r"|\b(?:hey|hi|ok|okay)[\s,]+(?:zen|xen)\b[\s,.!?:-]*"
                             r"|(?<=[.!?]\s)zen\b[\s,.!?:-]*"
                             # it often picks a first name instead: "Zander, open...", "Hey Xander, ..." (not Zain or Zayn)
                             r"|(?:^\W*|(?<=[.!?]\s))(?:(?:hey|hi|ok|okay)[\s,]+)?(?!zain|zayn|zone|zinc)[zx][a-z]{1,3}n[a-z]{0,4},\s*",
                             re.I)
    if not WAKE_RE.search(text):
        # at the very start of what you said, also accept what the recognizer turns the name into
        # ("Seen it, what time is it" / "Scene it" / "Zen, open YouTube"); mid-sentence these stay ordinary words
        m = START_RE.match(text)
        if not m:
            return None
        return re.sub(r"\s+", " ", text[m.end():]).strip(" ,.!?:-")
    rest = WAKE_RE.sub(" ", text, count=1)
    return re.sub(r"\s+", " ", rest).strip(" ,.!?:-")


def after_name(text, live):
    """The live words had the name, the final text spells it some other way ("Hey, Seneth's what's the time"): the command
    is whatever follows the word standing where the name was. Never lose what you said."""
    import difflib
    words = text.split()
    best, at = 0.0, None
    for i, w in enumerate(words):
        c = re.sub(r"[^a-z]", "", w.lower())
        r = difflib.SequenceMatcher(None, c, "zenith").ratio() if c else 0
        if r > best:
            best, at = r, i
    if best < 0.45:  # nothing like it: skip as many words as came before the name in the live text
        m = WAKE_RE.search(live) or START_RE.match(live)
        at = len(live[:m.start()].split()) if m else 0
        if re.match(r"(?:hey|hi|ok|okay)\W*$", words[at] if at < len(words) else "", re.I):
            at += 1
    return " ".join(words[at + 1:]).strip(" ,.!?:-")


STOP_WORDS = re.compile(r"(?:no |ok(?:ay)? |please |just )*(?:stop|stop it|stop talking|shut up|quiet|be quiet|never ?mind|enough|cancel)"
                        r"(?: (?:please|now|stop|it))*", re.I)


async def wake_loop():
    """Always-on, fully local: everything you say is transcribed on your Mac, but Zenith only responds when the
    sentence has "Zenith" in it (anywhere). Everything else is ignored and never leaves the Mac.
    Paused while Zenith is speaking or already listening for a command. Self-healing: an error in one round is
    logged and the next round starts, and if the loop ever dies it is restarted."""
    await asyncio.sleep(3)
    while True:
        try:
            await wake_round()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log("wake round error (recovering):", repr(e))
            await asyncio.sleep(1)


APPLE_RESTART = [0.0]
LAST_NAME = [0.0]  # when the name was last acted on: the next round starts with the same second and a half of sound


SENTENCE = re.compile(r"(?<=[.!?…])\s+")
JUST_POLITE = re.compile(r"\W*(?:please|now|okay|ok|thanks|thank you|quickly|right now|for me)?\W*", re.I)


def is_instant(text):
    try:
        return bool(fast.match(text, BRAIN.panel_open if BRAIN else False))
    except Exception:
        return False


def own_words(cmd):
    """You asked, and someone kept talking behind you: an instant command is just its own sentence. Several requests
    in a row ("Open YouTube. Turn it up.") all stay."""
    parts = SENTENCE.split(cmd.strip(), 1)
    if len(parts) == 2 and is_instant(parts[0]) and not wakeword.request(parts[1]):
        return parts[0]
    return cmd


def command_in(text):
    """What you asked for, from a sentence with the name in it. People talk around you, so it is what follows the name;
    only when nothing does ("play some music, Zenith") is it the sentence that led up to it."""
    found = list(WAKE_RE.finditer(text)) or [m for m in [START_RE.match(text)] if m]
    if not found:
        return ""
    m = next((x for x in reversed(found) if not JUST_POLITE.fullmatch(text[x.end():])), found[-1])
    after = text[m.end():].strip(" ,.!?:-")
    before = SENTENCE.split(text[:m.start()].strip())[-1].strip(" ,.!?:-")
    if JUST_POLITE.fullmatch(after):
        ended = re.search(r"[.!?…]\s*$", text[:m.start()])  # a finished sentence before the name may be somebody else's
        return wakeword.request(before) or ("" if ended else before)
    if wakeword.request(before) and not wakeword.request(after) and not SENTENCE.search(text[m.start():m.end()]):
        return f"{before} {after}"  # "play lofi beats, Zenith, on Spotify"
    rest = text[m.end():].strip(" ,:-")
    last = found[-1]
    if last is not m and JUST_POLITE.fullmatch(text[last.end():]):  # "open settings, Zenith" said with the name twice
        rest = text[m.end():last.start()].strip(" ,:-")
    return own_words(rest)


def name_command(text, tail):
    """Only the name's sound was caught, not its spelling. tail: what was said right after it. Returns the command,
    or '' when nobody asked for anything (people talking in the room)."""
    cmd = wakeword.request(wake_match(tail or "") or tail)
    if not cmd and len((tail or "").split()) <= 1:  # "play some music, Zenith": the request came first
        cmd = wakeword.request(SENTENCE.split((text or "").strip())[-1])
    if not cmd:  # the name was placed a little late: an instant command anywhere in it is still yours
        cmd = next((p.strip() for p in re.split(r"[.!?,…]+\s*", text or "") if len(p.split()) > 1 and is_instant(p)), "")
    return own_words(cmd)


async def wake_round():
    if APPLE.available() and APPLE.p is not None and APPLE.p.poll() is not None and time.time() - APPLE_RESTART[0] > 30:
        APPLE_RESTART[0] = time.time()  # the speech helper exited: bring it back (Whisper covers the gap)
        log("restarting Apple speech helper")
        APPLE.start()
    global NAME_EAR
    if True:
        s = brain_mod.settings()
        if not s.get("wake_word", True) or LISTENER.active:
            await asyncio.sleep(0.3)
            return
        speaking = PLAYER.busy()
        clean = time.time() - WAKE_MIC.clean_at < 0.5  # the speakers' sound is being removed: no echo to avoid
        if not speaking and not clean and time.time() - LAST_SPOKE[0] < 0.8:  # the room still rings with Zenith's last words
            await asyncio.sleep(0.2)
            return
        loop = asyncio.get_running_loop()
        hit = {"on": False, "text": ""}
        # Zenith's own name in what it is saying right now must not wake it
        own_name = speaking and any(wake_match(x) is not None for x in LAST_SAID[-2:])
        apple = APPLE.ok() and not LISTEN_BUSY
        # just answered: a follow-up needs no "Zenith". Only a round that began after Zenith went quiet can take one,
        # so the tail of its own voice is never mistaken for you
        if FOLLOW["armed"] and SPOTIFY is not None:
            await SPOTIFY.state()  # is music on? lyrics must never pass for a follow-up
        follow = follow_open() and not speaking and time.time() - LAST_SPOKE[0] > 0.6
        follow_ok = follow
        if NAME_EAR is None:
            NAME_EAR = await asyncio.to_thread(wakeword.Spotter, log)
        NAME_EAR.begin()
        said_name = time.time() - LAST_SPOKE[0] < 2.5 and any(wake_match(x) is not None for x in LAST_SAID[-2:])

        def name_heard(at):  # the sound of the name, whatever the recognizer makes of it
            if hit.get("name") or own_name or said_name:
                return
            if at < 1.5 * 16000 and time.time() - LAST_NAME[0] < 3:
                return  # the same "Zenith" again, from the start of this round's sound
            hit["name"] = at
            if hit["on"]:
                return
            hit["busy"] = PLAYER.busy() or BRAIN.lock.locked()
            hit["on"], hit["named"] = True, time.time()
            WAKE.heard_at = time.time()
            WAKE.end_after = 2.5
            loop.call_soon_threadsafe(lambda: asyncio.ensure_future(wake_now("(sound)")))

        def feed(samples):
            if apple:
                APPLE.feed(samples)
            at = NAME_EAR.feed(samples)
            if at:
                name_heard(at)

        def heard(t):
            try:
                _heard(t)
            except Exception as e:
                log("wake partial error", repr(e))

        def _heard(t):  # Apple's live words, as you speak: react the instant the name appears
            if not t:
                return
            WAKE.heard_at = time.time()
            hit["text"] = t
            if SPOTIFY is not None and SPOTIFY.playing:
                hit["music"] = True
            if not hit["on"]:
                hit["busy"] = PLAYER.busy() or BRAIN.lock.locked()
            if hit["on"]:  # keep judging whether you're done as the words come in
                rest = wake_match(t)
                if rest is None and hit.get("named") and WAKE.last_voice - hit["named"] < 0.3:
                    rest = ""  # nothing said since the name yet
                WAKE.end_after = 2.5 if rest == "" else 1.7 if UNFINISHED.search(t) else 0.8
                if rest:  # you're done and someone else is talking on: answer now instead of waiting for the room
                    m = WAKE_RE.search(t)
                    said = t[m.end():].strip() if m else ""
                    if own_words(said) != said and len(said[len(own_words(said)):].split()) >= 3:
                        WAKE.finish()
                return
            if clean and hit["busy"] and STOP_WORDS.fullmatch(re.sub(r"[^a-z ]", "", t.lower()).strip()):
                hit["on"] = hit["stop"] = True  # while it talks, a plain "stop" is enough
                loop.call_soon_threadsafe(lambda: asyncio.ensure_future(stop_all()))
                WAKE.finish()
                return
            if own_name or said_by_zenith(t) or is_echo(t):
                return
            if wake_match(t) is None:
                if not (follow_ok and follow_open() and len(t.split()) >= 2 and not NOT_A_FOLLOWUP.match(t) and not echo_like(t)):
                    return
                hit["follow"] = True
                FOLLOW["armed"] = 0.0
                hit["on"] = True
                WAKE.end_after = 2.2 if UNFINISHED.search(t) else 1.1
                loop.call_soon_threadsafe(lambda: asyncio.ensure_future(wake_now(t)))
                return
            hit["on"] = True
            # name heard: finish as soon as you pause; just the name so far, so wait for the command
            WAKE.end_after = 2.5 if wake_match(t) == "" else 1.7 if UNFINISHED.search(t) else 0.8
            loop.call_soon_threadsafe(lambda: asyncio.ensure_future(wake_now(t)))

        if apple:
            APPLE.on_partial = heard
            await asyncio.to_thread(APPLE.begin)  # never block the app while waiting for the recognizer
        try:
            # while Zenith talks, only a clearly louder voice than its own echo counts for the old path
            audio = await asyncio.to_thread(WAKE.record, False, 8.0 if speaking else 12.0, 30.0, 1.2,
                                            0.03 if speaking and not clean else 0.004, feed, 0.15, WAKE_MIC)
        except Exception as e:
            if apple:
                APPLE.cancel()
            log("wake mic", repr(e))
            await asyncio.sleep(2)
            return
        if audio is None or LISTENER.active or WAKE.cancelled:
            if apple:
                APPLE.cancel()
            if hit["on"]:
                asyncio.create_task(unduck_music())
            return
        text = None
        if apple:
            text = await asyncio.to_thread(APPLE.end, 2.5)
            if hit.get("stop"):
                await send({"type": "status", "text": "READY"})
                asyncio.create_task(unduck_music())
                return
            if hit.get("named") and wake_match(text or "") is None and wake_match(hit["text"]) is None:
                tail = await asyncio.to_thread(APPLE.transcribe, audio[max(0, hit["name"] - 8800):], 2.5)
                cmd = name_command(text, tail)
                log("name by sound:", repr(text), "->", repr(tail), "->", repr(cmd))
                text = "Zenith, " + cmd
            elif hit["on"] and not hit.get("follow"):
                if not text:
                    text = hit["text"]
                elif wake_match(text) is None:
                    text = "Zenith, " + after_name(text, hit["text"])
        if not text and not hit["on"]:
            text = await asyncio.to_thread(voice.transcribe_array, audio)
        elif hit.get("named") and not apple:  # Whisper only: just the part after the name
            tail = await asyncio.to_thread(voice.transcribe_array, audio[max(0, hit["name"] - 8800):])
            text = "Zenith, " + name_command("", tail)
        rest = wake_match(text) if text else None
        if rest is None and text and (hit.get("follow") or (follow_ok and not hit["on"] and len(text.split()) >= 2
                                                            and not NOT_A_FOLLOWUP.match(text) and not is_echo(text)
                                                            and not echo_like(text)
                                                            and not said_by_zenith(text))):
            rest = text.strip()  # a follow-up question, no name needed
            hit["follow"] = True
            FOLLOW["armed"] = 0.0
        if rest and not hit.get("follow"):
            rest = command_in(text)
        if not hit["on"] and (rest is None or is_echo(text) or said_by_zenith(text) or LISTEN_BUSY):
            return
        if rest is None:
            rest = ""
        LAST_NAME[0] = time.time()
        log("follow-up" if hit.get("follow") else "wake", repr(text))
        if rest.lower().strip(" .!") in ("stop", "cancel", "never mind", "nevermind", "shut up", "quiet", "be quiet"):
            await stop_all()
            if hit.get("busy"):
                asyncio.create_task(unduck_music())
            else:  # Zenith was quiet, so "stop" means the music: leave it paused
                await duck_music()
                DUCKED[0] = False
            await send({"type": "status", "text": "READY"})
            return
        if rest:  # "Zenith, open YouTube" / "Zenith, weather": the command came with it
            if PLAYER.busy() or BRAIN.lock.locked():
                await stop_all()
            await send({"type": "heard", "text": rest})

            async def run(cmd=rest):
                await duck_music()  # usually already paused by wake_now
                try:
                    await handle(cmd)
                finally:
                    await unduck_music()
            asyncio.create_task(run())
            await asyncio.sleep(0.6)  # let the reply start; the loop itself pauses while Zenith speaks
        elif hit["on"]:  # "Zenith" and then nothing: go quiet again, no reply
            await send({"type": "heard", "text": ""})
            await send({"type": "status", "text": "READY"})
            asyncio.create_task(unduck_music())
        else:  # the name only showed up in the final text: listen for the command
            if PLAYER.busy() or BRAIN.lock.locked():
                await stop_all()
            await send({"type": "wake"})
            await do_listen(False)


async def wake_now(t):
    """The name was just heard mid-sentence: cut Zenith off and show it's listening right away,
    before you've even finished talking."""
    log("wake (live)", repr(t))
    asyncio.create_task(duck_music())  # the music stops the moment you say the name
    if PLAYER.busy() or BRAIN.lock.locked():
        await stop_all()
    await send({"type": "wake"})


LISTEN_BUSY = False


async def do_listen(manual, target=None):
    global GEN, LISTEN_BUSY
    # one listen at a time: wake word, palm and space can fire together, and both would hear the same words
    if target:  # a window you just drew (or its mic): wait for the current listen to end instead of dropping it
        for _ in range(120):
            if not (LISTENER.active or LISTEN_BUSY):
                break
            await asyncio.sleep(0.1)
    if LISTENER.active or LISTEN_BUSY:
        if target:
            await AGENTS.ui(target, "heard", text="")
        return
    LISTEN_BUSY = True
    LISTEN_TARGET[0] = target
    try:
        await _do_listen(manual, target)
    except Exception as e:
        log("listen error (recovered):", repr(e))
        await send({"type": "status", "text": "READY"})
    finally:
        APPLE._release()  # never leave the speech engine locked, or every later listen waits on it
        LISTEN_BUSY = False
        LISTEN_TARGET[0] = None


# a sentence that isn't finished yet: keep listening through the pause
UNFINISHED = re.compile(r"(?:\b(?:and|or|but|so|the|a|an|to|of|for|with|in|on|at|my|your|is|are|um|uh|uhh|umm|like|then|that|which|about|from|if|because|me|i|it's|what|how|can you|could you|please)|,)\s*$", re.I)


LISTEN_TARGET = [None]  # the agent window the current listen is for (its live words go there)


async def live_captions(listener, rec=None):
    """While you speak: stream the audio to Apple's recognizer (live words under the waveform, final text the
    instant you stop). Without it, show Whisper's guesses every 0.6 s as before."""
    if APPLE.ok() and rec is not None:
        loop = asyncio.get_running_loop()
        APPLE.on_partial = lambda t: loop.call_soon_threadsafe(
            lambda: asyncio.ensure_future(send({"type": "partial", "text": t, "target": LISTEN_TARGET[0]})))
        APPLE.begin()
        sent = 0
        try:
            while True:
                chunks = listener.live
                n = len(chunks)
                if n > sent:
                    APPLE.feed(np.concatenate(chunks[sent:n]))
                    sent = n
                if rec.done():
                    chunks = listener.live
                    if len(chunks) > sent:
                        APPLE.feed(np.concatenate(chunks[sent:]))
                    return len(chunks)
                await asyncio.sleep(0.1)
        except asyncio.CancelledError:
            return sent
    last = 0
    while listener.active:
        await asyncio.sleep(0.6)
        if not listener.spoke or len(listener.live) == last:
            continue
        last = len(listener.live)
        try:
            audio = np.concatenate(list(listener.live))
            words = await asyncio.to_thread(voice.transcribe_array, audio)
        except Exception:
            continue
        if words and listener.active:
            await send({"type": "partial", "text": words, "target": LISTEN_TARGET[0]})
    return None


async def _do_listen(manual, target=None):
    global GEN
    WAKE.stop()  # the wake listener must not also grab this command
    if target:  # talking to a window: hush Zenith's voice, but let the main brain keep working
        PLAYER.stop()
        await AGENTS.ui(target, "listening")
    elif PLAYER.busy() or BRAIN.lock.locked():  # barge in: talking over Zenith interrupts it
        await stop_all()
    for _ in range(40):  # let the speaker go fully quiet before the mic opens, so it can't hear itself
        if not PLAYER.busy():
            break
        await asyncio.sleep(0.05)
    await send({"type": "status", "text": "LISTENING"})
    apple = APPLE.ok()
    if not apple:
        await duck_music()
    try:
        LISTENER.live = []
        if apple:
            # Apple hears every block the moment it's recorded; its live words also decide when you've finished:
            # a pause after a complete thought ends quickly, a pause mid-sentence ("open the... um") waits for you
            loop = asyncio.get_running_loop()

            def heard(t):
                if not t:
                    return
                LISTENER.heard_at = time.time()
                LISTENER.end_after = 1.7 if UNFINISHED.search(t) else 0.8
                if not DUCKED[0]:  # the music pauses once you speak, not when a hand happens to go up
                    loop.call_soon_threadsafe(lambda: asyncio.ensure_future(duck_music()))
                loop.call_soon_threadsafe(lambda: asyncio.ensure_future(
                    send({"type": "partial", "text": t, "target": LISTEN_TARGET[0]})))
            APPLE.on_partial = heard
            await asyncio.to_thread(APPLE.begin)
            # the always-open mic, with a short rewind: words you start before the mic "opens" are kept
            audio = await asyncio.to_thread(LISTENER.record, manual, 30.0, 5.0, 1.2, 0.004, APPLE.feed, 0.2,
                                            WAKE_MIC, 0.6)
            sent = 0
        else:
            rec = asyncio.ensure_future(asyncio.to_thread(LISTENER.record, manual))
            cap = asyncio.create_task(live_captions(LISTENER, rec))
            audio = await rec
            sent = await cap  # returns once the recording has ended and all audio was streamed
    except Exception as e:
        log("mic", e)
        APPLE.cancel()
        await send({"type": "error", "text": f"Microphone: {e}"})
        await send({"type": "status", "text": "READY"})
        return
    if audio is None or len(audio) < 16000 * 0.3:
        if sent is not None:
            APPLE.cancel()
        asyncio.create_task(unduck_music())
        await send({"type": "heard", "text": ""})
        await send({"type": "status", "text": "READY"})
        return
    await send({"type": "status", "text": "TRANSCRIBING"})
    text = None
    if sent is not None:  # Apple has been listening along: its answer is nearly instant
        text = await asyncio.to_thread(APPLE.end)
        if not text:
            log("apple stt gave nothing, using Whisper")
    if not text:
        text = await asyncio.to_thread(voice.transcribe_array, audio)
    log("heard", text)
    if not text or text.lower().strip(" .!") in ("you", "thank you", "thanks for watching") or is_echo(text):
        asyncio.create_task(unduck_music())
        await send({"type": "heard", "text": ""})
        await send({"type": "status", "text": "READY"})
        return
    rest = wake_match(text)
    if rest:  # "Zenith, open YouTube" said after the palm: drop the name
        text = rest
    await send({"type": "heard", "text": text})
    if target:  # the task (or answer) for a window you drew
        asyncio.create_task(unduck_music())
        await AGENTS.ui(target, "heard", text=text)
        asyncio.create_task(AGENTS.start(target, text))  # don't hold the mic while the window works
        await send({"type": "status", "text": "READY"})
        return

    async def run():
        try:
            await handle(text)
        finally:
            await unduck_music()
    # Claude answers in the background: the mic (and the wake word) are free again the moment you stop talking
    asyncio.create_task(run())


async def handle(text):
    """Instant local commands first (milliseconds); everything else goes to Claude."""
    t0 = time.time()
    FOLLOW["armed"] = 0.0  # a new request: the follow-up window belongs to its answer, not the last one
    w = AGENTS.match_confirm(text)
    if w:  # "Send those out": the go-ahead a window is waiting for
        log("confirm ->", w.id, repr(text))
        await send({"type": "status", "text": "READY"})
        asyncio.create_task(w.follow_up("CONFIRMED: " + text))
        return
    # only an explicit "stop watching / stop live": "I'm done" belongs to Claude (e.g. "explain the trick now")
    if LIVE["task"] and re.fullmatch(r"(?:ok(?:ay)? |please )?(?:stop|quit|end|exit) (?:watching|looking|live(?: mode)?|the live mode)(?: (?:me|now|please))*[.!]?", text.strip().lower()):
        await live_set(False)
        await emit({"type": "anno", "shapes": [], "replace": True})
        await emit({"type": "say", "text": "Stopped watching."})
        return
    r = extras.routine_for(text)
    if r:  # "good morning", "focus mode": a routine (#26)
        await run_routine(r)
        return
    aw = AGENTS.asking_window()
    if aw:  # a window asked you something: your answer goes to that window, unless it's a plain command
        try:
            cmd = fast.match(text, BRAIN.panel_open)
        except Exception:
            cmd = None
        if not cmd and not NEW_WINDOW.match(text.strip()):
            log("answer ->", aw.id, repr(text))
            await send({"type": "status", "text": "READY"})
            asyncio.create_task(aw.follow_up(text))
            return
    if SPOT_PICK and time.time() - SPOT_PICK["at"] < 45:  # Zenith just asked "which playlist?"
        try:
            cmd = fast.match(text, BRAIN.panel_open)
        except Exception:
            cmd = None
        # a real command ("next song", "open gmail") is not an answer: drop the question and just do it
        item = None if cmd and cmd[0][:2] != ("spotify", "play_name") else pick_playlist(text, SPOT_PICK["items"])
        if not item:
            SPOT_PICK.clear()
            await send({"type": "spotify_pick_close"})
        if item:
            SPOT_PICK.clear()
            await spotify_play(item)
            await emit({"type": "done"})
            log(f"spotify pick {text!r} -> {item['name']}")
            return
    m = NEW_WINDOW.match(text.strip())
    if m and m.group(1).strip():  # "Zenith, in a new window, find ..." : a parallel agent window
        wid = "w" + uuid.uuid4().hex[:6]
        AGENTS.new(wid)
        await send({"type": "agent_spawn", "id": wid})
        await AGENTS.start(wid, m.group(1).strip())
        await send({"type": "status", "text": "READY"})
        return
    try:  # the whole sentence may be one instant command ("open youtube and search lofi beats")
        whole = fast.match(text, BRAIN.panel_open)
    except Exception:
        whole = None
    parts = split_requests(text) if not whole else [text]
    if len(parts) > 1:  # "play some music, check my email and give me today's tasks": several requests at once
        quick, rest = [], []
        for p in parts:
            try:
                a = fast.match(p, BRAIN.panel_open)
            except Exception:
                a = None
            if a and a[0][:2] == ("spotify", "pick") and spot_last().get("href"):
                a = [("spotify_last",)]  # no "which playlist?" mid-sentence: carry on with your last one
            (quick.extend(a) if a else rest.append(p))
        if quick:
            log(f"split {parts} -> instant {quick}, Claude: {rest}")
            await run_fast(quick, t0, text, done=not rest)
            if rest:
                await BRAIN.ask(" and ".join(rest))
                FOLLOW["armed"] = time.time()
            return
    try:
        actions = fast.match(text, BRAIN.panel_open)
    except Exception as e:
        log("fast match error", e)
        actions = None
    if not actions:
        await BRAIN.ask(text)
        FOLLOW["armed"] = time.time()
        return
    await run_fast(actions, t0, text)


SPLIT_RE = re.compile(r"\s*(?:,\s*(?:and\s+(?:then\s+)?|then\s+)?|;\s*|\s+and\s+then\s+|\s+and\s+(?=(?:also\s+)?(?:check|give|open|show|play|tell|read|find|write|set|start|close|pause|stop|search|what|make|put|list)\b))", re.I)


def split_requests(text):
    """One sentence with several requests -> its parts. Plain sentences stay whole."""
    parts = [p.strip(" .") for p in SPLIT_RE.split(text.strip()) if p and p.strip(" .")]
    return parts if len(parts) > 1 else [text]


VOL_TASK = [None]  # the volume change under way, so its new level is read after it lands


async def ack_for(actions):
    """What to flash for a command that doesn't speak (#7: never leave the user guessing)."""
    a = actions[-1]
    if a[0] == "osa" and "volume" in a[1]:
        await asyncio.sleep(0.05)
        if VOL_TASK[0]:
            await asyncio.wait([VOL_TASK[0]], timeout=2)
        r = await asyncio.to_thread(fast.subprocess.run, ["osascript", "-e", "get volume settings"], capture_output=True, text=True)
        m = re.search(r"output volume:(\d+).*output muted:(\w+)", r.stdout)
        if m:
            vol, muted = int(m.group(1)), m.group(2) == "true"
            return ("🔇", "Muted") if muted else ("🔈" if vol < 34 else "🔉" if vol < 67 else "🔊", f"{vol}%")
        return ("🔉", "Volume")
    if a[0] == "app":
        return ("↗", f"Opened {a[1]}")
    if a[0] == "spotify":
        return {"pause": ("⏸", "Paused"), "play": ("▶", "Playing"), "next": ("⏭", "Next song"),
                "prev": ("⏮", "Previous song")}.get(a[1])
    if a[0] == "ui":
        ev = a[1]
        if ev.get("type") == "panel":
            return {"close": ("✕", f"Closed {ev.get('name') or ''}".strip()), "close_all": ("✕", "Closed all sites"),
                    "back": ("‹", "Back"), "reload": ("↻", "Reloaded"), "expand": ("⤢", "Expanded"),
                    "shrink": ("⤡", "Smaller")}.get(ev.get("action"))
        if ev.get("type") == "close_all":
            return ("✕", "Cleared")
        if ev.get("type") == "panel_scroll_cmd":
            return ("↓" if ev.get("dy", 0) > 0 else "↑", "Scrolled")
    if a[0] == "stop":
        return ("■", "Stopped")
    return None


async def run_fast(actions, t0, text, done=True):
    spoke = False
    for a in actions:
        kind = a[0]
        if kind == "ui":
            await send(a[1])
            ev = a[1]
            if ev.get("type") == "panel" and ev.get("action") in ("close", "close_all") or ev.get("type") == "close_all":
                async def undo():
                    await send({"type": "reopen"})
                push_undo("brought it back", undo)
        elif kind == "stop":
            await stop_all()
        elif kind == "osa":
            if "volume" in a[1]:  # one call: note the old volume (for undo) and change it
                script = ("set s to get volume settings\n" + a[1] +
                          "\nreturn ((output volume of s) as text) & \",\" & ((output muted of s) as text)")

                async def change(script=script, cmd=a[1]):  # in the background: the command returns at once
                    r = await asyncio.to_thread(fast.subprocess.run, ["osascript", "-e", script], capture_output=True, text=True)
                    m = re.match(r"(\d+),(\w+)", r.stdout.strip())
                    if not m:
                        fast.run_osa(cmd)
                        return
                    vol, muted = m.group(1), m.group(2)

                    async def undo(vol=vol, muted=muted):
                        fast.run_osa(f"set volume output volume {vol}")
                        fast.run_osa(f"set volume output muted {muted}")
                    push_undo(f"put the volume back to {vol} percent", undo)
                VOL_TASK[0] = asyncio.create_task(change())
            else:
                fast.run_osa(a[1])
        elif kind == "app":  # a real Mac app
            await asyncio.to_thread(fast.subprocess.run, ["open", "-a", a[1]], capture_output=True)
        elif kind == "setting":
            old = brain_mod.settings().get(a[1])
            brain_mod.save_settings({a[1]: a[2]})
            await send({"type": "settings", "settings": brain_mod.settings()})

            async def undo(k=a[1], v=old):
                brain_mod.save_settings({k: v})
                await send({"type": "settings", "settings": brain_mod.settings()})
            push_undo("put that setting back", undo)
        elif kind == "say":
            await emit({"type": "say", "text": a[1]})
            spoke = True
        elif kind == "spotify":
            spoke = await spotify_action(*a[1:]) or spoke
        elif kind == "memory":
            mem = brain_mod.load_memory()
            await send({"type": "memory", "items": mem})
            await emit({"type": "say", "text": f"I remember {len(mem)} things about you. Tap the cross on any to forget it."
                        if mem else "Nothing yet. Tell me things worth remembering and I'll keep them."})
            spoke = True
        elif kind == "spotify_last":
            await spotify_play(dict(spot_last()))
        elif kind == "undo":
            await do_undo()
            spoke = True
        else:
            spoke = await run_extra(a) or spoke
    if not done:
        return
    if spoke:
        await emit({"type": "done"})
    else:
        a = await ack_for(actions)
        if a:
            await send({"type": "ack", "icon": a[0], "text": a[1]})
        await send({"type": "status", "text": "READY"})
    log(f"fast {text!r} in {(time.time() - t0) * 1000:.0f} ms")


# ---------------- batch B/C instant actions ----------------
async def say(text):
    await emit({"type": "say", "text": text})


async def run_extra(a):
    """Instant local actions: timers, to-dos, brief, calendar, models, tour. Returns True if it spoke."""
    kind = a[0]
    if kind == "timer":
        _, secs, label = a
        tid = BRAIN.add_timer(time.time() + secs, label)
        await send({"type": "timers", "items": BRAIN.timer_list()})

        async def undo():
            BRAIN.cancel_timer_id(tid)
            await send({"type": "timers", "items": BRAIN.timer_list()})
        push_undo(f"cancelled the {label.lower()} {'timer' if label == 'Timer' else 'reminder'}", undo)
        if secs >= 3 * 3600 or label not in ("Timer",) and secs > 15 * 60:
            due = time.localtime(time.time() + secs)
            when = time.strftime("%-I:%M %p", due).replace("AM", "a.m.").replace("PM", "p.m.")
            await say(f"Okay, I'll remind you at {when}." if label != "Timer" else f"Timer set, done at {when}.")
        else:
            line = extras.say_duration(secs) + ("" if label == "Timer" else ", " + label.lower()) + ". Starting now."
            await say(line[0].upper() + line[1:])
        return True
    if kind == "timer_cancel":
        want = a[1].lower()
        gone = [(tid, l, due) for tid, (_, l, due) in list(BRAIN.timers.items()) if not want or want in l.lower()]
        for tid, _, _ in gone:
            BRAIN.cancel_timer_id(tid)
        await send({"type": "timers", "items": BRAIN.timer_list()})
        if not gone:
            await say("No timer like that is running." if BRAIN.timers else "No timers are running.")
            return True

        async def undo(gone=gone):
            for _, l, due in gone:
                if due > time.time():
                    BRAIN.add_timer(due, l)
            await send({"type": "timers", "items": BRAIN.timer_list()})
        push_undo("restarted it", undo)
        await say("Timer cancelled." if len(gone) == 1 else f"Cancelled {len(gone)} timers.")
        return True
    if kind == "timer_left":
        ts = sorted(BRAIN.timer_list(), key=lambda x: x["left"])
        if not ts:
            await say("No timers are running.")
        else:
            await say(" ".join(f"{'Your timer' if t['label'] == 'Timer' else t['label']}: {extras.say_duration(t['left'])} left." for t in ts[:3]))
        return True
    if kind == "todo":
        op, what = a[1], (a[2] if len(a) > 2 else "")
        items = brain_mod.load_todos()
        if op == "todo_read":
            left = [t["text"] for t in items if not t.get("done")]
            await send({"type": "todos"})
            n = len(left)
            await say(f"You have {n} thing{'s' * (n != 1)} on your list: {extras.spoken_list(left[:6])}." if left
                      else "Your list is clear. Nothing to do.")
            return True
        if op == "todo_add":
            tid = uuid.uuid4().hex[:6]
            items.append({"id": tid, "text": what, "done": False, "at": time.time()})
            brain_mod.save_todos(items)
            await send({"type": "todos"})

            async def undo():
                brain_mod.save_todos([i for i in brain_mod.load_todos() if i["id"] != tid])
                await send({"type": "todos"})
            push_undo(f"took {what} off your list", undo)
            await send({"type": "ack", "icon": "＋", "text": what[:40]})
            await say(f"Added {what}.")
            return True
        it = extras.find_todo(items if op != "todo_done" else [i for i in items if not i.get("done")] or items, what)
        if not it:
            await say(f"I couldn't find {what} on your list.")
            return True
        before = dict(it)
        if op == "todo_remove":
            brain_mod.save_todos([i for i in items if i["id"] != it["id"]])
            msg = f"Removed {it['text']}."
        else:
            it["done"] = op == "todo_done"
            brain_mod.save_todos(items)
            left = sum(1 for i in items if not i.get("done"))
            msg = (f"Done: {it['text']}. " + (f"{left} to go." if left else "That's everything!")) if it["done"] else f"{it['text']} is open again."
        await send({"type": "todos"})

        async def undo(before=before):
            cur = [i for i in brain_mod.load_todos() if i["id"] != before["id"]]
            cur.append(before)
            cur.sort(key=lambda i: i.get("at", 0))
            brain_mod.save_todos(cur)
            await send({"type": "todos"})
        push_undo(f"put {before['text']} back the way it was", undo)
        await say(msg)
        return True
    if kind == "brief":
        if not extras.BRIEF.get("weather") or time.time() - extras.BRIEF["at"] > 3600:
            await extras.refresh_brief()
        if extras.BRIEF.get("weather"):
            await send(extras.BRIEF["weather"])
        await send({"type": "todos"})
        if extras._ICS_CACHE["text"]:
            await show_calendar(0, speak=False)
        await say(extras.compose_brief(brain_mod.settings().get("name") or "", BRAIN.timer_list()))
        FOLLOW["armed"] = time.time()
        return True
    if kind == "calendar":
        await show_calendar(a[1])
        return True
    if kind == "fast_mode":
        s = extras.set_fast_mode(a[1])
        await send({"type": "settings", "settings": s})
        asyncio.create_task(BRAIN.prewarm())
        await say("Fast mode on. Harder questions go to fast Opus, paid from your usage credits." if a[1] else "Fast mode off.")
        return True
    if kind == "model":
        mode = a[1]
        brain_mod.save_settings({"model_mode": mode})
        await send({"type": "settings", "settings": brain_mod.settings()})
        lines = {"auto": "Auto mode. Haiku for quick things, Sonnet when it gets harder.",
                 "fast": "Switched to Haiku. Fastest answers.", "smart": "Switched to Sonnet. Sharper, a touch slower.",
                 "deep": "Switched to Opus. My deepest thinking; answers take longer."}
        await say(lines[mode])
        return True
    if kind == "model_say":
        s = brain_mod.settings()
        mode = s.get("model_mode", "auto")
        last = (BRAIN.turn_model or "").replace("claude-", "").split("-")[0].title()
        await say(f"Auto mode: Haiku for quick things, Sonnet for harder ones{'. Last answer used ' + last if last else ''}."
                  if mode == "auto" else f"I'm on {extras.MODELS[mode][1]}.")
        return True
    if kind == "record_stop":
        if not RECORDER.active():
            await say("I'm not recording right now.")
            return True
        RECORDER.stop()
        return False
    if kind == "tour":
        await send({"type": "tour"})
        await say("Here's a quick tour. Say Zenith anywhere in a sentence. After I answer, just keep talking for a few "
                  "seconds, no name needed. Say undo to take back what I just did, and open settings for everything else.")
        return True
    return False


async def show_calendar(offset, speak=True):
    evs, err = await extras.calendar_day(offset)
    when = "today" if offset == 0 else "tomorrow"
    if err == "none":
        if speak:
            await send({"type": "settings_open", "tab": "calendar"})
            await say("Your calendar isn't connected yet. I've opened the calendar settings: paste your Google "
                      "Calendar's secret iCal address there.")
        return
    if err:
        log("calendar", err)
        if speak:
            await say("I couldn't reach your calendar just now.")
        return
    body = "\n".join(f"- **{'All day' if e['all_day'] else extras.say_clock(e['start'])}** {e['title']}" for e in evs) or "Nothing scheduled."
    await send({"type": "card", "title": f"📅 {when.title()}", "body": body, "id": "calendar"})
    if speak:
        await say(extras.say_events(evs, when))


async def on_recording(kind, detail):
    """The recorder started, saved a video, or failed."""
    await send({"type": "recording", "state": kind, "name": os.path.basename(detail) if kind == "saved" else ""})
    if kind == "saved":
        await send({"type": "ack", "icon": "●", "text": "Recording saved"})
        await say("Recording saved. It's in your Movies folder, under Zenith.")
        await emit({"type": "done"})
    elif kind == "error":
        if re.search(r"declined|permission|not authori[sz]ed|TCC", detail, re.I):
            cu.ask_permission("screen")
            await say("I need Screen Recording permission first. Turn on Zenith in the window I opened, then restart me.")
        else:
            await say("The recording didn't work. Please try again.")
        await emit({"type": "done"})


RECORDER = recorder_mod.Recorder(on_recording, log)

ROUTINE_RAN = {}  # routine id -> date it last ran on its schedule


async def run_routine(r):
    """Run a routine's steps in order, each exactly as if you'd said it. 'say ...' steps are spoken as written."""
    log("routine", r["name"], r["steps"])
    await send({"type": "ack", "icon": "⚡", "text": r["name"]})
    for step in r["steps"]:
        step = step.strip()
        if not step:
            continue
        m = re.match(r"(?:say|speak)\s+(.+)", step, re.I)
        if m:
            await say(m.group(1))
            continue
        m = re.match(r"wait\s+(\d+(?:\.\d+)?)\s*(?:s|sec|secs|seconds?)?$", step, re.I)
        if m:
            await asyncio.sleep(min(60.0, float(m.group(1))))
            continue
        if extras.routine_for(step):  # no routine inside a routine (no loops)
            continue
        await handle(step)
        await asyncio.sleep(0.4)
    await emit({"type": "done"})


async def routine_clock():
    """Runs routines that have a time set (and days, if chosen) once on each such day."""
    while True:
        await asyncio.sleep(20)
        try:
            now = time.localtime()
            hm, today = time.strftime("%H:%M", now), time.strftime("%Y-%m-%d", now)
            for r in extras.load_routines():
                if not r.get("enabled", True) or not r.get("at") or r["at"] != hm:
                    continue
                if r.get("days") and now.tm_wday not in r["days"]:
                    continue
                if ROUTINE_RAN.get(r["id"]) == today:
                    continue
                ROUTINE_RAN[r["id"]] = today
                asyncio.create_task(run_routine(r))
        except Exception as e:
            log("routine clock", repr(e))


async def brief_loop():
    """Keeps the morning brief's weather and calendar fresh, so 'brief me' answers instantly (#19)."""
    await asyncio.sleep(5)
    while True:
        try:
            await extras.refresh_brief()
        except Exception as e:
            log("brief refresh", repr(e))
        await asyncio.sleep(20 * 60)


async def health_loop():
    """The status dots (#24): microphone, speech recognition, Claude, wake word, model."""
    while True:
        try:
            s = brain_mod.settings()
            mic = WAKE_MIC.stream is not None and WAKE_MIC.stream.active
            await send({"type": "health", "mic": bool(mic), "stt": bool(APPLE.ok()), "wake": s.get("wake_word", True),
                        "claude": "error" if BRAIN.last_error else "ok" if BRAIN.client is not None else "off",
                        "claude_err": BRAIN.last_error[:140], "model": extras.model_label(s),
                        "turn_model": (BRAIN.turn_model or "").replace("claude-", ""), "follow": s.get("follow_up", False)})
        except Exception as e:
            log("health", repr(e))
        await asyncio.sleep(3)


# ---------------- Spotify ----------------
SPOT_PICK = {}
SPOT_POLL = None
ORDINALS = {"first": 0, "one": 0, "1": 0, "second": 1, "two": 1, "2": 1, "third": 2, "three": 2, "3": 2,
            "fourth": 3, "four": 3, "4": 3, "fifth": 4, "five": 4, "5": 4, "last": -1}


def pick_playlist(text, items):
    """Which of your playlists did you just name? By name (forgiving) or by position ("the second one")."""
    import difflib
    t = re.sub(r"[^a-z0-9 ]", "", text.lower())
    names0 = [re.sub(r"[^a-z0-9 ]", "", i["name"].lower()) for i in items]
    t0 = re.sub(r"^(?:zenith )?(?:play |put on |um |uh |my |lets go with |go with |i want )+", "", t).strip()
    t0 = re.sub(r" (?:playlist|please|on spotify)$", "", t0).strip()
    if t0 in names0:  # an exact name wins, even one like "The 4"
        return items[names0.index(t0)]
    t = re.sub(r"^(?:zenith )?(?:play |put on |um |uh |the |my |playlist |lets go with |go with |i want )+", "", t).strip()
    t = re.sub(r" (?:playlist|one|please|on spotify)$", "", t).strip()
    if not t or not items:
        return None
    names = [re.sub(r"[^a-z0-9 ]", "", i["name"].lower()) for i in items]
    for i, n in enumerate(names):
        if t == n or (len(t) > 3 and (t in n or n in t)):
            return items[i]
    close = difflib.get_close_matches(t, names, n=1, cutoff=0.6)
    if close:
        return items[names.index(close[0])]
    for w in t.split():
        if w in ORDINALS and ORDINALS[w] < len(items):
            return items[ORDINALS[w]]
    if "liked" in t or "favourite" in t or "favorite" in t:
        return next((i for i in items if i["name"] == "Liked Songs"), None)
    return None


async def music_mic_loop():
    """While music plays, listen through the mic that has the speakers' sound removed: "Zenith" is heard over any song."""
    until, fails, n = 0.0, 0, 0
    while True:
        await asyncio.sleep(0.25)
        try:
            if SPOTIFY is None:
                continue
            n += 1
            if n % 4 == 0:
                await SPOTIFY.state()
            if SPOTIFY.playing or DUCKED[0] or PLAYER.busy() or BRAIN.lock.locked():  # or Zenith is about to talk
                until = time.time() + 10  # not mid-command: it stays a little after the music stops
            # it lowers the mic for everything else on the Mac, so not while your voice is being recorded
            rec = RECORDER is not None and RECORDER.active() and brain_mod.settings().get("rec_mic", True)
            on = time.time() < until and not rec and brain_mod.settings().get("wake_word", True)
            if on and WAKE_MIC.clean is not None and WAKE_MIC.clean.poll() is not None:
                fails += 1
                await asyncio.sleep(min(60, 3 * fails))
            if WAKE_MIC.set_clean(on):
                log("music mic", "on" if on else "off")
        except Exception as e:
            log("music mic", repr(e))


async def spotify_poll():
    """While music is on screen, keep the player card's song, art and progress live."""
    last = None
    while True:
        st = await SPOTIFY.state()
        key = (st.get("title"), st.get("playing"), st.get("pos"))
        if key != last:
            await send({"type": "spotify_state", **st})
            last = key
        await asyncio.sleep(1)


DUCKED = [False]
DUCK_LOCK = asyncio.Lock()  # a resume waits for a pause that is still on its way


async def duck_music():
    """You're about to talk to Zenith: pause Spotify so it can hear you (it resumes when Zenith is done)."""
    async with DUCK_LOCK:
        if SPOTIFY is None or DUCKED[0]:
            return
        try:
            st = await asyncio.wait_for(SPOTIFY.state(), 1.5)
            if st.get("playing") and await SPOTIFY.control("play") == "ok":
                DUCKED[0] = True
                log("music paused while you talk")
        except Exception as e:
            log("duck", e)


async def unduck_music():
    """Resume once Zenith has finished answering, unless you changed the music yourself in the meantime."""
    async with DUCK_LOCK:
        if not DUCKED[0]:
            return
    for _ in range(1200):  # up to 2 minutes for a long answer
        await asyncio.sleep(0.1)
        if not DUCKED[0]:
            return
        if not PLAYER.busy() and not BRAIN.lock.locked() and not LISTENER.active and not LISTEN_BUSY:
            await asyncio.sleep(0.6)
            if PLAYER.busy() or LISTENER.active:
                continue
            break
    if DUCKED[0]:
        DUCKED[0] = False
        st = await SPOTIFY.state()
        if not st.get("playing"):
            await SPOTIFY.control("play")
            log("music resumed")


SPOT_LAST = {}


def spot_last():
    if not SPOT_LAST:
        SPOT_LAST.update(brain_mod.settings().get("spotify_last") or {})
    return SPOT_LAST


async def spotify_show():
    """Bring the player card back (e.g. after it was closed while music kept playing)."""
    global SPOT_POLL
    await send({"type": "spotify_card", "playlist": spot_last() or None})
    if SPOT_POLL is None or SPOT_POLL.done():
        SPOT_POLL = asyncio.create_task(spotify_poll())
    await send({"type": "spotify_state", **(await SPOTIFY.state())})


HINTED = {}


async def spotify_play(item, hint=False):
    global SPOT_POLL
    DUCKED[0] = False
    SPOT_LAST.clear(); SPOT_LAST.update(item)
    brain_mod.save_settings({"spotify_last": {k: item.get(k) for k in ("name", "href", "art")}})  # kept across restarts
    await send({"type": "spotify_card", "playlist": item})
    await emit({"type": "say", "text": f"Playing {item['name']}." + (" Say 'switch playlist' to change it." if hint else "")})
    ok = await SPOTIFY.play(item["href"])
    if SPOT_POLL is None or SPOT_POLL.done():
        SPOT_POLL = asyncio.create_task(spotify_poll())
    if not ok:
        log("spotify: play button not found for", item["href"])
    else:
        await asyncio.sleep(3)
        st = await SPOTIFY.state()
        if st.get("drm") or (st.get("ready") and not st.get("playing")):
            log("spotify: did not start playing", st)


async def spotify_action(op, arg=None):
    """Returns True if it spoke."""
    if op == "show":
        await spotify_show()
        return False
    if op == "open":  # the Spotify icon: the player if something is playing, otherwise pick a playlist
        st = await SPOTIFY.state()
        op = "show" if st.get("playing") or st.get("title") else "choose"
        if op == "show":
            await spotify_show()
            return False
    if op == "stop":  # the player card was closed: the music stops with it
        DUCKED[0] = False
        if (await SPOTIFY.state()).get("playing"):
            await SPOTIFY.control("play")
        return False
    if op in ("pause", "play", "next", "prev") and DUCKED[0]:
        DUCKED[0] = False  # you gave a music command while it was paused for you: that wins
        if op == "pause":
            return False
        if op == "play":
            await SPOTIFY.control("play")
            return False
    if op == "pick" and spot_last().get("href"):  # "play some music": carry on with your last playlist, no question
        await spotify_play(dict(spot_last()), hint=not HINTED.get("switch"))
        HINTED["switch"] = True
        return True
    if op in ("pick", "choose"):
        await send({"type": "status", "text": "SPOTIFY"})
        items = await SPOTIFY.library()
        st = await SPOTIFY.state()
        if not items:
            if st.get("loggedIn") is False or not st.get("ready"):
                await send({"type": "web", "url": SPOTIFY_LOGIN, "title": "Spotify"})
                await emit({"type": "say", "text": "Log in to Spotify once in the panel, then ask me again."})
                SPOTIFY.reload_soon()
            else:
                await emit({"type": "say", "text": "I couldn't find any playlists in your Spotify library."})
            return True
        SPOT_PICK.update(items=items, at=time.time())
        await send({"type": "spotify_pick", "items": items})
        names = [i["name"] for i in items[:4]]
        spoken = ", ".join(names[:-1]) + " or " + names[-1] if len(names) > 1 else names[0]
        await emit({"type": "say", "text": f"Which playlist? {spoken}?"})
        return True
    if op == "play_name":
        items = SPOTIFY.playlists
        if not items and re.search(r"playlist|spotify|songs?|music|album", arg):
            items = await SPOTIFY.library()
        item = pick_playlist(arg, items)
        if item:
            await spotify_play(item)
            return True
        await BRAIN.ask("play " + arg)  # not one of the playlists: let Claude handle it
        return False
    cmd = {"play": "play", "pause": "play", "next": "next", "prev": "prev"}[op]
    st = await SPOTIFY.state()
    if op == "pause" and not st.get("playing") or op == "play" and st.get("playing"):
        return False
    r = await SPOTIFY.control(cmd)
    if r != "ok" and op in ("play", "pause", "next", "prev"):  # Spotify isn't running: fall back to Apple Music
        fast.run_osa({"play": 'tell application "Music" to play', "pause": 'tell application "Music" to pause',
                      "next": 'tell application "Music" to next track',
                      "prev": 'tell application "Music" to previous track'}[op])
    return False


SPOTIFY_LOGIN = "https://accounts.spotify.com/login?continue=https%3A%2F%2Fopen.spotify.com%2F"
NEW_WINDOW = re.compile(r"^\W*(?:(?:hey |ok |okay )?zenith[, ]+)?(?:please )?(?:in |open |make |create |start |spin up )?(?:a )?"
                        r"(?:new (?:window|agent|tab)|(?:an? )?(?:background )?agent|in the background)[,:.]?\s*(?:and |to |that |which |for )?(.+)$", re.I)
BRAIN = None
AGENTS = None
SPOTIFY = None
APPLE = stt_apple.AppleSTT(lambda *a: log(*a))
PLAYER = audio_mod.Player()
LISTENER = audio_mod.Listener()
NAME_EAR = None  # hears the sound of "Zenith", beside the speech recognizer (loaded with the first listen)
WAKE = audio_mod.Listener()
WAKE_MIC = audio_mod.Mic()  # stays open, so the start of "Zenith" is never lost between rounds
PANEL = None


def main_webview():
    try:
        from webview.platforms.cocoa import BrowserView
        return BrowserView.instances[window.uid].webview
    except Exception:
        return None


def set_mini(on):
    """Shrink Zenith into a small orb (top-right) while Claude uses the computer, then restore."""
    if window is None:
        return
    if PANEL is not None:
        PANEL.hide(on)
    try:
        if on:
            sw = 1440
            try:
                import webview
                sw = webview.screens[0].width
            except Exception:
                pass
            window._zenith_prev = (window.width, window.height, window.x, window.y)
            window.resize(300, 96)
            window.move(sw - 320, 40)
            window.on_top = True
        else:
            w, h, x, y = getattr(window, "_zenith_prev", (1280, 780, 80, 60))
            window.on_top = False
            window.resize(w, h)
            window.move(x, y)
    except Exception as e:
        log("mini", e)


def bring_front():
    """Put Zenith's window in front (so Claude's clicks/typing land in its panel)."""
    try:
        import AppKit
        from PyObjCTools import AppHelper
        AppHelper.callAfter(lambda: AppKit.NSApp.activateIgnoringOtherApps_(True))
    except Exception as e:
        log("front", e)


def summon():
    """Global hotkey: bring Zenith forward (un-minimise, restore from mini) and start listening."""
    try:
        import AppKit
        w = AppKit.NSApp.windows()
        for nw in w:
            if nw.isMiniaturized():
                nw.deminiaturize_(None)
        AppKit.NSApp.activateIgnoringOtherApps_(True)
    except Exception as e:
        log("summon", e)
    if loop:
        asyncio.run_coroutine_threadsafe(do_listen(False), loop)


HOTKEY = "⌃⌥Space"


def install_hotkey():
    """Control-Option-Space from anywhere on the Mac summons Zenith and starts listening (needs Accessibility)."""
    import AppKit
    from PyObjCTools import AppHelper
    want = AppKit.NSEventModifierFlagControl | AppKit.NSEventModifierFlagOption
    mask_all = (AppKit.NSEventModifierFlagControl | AppKit.NSEventModifierFlagOption |
                AppKit.NSEventModifierFlagCommand | AppKit.NSEventModifierFlagShift)

    def hit(ev):
        return ev.keyCode() == 49 and (ev.modifierFlags() & mask_all) == want

    def glob(ev):
        if hit(ev):
            summon()

    def local(ev):
        if hit(ev):
            summon()
            return None
        return ev

    def go():
        global _hk
        _hk = (AppKit.NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(AppKit.NSEventMaskKeyDown, glob),
               AppKit.NSEvent.addLocalMonitorForEventsMatchingMask_handler_(AppKit.NSEventMaskKeyDown, local))
        log("hotkey", HOTKEY, "ready")
        keep_app_awake()
    AppHelper.callAfter(go)


_ACTIVITY = []


def keep_app_awake():
    """Zenith must keep working while its window is behind other apps: no App Nap, and its page is never
    frozen for being hidden (that froze commands for minutes until the window came back to the front)."""
    import Foundation
    try:
        pi = Foundation.NSProcessInfo.processInfo()
        opts = Foundation.NSActivityUserInitiatedAllowingIdleSystemSleep | Foundation.NSActivityLatencyCritical
        _ACTIVITY.append(pi.beginActivityWithOptions_reason_(opts, "Zenith listens and acts in the background"))
    except Exception as e:
        log("activity", e)
    wv = main_webview()
    if wv is not None:
        import panel as _p
        _p.keep_awake(wv)
        log("background throttling off")


# ---------- http ----------
async def index(req):
    return web.FileResponse(os.path.join(WEB, "index.html"), headers={"Cache-Control": "no-store"})


async def ws_handler(req):
    ws = web.WebSocketResponse(heartbeat=20)
    await ws.prepare(req)
    sockets.add(ws)
    try:
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            m = json.loads(msg.data)
            t = m.get("type")
            if t == "ask" and m.get("text", "").strip():
                if PLAYER.busy():
                    await stop_all()
                asyncio.create_task(handle(m["text"].strip()))
            elif t == "agent_new":  # a window was just drawn: its first words become its task
                AGENTS.new(m["id"])
                asyncio.create_task(do_listen(False, m["id"]))
            elif t == "agent_listen":
                asyncio.create_task(do_listen(False, m["id"]))
            elif t == "agent_task" and m.get("text", "").strip():
                asyncio.create_task(AGENTS.start(m["id"], m["text"].strip()))
            elif t == "spotify_play" and m.get("item"):
                SPOT_PICK.clear()
                asyncio.create_task(spotify_play(m["item"]))
            elif t == "panel_hide":
                if PANEL is not None:
                    PANEL.hide(bool(m.get("on")), m.get("wid"))
            elif t == "spotify_tracks":
                async def _tracks():
                    await send({"type": "spotify_tracks", "items": await SPOTIFY.tracks(spot_last().get("href"))})
                asyncio.create_task(_tracks())
            elif t == "spotify_track" and m.get("i"):
                DUCKED[0] = False
                asyncio.create_task(SPOTIFY.play_track(m["i"]))
            elif t == "spotify_ctl":
                asyncio.create_task(spotify_action(m.get("cmd", "play")))
            elif t == "cam_frame":
                fut = CAM_WAIT.get(m.get("id"))
                if fut and not fut.done():
                    fut.set_result({k: m.get(k) for k in ("data", "w", "h", "error", "lum") if m.get(k) is not None})
            elif t == "voice_preview":  # onboarding: hear a voice before choosing it
                PLAYER.stop()
                nm = brain_mod.settings().get("name") or ""
                await say_q.put((GEN, {"type": "say", "voice": m.get("voice"),
                                       "text": f"Hi{(' ' + nm) if nm else ''}, I'm Zenith. This is how I'd sound."}))
            elif t == "onboarded":  # setup finished
                nm = brain_mod.settings().get("name") or ""
                await emit({"type": "say", "text": f"All set{', ' + nm if nm else ''}. Say Zenith whenever you need me."})
            elif t == "rec_go":  # countdown over: record with the choices from settings
                s = brain_mod.settings()
                RECORDER.start("screen" if s.get("rec_area") == "screen" else "window", s.get("rec_mic", True),
                               lambda: main_webview().window())
            elif t == "rec_stop":
                RECORDER.stop()
            elif t == "rec_show":
                recorder_mod.reveal(m.get("name"))
            elif t == "routine_run":
                r = next((x for x in extras.load_routines() if x["id"] == m.get("id")), None)
                if r:
                    asyncio.create_task(run_routine(r))
            elif t == "undo":
                asyncio.create_task(do_undo())
            elif t == "memory_forget":
                mem = [x for x in brain_mod.load_memory() if x != m.get("text")]
                brain_mod.save_memory(mem)
                await send({"type": "memory", "items": mem})
            elif t == "agent_close":
                asyncio.create_task(AGENTS.close(m["id"]))
            elif t == "listen":
                asyncio.create_task(do_listen(bool(m.get("manual"))))
            elif t == "listen_end":
                LISTENER.stop()
            elif t == "stop":
                await stop_all()
                await send({"type": "status", "text": "READY"})
            elif t == "reset":
                await BRAIN.reset()
            elif t == "panel_open":
                PANEL.open(m.get("wid", "w0"), m["url"], m["rect"])
                BRAIN.panel_open = True
            elif t == "panel_rect":
                PANEL.set_rect(m.get("wid", "w0"), m["rect"])
            elif t == "panel_focus":
                PANEL.focus(m.get("wid"))
            elif t == "panel_close":
                PANEL.close(m.get("wid"))
                BRAIN.panel_open = bool(m.get("left"))
            elif t == "panel_back":
                PANEL.back(m.get("wid"))
            elif t == "panel_reload":
                PANEL.reload(m.get("wid"))
            elif t == "panel_click":
                PANEL.click(m["x"], m["y"], m.get("wid"))
            elif t == "panel_scrollv":
                PANEL.scroll_v(m.get("x", -1), m.get("y", -1), m.get("v", 0), m.get("wid"))
            elif t == "panel_scroll":
                PANEL.scroll(m["x"], m["y"], m["dy"], m.get("wid"))
            elif t == "panel_cursor":
                PANEL.cursor(m.get("x", 0), m.get("y", 0), bool(m.get("on")), bool(m.get("pinch")), m.get("wid"))
    finally:
        sockets.discard(ws)
    return ws


async def api_stt(req):
    data = await req.read()
    try:
        text = await asyncio.to_thread(voice.transcribe, data)
    except Exception as e:
        log("stt", e)
        return web.json_response({"text": "", "error": str(e)})
    return web.json_response({"text": text})


async def api_todos(req):
    if req.method == "POST":
        m = await req.json()
        t = brain_mod.load_todos()
        if m.get("op") == "toggle":
            for i in t:
                if i["id"] == m["id"]:
                    i["done"] = not i["done"]
        elif m.get("op") == "add" and m.get("text"):
            import uuid
            t.append({"id": uuid.uuid4().hex[:6], "text": m["text"], "done": False, "at": time.time()})
        elif m.get("op") == "remove":
            t = [i for i in t if i["id"] != m["id"]]
        brain_mod.save_todos(t)
    return web.json_response(brain_mod.load_todos())


MUSIC_STATE = '''
if application "Music" is running then
  tell application "Music"
    if player state is stopped then return "stopped"
    set t to current track
    return (player state as text) & "|" & (name of t) & "|" & (artist of t) & "|" & (duration of t) & "|" & player position
  end tell
end if
return "off"'''


async def api_music(req):
    if req.method == "POST":
        cmd = (await req.json()).get("cmd")
        script = {"play": "playpause", "next": "next track", "prev": "previous track"}.get(cmd)
        if script:
            await asyncio.to_thread(cu.osascript, f'tell application "Music" to {script}')
    out = await asyncio.to_thread(cu.osascript, MUSIC_STATE)
    p = out.split("|")
    if len(p) < 5:
        return web.json_response({"state": out})
    return web.json_response({"state": p[0], "name": p[1], "artist": p[2],
                              "duration": float(p[3] or 0), "position": float(p[4] or 0)})


async def api_open(req):
    m = await req.json()
    if m.get("app"):
        r = await asyncio.to_thread(cu.subprocess.run, ["open", "-a", m["app"]], capture_output=True)
        return web.json_response({"ok": r.returncode == 0})
    elif m.get("url"):
        await asyncio.to_thread(cu.subprocess.run, ["open", m["url"]])
    return web.json_response({"ok": True})


async def api_log(req):
    log("ui", (await req.text())[:2000])
    return web.json_response({"ok": True})


# signed in to a site = its login cookie exists (names only; values are never read)
SIGNIN_COOKIES = {"google": ("google.com", ("SID", "__Secure-1PSID")), "x": ("x.com", ("auth_token",)),
                  "spotify": ("spotify.com", ("sp_dc",)), "github": ("github.com", ("user_session",)),
                  "chatgpt": ("chatgpt.com", ("__Secure-next-auth.session-token",)),
                  "claude": ("claude.ai", ("sessionKey",)), "discord": ("discord.com", ("__sdcfduid",))}


async def api_signins(req):
    try:
        cks = await asyncio.wait_for(PANEL.cookies(asyncio.get_running_loop()), 4)
    except Exception as e:
        log("signins", e)
        cks = []
    out = {k: any(d.endswith(dom) and n in names for d, n in cks) for k, (dom, names) in SIGNIN_COOKIES.items()}
    for k in brain_mod.settings().get("sites_signed_in") or []:  # sites with no login cookie (WhatsApp): you said done
        out[k] = out.get(k) or True
    return web.json_response(out)


async def api_routines(req):
    if req.method == "POST":
        return web.json_response(extras.save_routines(await req.json()))
    return web.json_response(extras.load_routines())


async def api_recordings(req):
    return web.json_response({"active": RECORDER.active(), "items": recorder_mod.recent()})


async def api_calendar_test(req):
    evs, err = await extras.calendar_day(0)
    if err == "none":
        return web.json_response({"ok": False, "text": "No address yet."})
    if err:
        return web.json_response({"ok": False, "text": err})
    return web.json_response({"ok": True, "text": extras.say_events(evs)})


async def api_settings(req):
    if req.method == "POST":
        body = await req.json()
        s = brain_mod.save_settings(body)
        if "fast_mode" in body:
            s = extras.set_fast_mode(body["fast_mode"])
            asyncio.create_task(BRAIN.prewarm())
        if "calendar_ics" in body:
            extras._ICS_CACHE.update(url="", at=0.0, text="")
            asyncio.create_task(extras.refresh_brief())
        await send({"type": "settings", "settings": s})
        WAKE.stop()  # restart the wake loop with the new setting
        return web.json_response(s)
    return web.json_response(brain_mod.settings())


async def screen_state():
    """One line for Claude: what's open and happening in Zenith right now (#6: instant, correct answers)."""
    parts = []
    sites = PANEL.sites() if PANEL else {}
    if sites:
        parts.append("sites open: " + ", ".join(h + (" (active)" if w == PANEL.active else "") for w, h in sites.items()))
    try:
        st = await asyncio.wait_for(SPOTIFY.state(), 1.0)
        if st.get("title"):
            parts.append(f"music: {'playing' if st.get('playing') or DUCKED[0] else 'paused'} '{st.get('title')}'"
                         + (f" by {st.get('artist')}" if st.get("artist") else "")
                         + (f" from playlist {spot_last().get('name')}" if spot_last().get("name") else ""))
        else:
            parts.append("music: off")
    except Exception:
        pass
    timers = BRAIN.timer_list() if BRAIN else []
    parts.append("timers: " + (", ".join(f"{t['label']} {t['left'] // 60}m{t['left'] % 60:02d}s left" for t in timers)
                               if timers else "none running"))
    wins = [w for w in AGENTS.wins.values() if w.task] if AGENTS else []
    if wins:
        parts.append("agent windows: " + "; ".join(
            f"{(w.task or '')[:50]!r} {'done' if getattr(w, 'finished', False) else 'asking you' if w.asking else 'working'}"
            for w in wins))
    if LIVE["task"]:
        parts.append("live camera mode ON")
    todos = [t for t in brain_mod.load_todos() if not t.get("done")]
    parts.append(f"to-dos left: {len(todos)}")
    return "; ".join(parts)


async def start_server(port):
    global say_q, BRAIN, PANEL, AGENTS, SPOTIFY
    import panel as panel_mod
    PANEL = panel_mod.Panel(main_webview)
    fast.OPEN_SITES = lambda: list(PANEL.sites().values())
    say_q = asyncio.Queue()
    BRAIN = brain_mod.Brain(emit)
    AGENTS = agents_mod.Agents(emit)
    import webread
    webread.HOST[0] = main_webview
    APPLE.start()  # Apple's on-device speech recognition; Whisper stays as the backup
    SPOTIFY = spotify_mod.Spotify(main_webview)
    SPOTIFY.start()  # loads in the background so your playlists are ready when you ask
    asyncio.create_task(SPOTIFY.library())  # your playlist names, ready before you ask
    BRAIN.on_mini = set_mini
    BRAIN.on_cam = cam_frame
    BRAIN.on_live = live_set
    BRAIN.on_front = bring_front
    BRAIN.on_panel_read = lambda: PANEL.read(asyncio.get_running_loop())
    BRAIN.on_panel_act = lambda *a: PANEL.act(asyncio.get_running_loop(), *a)
    BRAIN.on_panel_pick = PANEL.pick
    BRAIN.state_fn = screen_state
    BRAIN.restore_timers()
    brain_mod.clean_memory()
    BRAIN.on_panel_sites = lambda: list(PANEL.sites().values())
    BRAIN.on_undo = push_undo
    for job in (follow_loop, routine_clock, brief_loop, health_loop, music_mic_loop):
        asyncio.create_task(job())
    asyncio.create_task(speaker())
    asyncio.create_task(meter())
    async def keep_wake_alive():
        while True:
            t = asyncio.create_task(wake_loop())
            try:
                await t
            except Exception as e:
                log("wake loop died, restarting:", repr(e))
            await asyncio.sleep(1)
    asyncio.create_task(keep_wake_alive())
    asyncio.create_task(BRAIN.prewarm())
    app = web.Application(client_max_size=50 * 1024 * 1024)
    app.router.add_get("/", index)
    app.router.add_get("/ws", ws_handler)
    app.router.add_post("/api/stt", api_stt)
    app.router.add_route("*", "/api/todos", api_todos)
    app.router.add_route("*", "/api/music", api_music)
    app.router.add_post("/api/open", api_open)
    app.router.add_route("*", "/api/settings", api_settings)
    app.router.add_route("*", "/api/routines", api_routines)
    app.router.add_get("/api/calendar_test", api_calendar_test)
    app.router.add_get("/api/recordings", api_recordings)
    app.router.add_get("/api/signins", api_signins)
    app.router.add_post("/api/log", api_log)
    app.router.add_static("/web", WEB)
    app.router.add_static("/models", MODELS)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", port).start()


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def run_loop(port, ready):
    global loop
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    loop.run_until_complete(start_server(port))
    ready.set()
    loop.run_forever()


def main():
    global window
    os.makedirs(brain_mod.DATA, exist_ok=True)
    import fcntl  # single instance: a second launch exits at once
    global _lockf
    _lockf = open(os.path.join(brain_mod.DATA, ".lock"), "w")
    try:
        fcntl.flock(_lockf, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        sys.exit(0)
    if os.environ.get("ZENITH_SITE"):  # launched from Finder: no terminal, so keep output in the log
        sys.stdout = sys.stderr = open(LOG, "a", buffering=1)
        home = os.path.expanduser("~")
        os.environ["PATH"] = f"{home}/.local/bin:/opt/homebrew/bin:/usr/local/bin:" + os.environ.get("PATH", "/usr/bin:/bin")
    try:  # this Python has no system certificate bundle: HTTPS (weather etc.) needs certifi's
        import certifi
        os.environ.setdefault("SSL_CERT_FILE", certifi.where())
    except ImportError:
        pass
    log("start")
    try:
        log("permissions: screen recording =", cu.can_see(), "| accessibility =", cu.can_control())
    except Exception as e:
        log("permission check failed", e)
    port = free_port()
    ready = threading.Event()
    threading.Thread(target=run_loop, args=(port, ready), daemon=True).start()
    threading.Thread(target=voice.warm, daemon=True).start()
    ready.wait()
    url = f"http://127.0.0.1:{port}/"
    if "--browser" in sys.argv:  # debug: run headless and open in a browser
        print(url, flush=True)
        threading.Event().wait()
    import webview
    import webview_patch
    webview_patch.apply()
    window = webview.create_window("Zenith", url, width=1280, height=780, min_size=(300, 96),
                                   background_color="#000000")
    # private_mode=False: the default wipes all website data (your logins in the panel) on every launch
    webview.start(install_hotkey, debug="--debug" in sys.argv, private_mode=False)
    # The window was closed: quit for real. Otherwise worker threads keep a half-dead process alive whose
    # background work all fails ("cannot schedule new futures after shutdown") and blocks the next launch.
    log("window closed, quitting")
    time.sleep(1.0)  # let WebKit write the latest cookies/logins to disk before the process ends
    try:
        PLAYER.stop()
    except Exception:
        pass
    os._exit(0)


if __name__ == "__main__":
    main()
