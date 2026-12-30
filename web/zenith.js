// Zenith UI: webcam + hand gestures (MediaPipe), voice in/out, glass cards, Claude over a websocket.
import { FilesetResolver, HandLandmarker } from '/web/vendor/vision_bundle.mjs';

const $ = (id) => document.getElementById(id);
const report = (...a) => fetch('/api/log', { method: 'POST', body: a.map(String).join(' ') }).catch(() => {});
addEventListener('error', (e) => report('js error:', e.message, e.filename, e.lineno));
addEventListener('unhandledrejection', (e) => report('js rejection:', e.reason && (e.reason.stack || e.reason)));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ---------------- apps on the rails ----------------
const LEFT = [
  { name: 'X', icon: 'x', url: 'https://x.com' },
  { name: 'ChatGPT', icon: 'chatgpt', url: 'https://chatgpt.com' },
  { name: 'YouTube', icon: 'youtube', url: 'https://youtube.com' },
  { name: 'WhatsApp', icon: 'whatsapp', url: 'https://web.whatsapp.com', full: true },
  { name: 'Discord', icon: 'discord', url: 'https://discord.com/app', full: true },
  { name: 'Spotify', icon: 'spotify', card: 'spotify', full: true },
];
const RIGHT = [
  { name: 'GitHub', icon: 'github', url: 'https://github.com' },
  { name: 'Gmail', icon: 'mail', url: 'https://mail.google.com' },
  { name: 'Claude', icon: 'claude', app: 'Claude', url: 'https://claude.ai', full: true },
  { name: 'Drive', icon: 'google-drive', url: 'https://drive.google.com', full: true },
  { name: 'VS Code', icon: 'visual-studio-code', url: 'https://vscode.dev', full: true, wide: true },
  { name: 'Today', icon: null, card: 'today' },
];
const TODAY_SVG = `<svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="#111" stroke-width="2" stroke-linecap="round"><path d="M9 6h11M9 12h11M9 18h11"/><circle cx="4" cy="6" r="1.4" fill="#111"/><circle cx="4" cy="12" r="1.4" fill="#111"/><circle cx="4" cy="18" r="1.4" fill="#111"/></svg>`;

function buildRail(el, items) {
  for (const it of items) {
    const d = document.createElement('div');
    d.className = 'app' + (it.full ? ' full' : '');
    d.dataset.hit = 'app';
    d.innerHTML = (it.icon ? `<img src="/web/icons/${it.icon}.png" alt="">` : TODAY_SVG) + `<span class="tip">${it.name}</span>`;
    d.onclick = () => launch(it, d);
    el.appendChild(d);
  }
}
buildRail($('railL'), LEFT);
buildRail($('railR'), RIGHT);

async function launch(it, el) {
  if (it.card === 'today') return toggleToday();
  if (it.card === 'spotify') { wsSend({ type: 'spotify_ctl', cmd: 'open' }); return; }  // player if music is on, else your playlists
  if (it.url && !it.app) return openWeb(it.url, it.name, it.wide);
  const img = el.querySelector('img');
  $('launchImg').src = img ? img.src : '';
  const L = $('launch');
  L.classList.remove('go'); void L.offsetWidth; L.classList.add('go');
  await sleep(450);
  const r = await fetch('/api/open', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(it.app ? { app: it.app } : { url: it.url }) })
    .then((x) => x.json()).catch(() => ({ ok: false }));
  if (it.app && !r.ok && it.url) openWeb(it.url, it.name, it.wide);  // the Mac app isn't installed: its website
}

// ---------------- cards ----------------
function updateBusy() { document.body.classList.toggle('busy', !!web || document.querySelectorAll('.card:not(.out)').length > 0); }
function makeCard(col, cls, html, id) {
  if (id && document.getElementById(id)) return document.getElementById(id);
  const c = document.createElement('div');
  c.className = `card glass ${cls}`;
  if (id) c.id = id;
  c.innerHTML = `<div class="grab"></div><div class="x" data-hit="x">✕</div>` + html;
  c.querySelector('.x').onclick = () => closeCard(c);
  $(col).appendChild(c);
  updateBusy();
  return c;
}
function closeCard(c) { if (!c || c.classList.contains('out')) return; if (c.classList.contains('agentwin')) wsSend({ type: 'agent_close', id: c.id });
  if (c.classList.contains('spotify')) wsSend({ type: 'spotify_ctl', cmd: 'stop' }); c.classList.add('out'); setTimeout(() => { c.remove(); updateBusy(); }, 300); }
function closeAll() { document.querySelectorAll('.card').forEach((c) => { if (c.id !== 'music' && !c.classList.contains('working')) closeCard(c); }); }

