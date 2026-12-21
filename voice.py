"""Local voice for Zenith: Kokoro-82M (int8 ONNX) speaks, Whisper base.en listens. Both run on-device."""
import base64
import io
import os
import re
import threading

import numpy as np
import soundfile as sf

MODELS = os.path.expanduser("~/Library/Application Support/Zenith/models")

_tts = None
_stt = None
_lock = threading.Lock()


def tts():
    global _tts
    with _lock:
        if _tts is None:
            import onnxruntime as ort
            from kokoro_onnx import Kokoro
            so = ort.SessionOptions()
            so.intra_op_num_threads = 4  # leave cores free for audio, camera tracking and the UI (no crackles)
            so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            sess = ort.InferenceSession(os.path.join(MODELS, "kokoro-v1.0.fp16.onnx"), so,
                                        providers=["CPUExecutionProvider"])
            _tts = Kokoro.from_session(sess, os.path.join(MODELS, "voices-v1.0.bin"))
    return _tts


def stt():
    global _stt
    with _lock:
        if _stt is None:
            from faster_whisper import WhisperModel
            _stt = WhisperModel("base.en", device="cpu", compute_type="int8",
                                download_root=os.path.join(MODELS, "whisper"))
    return _stt


def warm():
    tts().create("Ready.", voice="bm_george", speed=1.08, lang="en-gb")  # first run compiles the graph: do it now
    stt()


def sentences(text):
    text = re.sub(r"[*_#`>]+", "", text)
    text = re.sub(r"https?://\S+", "the link", text)
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    out, cur = [], ""
    for p in parts:
        # the first chunk goes alone so speech starts fast; later short bits merge so the voice flows
        cur = f"{cur} {p}".strip()
        if not out or len(cur) > 40:
            out.extend(_split_long(cur))
            cur = ""
    if cur:
        out.extend(_split_long(cur))
    out = [o for o in out if o.strip()]
    # a long opening sentence starts at its first comma: the first words play sooner
    # the voice starts as soon as the first chunk is ready, so keep it short: cut a long opening sentence at its
    # first comma/colon/dash, or failing that before "and/but/so/because/which" (keeps natural phrasing)
    if out and len(out[0]) > 45:
        m = re.search(r"^.{12,}?[,:;\u2014\u2013](?=\s)", out[0]) or \
            re.search(r"^.{20,}?(?=\s(?:and|but|so|because|which|while|when|then)\s)", out[0])
        if m and len(out[0]) - m.end() > 12:
            out[0:1] = [m.group(0).strip(), out[0][m.end():].strip()]
    return [o for o in out if o]


def _split_long(s, limit=140):
    """Very long sentences are cut at commas/semicolons so each chunk synthesizes quickly."""
    if len(s) <= limit:
        return [s]
    out, cur = [], ""
    for piece in re.split(r"(?<=[,;:])\s+", s):
        if cur and len(cur) + len(piece) > limit:
            out.append(cur)
            cur = piece
        else:
            cur = f"{cur} {piece}".strip()
    if cur:
        out.append(cur)
    return out


def clean_for_speech(text):
    """Drop markdown and symbols the voice would read out literally."""
    text = re.sub(r"`{1,3}[^`]*`{1,3}", lambda m: m.group(0).strip("`"), text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)      # [link](url) -> link
    text = re.sub(r"https?://\S+", "the link", text)
    text = re.sub(r"[*_#>~|]+", "", text)
    text = re.sub(r"^\s*[-•]\s+", "", text, flags=re.M)
    return re.sub(r"\s+", " ", text).strip()


def speak(text, voice="bm_george", speed=1.08):
    """Returns (samples float32, sample_rate)."""
    text = clean_for_speech(text) or "."
    return tts().create(text, voice=voice, speed=speed, lang="en-gb" if voice.startswith("b") else "en-us")


from stt_apple import NAME as _NAME  # noqa: E402

PROMPT_WORDS = ((f"Hey Zenith, I'm {_NAME}. " if _NAME else "Hey Zenith. ") + "Open WhatsApp, YouTube, Gmail, GitHub, ChatGPT, Claude, VS Code, Spotify, "
                "X, Discord, Google Drive, Notion. Close the panel. Scroll down. Send those out.")


def transcribe_array(audio):
    # beam 5: weighs several readings before choosing (more accurate, no slower here). The prompt primes the
    # model with the names you actually say, so "WhatsApp" doesn't become "What's that".
    segs, _ = stt().transcribe(audio.astype(np.float32), language="en", beam_size=5, vad_filter=True,
                               condition_on_previous_text=False, initial_prompt=PROMPT_WORDS)
    return " ".join(s.text.strip() for s in segs).strip()


def speak_wav_b64(text, voice="bm_george", speed=1.08):
    samples, sr = speak(text, voice, speed)
    buf = io.BytesIO()
    sf.write(buf, samples, sr, format="WAV", subtype="PCM_16")
    return base64.b64encode(buf.getvalue()).decode()


def transcribe(wav_bytes):
    audio, sr = sf.read(io.BytesIO(wav_bytes), dtype="float32")
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    if sr != 16000:  # simple resample
        n = int(len(audio) * 16000 / sr)
        audio = np.interp(np.linspace(0, len(audio), n, endpoint=False), np.arange(len(audio)), audio)
        audio = audio.astype(np.float32)
    segs, _ = stt().transcribe(audio, language="en", beam_size=1, vad_filter=True,
                               initial_prompt="Zenith, open Safari, Claude, Spotify, YouTube, GitHub.")
    return " ".join(s.text.strip() for s in segs).strip()
