# Zenith — features and changes

## Round 21 (30 Dec) — fast mode

- **Settings → Brain → Fast mode**, or say "turn on fast mode" / "turn off fast mode". Off by default.
- It uses Claude's fast mode: Opus 5.5, up to 2.5× faster, **billed to your Claude usage credits** instead of your plan. Haiku and Sonnet have no fast mode.
- In Auto, quick things stay on Haiku and harder ones go to fast Opus instead of Sonnet. Agent windows and the live camera never use it, to avoid big bills.
- Settings shows whether the last Opus answer was really fast, and why if it wasn't.

## Round 20 (30 Dec) — hearing you when others are talking

- **Second ear for the name**: a tiny offline wake-word model listens for the sound of "Zenith" beside the speech recognizer. On 80 test calls with people talking behind, the two together catch 52 instead of 40; in a quiet room 79 instead of 76.
- **Only your words become the command**: what others say before and after you is dropped. Before, "…too expensive. Zenith, what time is it? This cowboy…" was sent whole.
- Instant commands run even if someone keeps talking behind you.
- If only the sound of the name was caught, Zenith acts only when what follows is a request, so background talk isn't answered.

## Round 19 (24 Dec) — the "Zenith" experience

- **Commands are never dropped** when the name is spelled differently in the final text ("Hey, Zenin. What is…").
- **Faster**: Zenith acts about 0.8 s after you go quiet, judged by real silence instead of the recognizer's late words. Room noise no longer keeps it waiting.
- **Only answers when called**: follow-ups without the name are off by default (Settings → Listening).
- "Zenith" with a pause before the command stays in the same listen. "Zenith" and then nothing: it goes quiet.
- A raised palm no longer pauses the music until you actually speak.
- While Zenith thinks or talks it listens with its own voice removed, and a plain "stop" is enough.
- **Claude opens the Mac app**, not claude.ai: the icon, "open Claude" and "open Claude Code". "Open Claude website" still opens the site.
- The name is recognized in more of the ways it gets misheard.

## Round 18 (24 Dec) — music and your name

- **Music pauses the moment you say "Zenith"**, also when you say the whole command in one breath. It resumes after the answer. "Zenith, stop" leaves it paused.
- **Hears you over music**: while a song plays, Zenith listens through a mic with the speakers' sound removed, so lyrics are never taken for you. Off while a screen recording includes your voice.
- Words from the song before "Zenith" are no longer added to your command, and lyrics can't count as a follow-up.
- **Your name is used rarely**: at most once in 20 minutes in Claude's answers, instead of after every sentence.
- Instant: "reduce the volume to 50%", "turn the volume down a bit", "change to playlist …".
- The volume shown on screen is always the new level.

## Round 17 (24 Dec) — screen recording

- **Record screen**: say "Zenith, record screen", or open Settings → Record screen.
  - Start from **Onboarding** (the welcome setup, with an empty name as on a first launch) or the **Main page** (a clean screen with all the icons).
  - Record Zenith's window or the whole screen, with Zenith's voice and, if you want, your own.
  - A 3-2-1 countdown runs before the video begins.
  - Stop with "Zenith, stop recording" or the red pill at the top of the screen. The pill is never in the video.
  - Videos are saved in Movies → Zenith (H.264, about 90 MB a minute). Quitting mid-recording still saves the video.

## Round 16 (21 Dec) — batches B and C

**Speed**
1. **Instant on your Mac, no Claude round trip (1–8 ms)**:
   - Maths: "what's 23 times 47", "15 percent of 240", "square root of 144", "2 to the power of 10".
   - Timers and reminders: "set a pasta timer for 10 minutes", "remind me in 20 minutes to call mom", "remind me at 5 pm to…", "how much time is left", "cancel the pasta timer".
   - To-dos: "add buy milk to my list", "remind me to email Sara", "mark buy milk done", "what's on my list".
2. **Auto model**: Haiku answers quick things in about a second. Harder requests go to Sonnet: step-by-step explanations, writing, code, planning, comparisons, clicking around apps. Agent windows use Sonnet.
3. **A short line while you wait**: when a slow tool starts, Zenith says a short line first: "Checking the weather.", "Let me look that up.", "Checking your inbox.". You can switch this off in settings.
4. **Morning brief, ready before you ask**: weather and calendar refresh every 20 minutes. "Brief me" or "good morning" gives the date, the weather, today's events and your list straight away.