function esc(s) { return String(s).replace(/[&<>"]/g, (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[ch])); }
function showCard(title, body, id) {
  if (id) { const old = document.getElementById('c-' + id); if (old) old.remove(); }
  const col = web ? 'colL' : $('colR').children.length <= $('colL').children.length ? 'colR' : 'colL';
  const cards = document.querySelectorAll(`#${col} .card.reply`);
  if (cards.length >= 2) closeCard(cards[0]);
  const lines = esc(body).split('\n');
  let html = '', inList = false;
  for (const ln of lines) {
    const m = ln.match(/^\s*[-•*]\s+(.*)/);
    if (m) { if (!inList) { html += '<ul>'; inList = true; } html += `<li>${m[1]}</li>`; continue; }
    if (inList) { html += '</ul>'; inList = false; }
    html += ln.replace(/\*\*(.+?)\*\*/g, '<b>$1</b>') + '\n';
  }
  if (inList) html += '</ul>';
  makeCard(col, 'light reply', `<div class="eyebrow">Zenith</div><h3>${esc(title)}</h3><div class="body">${html.trim()}</div>`, id ? 'c-' + id : undefined);
}

// A picture Claude drew (SVG) in a glowing card. Rendered in a sandboxed frame: no scripts can run.
function showVisual(m) {
  const id = 'v-' + m.id, old = document.getElementById(id);
  const frame = `<!doctype html><html><head><style>html,body{margin:0;background:transparent;overflow:hidden}
    svg{display:block;width:100%;height:auto;max-height:100vh;font-family:-apple-system,system-ui,sans-serif;
    filter:drop-shadow(0 0 3px rgba(120,255,226,.55)) drop-shadow(0 0 10px rgba(90,200,250,.25))}</style></head><body>${m.svg}</body></html>`;
  if (old) {  // same title: redraw in place
    old.querySelector('iframe').srcdoc = frame;
    old.querySelector('.vcap').textContent = m.caption || '';
    old.classList.remove('pop'); void old.offsetWidth; old.classList.add('pop');
    return;
  }
  const used = (id) => [...$(id).children].reduce((h, e) => h + e.offsetHeight, 0);
  const col = web ? 'colL' : used('colR') <= used('colL') ? 'colR' : 'colL';  // the column with more room
  const visuals = document.querySelectorAll('.card.visual');
  if (visuals.length >= 3) closeCard(visuals[0]);
  const c = makeCard(col, 'dark visual pop', `<div class="eyebrow">${esc(m.title)}</div>
    <iframe sandbox="" scrolling="no"></iframe><div class="vcap">${esc(m.caption || '')}</div>`, id);
  const f = c.querySelector('iframe');
  f.srcdoc = frame;
}

// Orbit-style grab: pinch an app icon, pull it out of the rail (it grows as it comes toward you), let go to open
let iconDrag = null;
function startIconDrag(el) {
  const r = el.getBoundingClientRect();
  const ghost = el.cloneNode(true);
  ghost.classList.remove('hover'); ghost.classList.add('ghost');
  ghost.style.left = r.left + 'px'; ghost.style.top = r.top + 'px';
  document.body.appendChild(ghost);
  el.classList.add('lifted');
  document.body.classList.add('grabbing');
  iconDrag = { el, ghost, x0: P.x, y0: P.y, cx: r.left + r.width / 2, cy: r.top + r.height / 2, w: r.width, far: 0 };
  moveIconDrag();
}
function moveIconDrag() {
  const d = iconDrag, dx = P.x - d.x0, dy = P.y - d.y0;
  d.far = Math.hypot(dx, dy);
  const k = Math.min(1, d.far / (innerWidth * 0.3));          // 0 at the rail .. 1 near the middle
  const scale = 1 + k * 1.6;
  d.ghost.style.transform = `translate3d(${dx}px, ${dy}px, 0) scale(${scale.toFixed(3)})`;
  d.ghost.style.boxShadow = `0 ${10 + k * 40}px ${30 + k * 60}px rgba(0,0,0,${0.3 + k * 0.25})`;
}
function endIconDrag() {
  const d = iconDrag; iconDrag = null;
  document.body.classList.remove('grabbing');
  d.el.classList.remove('lifted');
  if (d.far < 50) { d.ghost.remove(); d.el.click(); return; }   // barely moved: a plain click
  // burst open toward the middle of the window
  const r = d.ghost.getBoundingClientRect();
  const tx = innerWidth / 2 - (d.cx), ty = innerHeight / 2 - (d.cy);
  d.ghost.classList.add('release');
  requestAnimationFrame(() => { d.ghost.style.transform = `translate3d(${tx}px, ${ty}px, 0) scale(5)`; });
  setTimeout(() => d.ghost.remove(), 420);
  d.el.click();
}

// ---------- Orbit Day 3: agent windows ----------
let lastCursorHand = null;
function pickHand(hands) {
  if (!hands.length) return null;
  if (hands.length === 1 || !lastCursorHand) return (lastCursorHand = hands[0]);
  // keep following the hand that was already pointing
  const d = (h) => Math.hypot(h[8].x - lastCursorHand[8].x, h[8].y - lastCursorHand[8].y);
  return (lastCursorHand = d(hands[0]) <= d(hands[1]) ? hands[0] : hands[1]);
}

// draw a window in the air: pinch with BOTH hands and pull them apart
let drawing = null, drawLost = 0;
function handPinch(lm) { return dist(lm[4], lm[8]) / dist(lm[0], lm[9]) < 0.32; }
function drawCheck(a, b) {
  const both = handPinch(a) && handPinch(b);
  if (!both) { if (drawing && ++drawLost > 3) drawEnd(); return !!drawing; }
  drawLost = 0;
  const pa = videoToScreen({ x: (a[4].x + a[8].x) / 2, y: (a[4].y + a[8].y) / 2 });
  const pb = videoToScreen({ x: (b[4].x + b[8].x) / 2, y: (b[4].y + b[8].y) / 2 });
  const r = { x: Math.min(pa.x, pb.x), y: Math.min(pa.y, pb.y), w: Math.abs(pa.x - pb.x), h: Math.abs(pa.y - pb.y) };
  if (!drawing) {
    const el = document.createElement('div'); el.className = 'drawrect'; el.innerHTML = '<span>New window</span>';
    document.body.appendChild(el); drawing = { el, r };
  }
  // smooth the rectangle a little
  const o = drawing.r; for (const k of ['x', 'y', 'w', 'h']) o[k] += (r[k] - o[k]) * 0.5;
  Object.assign(drawing.el.style, { left: o.x + 'px', top: o.y + 'px', width: o.w + 'px', height: o.h + 'px' });
  drawing.el.classList.toggle('big', o.w > 160 && o.h > 110);
  return true;
}
function drawEnd() {
  const d = drawing; drawing = null; drawLost = 0;
  if (!d) return;
  if (d.r.w > 160 && d.r.h > 110) {
    const id = 'w' + Math.random().toString(36).slice(2, 8);
    d.el.classList.add('become'); setTimeout(() => d.el.remove(), 350);
    spawnAgentWin(id, d.r, true);
    wsSend({ type: 'agent_new', id });
  } else { d.el.classList.add('cancel'); setTimeout(() => d.el.remove(), 250); }
}

const agentWins = {};
let agentCascade = 0;
function spawnAgentWin(id, r, listening) {
  if (agentWins[id]) return agentWins[id];
  const W = 340, H = 420;
  if (!r) { const n = agentCascade++ % 4; r = { x: 130 + n * 36, y: 70 + n * 30, w: W, h: H }; }
  const w = Math.max(300, Math.min(420, r.w)), h = Math.max(260, Math.min(innerHeight - 160, r.h));
  const x = Math.max(110, Math.min(innerWidth - w - 110, r.x)), y = Math.max(56, Math.min(innerHeight - h - 130, r.y));
  const c = document.createElement('div');
  c.className = 'card agentwin glass dark' + (listening ? ' listening' : '');
  c.id = id;
  Object.assign(c.style, { position: 'fixed', left: x + 'px', top: y + 'px', width: w + 'px', height: h + 'px' });
  c.innerHTML = `<div class="grab"></div><div class="x" data-hit="x">✕</div>
    <div class="aw-head"><span class="aw-logo">✳</span><b class="aw-title">Zenith</b><b class="aw-mic" data-hit="btn" title="Talk to this window">🎙</b></div>
    <div class="aw-orb"><i></i></div>
    <div class="aw-task"></div>
    <div class="aw-prog"><span class="aw-label">Listening…</span><i class="aw-bar"><b></b></i></div>
    <div class="aw-scroll"><div class="aw-list"></div><div class="aw-out md"></div><div class="aw-draft md"></div></div>
    <div class="aw-foot"></div>`;
  c.querySelector('.x').onclick = () => closeCard(c);
  c.querySelector('.aw-mic').onclick = () => { c.classList.add('listening'); wsSend({ type: 'agent_listen', id }); };
  document.body.appendChild(c);
  agentWins[id] = c; updateBusy();
  return c;
}
function livePartial(text, target) {
  caption(`<span class="you">${esc(text)}</span>`, 4000);
  if (state === 'LISTENING') $('status').textContent = text.split(/\s+/).slice(-5).join(' ').toUpperCase();
  const lw = target && agentWins[target] ? agentWins[target].querySelector('.aw-task') : null;
  if (lw) { lw.textContent = text; lw.classList.add('on'); }
}
// small, safe markdown: headings, bold/italic, code, links, bullet and numbered lists, paragraphs
function md(src) {
  const inline = (t) => esc(t)
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>').replace(/__([^_]+)__/g, '<b>$1</b>')
    .replace(/(^|[\s(])\*([^*\n]+)\*(?=[\s).,!?:;]|$)/g, '$1<i>$2</i>')
    .replace(/\[([^\]]+)\]\((https?:[^)\s]+)\)/g, '<a data-url="$2">$1</a>')
    .replace(/(^|\s)(https?:\/\/[^\s<]+)/g, '$1<a data-url="$2">$2</a>');
  let html = '', list = null;
  const close = () => { if (list) { html += `</${list}>`; list = null; } };
  for (const raw of String(src).replace(/\r/g, '').split('\n')) {
    const line = raw.trimEnd();
    let m;
    if (!line.trim()) { close(); continue; }
    if ((m = line.match(/^\s*#{1,6}\s+(.*)/))) { close(); html += `<h4>${inline(m[1])}</h4>`; }
    else if ((m = line.match(/^\s*[-*•]\s+(.*)/))) { if (list !== 'ul') { close(); html += '<ul>'; list = 'ul'; } html += `<li>${inline(m[1])}</li>`; }
    else if ((m = line.match(/^\s*\d+[.)]\s+(.*)/))) { if (list !== 'ol') { close(); html += '<ol>'; list = 'ol'; } html += `<li>${inline(m[1])}</li>`; }
    else if (/^\s*(---+|\*\*\*+)\s*$/.test(line)) { close(); html += '<hr>'; }
    else { close(); html += `<p>${inline(line)}</p>`; }
  }
  close();
  return html;
}
function mdLinks(el) { el.querySelectorAll('a[data-url]').forEach((a) => { a.dataset.hit = 'btn'; a.onclick = () => openWeb(a.dataset.url, '', true); }); }
function typeOut(el, text) {
  clearInterval(el._t); let i = 0; el.innerHTML = ''; el.classList.add('on');
  const box = el.closest('.aw-scroll');
  el._t = setInterval(() => {
    i += 6; el.innerHTML = md(text.slice(0, i));
    if (box && box.scrollHeight - box.scrollTop - box.clientHeight < 80) box.scrollTop = 1e6;  // follow unless you scrolled up
    if (i >= text.length) { clearInterval(el._t); mdLinks(el); }
  }, 16);
}
function agentEvent(m) {
  const c = agentWins[m.id] || spawnAgentWin(m.id);
  const $c = (q) => c.querySelector(q);
  switch (m.op) {
    case 'task':
      c.classList.remove('listening', 'asking', 'finished'); c.classList.add('working');
      $c('.aw-title').textContent = m.title || 'Claude';
      $c('.aw-task').textContent = m.text; $c('.aw-task').classList.add('on');
      break;
    case 'progress': {
      $c('.aw-label').textContent = m.total ? `${m.label} · ${m.done} / ${m.total}` : m.label;
      const b = $c('.aw-bar b');
      b.style.width = m.total ? (100 * m.done / m.total).toFixed(0) + '%' : '';
      $c('.aw-bar').classList.toggle('indef', !m.total);
      break;
    }
    case 'activity': $c('.aw-label').textContent = m.text; $c('.aw-bar').classList.add('indef'); break;
    case 'item': {
      const it = document.createElement('div');
      it.className = 'aw-item' + (m.url ? ' link' : '');
      it.innerHTML = `<b>${esc(m.title)}</b>${m.detail ? `<span>${esc(m.detail)}</span>` : ''}`;
      if (m.url) { it.dataset.hit = 'btn'; it.onclick = () => openWeb(m.url, m.compose ? 'Gmail' : m.title, true); }
      $c('.aw-list').appendChild(it);
      $c('.aw-scroll').scrollTop = 1e6;
      break;
    }
    case 'draft': typeOut($c('.aw-draft'), m.text); break;
    case 'listening': c.classList.add('listening'); $c('.aw-label').textContent = 'Listening…'; break;
    case 'heard': c.classList.remove('listening'); if (!m.text) $c('.aw-label').textContent = 'Didn’t catch that. Tap 🎙 to try again'; break;
    case 'ask': {
      c.classList.add('asking'); c.classList.remove('listening');
      const f = $c('.aw-foot'); f.className = 'aw-foot ask'; f.textContent = m.text;
      $c('.aw-label').textContent = 'Waiting for your answer'; $c('.aw-bar').classList.remove('indef');
      break;
    }
    case 'note': { const o = $c('.aw-out'); o.innerHTML = md(m.text); o.classList.add('on'); mdLinks(o); $c('.aw-scroll').scrollTop = 1e6; break; }
    case 'confirm': {
      const f = $c('.aw-foot'); f.className = 'aw-foot confirm'; f.dataset.hit = 'btn';
      f.innerHTML = `Say “${esc(m.phrase)}”${m.what ? `<small>${esc(m.what)}</small>` : ''}`;
      f.onclick = () => { wsSend({ type: 'ask', text: m.phrase }); };
      $c('.aw-label').textContent = 'Ready for review'; $c('.aw-bar').classList.remove('indef');
      break;
    }
    case 'done':
      c.classList.remove('working'); c.classList.add('finished');
      $c('.aw-label').textContent = '✓ ' + (m.summary || 'Done'); $c('.aw-bar').classList.remove('indef'); $c('.aw-bar b').style.width = '100%';
      { const f = $c('.aw-foot'); if (f.classList.contains('confirm')) { f.className = 'aw-foot'; f.textContent = ''; delete f.dataset.hit; } }
      break;
    case 'error': $c('.aw-label').textContent = '⚠ ' + m.text; c.classList.remove('working'); break;
  }
}

// swipe away: a quick sideways sweep of an open hand flings the card (or the site panel) under it off screen
let swipePrev = null, swipeCool = 0;
function swipeCheck(A, t, nExt, pinchD) {
  if (pinching || scrolling || drawing || nExt < 3 || pinchD < 0.5) { swipePrev = null; return; }
  if (swipePrev && t - swipePrev.t > 0) {
    const vx = (A.x - swipePrev.x) / (t - swipePrev.t);
    const fast = Math.abs(vx) > innerWidth * 1.9;
    if (fast && performance.now() > swipeCool) {
      const target = inWeb(P.x, P.y) ? 'web' : document.elementFromPoint(P.x, P.y)?.closest('.card');
      if (target) { swipeCool = performance.now() + 900; fling(target, Math.sign(vx)); }
    }
  }
  swipePrev = { x: A.x, t };
}
function nearestBtn(card, x, y) {
  let best = null, bd = 70;  // within 70 px counts as meaning that button
  card.querySelectorAll('[data-cmd]').forEach((b) => {
    const r = b.getBoundingClientRect(), d = Math.hypot(x - (r.left + r.width / 2), y - (r.top + r.height / 2));
    if (d < bd) { bd = d; best = b; }
  });
  return best;
}
function fling(target, dir) {
  if (target && (target.id === 'music' || target.classList?.contains('agentwin'))) return;  // these close only with their ✕
  if (target === 'web') { closeWeb(web); return; }
  const c = target;
  const r = c.getBoundingClientRect();
  Object.assign(c.style, { position: 'fixed', left: r.left + 'px', top: r.top + 'px', width: r.width + 'px', margin: 0 });
  document.body.appendChild(c);
  c.style.transition = 'transform .38s cubic-bezier(.3,.6,.4,1), opacity .38s';
  requestAnimationFrame(() => { c.style.transform = `translateX(${dir * innerWidth * 0.9}px) rotate(${dir * 12}deg)`; c.style.opacity = 0; });
  if (c.classList.contains('agentwin')) wsSend({ type: 'agent_close', id: c.id });
  setTimeout(() => { c.remove(); updateBusy(); }, 400);
}

// Weather
function showWeather(w) {
  const old = document.getElementById('weather'); if (old) closeCard(old);
  const d = (w.desc || '').toLowerCase();
  const icon = /thunder/.test(d) ? '⛈' : /snow|sleet/.test(d) ? '❄️' : /rain|drizzle|shower/.test(d) ? '🌧' :
    /fog|mist|haze/.test(d) ? '🌫' : /overcast|cloud/.test(d) ? (/partly/.test(d) ? '⛅' : '☁️') : '☀️';
  const col = web ? 'colL' : 'colR';
  const c = makeCard(col, 'light weather', `<div class="eyebrow">${esc(w.place)}</div>
    <div class="wx-main"><span class="wx-icon">${icon}</span><span class="wx-temp">${esc(w.temp)}°</span></div>
    <div class="wx-desc">${esc(w.desc)} · feels ${esc(w.feels)}°</div>
    <div class="wx-row"><span>H ${esc(w.high)}° · L ${esc(w.low)}°</span><span>☔ ${esc(w.rain)}%</span><span>💨 ${esc(w.wind)} km/h</span></div>`, 'weather');
  setTimeout(() => closeCard(c), 60000);
}

// Timers: a live countdown chip under the toggles
let timerItems = [], timerBase = 0;
function setTimers(items) { timerItems = items || []; timerBase = performance.now(); drawTimers(); }
function drawTimers() {
  let el = document.getElementById('timers');
  if (!timerItems.length) { if (el) el.remove(); return; }
  if (!el) { el = document.createElement('div'); el.id = 'timers'; el.className = 'glass dark'; document.body.appendChild(el); }
  const gone = (performance.now() - timerBase) / 1000;
  const live = timerItems.map((t) => ({ ...t, left: Math.max(0, Math.round(t.left - gone)) })).filter((t) => t.left > 0);
  if (!live.length) { el.remove(); timerItems = []; return; }
  el.innerHTML = live.map((t) => `<span>⏱ ${esc(t.label)} <b>${Math.floor(t.left / 60)}:${String(t.left % 60).padStart(2, '0')}</b></span>`).join('');
}
setInterval(() => timerItems.length && drawTimers(), 1000);

// Today
async function renderToday() {
  const c = document.getElementById('today');
  if (!c) return;
  const todos = await (await fetch('/api/todos')).json();
  const left = todos.filter((t) => !t.done).length;
  const d = new Date();
  c.querySelector('.eyebrow').textContent = d.toLocaleDateString(undefined, { weekday: 'long', month: 'short', day: 'numeric' });
  c.querySelector('h3').textContent = `Today · ${left} left`;
  const list = c.querySelector('.list');
  list.innerHTML = todos.length ? '' : '<div class="empty">Nothing yet. Try: “Zenith, remind me to finish the deck.”</div>';
  for (const t of todos) {
    const r = document.createElement('div');
    r.className = 'todo' + (t.done ? ' done' : '');
    r.dataset.hit = 'todo';
    r.innerHTML = `<span class="c">${t.done ? '✓' : ''}</span><span>${esc(t.text)}</span>`;
    r.onclick = async () => { await fetch('/api/todos', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ op: 'toggle', id: t.id }) }); renderToday(); };
    list.appendChild(r);
  }
}
function toggleToday() {
  const c = document.getElementById('today');
  if (c) return closeCard(c);
  makeCard('colL', 'dark', '<div class="eyebrow"></div><h3>Today</h3><div class="list"></div>', 'today');
  renderToday();
}

// Music (Apple Music app)
let musicTimer = null;
async function renderMusic(cmd) {
  const c = document.getElementById('music');
  if (!c || c.classList.contains('spotify')) { clearInterval(musicTimer); return; }
  const r = await fetch('/api/music', cmd ? { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ cmd }) } : {});
  const s = await r.json();
  const on = s.name !== undefined;
  c.querySelector('.t').textContent = on ? s.name : 'Nothing playing';
  c.querySelector('.a').textContent = on ? s.artist : 'Pinch ▶ to start Music';
  c.querySelector('.bar i').style.width = on && s.duration ? `${(100 * s.position) / s.duration}%` : '0';
  c.querySelector('.pp').textContent = s.state === 'playing' ? '❚❚' : '▶';
}
function toggleMusic() {
  const c = document.getElementById('music');
  if (c && c.classList.contains('spotify')) return;  // Spotify player already up: keep it
  if (c) return closeCard(c);
  const card = makeCard('colR', 'dark music', `<div class="eyebrow">Music</div><div class="art">♪</div><div class="t"></div><div class="a"></div><div class="bar"><i></i></div>
    <div class="ctl"><b data-hit="btn" data-cmd="prev">⏮</b><b class="pp" data-hit="btn" data-cmd="play">▶</b><b data-hit="btn" data-cmd="next">⏭</b></div>`, 'music');
  card.querySelectorAll('[data-cmd]').forEach((b) => (b.onclick = () => renderMusic(b.dataset.cmd)));
  renderMusic();
  clearInterval(musicTimer);
  musicTimer = setInterval(() => renderMusic(), 2000);
}

