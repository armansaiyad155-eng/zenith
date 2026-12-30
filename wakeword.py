"""A tiny always-on listener for the name alone (sherpa-onnx keyword spotting, offline, about 4 MB).
It runs beside the speech recognizer: that one often writes the name as another word, or drops it when people are
talking in the background; this one listens for the sound of it. Together they miss far fewer calls than either alone."""
import os
import re

MODELS = os.path.expanduser("~/Library/Application Support/Zenith/models/kws")
TAG = "epoch-12-avg-2-chunk-16-left-64"
NAME = ["▁ Z EN I TH", "▁ Z E N I TH"]  # the model's own spelling pieces
# measured on 480 test clips: a higher score hears more over loud talk but starts to fire on ordinary speech
SCORE, THRESHOLD = 1.5, 0.1

_POLITE = r"(?:(?:please|hey|ok|okay|so|and|now|just|um|uh|can you|could you|would you|will you|i want you to|i need you to)[\s,]+)*"
_ASK = (r"(?:what|what's|whats|when|where|who|who's|why|how|which|is|are|am|do|does|did|can|could|should|will|"
        r"open|close|show|hide|play|pause|resume|stop|cancel|skip|next|previous|turn|set|start|begin|make|create|write|draw|"
        r"tell|give|find|search|google|look|watch|read|check|remind|remember|forget|add|remove|delete|send|text|message|"
        r"email|call|go|scroll|click|press|type|take|record|switch|change|move|put|mute|unmute|volume|louder|quieter|"
        r"explain|summari[sz]e|translate|calculate|count|help|guide|launch|quit|clear|copy|paste|undo|save|weather|"
        r"never ?mind|quiet|shut|i want|i need|i'd like|let's|let me)\b")
REQUEST = re.compile(r"(?:^|[.!?,]\s+)\W*(" + _POLITE + _ASK + r".*)", re.I | re.S)


def request(text):
    """The part of the text that asks for something, or '' if nobody is asking (background talk)."""
    m = REQUEST.search((text or "").strip())
    return m.group(1).strip() if m else ""


class Spotter:
    def __init__(self, log=print):
        self.k = self.s = None
        self.n = 0
        try:
            import sherpa_onnx
            f = os.path.join(MODELS, "name.txt")
            with open(f, "w") as o:
                o.write("\n".join(x + " @ZENITH" for x in NAME) + "\n")
            p = lambda n: os.path.join(MODELS, n)
            self.k = sherpa_onnx.KeywordSpotter(
                tokens=p("tokens.txt"), encoder=p(f"encoder-{TAG}.int8.onnx"), decoder=p(f"decoder-{TAG}.onnx"),
                joiner=p(f"joiner-{TAG}.int8.onnx"), num_threads=1, keywords_file=f, keywords_score=SCORE,
                keywords_threshold=THRESHOLD, max_active_paths=8)
            log("wake word model ready")
        except Exception as e:  # not installed: the speech recognizer alone still finds the name
            log("wake word model off:", repr(e))

    def begin(self):
        self.n = 0
        self.s = self.k.create_stream() if self.k else None

    def feed(self, samples):
        """Returns how many samples in we were when the name was heard, else None."""
        if self.s is None:
            return None
        hit = None
        for i in range(0, len(samples), 1600):  # small steps, so the position is exact
            part = samples[i:i + 1600]
            self.s.accept_waveform(16000, part)
            self.n += len(part)
            while self.k.is_ready(self.s):
                self.k.decode_stream(self.s)
                if self.k.get_result(self.s):
                    hit = hit or self.n
                    self.k.reset_stream(self.s)
        return hit