**Features**
5. **Follow-up without the name**: after an answer you have 8 seconds to keep talking ("and what about France?"). A thin cyan bar under the waveform counts down. "Thanks" and "okay" are ignored, and so is Zenith's own voice. You can switch it off in settings.
6. **Undo**: "undo" or "take that back" reverses the last thing Zenith did:
   - a to-do added, ticked or removed
   - a timer set or cancelled
   - a volume change
   - a closed site
   - a setting changed
   - a note or memory saved
7. **Routines**: say a phrase or set a time, and Zenith runs the steps in order. A step is anything you'd say to Zenith; "say …" speaks and "wait 5" pauses. Three come built in:
   - "good morning" gives the brief.
   - "focus mode" closes everything and starts a 25-minute timer.
   - "good night" pauses the music and reads your list.
8. **Settings panel**: say "Zenith, open settings" or press ⌘, for these sections:
   - General: name, answer length, wait lines, status dots.
   - Voice: 8 voices with previews, and speed.
   - Brain: the model selector.
   - Listening: wake word, follow-up, gestures, two-hand windows.
   - Calendar.
   - Routines: create, edit, set a time and days, run or delete.
9. **Model selector**: choose between Auto, Haiku, Sonnet and Opus, shown as glowing orbs. You can also say "switch to Sonnet", "use Opus", "fast mode" or "auto mode". "Which model are you using?" tells you which one is active and which one answered last.
10. **Google Calendar**: paste your calendar's secret iCal address into settings. Then "what's on my calendar", "what do I have tomorrow" and the brief all read it. Repeating events are handled.
11. **Email summary**: "summarise my email" reads your Gmail unread list. It is read-only and uses your sign-in inside Zenith.
12. **Status dots** (top left): mic, speech recognition, wake word, Claude and camera, plus the current model. Click them to open settings.
13. **Spoken errors**: when something fails, Zenith says why in plain words, for example "I've lost my sign-in to Claude. Run claude auth login." A brief overload or dropped connection is retried once without you noticing.
14. **Agent windows by voice**: "in the background, …" and "an agent to …" start an agent window, as well as "in a new window, …".
15. **Tour**: "give me a tour" or "what can you do" shows a card with the main features. Onboarding's last step now covers follow-ups and undo.

## Round 15 (21 Dec) — smoothness, batch A

1. **Several sites at once**: Gmail no longer closes when you open WhatsApp. Up to 3 sites sit side by side (newest on the right), "open gmail" again brings the open one forward, "close gmail" closes just that one, and the site under your hand is the one Zenith reads and acts on. The oldest makes room for a 4th and reopens instantly later.
2. **Works in the background**: commands no longer wait for Zenith's window to come to the front (macOS was freezing its page). No App Nap, no hidden-page throttling.
3. **Onboarding**: on first launch, Zenith asks your name (required), how long its answers should be, which voice it should use (with previews), and lets you sign in to Google, WhatsApp, Spotify, X, GitHub, Discord and ChatGPT inside Zenith (optional, with ✓ once signed in), then a quick tour. "Zenith, run setup again" brings it back.
4. **A pending question no longer swallows commands**: with the playlist picker open, "next song" or "open gmail" now just happen (the picker closes).
5. **"Play some music" plays your last playlist** without asking. "Switch playlist" / "show my playlists" opens the picker.
6. **Zenith knows what's on screen**: every request carries the open sites, the song playing, timers, agent windows and to-dos, so "what's playing?" or "is my timer done?" is answered instantly and correctly.
7. **Feedback for silent commands**: volume ("🔉 40%"), pause, next, close, scroll show a small confirmation pill with a soft tick.
8. **Your preferences stick**: "I prefer short answers" applies from the very next reply. Answer length (short / balanced / detailed) is enforced: past the limit, the rest goes on a "Full answer" card instead of being read out.
9. **Cleaner memory**: no more file paths or downloads saved as facts about you (old junk removed). "What do you know about me" shows an instant memory card; tap ✕ on any fact to forget it.
10. **Agent windows wait their turn**: a finished window speaks one short line only once Zenith is quiet, never over your conversation.
11. The welcome pill shows the Zenith icon instead of the old "C".
12. **One-step searches**: "open YouTube and search lofi beats" (also Google, Amazon, Reddit, X) goes straight to the results.
13. **Echo guard**: Zenith ignores its own voice (including when it says its own name), waits for the room to go quiet after speaking, and you can cut in mid-answer by saying "Zenith" clearly.
14. **Timers survive restarts**, play a chime and show a Mac notification (seen even when Zenith is hidden). A timer that came due while Zenith was off is announced at launch.
15. **Dark-room check**: if the camera is too dark to see, Zenith says so straight away instead of guessing.