// ---------------- Spotify: playlist picker + player ----------------
function spotifyPick(items) {
  const old = document.getElementById('sppick'); if (old) old.remove();
  const tiles = items.slice(0, 12).map((it, i) => `<div class="sptile" data-hit="btn" data-i="${i}">
      <div class="spimg"${it.art ? ` style="background-image:url('${esc(it.art)}')"` : ''}>${it.art ? '' : '♪'}</div>
      <div class="spname">${esc(it.name)}</div></div>`).join('');
  const c = makeCard('colR', 'dark sppick', `<div class="eyebrow">Spotify · which playlist?</div><div class="spgrid">${tiles}</div>
    <div class="sphint">Say its name, or pinch one</div>`, 'sppick');
  c.querySelectorAll('.sptile').forEach((t) => (t.onclick = () => { wsSend({ type: 'spotify_play', item: items[+t.dataset.i] }); closeCard(c); }));
}
function spotifyCard(pl) {
  const pick = document.getElementById('sppick'); if (pick) closeCard(pick);
  const old = document.getElementById('music'); if (old && !old.classList.contains('spotify')) { clearInterval(musicTimer); old.remove(); }
  let c = document.getElementById('music');
  if (!c) {
    c = makeCard('colR', 'dark music spotify', `<div class="eyebrow">Spotify · <span class="pl"></span></div>
      <div class="sptracks list"><div class="spempty">Loading songs…</div></div><div class="art">♪</div>
      <div class="t">Starting…</div><div class="a"></div><div class="bar"><i></i></div><div class="tm"><span class="p">0:00</span><span class="d"></span></div>
      <div class="ctl"><b data-hit="btn" data-cmd="prev">⏮</b><b class="pp" data-hit="btn" data-cmd="play">▶</b><b data-hit="btn" data-cmd="next">⏭</b><b class="spl" data-hit="btn" title="Song list">☰</b></div>`, 'music');
    c.querySelector('.spl').onclick = () => {  // switch between the player and the song list
      const on = c.classList.toggle('listmode');
      c.querySelector('.spl').textContent = on ? '♪' : '☰';
      if (on) wsSend({ type: 'spotify_tracks' });
    };
    c.querySelectorAll('[data-cmd]').forEach((b) => (b.onclick = () => {
      const cmd = b.dataset.cmd === 'play' ? (c.classList.contains('playing') ? 'pause' : 'play') : b.dataset.cmd;
      wsSend({ type: 'spotify_ctl', cmd });
      if (b.dataset.cmd === 'play') c.classList.toggle('playing');  // instant feedback; the next state confirms it
      spotifyPP(c);
    }));
  }
  c.querySelector('.pl').textContent = pl ? pl.name : '';
}
function spotifyTracks(items) {
  const c = document.getElementById('music'); if (!c) return;
  const box = c.querySelector('.sptracks');
  if (!items.length) { box.innerHTML = '<div class="spempty">No songs found on this playlist.</div>'; return; }
  const now = c.querySelector('.t').textContent;
  box.innerHTML = items.map((it) => `<div class="sptrack${it.title === now ? ' now' : ''}" data-hit="btn" data-i="${it.i}">
    <div class="sptimg"${it.art ? ` style="background-image:url('${esc(it.art)}')"` : ''}></div>
    <div class="sptxt"><div class="sptt">${esc(it.title)}</div><div class="spta">${esc(it.artist)}</div></div><div class="sptd">${esc(it.dur)}</div></div>`).join('');
  box.querySelectorAll('.sptrack').forEach((r) => (r.onclick = () => {
    wsSend({ type: 'spotify_track', i: +r.dataset.i });
    box.querySelectorAll('.sptrack.now').forEach((x) => x.classList.remove('now')); r.classList.add('now');
  }));
  const cur = box.querySelector('.now'); if (cur) cur.scrollIntoView({ block: 'center' });
}
function spotifyPP(c) { c.querySelector('.pp').textContent = c.classList.contains('playing') ? '⏸' : '▶'; }
function spotifyState(m) {
  const c = document.getElementById('music');
  if (!c || !c.classList.contains('spotify')) return;
  if (m.title && c.querySelector('.t').textContent !== m.title) {
    c.querySelector('.t').textContent = m.title;
    c.querySelectorAll('.sptrack').forEach((r) => r.classList.toggle('now', r.querySelector('.sptt').textContent === m.title));
  }
  c.querySelector('.a').textContent = m.artist || '';
  const art = c.querySelector('.art');
  if (m.art && art.dataset.src !== m.art) { art.dataset.src = m.art; art.textContent = ''; art.style.backgroundImage = `url('${m.art}')`; art.classList.add('img'); }
  c.classList.toggle('playing', !!m.playing); spotifyPP(c);
  c.querySelector('.bar i').style.width = m.max ? `${(100 * m.value) / m.max}%` : '0';
  c.querySelector('.p').textContent = m.pos || ''; c.querySelector('.d').textContent = m.dur || '';
}

// Notification pill
let pillT;
// what Zenith remembers about you: each fact has a ✕ to forget it
function showMemory(items) {
  const old = document.getElementById('c-memory');
  const rows = items.length ? items.map((t) => `<div class="mem-row"><span>${esc(t)}</span><b data-hit="btn" class="mem-x" data-t="${esc(t)}">✕</b></div>`).join('')
    : '<div class="mem-empty">Nothing yet.</div>';
  const html = `<div class="eyebrow">Memory · ${items.length}</div><div class="body mem-list">${rows}</div>`;
  const c = old || makeCard(web ? 'colL' : 'colR', 'dark memory', html, 'c-memory');
  if (old) { c.querySelector('.eyebrow').textContent = `Memory · ${items.length}`; c.querySelector('.mem-list').innerHTML = rows; }
  c.querySelectorAll('.mem-x').forEach((b) => (b.onclick = () => { b.parentElement.classList.add('gone'); wsSend({ type: 'memory_forget', text: b.dataset.t }); }));
}
// a tiny confirmation (and soft tick) for commands that don't speak: volume, pause, next, close...
let ackT, actx;
function ack(icon, text) {
  $('ackIcon').textContent = icon || '✓'; $('ackText').textContent = text || '';
  $('ack').classList.add('show');
  clearTimeout(ackT); ackT = setTimeout(() => $('ack').classList.remove('show'), 1400);
  try {
    actx = actx || new AudioContext();
    const o = actx.createOscillator(), g = actx.createGain(), t = actx.currentTime;
    o.frequency.setValueAtTime(1320, t); o.frequency.exponentialRampToValueAtTime(880, t + 0.06);
    g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(0.05, t + 0.01); g.gain.exponentialRampToValueAtTime(0.0001, t + 0.09);
    o.connect(g).connect(actx.destination); o.start(t); o.stop(t + 0.1);
  } catch {}
}
function notify(title, text) {
  $('pillTitle').textContent = title; $('pillText').textContent = text;
  $('pill').classList.add('show');
  clearTimeout(pillT); pillT = setTimeout(() => $('pill').classList.remove('show'), 5000);
}

// ---------------- status + caption ----------------
let state = 'READY';
function setStatus(s) {
  state = s; $('status').textContent = s; $('miniText').textContent = s;
  const n = { READY: 0, LISTENING: 1, TRANSCRIBING: 1, WAKING: 2, THINKING: 2, WORKING: 3, SPEAKING: 4 }[s] ?? 0;
  document.querySelectorAll('#dots i').forEach((d, i) => d.classList.toggle('on', i < n));
}
// like Orbit: the status word names what just opened (GMAIL, X…) for a moment
let flashT;
function flashStatus(word) {
  if (!word) return;
  $('status').textContent = String(word).toUpperCase();
  clearTimeout(flashT); flashT = setTimeout(() => { $('status').textContent = state; }, 1600);
}
let capT;
function caption(html, ms = 9000) { $('caption').innerHTML = html; $('caption').style.opacity = 1; clearTimeout(capT); capT = setTimeout(() => ($('caption').style.opacity = 0), ms); }

// ---------------- websocket to the brain (mic + speaker live in the Mac app, not this page) ----------------
let ws, claudeBusy = false, speaking = false, serverLevel = 0;
const wsSend = (o) => ws && ws.readyState === 1 && ws.send(JSON.stringify(o));

// ---------------- camera vision: snapshots for Claude + annotations on the camera view ----------------
// Coordinates are 0-1000 across / down the camera view exactly as you see it (mirror image, full window), so
// what Claude points at in a snapshot lands on the same spot on screen.
let annos = [], annoT0 = 0, annoRaf = 0;
const ANNO = '#78ffe2';
function annoResize() { const c = $('anno'); c.width = innerWidth * devicePixelRatio; c.height = innerHeight * devicePixelRatio; }
addEventListener('resize', () => { annoResize(); drawAnnos(performance.now()); });
function drawAnnosOn(ctx, W, H, t, glow) {
  const X = (v) => (v / 1000) * W, Y = (v) => (v / 1000) * H, u = Math.min(W, H) / 1000;
  ctx.lineCap = 'round'; ctx.lineJoin = 'round';
  for (const a of annos) {
    const pulse = 1 + 0.06 * Math.sin((t - annoT0) / 260);
    ctx.save();
    ctx.strokeStyle = a.color || ANNO; ctx.fillStyle = a.color || ANNO;
    ctx.lineWidth = Math.max(3, 6 * u); ctx.shadowColor = a.color || ANNO; ctx.shadowBlur = glow ? 18 * u : 0;
    let lx = X(a.x), ly = Y(a.y);
    if (a.kind === 'arrow') {
      const x1 = X(a.x), y1 = Y(a.y), x2 = X(a.x2 ?? a.x), y2 = Y(a.y2 ?? a.y);
      ctx.setLineDash([22 * u, 14 * u]); ctx.lineDashOffset = -((t - annoT0) / 18);
      ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke(); ctx.setLineDash([]);
      const ang = Math.atan2(y2 - y1, x2 - x1), hl = 34 * u;
      ctx.beginPath(); ctx.moveTo(x2, y2);
      ctx.lineTo(x2 - hl * Math.cos(ang - 0.45), y2 - hl * Math.sin(ang - 0.45));
      ctx.lineTo(x2 - hl * Math.cos(ang + 0.45), y2 - hl * Math.sin(ang + 0.45)); ctx.closePath(); ctx.fill();
    } else if (a.kind === 'circle') {
      const r = X(a.r || 60) * pulse;
      ctx.beginPath(); ctx.arc(X(a.x), Y(a.y), r, 0, Math.PI * 2); ctx.stroke(); ly = Y(a.y) - r - 14 * u;
    } else if (a.kind === 'box') {
      const w = X(a.w || 100), h = Y(a.h || 100), x = X(a.x), y = Y(a.y), rr = 14 * u;
      ctx.beginPath(); ctx.roundRect ? ctx.roundRect(x, y, w, h, rr) : ctx.rect(x, y, w, h); ctx.stroke();
      lx = x + w / 2; ly = y - 14 * u;
    } else if (a.kind === 'dot') {
      ctx.beginPath(); ctx.arc(X(a.x), Y(a.y), 12 * u * pulse, 0, Math.PI * 2); ctx.fill(); ly = Y(a.y) - 26 * u;
    }
    if (a.text) {
      ctx.shadowBlur = 0; ctx.font = `600 ${Math.max(15, 26 * u)}px system-ui, -apple-system`;
      const tw = ctx.measureText(a.text).width, ph = Math.max(15, 26 * u) * 1.5, pw = tw + 24 * u;
      const bx = Math.min(W - pw - 6, Math.max(6, lx - pw / 2)), by = Math.min(H - ph - 6, Math.max(6, ly - ph));
      ctx.fillStyle = 'rgba(6,16,22,.78)'; ctx.beginPath(); ctx.roundRect ? ctx.roundRect(bx, by, pw, ph, ph / 2) : ctx.rect(bx, by, pw, ph); ctx.fill();
      ctx.strokeStyle = a.color || ANNO; ctx.lineWidth = Math.max(1.5, 2 * u); ctx.stroke();
      ctx.fillStyle = '#fff'; ctx.textBaseline = 'middle'; ctx.fillText(a.text, bx + 12 * u, by + ph / 2);
    }
    ctx.restore();
  }
}
function drawAnnos(t) {
  const c = $('anno'), ctx = c.getContext('2d');
  ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.clearRect(0, 0, c.width, c.height);
  ctx.setTransform(devicePixelRatio, 0, 0, devicePixelRatio, 0, 0);
  drawAnnosOn(ctx, innerWidth, innerHeight, t, true);
}
function annoLoop(t) { drawAnnos(t); annoRaf = annos.length ? requestAnimationFrame(annoLoop) : 0; }
function setAnnos(shapes, replace) {
  if (!$('anno').width) annoResize();
  annos = (replace === false ? annos : []).concat(shapes || []).slice(-24); annoT0 = performance.now();
  if (!annoRaf) annoRaf = requestAnimationFrame(annoLoop);
  if (!annos.length) drawAnnos(0);
}
// what the camera shows right now, cropped and mirrored exactly like the screen (optionally with the annotations)
function camSnap(withAnno, maxW) {
  const v = $('cam'), vw = v.videoWidth, vh = v.videoHeight;
  if (!vw) return null;
  const W = Math.min(maxW || 1024, innerWidth), H = Math.round(W * innerHeight / innerWidth);
  const c = document.createElement('canvas'); c.width = W; c.height = H;
  const ctx = c.getContext('2d');
  const s = Math.max(W / vw, H / vh), dw = vw * s, dh = vh * s;
  ctx.save(); ctx.translate(W, 0); ctx.scale(-1, 1);               // mirror, as on screen
  ctx.drawImage(v, (W - dw) / 2, (H - dh) / 2, dw, dh); ctx.restore();
  // how bright is the view? (sampled before annotations) - a dark room makes vision useless, so say so at once
  let lum = 0; try { const px = ctx.getImageData(0, 0, W, H).data; let n = 0;
    for (let i = 0; i < px.length; i += 4 * 97) { lum += 0.2126 * px[i] + 0.7152 * px[i + 1] + 0.0722 * px[i + 2]; n++; } lum /= n; } catch {}
  if (withAnno && annos.length) drawAnnosOn(ctx, W, H, performance.now(), false);
  return { data: c.toDataURL('image/jpeg', 0.72).split(',')[1], w: W, h: H, lum: Math.round(lum) };
}
function setEye(mode) { liveOn = mode === 'live';
  const e = $('eye'); e.className = mode ? 'on ' + mode : ''; e.querySelector('span').textContent = mode === 'live' ? 'LIVE' : 'WATCHING'; }
