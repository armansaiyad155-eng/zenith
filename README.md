# Zenith

A JARVIS-style assistant for macOS that you control with your voice and your hand.

Zenith opens as its own window. Your webcam feed fills the background, and your fingertip becomes the cursor. Apps sit on glass rails, answers arrive as floating cards, and Claude does the thinking. It can also see and operate your Mac.

<!-- Add a demo GIF or video here: ![Zenith demo](assets/demo.gif) -->

## What it does

- **Hand control:** point to move the cursor, pinch to click, and raise two fingers to scroll. Hold an open palm to talk, and hold a fist to stop. Swipe to fling cards away, or pinch with both hands and pull them apart to open a new agent window. Hand tracking runs on the GPU at 60 fps with MediaPipe.
- **Voice:** say "Zenith…" to wake it. Speech is recognised on your Mac by Apple's on-device speech engine, with Whisper base.en as a fallback. Zenith replies in a local Kokoro voice (82M parameters, well under 1 GB).
- **Claude brain:** built on the Claude Agent SDK, with tools for screenshots, clicking, typing, AppleScript, timers, notes, to-dos, weather and memory.
- **Everything inside Zenith:** WhatsApp, X, YouTube, Gmail, GitHub, VS Code (vscode.dev), Discord, Notion and more open in a side panel, and you stay logged in.
- **Spotify player:** "play some music" lets you pick one of your playlists. The card shows the cover and controls, plus a song list you can scroll. Music pauses while you talk to Zenith.
- **Agent windows:** hand off several tasks at once. Zenith never sends, posts or buys anything without your spoken confirmation.
- **It can see you:** looks through your camera ("which outfit looks better?"), watches a sequence ("spot the trick"), or coaches you live ("teach me a magic trick") while drawing arrows and labels right on your camera view.
- **Memory:** remembers people, preferences and plans on its own, plus your recent conversations across restarts, all stored on your Mac.
- **Show me how:** a glowing ring on the real screen points at what to click next.
- **Drawn explanations:** diagrams and charts appear as glowing cards while Zenith explains.
- **Instant commands:** common requests like "open YouTube", "next song" or "scroll down" skip the LLM entirely.

## Requirements

- An Apple Silicon Mac. macOS 26 or later is needed for Apple speech; older versions use Whisper.
- [Python 3.13 from python.org](https://www.python.org/downloads/macos/) (the framework build, not Homebrew).
- [Claude Code](https://claude.com/claude-code), installed and signed in. Run `claude` once.
- Xcode Command Line Tools: `xcode-select --install`

## Install

```bash
git clone https://github.com/armansaiyad155-eng/zenith.git
cd zenith
./setup.sh
```

The setup script creates a Python environment in `~/Library/Application Support/Zenith`, downloads the voice, hand and wake-word models (about 240 MB), builds the speech helper and installs `/Applications/Zenith.app`. Open Zenith and allow Camera, Microphone, Screen Recording and Accessibility.

After you change the code, run `./build.sh` to redeploy it. The app bundle is only rebuilt when the launcher changes, so macOS keeps your permissions.

## How it's built

| Part | Files |
|---|---|
| Window, websocket server, voice loop | `app.py`, `launcher.c`, `build.sh` |
| Claude brain and tools | `brain.py`, `agents.py`, `computer.py` |
| Instant commands | `fast.py` |
| Speech in and out | `stt/main.swift`, `stt_apple.py`, `voice.py`, `audio.py` |
| In-app sites and Spotify | `panel.py`, `spotify.py` |
| On-screen pointer | `overlay.py` |
| UI and hand tracking | `web/` |

Settings live in `~/Library/Application Support/Zenith/settings.json`: your name, the Claude model, the voice, gestures and the wake word.

## Privacy

The camera, hand tracking, speech recognition and the voice all run on your Mac. Only what you ask Claude, plus screenshots when it operates your screen, is sent to Anthropic.
- Wake word: [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) and its GigaSpeech keyword model (Apache 2.0).

## Credits

Inspired by [Orbit](https://x.com/nisshp27/status/2133300937062322190). Built with the [Claude Agent SDK](https://docs.claude.com/en/docs/agent-sdk/overview), [MediaPipe](https://github.com/google-ai-edge/mediapipe), [Kokoro](https://github.com/thewh1teagle/kokoro-onnx), [faster-whisper](https://github.com/SYSTRAN/faster-whisper) and [pywebview](https://github.com/r0x0r/pywebview).

MIT License.
