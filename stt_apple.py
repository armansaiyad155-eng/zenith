"""Apple's on-device speech recognition (the same system engine Roamies uses), via the small zenith-stt helper.
Audio is streamed while you speak, so words appear live and the final text is ready as soon as you stop."""
import json
import os
import queue
import re
import subprocess
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BIN = os.path.join(HERE, "stt", "zenith-stt")
def user_name():
    """Your name, from settings.json ("name"), so speech recognition expects it."""
    try:
        with open(os.path.expanduser("~/Library/Application Support/Zenith/settings.json")) as f:
            return (json.load(f).get("name") or "").strip()
    except Exception:
        return ""


NAME = user_name()
HINTS = "|".join(w for w in ["Zenith", "Hey Zenith", "OK Zenith", NAME, "WhatsApp", "YouTube", "Spotify", "VS Code", "GitHub", "Gmail",
                             "ChatGPT", "Claude", "Discord", "Notion"] if w)
# words Apple often hears slightly wrong
FIX = [(re.compile(r"\b(Zenit|Zennith|Zenath|Zeneth|Zenyth|Xenith|Senith|Zenix)\b", re.I), "Zenith")]
if NAME == "Arman":
    FIX.append((re.compile(r"\b(Armond|Armand|Armin|Armaan|Arm and)\b", re.I), "Arman"))


def fix_names(text):
    for rx, rep in FIX:
        text = rx.sub(rep, text)
    return text


class AppleSTT:
    def __init__(self, log=print):
        self.log = log
        self.p = None
        self.ready = False
        self.finals = queue.Queue()
        self.on_partial = None
        self.lock = threading.Lock()
        self.session = threading.Lock()  # one recognition at a time
        self.holding = False
        self.active = False

    def available(self):
        return os.path.exists(BIN)

    def start(self):
        if not self.available():
            return False
        try:
            self.p = subprocess.Popen([BIN, HINTS], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL, bufsize=0)
        except Exception as e:
            self.log("apple stt failed to start", e)
            return False
        threading.Thread(target=self._read, daemon=True).start()
        return True

    def _read(self):
        for raw in self.p.stdout:
            try:
                m = json.loads(raw)
            except Exception:
                continue
            if m.get("ready"):
                self.ready = True
                self.log("speech: Apple on-device recognizer ready,", m.get("locale"))
            elif "partial" in m:
                if self.active and self.on_partial and m["partial"]:
                    self.on_partial(fix_names(m["partial"]))
            elif "final" in m:
                self.finals.put(m)
            elif "error" in m:
                self.log("apple stt", m["error"])
        self.ready = False
        self.log("apple stt helper exited")

    def _write(self, b):
        with self.lock:
            self.p.stdin.write(b)
            self.p.stdin.flush()

    def ok(self):
        return self.p is not None and self.p.poll() is None and self.ready

    def begin(self):
        if self.session.acquire(timeout=4):
            self.holding = True
        while not self.finals.empty():
            self.finals.get_nowait()
        self.active = True
        self._write(b"BEGIN\n")

    def feed(self, samples):
        b = samples.astype("float32").tobytes()
        if b:
            self._write(b"AUDIO %d\n" % len(b) + b)

    def end(self, timeout=5.0):
        """Blocking: the final transcript, or None if Apple didn't answer in time."""
        self.active = False
        try:
            self._write(b"END\n")
            t = time.time()
            try:
                m = self.finals.get(timeout=timeout)
            except queue.Empty:
                return None
        finally:
            self._release()
        self.log(f"apple stt final in {(time.time() - t) * 1000:.0f} ms")
        return fix_names(m.get("final", "").strip())

    def cancel(self):
        self.active = False
        try:
            self._write(b"CANCEL\n")
        except Exception:
            pass
        self._release()

    def _release(self):
        if self.holding:
            self.holding = False
            try:
                self.session.release()
            except RuntimeError:
                pass

    def transcribe(self, samples, timeout=4.0):
        """Blocking one-shot: a whole clip in, its text out (None if Apple didn't answer)."""
        self.begin()
        self.feed(samples)
        return self.end(timeout)