function settle() { if (!claudeBusy && !speaking && !['LISTENING', 'TRANSCRIBING'].includes(state)) setStatus('READY'); }
function connect() {
  ws = new WebSocket(`ws://${location.host}/ws`);
  ws.onmessage = (e) => {
    const m = JSON.parse(e.data);
    switch (m.type) {
      case 'status':
        setStatus(m.text);
        if (m.text === 'LISTENING') caption('<span class="you">Listening…</span>', 20000);
        if (m.text === 'THINKING' || m.text === 'WAKING') claudeBusy = true;
        if (m.text === 'READY') { claudeBusy = false; serverLevel = 0; }
        break;
      case 'heard': m.text ? caption(`<span class="you">“${esc(m.text)}”</span>`) : caption('<span class="you">Didn’t catch that.</span>', 2500); break;
      case 'level': serverLevel = m.v; break;
      case 'partial': livePartial(m.text, m.target); break;
      case 'agent_spawn': spawnAgentWin(m.id); break;
      case 'agent': agentEvent(m); break;
      case 'speaking': speaking = m.on; if (m.on) setStatus('SPEAKING'); else { serverLevel = 0; settle(); } break;
      case 'text': caption(esc(m.text), 14000); break;
      case 'tool': setStatus('WORKING'); $('miniText').textContent = m.name.toUpperCase(); break;
      case 'card': showCard(m.title, m.body, m.id === 'notes' ? 'notes' : undefined); break;
      case 'visual': showVisual(m); break;
      case 'cam_snap': { const f = camSnap(m.anno !== false, m.maxW); wsSend({ type: 'cam_frame', id: m.id, ...(f || { error: 'camera not ready' }) }); break; }
      case 'anno': setAnnos(m.shapes, m.replace); break;
      case 'eye': setEye(m.mode); break;
      case 'clear_visuals': document.querySelectorAll('.card.visual').forEach(closeCard); break;
      case 'weather': showWeather(m); break;
      case 'timers': setTimers(m.items); break;
      case 'web': openWeb(m.url, m.title, m.wide); flashStatus(m.title); break;
      case 'music_card': toggleMusic(); break;
      case 'spotify_pick': spotifyPick(m.items); break;
      case 'spotify_pick_close': { const p = document.getElementById('sppick'); if (p) closeCard(p); break; }
      case 'ack': ack(m.icon, m.text); break;
      case 'memory': showMemory(m.items); break;
      case 'onboard': startOnboarding(); break;
      case 'spotify_card': spotifyCard(m.playlist); break;
      case 'spotify_state': spotifyState(m); break;
      case 'spotify_tracks': spotifyTracks(m.items); break;
      case 'close_all': closeAll(); closeAllWebs(); break;
      case 'panel_scroll_cmd': if (web && web.rect) wsSend({ type: 'panel_scroll', wid: web.id, x: web.rect.w / 2, y: web.rect.h / 2, dy: m.dy }); break;
      case 'panel':
        if (m.name) { const w = findWeb(m.name); if (w) setActiveWeb(w); else if (m.action === 'close') break; }
        if (!web) break;
        if (m.action === 'close') closeWeb();
        else if (m.action === 'close_all') closeAllWebs();
        else if (m.action === 'back') wsSend({ type: 'panel_back', wid: web.id });
        else if (m.action === 'reload') wsSend({ type: 'panel_reload', wid: web.id });
        else setWide(m.action === 'expand');
        break;
      case 'notify': notify(m.title, m.text); break;
      case 'todos': if (!document.getElementById('today')) toggleToday(); else renderToday(); break;
      case 'launch': notify('Opening', m.name); break;
      case 'mini': document.body.classList.toggle('mini', m.on); break;
      case 'error': caption(`<span class="you">${esc(m.friendly || m.text)}</span>`); notify('Zenith hit a snag', (m.friendly || m.text).slice(0, 140)); break;
      case 'done': claudeBusy = false; settle(); break;
      case 'settings': applyToggles(m.settings); if (st && !st.dirty) { st.s = m.settings; } break;
      case 'wake': setStatus('LISTENING'); setFollow(false); break;
      case 'follow': setFollow(m.on, m.secs); break;
      case 'health': setHealth(m); break;
      case 'model_used': lastModel = m.model; if (m.fast) lastFast = m.fast === 'on' ? 'on' : m.why || m.fast; break;
      case 'settings_open': openSettings(m.tab); break;
      case 'health_toggle': $('health').classList.toggle('hide'); break;
      case 'reopen': reopenLast(); break;
      case 'tour': showTour(); break;
      case 'recording': onRecording(m); break;
    }
  };
  ws.onclose = () => setTimeout(connect, 1000);
}
connect();
function ask(text) {
  if (!text.trim()) return;
  claudeBusy = true;
  caption(`<span class="you">“${esc(text)}”</span>`);
  setStatus('THINKING');
  wsSend({ type: 'ask', text });
}
function stopAll() { wsSend({ type: 'stop' }); claudeBusy = false; setStatus('READY'); }
$('miniStop').onclick = stopAll;
function listen(manual = false) { wsSend({ type: 'listen', manual }); }
function finishListen() { wsSend({ type: 'listen_end' }); }

