"""Agent windows (Orbit "Day 3"): each window you draw runs its own Claude session in parallel,
reports live progress into its card, and waits for your spoken go-ahead before anything outward-facing."""
import asyncio
import difflib
import re
import time
import urllib.parse

from claude_agent_sdk import (
    AssistantMessage, ClaudeAgentOptions, ClaudeSDKClient, ResultMessage, TextBlock, ToolUseBlock,
    create_sdk_mcp_server, tool,
)

import brain as brain_mod
import computer as cu
import webread

PROMPT = """You are one of {name}'s agent windows inside Zenith (their Mac assistant). You work on ONE task, in parallel with \
other windows, and everything you do is shown live in your window. Today is {today}.

How to work:
- Call `progress` right away and at every new phase (e.g. "Finding startups", done=3, total=10). Short labels.
- Each result the user should see (a company, a link, a finding) goes in with `add_item` as soon as you have it.
- Anything long you write (a post, an email, a summary) goes through `write_draft`; it types out in the window.
- Use WebSearch / WebFetch for public research. For anything behind the user's logins (their X profile, followers, \
Gmail, GitHub, a dashboard) use `read_site`: it opens the page signed in as them, e.g. https://x.com/home or their profile.
- Use WebSearch / WebFetch for research. Be fast: prefer a few good searches over many.
- You can NOT send emails or messages, post, buy or change anything yourself. When the task needs that, prepare it \
fully, then call `ask_confirm` with a 2-4 word phrase for the user to say (e.g. "Send those out") and stop. If you \
then get "CONFIRMED", call `compose_email` once per recipient: that puts a ready-to-send Gmail draft link in the \
window for the user to open and send. Never invent email addresses: use only ones you found, otherwise say so.
- If you need a detail or a choice from the user, call `ask_user` with ONE short question and end your turn. \
Their spoken answer comes back to you as your next message (only you get it, not the other windows).
- Finish with `finish` and a one-sentence summary (it is spoken aloud). Plain text, no markdown."""