- Camera: always uses the real webcam (FaceTime HD), skipping OBS and other virtual cameras.

- Agent windows: results now show as properly formatted text (headings, bold, lists, links) in a scrollable area, instead of a tiny faded line cut at 400 characters. Hand and trackpad scrolling both work.
- Wake word: the mic stays open with a 1.5 s rewind, so "Zenith" is never lost between listening rounds. Words stream to the recognizer live, so Zenith reacts while you're still saying its name. Much more forgiving of mishearings (zenit, senith, xeneth, "seen it", "zen"...), and it finishes about 1 s after you stop talking.

- Listening: commands use the always-open mic with a 0.6 s rewind, so your first words are never clipped. Audio streams to the recognizer block by block. Zenith waits through mid-sentence pauses ("what's the capital of... France") and finishes about 1 s after a complete thought. Quiet speech counts once the recognizer hears words.
- Brain: Claude Haiku 5.5 with extended thinking off and low effort. Answers arrive in about 1.5 s (Sonnet took 5–11 s), and the voice starts on the first short phrase, about 2 s after you stop talking.

- Voice: Heart (af_heart), Kokoro's most natural-sounding voice, is now the default and comes first in onboarding.

## Round 14 (19 Dec) — reliability

- "Zenith" no longer goes deaf: the wake word stayed ignored while Claude was answering a request you'd started by palm, space or a bare "Zenith", and after every command it waited for Claude to fully finish. Now the mic is free again the moment you stop talking.
- The always-on listener heals itself: an error in one round is logged and it carries on, it's restarted if it ever dies, and Apple's speech helper is brought back if it exits.
- The speech engine can no longer get stuck locked after a mic error (that added a 4-second delay to every later listen).
- Moving your hands no longer cuts Zenith off: open palm (talk) and fist (stop) only count when the hand is held still, palm only while Zenith is idle, fist only while it talks or works, and neither fires in live mode. A fist no longer closes your cards.
- Talking to an agent window no longer blocks the mic while that window works.
- Watchdog: if Claude goes silent for 2 minutes, Zenith resets instead of hanging.

## Round 13 (19 Dec) — Zenith can see you

- **Look**: "which of these looks better?", "what am I holding?" — Zenith looks through your camera and answers.
- **Watch, then answer**: "watch me do this trick and tell me how it works" — it watches for up to 20 seconds (a red WATCHING light shows), then answers from the whole sequence.
- **Live mode**: "teach me a magic trick" — it keeps looking and guides you step by step, speaking only when there's something useful (a green LIVE light shows). Say "stop watching" to end it; it also stops itself after about ten minutes.
- **Draws on your camera view**: glowing arrows, circles, boxes and labels ("put the card here →") placed on the real objects you're holding. Its drawings appear in what it sees, so it checks they landed on the right thing and moves them if you moved.
- **Toggle for two-hand windows**: a "🤏🤏 Windows" switch at the top right, or say "Zenith, turn off the window making feature" (and "turn it on" again).
- **Memory**: Zenith quietly remembers things worth knowing (people, preferences, plans, routines) without being told, and remembers your recent conversations across restarts ("what did I tell you yesterday?"). It can search older conversations too. Everything stays on your Mac (memory.json, history.jsonl). Say "what do you remember about me" or "forget that…".
- The always-on mic stops the moment Zenith starts talking, so its own voice no longer leaks into what it heard.
- Fixed: the show-me-how pointer was never set up, so it would have crashed on first use.

## Round 12 (18 Dec) — new name

- Cash is now **Zenith**. Wake word: "Zenith" (also catches zenit / xenith / senith). App, data folder and repo all renamed; logins carried over.
- Agent windows work independently: talking to a window (its 🎙) continues its job instead of restarting it on top of itself (that crashed both runs).
- Windows can ask you things: the question is spoken and shown in that window, and your next answer goes to that window only, not to Zenith's main brain.
- Windows can read pages signed in as you (your X profile, Gmail, GitHub) in their own hidden browser, so several can work at once without touching your panel.
- Drawing a second window no longer kills the first: windows don't fling away with a hand sweep (only ✕ closes them), and clicks pause while both hands are up.
- A window's voice task is never dropped if Zenith was already listening; it waits its turn. Live words appear in the right window.
- "Close everything" leaves windows that are still working.
- Several requests in one sentence: "play some music, check my email and give me today's tasks" starts the music instantly (your last playlist) and hands the rest to Claude.
- Always listening, but Zenith only responds when you say "Zenith" somewhere in the sentence (start, middle or end). It now uses Apple's recogniser for this, which catches the name far more reliably.
- Clean bottom: no status word or captions above the waveform, just the wave.
- The Music icon is now Spotify: it opens your player, or your playlists if nothing's playing.