// ---------------- web panels: sites open INSIDE Zenith, several side by side (each a native WebKit view over its card) ----------------
let webs = [];   // open sites, oldest first: { id, card, url, host, rect }
let web = null;  // the active one: last opened, or the one your hand is over (Claude reads/acts on this one)
const MAX_WEBS = 3;
let webSeq = 0;
const hostOf = (u) => { try { return new URL(u).hostname.replace(/^www\./, ''); } catch { return ''; } };
function webRect(w = web) {
  const b = w.card.querySelector('.web-body').getBoundingClientRect();
  return { x: Math.round(b.left), y: Math.round(b.top), w: Math.round(b.width), h: Math.round(b.height) };
}
function setActiveWeb(w) {
  if (!w || w === web) return;
  web = w; webs.forEach((x) => x.card.classList.toggle('active', x === w));
  wsSend({ type: 'panel_focus', wid: w.id });
}
// lay the open sites out right-to-left (newest on the right); 2 keep your cards column, 3 use the full width
function layoutWebs() {
  const n = webs.length, wide = webs.find((w) => w.card.classList.contains('wide'));
  document.body.classList.toggle('webopen', n > 0);
  document.body.classList.toggle('webmulti', n > 2 || !!wide);
  webs.forEach((w, i) => {
    const hidden = !!wide && w !== wide;
    w.card.style.display = hidden ? 'none' : '';
    wsSend({ type: 'panel_hide', wid: w.id, on: hidden });
    if (wide || n === 1) { w.card.style.width = w.card.style.right = ''; return; }
    const left = n > 2 ? 112 : 120 + 330 + 16, gap = 14;
    const width = Math.min(620, (innerWidth - 112 - left - gap * (n - 1)) / n);
    w.card.style.width = width + 'px';
    w.card.style.right = (112 + (n - 1 - i) * (width + gap)) + 'px';
  });
  followWebs();
}
function followWebs() {  // keep the native views glued to their cards while they animate
  const t0 = performance.now();
  (function follow() {
    webs.forEach((w) => { if (w.card.style.display !== 'none') { w.rect = webRect(w); wsSend({ type: 'panel_rect', wid: w.id, rect: w.rect }); } });
    if (performance.now() - t0 < 650) requestAnimationFrame(follow);
  })();
}
function findWeb(name) {
  const n = (name || '').toLowerCase().replace(/^the |^my /, '').trim();
  if (!n) return null;
  return webs.find((w) => (w.title || '').toLowerCase() === n || w.host.split('.')[0] === n.replace(/\s/g, '') ||
    w.host.includes(n.replace(/\s/g, '')) || (w.title || '').toLowerCase().includes(n)) || null;
}
function openWeb(url, title, wide) {
  if (!/^https?:\/\//.test(url)) url = 'https://' + url;
  const host = hostOf(url);
  let w = webs.find((x) => x.host === host);  // already open: bring that one up (and go to the page asked for)
  if (!w) {
    if (webs.length >= MAX_WEBS) closeWeb(webs[0]);  // the oldest makes room (it reopens instantly later)
    const card = document.createElement('div');
    card.className = 'webcard glass dark';
    card.innerHTML = `<div class="web-bar"><b data-hit="btn" class="wb back">‹</b><b data-hit="btn" class="wb reload">↻</b>
      <span class="web-title"></span><b data-hit="btn" class="wb expand" title="Expand">⤢</b><b data-hit="x" class="wb close">✕</b></div><div class="web-body"><div class="web-loading">Loading…</div></div>`;
    document.body.appendChild(card);
    w = { id: 'p' + (++webSeq), card, host };
    card.querySelector('.back').onclick = () => wsSend({ type: 'panel_back', wid: w.id });
    card.querySelector('.reload').onclick = () => wsSend({ type: 'panel_reload', wid: w.id });
    card.querySelector('.close').onclick = () => closeWeb(w);
    card.querySelector('.expand').onclick = () => setWide(!w.card.classList.contains('wide'), w);
    card.addEventListener('mousedown', () => setActiveWeb(w));
    webs.push(w);
    if (webs.length > 1) {  // a second site: nobody stays expanded, they go side by side
      webs.forEach((x) => x.card.classList.remove('wide')); document.body.classList.remove('webwide');
    }
  } else if (w.url === url && w.card.style.display !== 'none') { setActiveWeb(w); flashCard(w.card); return; }
  w.url = url; w.title = title || host;
  w.card.querySelector('.web-title').textContent = w.title;
  if (wide !== undefined && webs.length === 1) w.card.classList.toggle('wide', !!wide);
  web = w; webs.forEach((x) => x.card.classList.toggle('active', x === w));
  layoutWebs();
  requestAnimationFrame(() => { w.rect = webRect(w); wsSend({ type: 'panel_open', wid: w.id, url, rect: w.rect }); });
  updateBusy();
}
function flashCard(c) { c.classList.remove('flash'); void c.offsetWidth; c.classList.add('flash'); }
function setWide(on, w = web) {
  if (!w) return;
  webs.forEach((x) => x.card.classList.toggle('wide', on && x === w));
  document.body.classList.toggle('webwide', on);
  setActiveWeb(w);
  layoutWebs();
}
const CLOSED = [];  // recently closed sites, for "undo"
function reopenLast() { const c = CLOSED.pop(); if (c) openWeb(c.url, c.title); }
function closeWeb(w = web) {
  if (!w) return;
  if (w.url) { CLOSED.push({ url: w.url, title: w.title }); CLOSED.splice(0, CLOSED.length - 6); }
  webs = webs.filter((x) => x !== w);
  const left = webs.length > 0;
  wsSend({ type: 'panel_close', wid: w.id, left });
  if (w.card.classList.contains('wide')) document.body.classList.remove('webwide');
  w.card.remove();
  web = left ? webs[webs.length - 1] : null;
  if (web) wsSend({ type: 'panel_focus', wid: web.id });
  layoutWebs();
  updateBusy();
}
function closeAllWebs() { [...webs].forEach((w) => closeWeb(w)); }
addEventListener('resize', () => { if (webs.length) layoutWebs(); });
// is (x, y) over a site? The one under your hand becomes the active one.
function inWeb(x, y) {
  for (const w of webs) {
    const r = w.rect;
    if (r && w.card.style.display !== 'none' && x >= r.x && x <= r.x + r.w && y >= r.y && y <= r.y + r.h) { setActiveWeb(w); return true; }
  }
  return false;
}

// ---------------- waveform ----------------
let lvl = 0, t0 = 0;
function drawWave(cv, scale = 1) {
  const g = cv.getContext('2d'), W = cv.width, H = cv.height;
  g.clearRect(0, 0, W, H);
  const lines = 5;
  for (let k = 0; k < lines; k++) {
    g.beginPath();
    const amp = (6 + lvl * 260 + (state === 'THINKING' || state === 'WORKING' ? 10 : 0)) * scale * (1 - k * 0.15);
    for (let x = 0; x <= W; x += 4) {
      const p = x / W;
      const env = Math.pow(Math.sin(Math.PI * p), 2.2);
      const y = H / 2 + Math.sin(p * (8 + k * 2.3) + t0 * (1.4 + k * 0.35) + k) * amp * env;
      x ? g.lineTo(x, y) : g.moveTo(x, y);
    }
    g.strokeStyle = `rgba(255,255,255,${0.75 - k * 0.12})`; g.lineWidth = k ? 1 : 1.6; g.stroke();
  }
}
function waveLoop() {
  const target = state === 'LISTENING' || state === 'SPEAKING' ? serverLevel * (state === 'LISTENING' ? 2.2 : 1.6) : 0;
  lvl += (Math.min(target, 0.35) - lvl) * 0.25;
  t0 += 0.045 + lvl * 0.3;
  if (document.body.classList.contains('mini')) drawWave($('miniWave'), 0.5); else drawWave($('wave'));
  requestAnimationFrame(waveLoop);
}
waveLoop();
$('wave').onclick = $('status').onclick = () => (state === 'LISTENING' ? finishListen() : listen());

// ---------------- keyboard ----------------
let spaceDown = false;
addEventListener('keydown', (e) => {
  if (ob || st || (document.activeElement && ['INPUT', 'TEXTAREA'].includes(document.activeElement.tagName) && document.activeElement !== $('askIn'))) return;
  if (document.activeElement === $('askIn')) { if (e.key === 'Escape') { $('ask').classList.remove('show'); $('askIn').blur(); } return; }
  if (e.code === 'Space' && !spaceDown) { spaceDown = true; listen(true); e.preventDefault(); }
  else if (e.key === 'Escape') { if (state !== 'READY') stopAll(); else if (web) closeWeb(); else closeAll(); }
  else if (e.key === 'Enter' || e.key === '/') { $('ask').classList.add('show'); $('askIn').focus(); e.preventDefault(); }
});
addEventListener('keyup', (e) => { if (e.code === 'Space' && spaceDown) { spaceDown = false; finishListen(); } });
$('ask').onsubmit = (e) => { e.preventDefault(); const t = $('askIn').value; $('askIn').value = ''; $('ask').classList.remove('show'); $('askIn').blur(); ask(t); };

// ---------------- camera + hand gestures ----------------
const cur = $('cursor');
let hl, lastVideoTime = -1;
const HINT = '☝ point · 🤏 pinch to click · ✌ two fingers to scroll · 🤏🤏 pinch both hands & pull apart for a new agent window · 👋 swipe to dismiss · ✋ hold palm or ⌃⌥Space to talk · ✊ hold fist to stop · space to talk';
const P = { x: innerWidth / 2, y: innerHeight / 2 };
let overWeb = false, scrollY0 = null;
// One Euro filter: heavy smoothing when the hand is still, almost none when it moves fast (no lag on big moves)
class OneEuro {
  constructor(minCutoff = 1.4, beta = 0.012, dCutoff = 1.0) { Object.assign(this, { minCutoff, beta, dCutoff, x: null, dx: 0, t: null }); }
  alpha(cutoff, dt) { const tau = 1 / (2 * Math.PI * cutoff); return 1 / (1 + tau / dt); }
  filter(x, t) {
    if (this.x === null) { this.x = x; this.t = t; return x; }
    const dt = Math.max(1e-3, t - this.t); this.t = t;
    const dx = (x - this.x) / dt;
    this.dx += this.alpha(this.dCutoff, dt) * (dx - this.dx);
    const cutoff = this.minCutoff + this.beta * Math.abs(this.dx);
    this.x += this.alpha(cutoff, dt) * (x - this.x);
    return this.x;
  }
}
// still hand: heavy smoothing (no jitter). Moving hand: the filter opens up fast (higher beta) so the dot keeps up.
const fx = new OneEuro(1.3, 0.022), fy = new OneEuro(1.3, 0.022);
const T = { x: innerWidth / 2, y: innerHeight / 2 };
let handSeen = false;
(function renderCursor() { // 60 fps, independent of camera frame rate
  if (handSeen) {
    // frame-rate independent glide toward the target (~22 ms time constant), so it feels the same at any fps
    const now = performance.now(), dt = Math.min(50, now - (renderCursor.last || now)); renderCursor.last = now;
    const k = 1 - Math.exp(-dt / 22);
    P.x += (T.x - P.x) * k; P.y += (T.y - P.y) * k;
    cur.style.transform = `translate3d(${P.x.toFixed(1)}px, ${P.y.toFixed(1)}px, 0)`;
    // over the in-app site the dot is a native view: move it every frame too, not only per camera frame
    if (overWeb && web && web.rect) wsSend({ type: 'panel_cursor', wid: web.id, x: Math.round(P.x - web.rect.x), y: Math.round(P.y - web.rect.y), on: true, pinch: pinching });
  }
  requestAnimationFrame(renderCursor);
})();
let scrolling = false, scrollOn = 0, scrollOff = 0, scrollPrev = null, scrollEl = null;
const fsy = new OneEuro(1.0, 0.02);
// the same feel for Zenith's own cards: a local 60 fps scroller with momentum
const localS = { v: 0, want: 0, t: 0, run: false, last: 0, el: null };
function scrollVel(v, release) {
  if (inWeb(P.x, P.y)) { wsSend({ type: 'panel_scrollv', wid: web.id, x: Math.round(P.x - web.rect.x), y: Math.round(P.y - web.rect.y), v: Math.round(release ? localS.want : v) }); if (!release) localS.want = v; return; }
  if (!localS.run) localS.el = document.elementFromPoint(P.x, P.y)?.closest('.body, .list, .aw-scroll');
  if (!localS.el) return;
  if (!release) { localS.want = v; localS.t = performance.now(); }
  if (localS.run) return;
  localS.run = true; localS.last = performance.now();
  (function step(now) {
    const dt = Math.min(0.05, (now - localS.last) / 1000); localS.last = now;
    if (now - localS.t < 90) localS.v += (localS.want - localS.v) * 0.35; else localS.v *= Math.pow(0.06, dt);
    if (Math.abs(localS.v) < 8) { localS.v = 0; localS.run = false; return; }
    localS.el.scrollTop += localS.v * dt; requestAnimationFrame(step);
  })(performance.now());
}
let tipOff = null; // fingertip offset from the palm, in screen px
let holdAt = null, liveOn = false;
let pinching = false, hoverEl = null, palmSince = 0, fistSince = 0, gestureCool = 0, dragCard = null, dragOff = null;

// Pick a real webcam: skip virtual cameras (OBS, Snap, Camo, etc.) that can come first in the list.
const VIRTUAL_CAM = /obs|virtual|snap camera|camo|mmhmm|ndi|xsplit|manycam|epoccam|droidcam|continuity|desk view|iphone/i;
async function camConstraints() {
  const base = { width: 1280, height: 720 };
  try {
    let devs = (await navigator.mediaDevices.enumerateDevices()).filter(d => d.kind === 'videoinput');
    if (devs.length && !devs.some(d => d.label)) { // labels are empty until permission is granted once
      const t = await navigator.mediaDevices.getUserMedia({ video: true }); t.getTracks().forEach(x => x.stop());
      devs = (await navigator.mediaDevices.enumerateDevices()).filter(d => d.kind === 'videoinput');
    }
    const real = devs.find(d => /facetime|built-in|integrated/i.test(d.label)) || devs.find(d => !VIRTUAL_CAM.test(d.label));
    if (real) { report('camera device:', real.label); return { ...base, deviceId: { exact: real.deviceId } }; }
  } catch (e) { report('camera pick failed', e && e.message); }
  return { ...base, facingMode: 'user' };
}
async function restartCamera() {
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ video: await camConstraints() });
    $('cam').srcObject = stream; await $('cam').play();
    stream.getVideoTracks()[0].onended = () => setTimeout(restartCamera, 1000);
    report('camera restarted');
  } catch (e) { report('camera restart failed', e && e.name, e && e.message); }
}
setInterval(() => { const v = $('cam'); if (v.srcObject && v.paused) v.play().catch(() => {}); }, 2000);
async function initCamera() {
  try {
    let stream, lastErr;
    for (let i = 0; i < 6 && !stream; i++) { // the camera can still be held for a moment by a closing app: retry
      try { stream = await navigator.mediaDevices.getUserMedia({ video: await camConstraints() }); }
      catch (err) { lastErr = err; if (err && err.name === 'NotAllowedError') break; await sleep(1500); }
    }
    if (!stream) throw lastErr;
    $('cam').srcObject = stream;
    await $('cam').play();
  } catch (e) {
    report('camera:', e && e.name, e && e.message, 'mediaDevices=', !!navigator.mediaDevices, 'secure=', isSecureContext);
    // busy (still held by a closing app, or another app): keep trying quietly for 2 minutes
    if (!(e && e.name === 'NotAllowedError') && (initCamera.tries = (initCamera.tries || 0) + 1) < 24) { setTimeout(initCamera, 5000); return; }
    notify('Camera blocked', 'Allow Zenith in System Settings → Privacy → Camera.');
    return;
  }
  report('camera ok', $('cam').videoWidth, 'x', $('cam').videoHeight);
  const track = $('cam').srcObject.getVideoTracks()[0];
  track.onended = () => { report('camera track ended, restarting'); setTimeout(restartCamera, 500); };
  // preferred: background worker. If it isn't ready in 8 s, track on the main thread as before.
  if (startWorker()) {
    trackLoop();
    for (let i = 0; i < 80 && worker && !workerReady; i++) await sleep(100);
    if (workerReady) { $('hint').textContent = HINT; setTimeout(() => ($('hint').style.opacity = 0.25), 9000); return; }
    if (worker) { worker.terminate(); worker = null; report('worker too slow to start, tracking on main thread'); }
  }
  const fs = await FilesetResolver.forVisionTasks('/web/vendor');
  const opts = (delegate) => ({ baseOptions: { modelAssetPath: '/models/hand/hand_landmarker.task', delegate }, runningMode: 'VIDEO', numHands: 2,
    minHandDetectionConfidence: 0.6, minHandPresenceConfidence: 0.6, minTrackingConfidence: 0.5 });
  try { hl = await HandLandmarker.createFromOptions(fs, opts('GPU')); report('hand tracking on GPU'); }
  catch (e) { hl = await HandLandmarker.createFromOptions(fs, opts('CPU')); report('hand tracking on CPU', e && e.message); }
  $('hint').textContent = HINT;
  setTimeout(() => ($('hint').style.opacity = 0.25), 9000);
  if (!worker) trackLoop();
}

const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
function videoToScreen(lm) {
  // the video is mirrored and object-fit: cover; map normalized coords to the visible frame,
  // stretch the comfortable middle of the frame to the window, and ease into the edges instead of
  // clipping (a hard clip made a wide band near each edge pin the cursor there: "magnetic" edges)
  const v = $('cam'), vw = v.videoWidth, vh = v.videoHeight, W = innerWidth, H = innerHeight;
  const s = Math.max(W / vw, H / vh), ox = (W - vw * s) / 2, oy = (H - vh * s) / 2;
  const x = (1 - lm.x) * vw * s + ox, y = lm.y * vh * s + oy;
  return { x: softEdge(x / W) * W, y: softEdge(y / H) * H };
}
function softEdge(u) {
  // straight mapping, same speed everywhere: the middle 86% of the camera frame spans the whole window.
  // (Slowing down near the edges felt like the edges pulled the cursor in.)
  return Math.max(0.002, Math.min(0.998, 0.5 + (u - 0.5) * 1.16));
}
function hitAt(x, y) {
  let el = document.elementFromPoint(x, y);
  while (el && el !== document.body) { if (el.dataset && el.dataset.hit) return el; el = el.parentElement; }
  return null;
}
function setHover(el) {
  if (hoverEl === el) return;
  hoverEl?.classList.remove('hover');
  hoverEl = el; el?.classList.add('hover');
}

const perf = { det: [], frames: [], lat: [], last: 0 };
(function frameMeter(t) { if (perf.last) perf.frames.push(t - perf.last); perf.last = t; requestAnimationFrame(frameMeter); })(0);
setInterval(() => {
  const avg = (a) => a.length ? (a.reduce((x, y) => x + y, 0) / a.length).toFixed(1) : '-';
  const max = (a) => a.length ? Math.max(...a).toFixed(0) : '-';
  const jank = perf.frames.filter((f) => f > 25).length;
  report(`perf detect avg ${avg(perf.det)}ms max ${max(perf.det)}ms (${perf.det.length} frames), frame->result ${avg(perf.lat)}ms | ui frame avg ${avg(perf.frames)}ms, ${jank}/${perf.frames.length} frames >25ms`);
  perf.det = []; perf.frames = []; perf.lat = [];
}, 10000);
let twoHandCool = 0;
function onHands(hands) {
  if (hands.length === 2) twoHandCool = performance.now() + 700;
  if (drawOn && hands.length === 2 && drawCheck(hands[0], hands[1])) handleHand(null, true);
  else { if (drawing) drawEnd(); handleHand(pickHand(hands)); }
}
// Frames go to the worker one at a time (never queue up): it always works on the newest frame.
let worker = null, inflight = false, workerReady = false, sentAt = 0;
function startWorker() {
  try { worker = new Worker('/web/tracker.js'); } catch (e) { report('worker failed', e && e.message); return false; }
  worker.onmessage = (e) => {
    const m = e.data;
    if (m.type === 'ready') { workerReady = true; report('hand tracking in background worker on ' + m.mode, m.why || ''); }
    else if (m.type === 'failed') { report('worker init failed, tracking on main thread', m.why); worker = null; }
    else if (m.type === 'result') {
      inflight = false;
      perf.det.push(m.ms); perf.lat.push(performance.now() - sentAt);
      if (gesturesOn && !document.body.classList.contains('mini')) onHands(m.hands);
    }
  };
  worker.onerror = (e) => { report('worker error', e.message); worker = null; inflight = false; };
  return true;
}
async function sendFrame(v) {
  inflight = true; sentAt = performance.now();
  try {
    let bm;
    try { bm = await createImageBitmap(v, { resizeWidth: 640, resizeHeight: 360, resizeQuality: 'low' }); }
    catch { bm = await createImageBitmap(v); }
    worker.postMessage({ type: 'frame', bitmap: bm, ts: sentAt }, [bm]);
  } catch (e) { inflight = false; }
}
function trackLoop() {
  const v = $('cam');
  if (gesturesOn && v.currentTime !== lastVideoTime && v.readyState >= 2 && !document.body.classList.contains('mini')) {
    if (worker && workerReady) {
      if (!inflight) { lastVideoTime = v.currentTime; sendFrame(v); }
    } else if (hl && !worker) {
      lastVideoTime = v.currentTime;
      const t0 = performance.now();
      const res = hl.detectForVideo(v, t0);
      onHands(res.landmarks || []);
      perf.det.push(performance.now() - t0);
    }
  }
  requestAnimationFrame(trackLoop);
}

