"""Native audio for Zenith: microphone capture with voice-activity detection, and speech playback.
Runs in Python (not the web page), so WebKit's autoplay and gesture rules can't silence it."""
import os
import subprocess
import threading
import time

import numpy as np
import sounddevice as sd

SR_IN = 16000
CLEAN_BIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mic", "zenith-mic")


class Player:
    """One continuous output stream fed from a queue: no stream is opened per sentence, and a large
    buffer ("high" latency) absorbs CPU spikes while the next sentence is being synthesized, so no crackles.
    level is the current loudness (0..1) for the waveform."""

    RATE = 24000  # Kokoro's output rate

    def __init__(self):
        self.lock = threading.Lock()
        self.chunks = []      # list of float32 arrays waiting to play
        self.pos = 0          # read position inside chunks[0]
        self.level = 0.0
        self._idle_since = time.time()
        self.stream = None
        self._open()

    def _open(self):
        try:
            self.stream = sd.OutputStream(samplerate=self.RATE, channels=1, dtype="float32",
                                          latency="high", blocksize=1024, callback=self._cb)
            self.stream.start()
        except Exception as e:
            print("audio out error", e, flush=True)
            self.stream = None

    def _cb(self, out, frames, t, status):
        buf = out[:, 0]
        filled = 0
        with self.lock:
            while filled < frames and self.chunks:
                c = self.chunks[0]
                n = min(frames - filled, len(c) - self.pos)
                buf[filled:filled + n] = c[self.pos:self.pos + n]
                filled += n
                self.pos += n
                if self.pos >= len(c):
                    self.chunks.pop(0)
                    self.pos = 0
            if filled:
                self._idle_since = time.time()
        buf[filled:] = 0.0
        self.level = float(np.sqrt(np.mean(buf[:max(filled, 1)] ** 2))) if filled else 0.0

    def add(self, samples, sr):
        x = np.asarray(samples, dtype=np.float32)
        if sr != self.RATE:
            n = int(len(x) * self.RATE / sr)
            x = np.interp(np.linspace(0, len(x), n, endpoint=False), np.arange(len(x)), x).astype(np.float32)
        # 8 ms fade in/out: sentence joins never click
        f = min(len(x) // 2, int(self.RATE * 0.008))
        if f:
            ramp = np.linspace(0, 1, f, dtype=np.float32)
            x[:f] *= ramp
            x[-f:] *= ramp[::-1]
        gap = np.zeros(int(self.RATE * 0.06), dtype=np.float32)  # a breath between sentences
        if self.stream is None or not self.stream.active:
            self._open()
        with self.lock:
            self.chunks.append(np.concatenate([x, gap]))

    def stop(self):
        with self.lock:
            self.chunks.clear()
            self.pos = 0
        self.level = 0.0

    def busy(self):
        with self.lock:
            if self.chunks:
                return True
        return time.time() - self._idle_since < 0.25  # let the buffer drain


class Mic:
    """One always-open microphone stream for the wake word. Keeps the last few seconds, so a new listening round
    starts with what you said just before it: nothing falls in the gap between rounds."""

    def __init__(self, keep_s=4.0):
        self.blocks = []      # (index, samples)
        self.n = 0
        self.keep = int(keep_s * SR_IN / 800) + 1
        self.lock = threading.Lock()
        self.stream = None
        self.clean = None      # zenith-mic, running while music plays
        self.clean_at = 0.0    # when it last gave us sound

    def _cb(self, indata, frames, t, status):
        if time.time() - self.clean_at > 0.5:  # otherwise the music-free mic is feeding us
            self._push(indata[:, 0].copy())

    def set_clean(self, on):
        """Music is on: listen through a mic with the speakers' sound removed. If it fails, the plain one carries on."""
        running = self.clean is not None and self.clean.poll() is None
        if on and not running and os.path.exists(CLEAN_BIN):
            self.clean = subprocess.Popen([CLEAN_BIN], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                          stderr=subprocess.DEVNULL, bufsize=0)
            threading.Thread(target=self._read_clean, args=(self.clean,), daemon=True).start()
            return True
        if not on and running:
            self.clean.stdin.close()  # it leaves when its input closes
            self.clean = None
            return True
        return False

    def _read_clean(self, p):
        buf = b""
        while True:
            d = p.stdout.read(3200)
            if not d:
                break
            if p is not self.clean:
                continue
            buf += d
            while len(buf) >= 3200:
                self.clean_at = time.time()
                self._push(np.frombuffer(buf[:3200], dtype=np.float32).copy())
                buf = buf[3200:]
        p.wait()

    def _push(self, block):
        with self.lock:
            self.blocks.append((self.n, block))
            self.n += 1
            if len(self.blocks) > self.keep:
                del self.blocks[: len(self.blocks) - self.keep]

    def ensure(self):
        if self.stream is None or not self.stream.active:
            try:
                if self.stream is not None:
                    self.stream.close()
            except Exception:
                pass
            self.stream = sd.InputStream(samplerate=SR_IN, channels=1, dtype="float32", blocksize=800, callback=self._cb)
            self.stream.start()
            time.sleep(0.1)

    def since(self, i):
        """Blocks recorded at index >= i, and the next index to ask for."""
        with self.lock:
            out = [b for k, b in self.blocks if k >= i]
            return out, self.n


class Listener:
    """Records one utterance. Ends after ~1.8 s of silence following real speech (or on stop() if manual)."""

    def __init__(self):
        self.level = 0.0
        self.active = False
        self.cancelled = False
        self.live = []
        self.spoke = False
        self._end = threading.Event()

    def stop(self):
        self.cancelled = True
        self._end.set()

    def finish(self):
        """End the recording now but keep what was heard so far (unlike stop, which throws it away)."""
        if self.active:
            self._end.set()

    def record(self, manual=False, max_s=30.0, no_speech_s=7.0, end_silence_s=1.1, floor=0.004, on_audio=None, min_voiced=0.35,
               mic=None, preroll_s=1.5):
        """Blocking. Returns float32 audio at 16 kHz, or None if nothing was said.
        on_audio(samples) gets every new block as it arrives (for live recognition). Setting self.end_after
        (seconds of silence) while recording ends it sooner, e.g. once the wake word has been heard."""
        self.end_after = None
        self.heard_at = 0.0  # last time the recognizer heard words (counts as voice for quiet speech)
        chunks = []
        spoke = False
        voiced = 0.0  # seconds of speech heard: a cough or click doesn't count as having spoken
        start = last_voice = self.last_voice = time.time()
        noise = [0.001]
        recent = []  # loudness of the last few seconds
        self._end.clear()
        self.cancelled = False
        self.active = True

        def cb(indata, frames, t, status):
            chunks.append(indata[:, 0].copy())
        self.live = chunks   # read by the live-caption loop while recording
        self.spoke = False

        stream = None
        if mic is not None:  # shared always-open mic: start with the last moment before this round
            mic.ensure()
            _, nxt = mic.since(10 ** 12)
            pos = [max(0, nxt - int(preroll_s * SR_IN / 800))]

            class _Feed:
                def __enter__(self_):
                    return self_

                def __exit__(self_, *a):
                    return False
            stream = _Feed()

            def pump():
                got, pos[0] = mic.since(pos[0])
                chunks.extend(got)
        try:
            with (stream or sd.InputStream(samplerate=SR_IN, channels=1, dtype="float32", blocksize=800, callback=cb)):
                seen = 0
                while not self._end.is_set():
                    time.sleep(0.05)
                    if mic is not None:
                        pump()
                    if len(chunks) == seen:
                        continue
                    new = np.concatenate(chunks[seen:])
                    seen = len(chunks)
                    if on_audio:
                        try:
                            on_audio(new)
                        except Exception:
                            on_audio = None
                    rms = float(np.sqrt(np.mean(new ** 2)))
                    self.level = rms
                    now = time.time()
                    thresh = max(floor, np.median(noise) * 3.5)  # this mic is quiet: noise ~0.0006, speech ~0.005-0.1
                    recent.append(rms)
                    del recent[:-80]
                    # far below your voice is the room, not you; once you've called Zenith, others talking behind you too
                    if rms > thresh and rms > (0.2 if self.end_after else 0.1) * max(recent):
                        voiced += len(new) / SR_IN
                        last_voice = self.last_voice = now
                        if voiced > min_voiced:
                            spoke = self.spoke = True
                    elif not spoke:
                        noise.append(rms)
                        noise[:] = noise[-20:]
                    if manual:
                        if now - start > 60:
                            break
                        continue
                    # done when you've been quiet long enough. The recognizer's words lag about a second behind your
                    # voice, so real silence decides; in a noisy room its words do
                    if self.end_after and not manual and (now - last_voice > self.end_after
                                                          or now - self.heard_at > self.end_after + 1.2):
                        break
                    if spoke and not self.end_after and (now - last_voice > end_silence_s
                                                         or self.heard_at and now - self.heard_at > 2.0):
                        break  # quiet, or only room noise since the last words
                    if not spoke and not self.end_after and now - start > no_speech_s:
                        break
                    if now - start > max_s:
                        break
        finally:
            self.active = False
            self.level = 0.0
        if not chunks or (not spoke and not manual and not self.end_after):
            return None
        return np.concatenate(chunks)