## Round 11 (18 Dec) — from Roamies, plus your requests
- Apple's on-device speech recognition (Indian English model, built into macOS): words appear live as you speak and the text is ready ~0.1-0.3 s after you stop. Whisper stays as the automatic backup.
- Show me how: ask "how do I ... in <app>?" and Zenith rings the exact button on your real screen, says the step, waits for your click, checks it worked, then shows the next one. It guides; it doesn't click for you unless you ask.
- Drawn explanations: Zenith draws diagrams, charts, timelines and labelled figures in glowing cards while it explains ("draw that", "clear it").
- Spotify song list: ☰ on the player switches to the playlist's songs; scroll (two fingers or mouse) and pinch one to play it. ♪ switches back.
- The Spotify player only closes with its ✕: a missed pinch no longer drags it away, swipes and "close everything" leave it, and "bring up the player" brings it back.

## Round 10 (18 Dec) — Spotify, plus polish
- Spotify inside Zenith: say "play some music" and Zenith shows your playlists as a grid and asks which one. Answer by name ("Gym Bangers"), by position ("the second one"), or pinch a tile.
- Spotify player card: album art, song, artist, live progress, and previous / play-pause / next. Voice: "pause", "next song", "previous", "resume", or "play my <playlist> playlist" directly.
- First time: Zenith opens the Spotify login in the panel; you log in once and it stays logged in.
- Talking to Zenith pauses the music; it picks up again when Zenith has answered (unless you changed the music yourself).
- Closing the player (✕, swipe, "close everything") stops the music with it.
- Your playlist names load at startup, so "play The 4" works straight away and the picker opens instantly.
- Fixed: your library now loads (Spotify's new layout has no links, so Zenith reads the items' IDs); song, artist and cover come from the media info macOS uses for Now Playing.
- Fixed: Zenith ignored "play some music" after it had said those words itself (the echo filter now only acts while Zenith is speaking, and never on a command).
- Fixed: "Claude hit a snag" when Zenith looked at a busy screen (screenshots were too large for the connection; now JPEG, ~5x smaller, with a bigger limit).
- Sites you open stay alive in the background (last 3), so reopening WhatsApp, Gmail or Claude is instant and keeps your place; videos pause when hidden.

## Round 9 (18 Dec) — hearing you better
- More careful transcription (beam search): weighs several readings before choosing; no slower.
- Vocabulary priming: the speech model expects your name and app names ("Arman", "WhatsApp", "VS Code"…), so they stop turning into "Armin" or "What's that".
- Forgiving app names: "open what's app", "open you tube", "open git hub", "open cloud" and near-misses still open the right thing.

## Round 8 (18 Dec) — smoothness only
- Hand tracking moved to a background worker. Before: ~37 fps with 9% of frames dropped, because detection blocked the screen. After: a steady 60 fps (0-1 dropped frames per 600; about 1% with a video playing in the panel).
- Cursor keeps up with your finger better: the smoothing filter opens up faster when your hand moves, and the dot glides with a frame-rate-independent ~22 ms lag (was ~28 ms and varied with frame drops).
- Falls back to the old tracking automatically if the background worker can't start.

## Round 7 (18 Dec) — Orbit "Day 3" features
- Agent windows: each runs its own Claude session in parallel with Zenith and the other windows. Live progress ("Finding startups · 3 / 10") with a progress bar, results list that fills in, drafts that type themselves out, and a ✓ summary that Zenith speaks when it's done.
- Draw a window in the air: pinch with BOTH hands and pull them apart; let go and the window starts listening for its task. Or say "Zenith, in a new window, …" / "new agent: …".
- Voice confirmation: windows never send or post on their own. They stop at a pill like Say "Send those out"; saying it (or pinching the pill) continues that window. Emails become ready-to-send Gmail drafts you open from the window.
- Swipe away: a quick sideways sweep of an open hand flings the card or window under it off screen (and stops its agent).
- Live captions: your words appear under the waveform while you speak, and inside a window that's listening.
- Two hands tracked (needed for drawing windows); the cursor stays on the hand that was already pointing.