function handleHand(lm, keepDraw) {
  const now = performance.now();
  if (!lm) {
    cur.classList.remove('on', 'pinch', 'charge'); setHover(null); pinching = false; dragCard = null; palmSince = fistSince = 0;
    if (overWeb) { overWeb = false; wsSend({ type: 'panel_cursor', on: false }); }
    handSeen = false; fx.x = fy.x = null; tipOff = null;
    if (scrolling) { scrolling = false; scrollVel(0, true); } scrollOn = scrollOff = 0; return;
  }
  const size = dist(lm[0], lm[9]);
  const ext = (tip, pip) => dist(lm[tip], lm[0]) > dist(lm[pip], lm[0]) * 1.12;
  const fingers = [ext(8, 6), ext(12, 10), ext(16, 14), ext(20, 18)];
  const nExt = fingers.filter(Boolean).length;
  const pinchD = dist(lm[4], lm[8]) / size;

  // cursor = palm + fingertip offset. The palm hardly moves when you pinch, and the offset freezes while the
  // fingers close, so pinching clicks exactly where you were pointing instead of dragging the cursor along
  const palmC = { x: (lm[0].x + lm[5].x + lm[9].x + lm[13].x + lm[17].x) / 5, y: (lm[0].y + lm[5].y + lm[9].y + lm[13].y + lm[17].y) / 5 };
  const A = videoToScreen(palmC), I = videoToScreen(lm[8]);
  const want = { x: I.x - A.x, y: I.y - A.y };
  if (!tipOff) tipOff = want;
  else if (!pinching && pinchD > 0.62) { const k = pinchD > 0.8 ? 0.6 : 0.25; tipOff.x += (want.x - tipOff.x) * k; tipOff.y += (want.y - tipOff.y) * k; }
  const p = { x: Math.max(0, Math.min(innerWidth - 1, A.x + tipOff.x)), y: Math.max(0, Math.min(innerHeight - 1, A.y + tipOff.y)) };
  const t = now / 1000;
  T.x = fx.filter(p.x, t); T.y = fy.filter(p.y, t); // jitter-free target; the render loop glides the dot to it
  handSeen = true;
  cur.classList.add('on');
  swipeCheck(A, t, nExt, pinchD);

  // pinch with hysteresis
  const wasPinch = pinching;
  if (!pinching && pinchD < 0.28) pinching = true;
  else if (pinching && pinchD > 0.42) pinching = false;
  cur.classList.toggle('pinch', pinching);

  // two fingers up (index + middle, others folded): scroll like dragging a page on a trackpad.
  // Hand up = content moves up. Velocity-based, 60 fps, with momentum; the pose needs 2 frames to start and
  // 4 frames gone to stop, so a flickering detection doesn't stop and restart it.
  // strict pose: index + middle clearly straight, ring + pinky clearly curled. Fast hand motion blurs the
  // camera image and fakes this pose for a frame or two, so it must hold for 4 frames to start, and any
  // 2 frames without it (or a mostly sideways sweep) end it.
  const strong = (tip, pip) => dist(lm[tip], lm[0]) > dist(lm[pip], lm[0]) * 1.22;
  const curled = (tip, pip) => dist(lm[tip], lm[0]) < dist(lm[pip], lm[0]) * 1.02;
  const twoUp = strong(8, 6) && strong(12, 10) && curled(16, 14) && curled(20, 18) && pinchD > 0.45;
  if (twoUp) { scrollOn++; scrollOff = 0; } else { scrollOff++; scrollOn = 0; }
  if (!scrolling && scrollOn >= 4) { scrolling = true; scrollPrev = null; fsy.x = null; }
  else if (scrolling && scrollOff >= 2) { scrolling = false; scrollVel(0, true); }
  if (scrolling) {
    const y = fsy.filter(A.y, t);
    if (scrollPrev) {
      const dt = Math.max(0.016, t - scrollPrev.t);
      const vx = (A.x - scrollPrev.x) / dt, vy = (A.y - scrollPrev.ry) / dt;
      if (Math.abs(vx) > innerWidth * 0.8 && Math.abs(vx) > Math.abs(vy) * 2) { scrolling = false; scrollOn = 0; scrollVel(0, true); }
      else {
        const v = -((y - scrollPrev.y) / dt) * 2.6;               // px/s; hand up -> positive -> scroll down
        scrollVel(Math.abs(v) < 40 ? 0 : v, false);
      }
    }
    scrollPrev = { y, ry: A.y, x: A.x, t };
  }
  cur.classList.toggle('scroll', scrolling);

  // over the in-app website: show the dot there (the page sits above this layer) and forward pinches as clicks
  const nowOverWeb = inWeb(P.x, P.y);
  if (nowOverWeb) {
    overWeb = true;
    cur.classList.remove('on');
    setHover(null);
    if (pinching && !wasPinch) wsSend({ type: 'panel_click', wid: web.id, x: Math.round(P.x - web.rect.x), y: Math.round(P.y - web.rect.y) });
  } else if (overWeb) { overWeb = false; wsSend({ type: 'panel_cursor', on: false }); }

  const el = nowOverWeb ? null : hitAt(P.x, P.y);
  if (!pinching) setHover(el);
  if (pinching && !wasPinch && !nowOverWeb && performance.now() > twoHandCool) {
    const card = document.elementFromPoint(P.x, P.y)?.closest('.card');
    if (el && el.classList.contains('app') && el.closest('.rail')) startIconDrag(el);
    else if (el) el.click();
    else if (card && card.id === 'music') { const b = nearestBtn(card, P.x, P.y); if (b) b.click(); }  // the player never drags
    else if (card) { dragCard = card; const r = card.getBoundingClientRect(); dragOff = { x: P.x - r.left, y: P.y - r.top }; }
  }
  if (pinching && dragCard) {
    dragCard.style.position = 'fixed'; dragCard.style.width = dragCard.offsetWidth + 'px';
    dragCard.style.left = P.x - dragOff.x + 'px'; dragCard.style.top = P.y - dragOff.y + 'px';
    document.body.appendChild(dragCard);
  }
  if (!pinching) dragCard = null;
  if (iconDrag) { if (pinching) moveIconDrag(); else endIconDrag(); }

  // held gestures: open palm = talk, fist = stop. Hands doing things (holding cards, gesturing while you talk)
  // pass through these shapes all the time, so they only count when the hand is held STILL, and only when they
  // make sense: palm only while Zenith is idle (the wake word covers the rest), fist only while it talks or works.
  // Neither fires in live mode, where your hands are busy with what Zenith is watching.
  if (now < gestureCool) return;
  const busy = speaking || claudeBusy || ['THINKING', 'WORKING', 'SPEAKING'].includes(state);
  const idle = !busy && !['LISTENING', 'TRANSCRIBING'].includes(state);
  const palm = !liveOn && idle && nExt === 4 && pinchD > 0.6;
  const fist = !liveOn && busy && nExt === 0 && pinchD > 0.25;
  const w = lm[0];
  if ((palm || fist) && holdAt && Math.hypot(w.x - holdAt.x, w.y - holdAt.y) > 0.035) { palmSince = fistSince = 0; }  // moved: start over
  if (!palmSince && !fistSince) holdAt = { x: w.x, y: w.y };
  palmSince = palm ? palmSince || now : 0;
  fistSince = fist ? fistSince || now : 0;
  cur.classList.toggle('charge', !!(palmSince || fistSince) && now - (palmSince || fistSince) > 350);
  if (palmSince && now - palmSince > 1100) {
    palmSince = 0; gestureCool = now + 2000; cur.classList.remove('charge');
    listen();  // palm only starts; silence ends it
  } else if (fistSince && now - fistSince > 900) {
    fistSince = 0; gestureCool = now + 2000; cur.classList.remove('charge');
    stopAll();
  }
}

// ---------------- toggles: gestures on/off, "Zenith" wake word on/off (saved) ----------------
let gesturesOn = true, drawOn = true;
function applyToggles(s) {
  drawOn = s.draw_windows !== false;
  $('tgDraw').classList.toggle('on', drawOn);
  if (!drawOn && drawing) { drawing.el.remove(); drawing = null; }
  gesturesOn = s.gestures !== false;
  $('tgGest').classList.toggle('on', gesturesOn);
  $('tgWake').classList.toggle('on', s.wake_word !== false);
  if (!gesturesOn) handleHand(null);
  $('hint').style.display = gesturesOn ? '' : 'none';
}
async function saveSetting(k, v) {
  const s = await (await fetch('/api/settings', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ [k]: v }) })).json();
  applyToggles(s);
  notify({ gestures: 'Hand gestures', wake_word: 'Wake word “Zenith”', draw_windows: 'Two-hand windows' }[k] || k, v ? 'On' : 'Off');
}
$('tgGest').onclick = () => saveSetting('gestures', !$('tgGest').classList.contains('on'));
$('tgWake').onclick = () => saveSetting('wake_word', !$('tgWake').classList.contains('on'));
$('tgDraw').onclick = () => saveSetting('draw_windows', !$('tgDraw').classList.contains('on'));
addEventListener('keydown', (e) => { if (!ob && !st && !['INPUT', 'TEXTAREA'].includes(document.activeElement?.tagName) && (e.key === 'g' || e.key === 'G')) $('tgGest').click(); });

// ---------------- boot ----------------
setStatus('READY');
toggleToday();
initCamera();
setTimeout(async () => {
  const s = await (await fetch('/api/settings')).json();
  applyToggles(s);
  if (s.status_dots === false) $('health')?.classList.add('hide');
  if (!s.onboarded || !(s.name || '').trim()) { startOnboarding(); return; }  // first launch: set Zenith up
  notify('Zenith', `Good to see you, ${s.name}. Say “Zenith”, hold up your palm, or press space to talk.`);
}, 900);