class AgentWindow:
    def __init__(self, wid, emit, on_done):
        self.id = wid
        self.emit = emit
        self.on_done = on_done
        self.client = None
        self.task = None
        self.runner = None
        self.awaiting = None      # phrase the user can say to confirm
        self.title = "Claude"
        self.items = 0
        self.asking = None        # question the user should answer
        self.asking_at = 0.0
        self.finished = False
        self.asked_turn = False
        self.answer_pending = False
        self.last_text = ""

    async def ui(self, op, **kw):
        await self.emit({"type": "agent", "id": self.id, "op": op, **kw})

    def _tools(self):
        win = self

        def ok(t):
            return {"content": [{"type": "text", "text": t}]}

        @tool("progress", "Show the current phase in your window. done/total optional (0 if unknown).",
              {"label": str, "done": int, "total": int})
        async def progress(a):
            await win.ui("progress", label=a["label"], done=a.get("done", 0), total=a.get("total", 0))
            return ok("shown")

        @tool("add_item", "Add one result to your window's list.", {"title": str, "detail": str, "url": str})
        async def add_item(a):
            win.items += 1
            await win.ui("item", title=a["title"], detail=a.get("detail", ""), url=a.get("url", ""))
            return ok(f"added ({win.items})")

        @tool("write_draft", "Show a draft (post, email, summary) in your window; it types out live. Replaces the "
              "previous draft.", {"text": str})
        async def write_draft(a):
            await win.ui("draft", text=a["text"])
            return ok("shown")

        @tool("ask_confirm", "Ask the user to confirm an outward action by saying a short phrase. Then stop and wait.",
              {"phrase": str, "what": str})
        async def ask_confirm(a):
            win.awaiting = a["phrase"].strip().strip('"')
            await win.ui("confirm", phrase=win.awaiting, what=a.get("what", ""))
            return ok("waiting for the user's go-ahead; end your turn now")

        @tool("ask_user", "Ask the user one short question (spoken aloud and shown in your window). Then end your "
              "turn: their answer comes back as your next message.", {"question": str})
        async def ask_user(a):
            await win.set_asking(a["question"].strip())
            return ok("asked; end your turn now and wait for the answer")

        @tool("read_site", "Open a page signed in as the user (their X, Gmail, GitHub...) and return its title and "
              "visible text. Private to this window.", {"url": str})
        async def read_site(a):
            url = a["url"].strip()
            if not url.startswith("http"):
                url = "https://" + url
            await win.ui("activity", text="Reading " + url[:60])
            r = await webread.read(url)
            if r.get("error"):
                return ok("could not read it: " + r["error"])
            return ok(f"{r.get('title', '')}\n{r.get('url', '')}\n\n{r.get('text', '')}")

        @tool("compose_email", "After CONFIRMED: put a ready Gmail draft for one recipient in the window.",
              {"to": str, "subject": str, "body": str})
        async def compose_email(a):
            url = "https://mail.google.com/mail/?view=cm&fs=1&" + urllib.parse.urlencode(
                {"to": a["to"], "su": a["subject"], "body": a["body"]})
            await win.ui("item", title="✉ " + a["to"], detail=a["subject"], url=url, compose=True)
            return ok("draft link ready in the window (the user opens and sends it)")

        @tool("copy", "Copy text to the user's clipboard.", {"text": str})
        async def copy(a):
            await asyncio.to_thread(cu.subprocess.run, ["pbcopy"], input=a["text"], text=True)
            return ok("copied")

        @tool("finish", "Mark the task done with a one-sentence summary (spoken aloud).", {"summary": str})
        async def finish(a):
            win.finished = True
            await win.ui("done", summary=a["summary"])
            await win.emit({"type": "agent_say", "id": win.id, "text": a["summary"]})
            return ok("done")

        return [progress, add_item, write_draft, ask_confirm, ask_user, read_site, compose_email, copy, finish]

    async def set_asking(self, q):
        self.asked_turn = True
        self.asking, self.asking_at = q, time.time()
        await self.ui("ask", text=q)
        await self.emit({"type": "agent_say", "id": self.id, "text": q, "question": True})

    async def start(self, task):
        self.task = task
        self.title = "Claude"
        await self.ui("task", text=task, title=self.title)
        await self.ui("progress", label="Thinking…", done=0, total=0)
        self.runner = asyncio.create_task(self._run(task))

    async def follow_up(self, text):
        self.awaiting = None
        self.asking = None
        self.answer_pending = True  # the turn still finishing must not ask again: your answer is on its way
        self.finished = False
        await self.ui("task", text=text, title=self.title)
        await self.ui("progress", label="Working on it…", done=0, total=0)
        if self.runner and not self.runner.done():
            await self.runner
        self.runner = asyncio.create_task(self._run(text))

    async def _connect(self):
        s = brain_mod.settings()
        tools = self._tools()
        server = create_sdk_mcp_server(name="win", version="1.0.0", tools=tools)
        opts = ClaudeAgentOptions(
            system_prompt=PROMPT.format(name=s["name"] or "the user", today=time.strftime("%A %d %B %Y")) + brain_mod.memory_prompt(),
            # agent windows do longer, multi-step work: Sonnet in auto mode, else the model you picked
            model=s.get("smart_model") or s["model"] if s.get("model_mode", "auto") in ("auto", "smart") else
            s.get("deep_model") if s.get("model_mode") == "deep" else s["model"],
            mcp_servers={"win": server},
            allowed_tools=[f"mcp__win__{t.name}" for t in tools] + ["WebSearch", "WebFetch"],
            disallowed_tools=["Bash", "Write", "Edit", "NotebookEdit", "Task", "Agent", "Read", "Glob", "Grep"],
            permission_mode="default", strict_mcp_config=True, setting_sources=[],
            max_buffer_size=16 * 1024 * 1024,  # screenshots and long pages must not overflow the 1 MB default
            cwd=brain_mod.DATA, max_turns=80,
        )
        self.client = ClaudeSDKClient(options=opts)
        await self.client.connect()

    async def _run(self, text):
        self.last_text = ""
        self.asked_turn = False
        self.answer_pending = False
        try:
            if self.client is None:
                await self._connect()
            await self.client.query(text)
            async for msg in self.client.receive_response():
                if isinstance(msg, AssistantMessage):
                    for b in msg.content:
                        if isinstance(b, TextBlock) and b.text.strip():
                            self.last_text = b.text.strip()
                            await self.ui("note", text=self.last_text[:6000])
                        elif isinstance(b, ToolUseBlock) and b.name in ("WebSearch", "WebFetch"):
                            q = (b.input or {}).get("query") or (b.input or {}).get("url") or ""
                            await self.ui("activity", text=("Searching " if b.name == "WebSearch" else "Reading ") + str(q)[:70])
                elif isinstance(msg, ResultMessage) and msg.is_error:
                    await self.ui("error", text=str(msg.result or "error")[:200])
            # it ended its turn with a question but forgot ask_user: still route your answer here
            if not (self.finished or self.awaiting or self.asked_turn or self.answer_pending) \
                    and self.last_text.rstrip().endswith("?"):
                await self.set_asking(self.last_text[-300:])
        except asyncio.CancelledError:
            raise
        except Exception as e:
            print("agent error:", repr(e), flush=True)
            await self.ui("error", text=f"{type(e).__name__}: {e}"[:200])

    async def close(self):
        if self.runner and not self.runner.done():
            self.runner.cancel()
        if self.client is not None:
            try:
                await self.client.disconnect()
            except Exception:
                pass
            self.client = None


class Agents:
    def __init__(self, emit):
        self.emit = emit
        self.wins = {}
        self.pending = None   # window waiting for its task (just drawn)

    def new(self, wid):
        w = AgentWindow(wid, self.emit, None)
        self.wins[wid] = w
        self.pending = wid
        return w

    async def start(self, wid, task):
        w = self.wins.get(wid) or self.new(wid)
        if self.pending == wid:
            self.pending = None
        if w.task:  # it already has a job: what you said is a follow-up for it, not a restart
            await w.follow_up(task)
        else:
            await w.start(task)

    async def ui(self, wid, op, **kw):
        await self.emit({"type": "agent", "id": wid, "op": op, **kw})

    def asking_window(self, within=180):
        """The window that most recently asked you something and is still waiting, or None."""
        ws = [w for w in self.wins.values() if w.asking and time.time() - w.asking_at < within]
        return max(ws, key=lambda w: w.asking_at) if ws else None

    async def close(self, wid):
        w = self.wins.pop(wid, None)
        if self.pending == wid:
            self.pending = None
        if w:
            await w.close()

    def match_confirm(self, text):
        """The window whose confirmation phrase the user just said (fuzzy), or None."""
        t = re.sub(r"[^a-z ]", "", text.lower()).strip()
        t = re.sub(r"^(?:hey |ok |okay )?zenith ", "", t)
        best, score = None, 0.0
        for w in self.wins.values():
            if not w.awaiting:
                continue
            p = re.sub(r"[^a-z ]", "", w.awaiting.lower()).strip()
            r = difflib.SequenceMatcher(None, t, p).ratio()
            if p and p in t:
                r = max(r, 0.9)
            if r > score:
                best, score = w, r
        return best if score >= 0.72 else None
