#!/bin/bash
# One-time setup for Zenith: Python environment, local voice + hand models, speech helper, then the app.
set -euo pipefail
cd "$(dirname "$0")"
DATA="$HOME/Library/Application Support/Zenith"
PY=/Library/Frameworks/Python.framework/Versions/3.13/bin/python3.13

[ "$(uname -m)" = arm64 ] || { echo "Zenith needs an Apple Silicon Mac."; exit 1; }
[ -x "$PY" ] || { echo "Install Python 3.13 from https://www.python.org/downloads/macos/ first (the python.org installer, not Homebrew)."; exit 1; }
command -v claude >/dev/null || echo "Note: install Claude Code (https://claude.com/claude-code) and run 'claude' once to sign in; Zenith's brain uses it."

mkdir -p "$DATA/models/hand"
echo "→ Python packages"
[ -d "$DATA/venv" ] || "$PY" -m venv "$DATA/venv"
"$DATA/venv/bin/python" -m pip install -q --upgrade pip
"$DATA/venv/bin/python" -m pip install -q -r requirements.txt

echo "→ Models (about 220 MB, once)"
get() { [ -s "$2" ] || curl -L --fail --progress-bar -o "$2" "$1"; }
K=https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0
get "$K/kokoro-v1.0.fp16.onnx" "$DATA/models/kokoro-v1.0.fp16.onnx"
get "$K/voices-v1.0.bin" "$DATA/models/voices-v1.0.bin"
get https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task \
    "$DATA/models/hand/hand_landmarker.task"

echo "→ Wake word model (18 MB, once)"
KWS=sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01
KWT=epoch-12-avg-2-chunk-16-left-64
if [ ! -s "$DATA/models/kws/tokens.txt" ]; then
  mkdir -p "$DATA/models/kws"
  curl -L --fail --progress-bar "https://github.com/k2-fsa/sherpa-onnx/releases/download/kws-models/$KWS.tar.bz2" \
    | tar xj -C "$DATA/models/kws" --strip-components 1 \
        "$KWS/encoder-$KWT.int8.onnx" "$KWS/decoder-$KWT.onnx" "$KWS/joiner-$KWT.int8.onnx" "$KWS/tokens.txt" \
    || echo "  (skipped: Zenith hears its name less well)"
fi

echo "→ Apple speech helper"
(cd stt && swiftc -O -parse-as-library main.swift -o zenith-stt) \
  || echo "  (skipped: needs macOS 26 + Xcode tools; Zenith falls back to Whisper)"

echo "→ Screen recorder"
(cd rec && swiftc -O -swift-version 5 main.swift -o zenith-rec) \
  || echo "  (skipped: needs macOS 15 + Xcode tools; screen recording won't work)"

echo "→ Music-proof microphone"
(cd mic && swiftc -O -swift-version 5 main.swift -o zenith-mic) \
  || echo "  (skipped: needs macOS 14 + Xcode tools; Zenith hears less well over music)"

if [ ! -f "$DATA/settings.json" ]; then
  read -r -p "What should Zenith call you? " NAME
  printf '{\n  "name": "%s"\n}\n' "${NAME//\"/}" > "$DATA/settings.json"
fi

echo "→ Building /Applications/Zenith.app"
./build.sh
echo "Done. Open Zenith from Applications (allow Camera, Microphone, Screen Recording and Accessibility when asked)."