// ---------------- onboarding: name (required), answer length, voice, sign-ins (optional), quick tour ----------------
const OB_SITES = [
  { id: 'google', name: 'Google', sub: 'Gmail · Calendar · YouTube · Drive', icon: 'mail', url: 'https://accounts.google.com/ServiceLogin?continue=https%3A%2F%2Fmail.google.com%2Fmail%2F' },
  { id: 'whatsapp', name: 'WhatsApp', sub: 'Scan the QR code with your phone', icon: 'whatsapp', url: 'https://web.whatsapp.com', manual: true },
  { id: 'spotify', name: 'Spotify', sub: 'Music, played inside Zenith', icon: 'spotify', url: 'https://accounts.spotify.com/login?continue=https%3A%2F%2Fopen.spotify.com%2F' },
  { id: 'x', name: 'X', sub: 'Your feed and posts', icon: 'x', url: 'https://x.com/i/flow/login' },
  { id: 'github', name: 'GitHub', sub: 'Repos and notifications', icon: 'github', url: 'https://github.com/login' },
  { id: 'discord', name: 'Discord', sub: 'Servers and DMs', icon: 'discord', url: 'https://discord.com/login', manual: true },
  { id: 'chatgpt', name: 'ChatGPT', sub: '', icon: 'chatgpt', url: 'https://chatgpt.com/auth/login' },
];
const OB_VOICES = [
  { id: 'af_heart', name: 'Heart', sub: 'American · most natural' }, { id: 'bm_george', name: 'George', sub: 'British · calm' },
  { id: 'am_michael', name: 'Michael', sub: 'American · steady' }, { id: 'bf_emma', name: 'Emma', sub: 'British · bright' },
];
const OB_LEN = [
  { id: 'short', name: 'Short', sub: 'One or two sentences. Straight to the point.' },
  { id: 'balanced', name: 'Balanced', sub: 'A few sentences when it helps.' },
  { id: 'detailed', name: 'Detailed', sub: 'Thorough answers; long ones go on a card.' },
];
let ob = null;  // { step, s: settings, signins, away }
const postSettings = async (o) => (await fetch('/api/settings', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(o) })).json();
async function startOnboarding(fresh) {  // fresh: for a recording, look like a first launch (empty name)
  const s = await (await fetch('/api/settings')).json();
  if (fresh) s.name = '';
  ob = { step: 0, s, signins: {}, fresh };
  let el = $('onboard');
  if (!el) { el = document.createElement('div'); el.id = 'onboard'; document.body.appendChild(el); }
  el.className = 'show';
  renderOnboarding();
}
function obChoice(list, cur, cls) {
  return `<div class="ob-choices ${cls}">` + list.map((o) => `<div class="ob-choice glass dark${o.id === cur ? ' sel' : ''}" data-hit="btn" data-id="${o.id}">
    <div class="ob-cname">${esc(o.name)}</div><div class="ob-csub">${esc(o.sub)}</div>${cls === 'voices' ? '<b class="ob-play" data-hit="btn">▶</b>' : ''}</div>`).join('') + '</div>';
}
function renderOnboarding() {
  const el = $('onboard'), s = ob.s, N = 5;
  const dots = `<div class="ob-dots">${Array.from({ length: N }, (_, i) => `<i class="${i === ob.step ? 'on' : i < ob.step ? 'done' : ''}"></i>`).join('')}</div>`;
  let body = '', next = 'Continue', back = ob.step > 0, skip = '';
  if (ob.step === 0) {
    body = `<img class="ob-logo" src="/web/icons/zenith.png" alt=""><h1>Hi, I'm Zenith.</h1><p>Your assistant that listens, sees and acts, right here on your Mac. First, what should I call you?</p>
      <input id="obName" class="ob-input" placeholder="Your name" maxlength="40" autocomplete="off" value="${esc(s.name || '')}">`;
  } else if (ob.step === 1) {
    body = `<h1>How long should my answers be?</h1><p>You can change this any time. Just say “Zenith, keep it short”.</p>${obChoice(OB_LEN, s.answer_length || 'short', 'len')}`;
  } else if (ob.step === 2) {
    body = `<h1>Pick my voice</h1><p>Tap ▶ to hear it.</p>${obChoice(OB_VOICES, s.voice || 'af_heart', 'voices')}`;
  } else if (ob.step === 3) {
    body = `<h1>Sign in to your sites <span class="ob-opt">optional</span></h1><p>Sites open inside Zenith. Sign in once and I can read your email, play your music and more. You stay signed in.</p>
      <div class="ob-sites">${OB_SITES.map((x) => { const ok = ob.signins[x.id];
        return `<div class="ob-site glass dark${ok ? ' ok' : ''}"><img src="/web/icons/${x.icon}.png" alt=""><div class="ob-sname"><b>${esc(x.name)}</b><span>${esc(x.sub)}</span></div>
        ${ok ? '<span class="ob-check">✓ Signed in</span>' : `<b class="ob-btn" data-hit="btn" data-site="${x.id}">Sign in</b>`}</div>`; }).join('')}</div>`;
    next = 'Continue'; skip = '<b class="ob-skip" data-hit="btn">Skip for now</b>';
    fetch('/api/signins').then((r) => r.json()).then((r) => {
      const changed = OB_SITES.some((x) => !!r[x.id] !== !!ob.signins[x.id]);
      ob.signins = r; if (changed && ob && ob.step === 3 && !ob.away) renderOnboarding();
    }).catch(() => {});
  } else {
    body = `<h1>You're all set${s.name ? ', ' + esc(s.name) : ''}.</h1><div class="ob-tour">
      <div><b>🎙 Say “Zenith…”</b><span>anywhere in a sentence: “play some music, Zenith”.</span></div>
      <div><b>✋ Hold up your palm</b><span>or press space to talk. Make a fist to stop me.</span></div>
      <div><b>💬 Just keep talking</b><span>for a few seconds after I answer: no name needed. Say “undo” to take something back.</span></div>
      <div><b>☝️ Point and pinch</b><span>to click; pinch and drag to scroll or move cards.</span></div>
      <div><b>⚙️ “Zenith, open settings”</b><span>anytime. “Run setup again” brings this back.</span></div></div>`;
    next = 'Start using Zenith';
  }
  el.innerHTML = `<div class="ob-card glass dark">${dots}<div class="ob-body">${body}</div>
    <div class="ob-foot">${back ? '<b class="ob-back" data-hit="btn">Back</b>' : '<span></span>'}<span class="ob-right">${skip}<b class="ob-next${ob.step === 0 && !(s.name || '').trim() ? ' off' : ''}" data-hit="btn">${next}</b></span></div></div>`;
  const nameIn = $('obName');
  if (nameIn) {
    setTimeout(() => nameIn.focus(), 50);
    nameIn.oninput = () => { s.name = nameIn.value; el.querySelector('.ob-next').classList.toggle('off', !nameIn.value.trim()); };
    nameIn.onkeydown = (e) => { if (e.key === 'Enter') obNext(); };
  }
  el.querySelectorAll('.ob-choice').forEach((c) => (c.onclick = (e) => {
    const id = c.dataset.id;
    if (ob.step === 1) s.answer_length = id; else s.voice = id;
    if (ob.step === 2) wsSend({ type: 'voice_preview', voice: id });
    el.querySelectorAll('.ob-choice').forEach((x) => x.classList.toggle('sel', x === c));
  }));
  el.querySelectorAll('.ob-btn').forEach((b) => (b.onclick = () => obSignIn(OB_SITES.find((x) => x.id === b.dataset.site))));
  const q = (sel, fn) => { const b = el.querySelector(sel); if (b) b.onclick = fn; };
  q('.ob-next', obNext); q('.ob-skip', obNext); q('.ob-back', () => { ob.step--; renderOnboarding(); });
}
async function obNext() {
  const s = ob.s;
  if (ob.step === 0) { s.name = (s.name || '').trim(); if (!s.name) { $('obName')?.classList.add('shake'); setTimeout(() => $('obName')?.classList.remove('shake'), 500); return; } await postSettings({ name: s.name }); }
  if (ob.step === 1) await postSettings({ answer_length: s.answer_length || 'short' });
  if (ob.step === 2) await postSettings({ voice: s.voice || 'af_heart' });
  if (ob.step === 4) {
    await postSettings({ onboarded: true });
    $('onboard').classList.remove('show');
    ob = null;
    wsSend({ type: 'onboarded' });
    return;
  }
  ob.step++; renderOnboarding();
}
// sign in: the setup steps aside, the site opens big inside Zenith, and a "Done" button brings setup back
function obSignIn(site) {
  ob.away = site;
  $('onboard').classList.add('away');
  openWeb(site.url, site.name, true);
  let bar = $('obDone');
  if (!bar) { bar = document.createElement('div'); bar.id = 'obDone'; bar.className = 'glass dark'; document.body.appendChild(bar); }
  bar.innerHTML = `<span>Sign in to <b>${esc(site.name)}</b>, then</span><b class="ob-btn" data-hit="btn">Done ✓</b>`;
  bar.classList.add('show');
  bar.querySelector('.ob-btn').onclick = async () => {
    const w = webs.find((x) => x.host === hostOf(site.url)) || web;
    if (w) closeWeb(w);
    bar.classList.remove('show');
    if (site.manual) {  // no login cookie to check (WhatsApp, Discord): your word counts
      const s = await (await fetch('/api/settings')).json();
      await postSettings({ sites_signed_in: [...new Set([...(s.sites_signed_in || []), site.id])] });
    }
    ob.away = null;
    $('onboard').classList.remove('away');
    renderOnboarding();
  };
}


// ---------------- follow-up cue (#23): after an answer, just keep talking for a few seconds ----------------
let followT;
function setFollow(on, secs = 8) {
  const b = $('followBar');
  document.body.classList.toggle('follow', !!on);
  clearTimeout(followT);
  if (on) { b.style.transition = 'none'; b.style.transform = 'scaleX(1)'; void b.offsetWidth; b.style.transition = `transform ${secs}s linear`; b.style.transform = 'scaleX(0)';
    followT = setTimeout(() => document.body.classList.remove('follow'), secs * 1000 + 300); }
}

// ---------------- status dots (#24) ----------------
let lastModel = '', lastFast = '', camOk = false;
function setHealth(h) {
  const el = $('health');
  if (!el) return;
  camOk = !!(document.getElementById('cam')?.srcObject?.active);
  const dot = (id, cls, tip) => { const d = el.querySelector(`[data-k="${id}"]`); d.className = 'hd ' + cls; d.title = tip; };
  dot('mic', h.mic ? 'ok' : 'bad', h.mic ? 'Microphone on' : 'Microphone off');
  dot('stt', h.stt ? 'ok' : 'warn', h.stt ? 'Apple speech recognition ready' : 'Using Whisper (Apple speech not ready)');
  dot('wake', h.wake ? 'ok' : 'off', h.wake ? 'Listening for “Zenith”' : 'Wake word off');
  dot('claude', h.claude === 'ok' ? 'ok' : h.claude === 'error' ? 'bad' : 'warn', h.claude === 'error' ? 'Claude: ' + h.claude_err : h.claude === 'ok' ? 'Claude connected' : 'Claude connecting');
  dot('cam', camOk ? 'ok' : 'off', camOk ? 'Camera on' : 'Camera off');
  el.querySelector('.hm').textContent = h.model + (h.model === 'Auto' && h.turn_model ? ' · ' + h.turn_model.split('-')[0].replace(/^./, (c) => c.toUpperCase()) : '');
}
(function makeHealth() {
  const el = document.createElement('div');
  el.id = 'health'; el.className = 'glass dark'; el.dataset.hit = 'btn';
  el.innerHTML = ['mic', 'stt', 'wake', 'claude', 'cam'].map((k) => `<span class="hd off" data-k="${k}"><i></i>${{ mic: 'Mic', stt: 'Speech', wake: 'Wake', claude: 'Claude', cam: 'Cam' }[k]}</span>`).join('') + '<span class="hm">…</span>';
  el.onclick = () => openSettings('');
  document.body.appendChild(el);
  const f = document.createElement('div'); f.id = 'followWrap'; f.innerHTML = '<span>Go on, I’m listening</span><div id="followBar"></div>';
  $('bottom').appendChild(f);
})();

// ---------------- tour (#27) ----------------
function showTour() {
  const items = [
    ['🎙 Say “Zenith…”', 'anywhere in a sentence: “play some music, Zenith”.'],
    ['💬 Keep talking', 'after I answer you have a few seconds to follow up, no name needed.'],
    ['⚡ Instant', 'timers, to-dos, maths, volume and music happen on your Mac in milliseconds.'],
    ['☀️ “Brief me”', 'weather, calendar and your list, ready before you ask.'],
    ['↶ “Undo”', 'takes back what I just did: a closed site, a to-do, a timer, the volume.'],
    ['🧠 Models', '“switch to Sonnet”, “use Opus”, or Auto: Haiku for quick, Sonnet for hard.'],
    ['⚙️ “Open settings”', 'voice, models, listening, calendar and your routines.'],
    ['🤏🤏 New window', 'pinch with both hands and pull apart, or say “in a new window, …”.'],
  ];
  showCard('A quick tour', items.map(([a, b]) => `- **${a}** ${b}`).join('\n'), 'tour');
}