## Round 6 (18 Dec) — speed, after studying the Orbit video
- Instant commands, no Claude round trip: open any app or site, close/back/reload/expand/shrink/scroll the panel, close everything, stop, gestures or wake word on/off, play/pause/next/previous, volume up/down/set/mute, time and date. Opening an app went from ~9-14 s to under 0.1 s. Anything else still goes to Claude.
- Zenith decides you've finished talking after 1.1 s of silence (was 1.8 s); "Zenith, …" commands after 0.9 s.
- Grab-and-pull, like Orbit: pinch an app icon, pull it out of the rail (it grows as it comes toward you, the rails dim and the cursor becomes a ring), let go to open it with a burst. A pinch without pulling still opens it as before.
- The status word briefly names what just opened (YOUTUBE, GMAIL…), as Orbit does.
- Scrolling rebuilt: two fingers up scrolls like a trackpad (hand up = page moves up), smooth 60 fps, follows your hand's speed and glides to a stop. Works on sites in the panel and on Zenith's cards. The cursor turns into a pill while scrolling. Scroll mode only starts on a clear, held two-finger pose (fast hand movement no longer triggers it and freezes the cursor).
- Performance meter in the log (hand-tracking time and dropped frames) to find the next smoothness fix.

## Round 5 (18 Dec)
- Logins now persist: sites in the panel (Claude, Gmail, WhatsApp, X…) stay signed in after you quit and reopen Zenith. The window library was wiping all website data on every launch.
- Zenith waits a moment on quit so the latest logins are saved to disk.
- WhatsApp opens as WhatsApp Web inside Zenith (icon and "Zenith, open WhatsApp").
- Steady pinch: the cursor follows your palm plus a fingertip offset that freezes as your fingers close, so pinching clicks where you pointed instead of jumping.
- Edges: even cursor speed all the way to the window edge (no slow-down zone, smaller dead band), so the edges no longer feel magnetic.

## Round 4 (17 Dec, night)
- Global hotkey ⌃⌥Space (Control-Option-Space): from any app, brings Zenith forward (even if minimised) and starts listening.
- Clipboard: "fix the spelling of what I copied", "summarise what I copied", "translate this"; Zenith can put results back on the clipboard for you to paste.
- Quick notes: "Zenith, take a note: …", "show my notes", "delete the ramen note". Notes card that updates in place.
- "Brief me" / "Good morning": date, weather, to-dos, timers and notes in a short spoken briefing.

## Round 3 (17 Dec, evening)
- Panel control without the mouse: Claude clicks buttons by their text ("Accept all", "Continue") and types into fields ("Email") directly in the in-app site. Instant, no screenshots.
- Timers and reminders: "Zenith, set a timer for 10 minutes" / "remind me in an hour to call mum". Live countdown chip top-right; Zenith speaks when it fires. List and cancel by voice.
- Weather: "Zenith, what's the weather?" (or in any city) shows a weather card: temperature, feels-like, high/low, rain chance, wind.
- Long-term memory: "Zenith, remember that my gym days are Mon/Wed/Fri". Kept across restarts; "forget ..." removes it.
- "What's new?" / "What can you do?": Zenith reads this changelog.

## Round 2 (17 Dec, afternoon)
- Panel controls by voice: close, back, reload, expand, shrink.
- Claude reads the page in the panel instantly ("what's on this page?").
- Knows the time and date with no lookup.
- Long first sentences start speaking at the first comma (faster first words).
- Cursor over the in-app site moves at full 60fps.
- Permission prompts limited to once a day; the app bundle stays stable so macOS keeps your approvals.

## Round 1 (17 Dec)
- Everything opens inside Zenith: VS Code (vscode.dev), WhatsApp, Discord, Claude, Drive, Gmail, X, YouTube, GitHub, plus Slack, Notion, Figma, Spotify, Docs, Sheets, Calendar, Telegram, LinkedIn and more by voice.
- ⤢ expand button for a near-full-window panel (coding apps open expanded).
- Claude can see and work inside the panel while Zenith stays on screen.
- Screenshots fixed (closing the window now fully quits Zenith).
- Crackle-free voice: one continuous audio stream, soft fades between sentences.
- Speaks while Claude is still writing: first word about 3 seconds after you ask.
- Connects to Claude at launch (no warm-up pause on the first command).

## Core
- JARVIS-style UI: live camera, glass cards, app rails, waveform, status word.
- Hand gestures: fingertip cursor, pinch to click/drag, two fingers to scroll, open palm to talk, fist to stop. Toggle with G or the switch.
- Wake word "Zenith" (toggle in the top-right).
- Local voice: Kokoro (speech) and Whisper (listening) on your Mac.
- Claude (Sonnet 5.5) brain with computer use, to-dos, Apple Music, cards and notifications.
- Mini mode while Claude controls other apps.