// ---------------- settings panel ("Zenith, open settings") with model selector and routines ----------------
const ST_TABS = [['general', 'General'], ['voice', 'Voice'], ['brain', 'Brain'], ['listening', 'Listening'], ['calendar', 'Calendar'], ['routines', 'Routines'], ['record', 'Record screen']];
const ST_MODELS = [
  { id: 'auto', name: 'Auto', tag: 'Recommended', sub: 'Haiku for quick things, Sonnet when it gets harder. Fast and sharp.' },
  { id: 'fast', name: 'Haiku', tag: 'Fastest', sub: 'Answers in about a second. Everyday questions and commands.' },
  { id: 'smart', name: 'Sonnet', tag: 'Balanced', sub: 'Sharper reasoning, writing and computer use. A little slower.' },
  { id: 'deep', name: 'Opus', tag: 'Deepest', sub: 'For hard problems. Noticeably slower; uses more of your limit.' },
];
const ST_VOICES = [
  { id: 'af_heart', name: 'Heart', sub: 'American · most natural' }, { id: 'af_bella', name: 'Bella', sub: 'American · warm' },
  { id: 'af_nicole', name: 'Nicole', sub: 'American · soft' }, { id: 'am_michael', name: 'Michael', sub: 'American · steady' },
  { id: 'am_fenrir', name: 'Fenrir', sub: 'American · deep' }, { id: 'bm_george', name: 'George', sub: 'British · calm' },
  { id: 'bm_fable', name: 'Fable', sub: 'British · storyteller' }, { id: 'bf_emma', name: 'Emma', sub: 'British · bright' },
];
const ST_DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
let st = null;  // { tab, s, routines, dirty }
async function openSettings(tab) {
  const [s, routines, rec] = await Promise.all(['settings', 'routines', 'recordings'].map((u) => fetch('/api/' + u).then((r) => r.json())));
  st = { tab: ST_TABS.some((t) => t[0] === tab) ? tab : (st?.tab || 'general'), s, routines, rec, dirty: false };
  let el = $('settings');
  if (!el) { el = document.createElement('div'); el.id = 'settings'; document.body.appendChild(el); }
  el.className = 'show';
  webs.forEach((w) => wsSend({ type: 'panel_hide', wid: w.id, on: true }));  // native site views sit above the page
  renderSettings();
}
function closeSettings() {
  const el = $('settings'); if (!el) return;
  el.className = ''; st = null;
  webs.forEach((w) => wsSend({ type: 'panel_hide', wid: w.id, on: false }));
}
async function stSave(o) { const s = await postSettings(o); applyToggles(s); if (st) { st.s = s; stFlash(); } }
async function stSaveRoutines() { if (!st) return; const r = await (await fetch('/api/routines', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(st.routines) })).json(); if (st) { st.routines = r; stFlash(); } }
function stFlash() { const f = $('settings')?.querySelector('.st-saved'); if (f) { f.classList.remove('on'); void f.offsetWidth; f.classList.add('on'); } }
const stToggle = (k, label, sub, on) => `<div class="st-row"><div><b>${label}</b><span>${sub}</span></div><div class="st-sw${on ? ' on' : ''}" data-hit="btn" data-k="${k}"><i></i></div></div>`;
function renderSettings() {
  const el = $('settings'), s = st.s;
  let body = '';
  if (st.tab === 'general') {
    body = `<h2>General</h2>
      <label class="st-field"><b>Your name</b><input id="stName" value="${esc(s.name || '')}" maxlength="40" placeholder="Your name"></label>
      <div class="st-label">Answer length</div><div class="st-seg">${[['short', 'Short'], ['balanced', 'Balanced'], ['detailed', 'Detailed']].map(([k, n]) => `<b data-hit="btn" data-len="${k}" class="${(s.answer_length || 'short') === k ? 'sel' : ''}">${n}</b>`).join('')}</div>
      ${stToggle('fillers', 'Quick “one moment” lines', 'Say a short line when something will take a few seconds', s.fillers !== false)}
      ${stToggle('status_dots', 'Status dots', 'Mic, speech, Claude and camera health, top left', s.status_dots !== false)}
      <div class="st-actions"><b class="st-btn" data-hit="btn" data-act="memory">What you remember</b><b class="st-btn" data-hit="btn" data-act="tour">Show the tour</b><b class="st-btn" data-hit="btn" data-act="setup">Run setup again</b></div>`;
  } else if (st.tab === 'voice') {
    body = `<h2>Voice</h2><p class="st-p">All voices run on your Mac. Tap one to hear it and use it.</p>
      <div class="st-grid">${ST_VOICES.map((v) => `<div class="st-card${(s.voice || 'af_heart') === v.id ? ' sel' : ''}" data-hit="btn" data-voice="${v.id}"><b>${v.name}</b><span>${v.sub}</span></div>`).join('')}</div>
      <div class="st-label">Speed <em id="stSpeedV">${Number(s.speed || 1.08).toFixed(2)}×</em></div>
      <input id="stSpeed" class="st-range" type="range" min="0.85" max="1.35" step="0.01" value="${s.speed || 1.08}">`;
  } else if (st.tab === 'brain') {
    const mode = s.model_mode || 'auto';
    body = `<h2>Brain</h2><p class="st-p">Which Claude model answers you. Say “switch to Sonnet”, “use Opus” or “auto mode” any time.</p>
      <div class="st-models">${ST_MODELS.map((m) => `<div class="st-model${mode === m.id ? ' sel' : ''}" data-hit="btn" data-mode="${m.id}">
        <div class="st-orb ${m.id}"></div><div><b>${m.name} <em>${m.tag}</em></b><span>${m.sub}</span></div></div>`).join('')}</div>
      ${stToggle('fast_mode', 'Fast mode', 'Same Opus, up to 2.5× faster. Costs extra: paid from your Claude usage credits, not your plan', s.fast_mode === true)}
      ${s.fast_mode ? `<p class="st-p dim">${mode === 'auto' ? 'Quick things stay on Haiku. Harder ones go to fast Opus.' : mode === 'deep' ? 'Every answer uses fast Opus. Auto costs less.' : 'Not in use: this model has no fast mode. Pick Auto or Opus.'}${lastFast ? ' Last Opus answer: ' + (lastFast === 'on' ? 'fast.' : lastFast === 'extra_usage_disabled' ? 'normal speed. Turn on usage credits at claude.ai → Settings → Usage.' : 'normal speed (' + esc(lastFast.replace(/_/g, ' ')) + ').') : ''}</p>` : ''}
      <p class="st-p dim">${lastModel ? 'Last answer: ' + esc(lastModel) + '. ' : ''}Agent windows use Sonnet in Auto, since their tasks run longer.</p>`;
  } else if (st.tab === 'listening') {
    body = `<h2>Listening</h2>
      ${stToggle('wake_word', 'Wake word “Zenith”', 'Always listening on your Mac; nothing leaves it until you say the name', s.wake_word !== false)}
      ${stToggle('follow_up', 'Follow-up without the name', 'For a few seconds after I answer, just keep talking', s.follow_up === true)}
      ${stToggle('gestures', 'Hand gestures', 'Point, pinch, swipe, palm to talk, fist to stop', s.gestures !== false)}
      ${stToggle('draw_windows', 'Two-hand agent windows', 'Pinch both hands and pull apart to start an agent', s.draw_windows !== false)}`;
  } else if (st.tab === 'calendar') {
    body = `<h2>Calendar</h2><p class="st-p">Connect Google Calendar with its private iCal address (read-only). In Google Calendar on the web: ⚙ Settings → your calendar → <b>Integrate calendar</b> → copy <b>Secret address in iCal format</b>, and paste it here.</p>
      <label class="st-field"><b>Secret iCal address</b><input id="stIcs" value="${esc(s.calendar_ics || '')}" placeholder="https://calendar.google.com/calendar/ical/…/basic.ics"></label>
      <div class="st-actions"><b class="st-btn" data-hit="btn" data-act="ics">Save and test</b><b class="st-btn" data-hit="btn" data-act="gcal">Open Google Calendar settings</b></div><div class="st-p" id="stIcsOut"></div>
      ${stToggle('brief_auto', 'Keep the morning brief ready', 'Fetch weather and calendar every 20 minutes so “brief me” is instant', s.brief_auto !== false)}`;
  } else if (st.tab === 'record') {
    const seg = (k, cur, opts) => `<div class="st-seg">${opts.map(([v, n]) => `<b data-hit="btn" data-rec="${k}" data-v="${v}" class="${cur === v ? 'sel' : ''}">${n}</b>`).join('')}</div>`;
    const pick = (v, n, sub) => `<div class="st-card${(s.rec_start || 'main') === v ? ' sel' : ''}" data-hit="btn" data-rec="rec_start" data-v="${v}"><b>${n}</b><span>${sub}</span></div>`;
    body = `<h2>Record screen</h2><p class="st-p">Records video with Zenith's voice. A 3-2-1 countdown runs first and isn't in the video.</p>
      <div class="st-label">Start from</div><div class="st-grid two">${pick('onboarding', 'Onboarding', 'The welcome setup, as on a first launch')}${pick('main', 'Main page', 'A clean screen with all the icons')}</div>
      <div class="st-label">Record</div>${seg('rec_area', s.rec_area || 'window', [['window', 'Zenith window'], ['screen', 'Whole screen']])}
      ${stToggle('rec_mic', 'Record my voice too', 'Uses your microphone. Headphones avoid an echo of Zenith’s voice', s.rec_mic !== false)}
      <div class="st-actions">${st.rec.active ? '<b class="st-btn rec" data-hit="btn" data-act="recstop">■ Stop recording</b>' : '<b class="st-btn rec" data-hit="btn" data-act="recgo">● Start recording</b>'}</div>
      <p class="st-p dim">To stop: say “Zenith, stop recording” or click the red pill at the top of your screen. The pill isn't in the video.</p>
      ${st.rec.items.length ? '<div class="st-label">Recent, in Movies → Zenith</div>' + st.rec.items.map((r) => `<div class="st-row"><div><b>${esc(r.name.replace(/\.mp4$/, ''))}</b><span>${r.mb} MB</span></div><b class="st-mini" data-hit="btn" data-recshow="${esc(r.name)}">Show in Finder</b></div>`).join('') : ''}`;
  } else {
    body = `<h2>Routines</h2><p class="st-p">Say a phrase (or set a time) and Zenith runs the steps in order. A step is anything you'd say to Zenith; “say …” speaks, “wait 5” pauses.</p>
      <div class="st-routines">${st.routines.map((r, i) => `<div class="st-rt${r.enabled === false ? ' off' : ''}" data-i="${i}">
        <div class="st-rt-head"><input class="rt-name" value="${esc(r.name)}" maxlength="40"><div class="st-sw${r.enabled !== false ? ' on' : ''}" data-hit="btn" data-rt="enabled"><i></i></div>
        <b class="st-mini" data-hit="btn" data-rt="run">▶ Run</b><b class="st-mini del" data-hit="btn" data-rt="del">✕</b></div>
        <label class="st-field"><b>Say</b><input class="rt-phrases" value="${esc((r.phrases || []).join(', '))}" placeholder="good morning, start my day"></label>
        <label class="st-field"><b>Steps, one per line</b><textarea class="rt-steps" rows="${Math.max(2, (r.steps || []).length)}">${esc((r.steps || []).join('\n'))}</textarea></label>
        <div class="st-when"><b>At</b><input class="rt-at${r.at ? '' : ' empty'}" type="time" value="${esc(r.at || '')}">${r.at ? '<b class="st-mini" data-hit="btn" data-rt="notime">clear</b>' : ''}<span class="st-days">${ST_DAYS.map((d, k) => `<i data-hit="btn" data-day="${k}" class="${(r.days || []).includes(k) ? 'on' : ''}">${d[0]}</i>`).join('')}</span><em>${r.at ? ((r.days || []).length ? '' : 'every day') : 'no set time'}</em></div>
      </div>`).join('')}</div>
      <div class="st-actions"><b class="st-btn" data-hit="btn" data-act="addrt">＋ New routine</b></div>`;
  }
  el.innerHTML = `<div class="st-card-main glass dark"><div class="st-side"><div class="st-title"><img src="/web/icons/zenith.png" alt="">Settings</div>
    ${ST_TABS.map(([k, n]) => `<b data-hit="btn" data-tab="${k}" class="${st.tab === k ? 'sel' : ''}">${n}</b>`).join('')}<span class="st-saved">Saved ✓</span></div>
    <div class="st-body">${body}</div><b class="st-x" data-hit="x">✕</b></div>`;
  const q = (sel) => [...el.querySelectorAll(sel)];
  q('[data-tab]').forEach((b) => (b.onclick = () => { st.tab = b.dataset.tab; renderSettings(); }));
  el.querySelector('.st-x').onclick = closeSettings;
  el.onclick = (e) => { if (e.target === el) closeSettings(); };
  q('.st-sw[data-k]').forEach((b) => (b.onclick = async () => { const k = b.dataset.k, on = !b.classList.contains('on'); b.classList.toggle('on', on); await stSave({ [k]: on }); if (k === 'status_dots') $('health').classList.toggle('hide', !on); if (k === 'fast_mode' && st) { lastFast = ''; renderSettings(); } }));
  q('[data-len]').forEach((b) => (b.onclick = async () => { await stSave({ answer_length: b.dataset.len }); renderSettings(); }));
  q('[data-voice]').forEach((b) => (b.onclick = async () => { await stSave({ voice: b.dataset.voice }); wsSend({ type: 'voice_preview', voice: b.dataset.voice }); renderSettings(); }));
  q('[data-mode]').forEach((b) => (b.onclick = async () => { await stSave({ model_mode: b.dataset.mode }); renderSettings(); }));
  q('[data-rec]').forEach((b) => (b.onclick = async () => { await stSave({ [b.dataset.rec]: b.dataset.v }); if (st) renderSettings(); }));
  q('[data-recshow]').forEach((b) => (b.onclick = () => wsSend({ type: 'rec_show', name: b.dataset.recshow })));
  const name = $('stName'); if (name) name.onchange = () => name.value.trim() && stSave({ name: name.value.trim() });
  const sp = $('stSpeed'); if (sp) { sp.oninput = () => ($('stSpeedV').textContent = Number(sp.value).toFixed(2) + '×'); sp.onchange = () => stSave({ speed: Number(sp.value) }); }
  q('[data-act]').forEach((b) => (b.onclick = async () => {
    const a = b.dataset.act;
    if (a === 'recgo') beginRecording(st.s.rec_start || 'main');
    if (a === 'recstop') { closeSettings(); wsSend({ type: 'rec_stop' }); }
    if (a === 'memory') { closeSettings(); ask('what do you remember about me'); }
    if (a === 'tour') { closeSettings(); showTour(); }
    if (a === 'setup') { closeSettings(); startOnboarding(); }
    if (a === 'gcal') { closeSettings(); openWeb('https://calendar.google.com/calendar/u/0/r/settings', 'Calendar', true); }
    if (a === 'ics') { const out = $('stIcsOut'); out.textContent = 'Checking…'; await stSave({ calendar_ics: $('stIcs').value.trim() });
      const r = await (await fetch('/api/calendar_test')).json(); out.textContent = (r.ok ? '✓ ' : '⚠ ') + r.text; }
    if (a === 'addrt') { st.routines.push({ id: '', name: 'New routine', phrases: [], steps: [], at: '', days: [], enabled: true }); await stSaveRoutines(); renderSettings(); el.querySelector('.st-body').scrollTop = 1e6; }
  }));
  q('.st-rt').forEach((box) => {
    const r = st.routines[+box.dataset.i];
    const save = () => stSaveRoutines();
    box.querySelector('.rt-name').onchange = (e) => { r.name = e.target.value; save(); };
    box.querySelector('.rt-phrases').onchange = (e) => { r.phrases = e.target.value.split(',').map((x) => x.trim()).filter(Boolean); save(); };
    box.querySelector('.rt-steps').onchange = (e) => { r.steps = e.target.value.split('\n').map((x) => x.trim()).filter(Boolean); save(); };
    box.querySelector('.rt-at').onchange = async (e) => { r.at = e.target.value; await save(); renderSettings(); };
    box.querySelectorAll('[data-day]').forEach((d) => (d.onclick = async () => { const k = +d.dataset.day; r.days = (r.days || []).includes(k) ? r.days.filter((x) => x !== k) : [...(r.days || []), k].sort(); await save(); renderSettings(); }));
    const nt = box.querySelector('[data-rt="notime"]'); if (nt) nt.onclick = async () => { r.at = ''; await save(); renderSettings(); };
    box.querySelector('[data-rt="enabled"]').onclick = async () => { r.enabled = r.enabled === false; await save(); renderSettings(); };
    box.querySelector('[data-rt="run"]').onclick = () => { closeSettings(); wsSend({ type: 'routine_run', id: r.id }); };
    box.querySelector('[data-rt="del"]').onclick = async () => { if (!box.classList.contains('confirm')) { box.classList.add('confirm'); box.querySelector('[data-rt="del"]').textContent = 'Delete?'; return; }
      st.routines.splice(+box.dataset.i, 1); await save(); renderSettings(); };
  });
}
addEventListener('keydown', (e) => { if (e.key === 'Escape' && st) closeSettings(); if ((e.metaKey) && e.key === ',') { e.preventDefault(); st ? closeSettings() : openSettings(''); } });

// ---------------- screen recording: set the scene, count down, then the Mac app records ----------------
let recPending = false;
async function beginRecording(from) {
  if (recPending) return;
  recPending = true;
  closeSettings(); closeAll(); closeAllWebs();
  if (from === 'onboarding') await startOnboarding(true); else endOnboarding();
  const el = document.createElement('div'); el.id = 'recCount'; document.body.appendChild(el);
  for (const n of [3, 2, 1]) { el.innerHTML = `<b>${n}</b>`; await sleep(900); }
  el.remove();
  await sleep(150);  // let the last number leave the screen before the first frame
  wsSend({ type: 'rec_go' });
}
function endOnboarding() { if (!ob) return; $('onboard').classList.remove('show', 'away'); $('obDone')?.classList.remove('show'); ob = null; }
function onRecording(m) {
  recPending = false;
  if (m.state !== 'started' && ob?.fresh) endOnboarding();  // the setup was only up for the video
  if (st && st.tab === 'record') openSettings('record');
}
