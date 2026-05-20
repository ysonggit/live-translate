"""Always-on-top subtitle overlay served in the browser via WebSocket.

A tiny aiohttp server serves an HTML page and pushes subtitle updates
over a WebSocket.  Other threads push updates via `update(seg)`, which
is queue-safe.  The server polls the queue with an asyncio task.
"""
from __future__ import annotations

import asyncio
import json
import webbrowser
from dataclasses import dataclass
from typing import Optional

from aiohttp import web

MAX_LINES = 5
HOST = "127.0.0.1"
PORT = 8765

HTML = """\
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>DE → ZH</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&family=JetBrains+Mono:wght@400;500&display=swap" rel="stylesheet">
<style>
  :root {
    /* open-design.ai web app design tokens */
    --bg-canvas: #faf9f7;
    --bg-warm: #f0eeeb;
    --bg-panel: #ffffff;
    --bg-hover: #eef1f5;
    --text-primary: #1a1916;
    --text-strong: #0d0c0a;
    --text-secondary: #74716b;
    --text-muted: #989590;
    --text-dim: #b3b0a8;
    --accent: #c96442;
    --accent-hover: #b45a3b;
    --accent-soft: #f5d8cb;
    --accent-tint: #fbeee5;
    --accent-glow: rgba(201,100,66,0.25);
    --de-accent: #2348b8;
    --de-bg: #e8efff;
    --de-border: #c8d6ff;
    --zh-accent: #6c3aa6;
    --zh-bg: #f3ecf9;
    --zh-border: #e4d4f1;
    --adv-accent: #b26200;
    --adv-bg: #fff3e0;
    --adv-border: #ffe0b2;
    --success: #1f7a3a;
    --success-bg: #e8f7ee;
    --success-glow: rgba(31,122,58,0.3);
    --danger: #9c2a25;
    --danger-bg: #fdecea;
    --border: #e1e5eb;
    --border-strong: #c9d0da;
    --border-soft: #edf0f4;
    --shadow-sm: 0 1px 2px rgba(28,27,26,0.05), 0 1px 3px rgba(28,27,26,0.04);
    --shadow-md: 0 6px 24px rgba(28,27,26,0.07), 0 2px 6px rgba(28,27,26,0.04);
    --radius-sm: 8px;
    --radius: 12px;
    --radius-lg: 16px;
    --radius-pill: 999px;
  }

  * { margin: 0; padding: 0; box-sizing: border-box; }

  body {
    background: var(--bg-canvas);
    color: var(--text-primary);
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, system-ui, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
    font-feature-settings: "lnum";
    height: 100vh;
    overflow: hidden;
    display: flex;
    flex-direction: column;
  }

  /* ═══════════ TOP HUD BAR ═══════════ */
  .hud-bar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 10px 20px;
    background: var(--bg-panel);
    border-bottom: 1px solid var(--border);
    box-shadow: var(--shadow-sm);
    flex-shrink: 0;
    position: relative;
    z-index: 10;
  }

  .hud-left {
    display: flex;
    align-items: center;
    gap: 10px;
  }

  /* Audio pulse ring */
  .pulse-ring {
    width: 28px; height: 28px;
    position: relative;
    display: flex; align-items: center; justify-content: center;
  }
  .pulse-ring .ring {
    position: absolute;
    width: 100%; height: 100%;
    border-radius: 50%;
    border: 1.5px solid var(--accent);
    opacity: 0.2;
    transition: opacity 0.3s;
  }
  .pulse-ring.active .ring {
    animation: pulseRing 1.5s ease-out infinite;
  }
  .pulse-ring .ring:nth-child(2) { animation-delay: 0.5s; }
  .pulse-ring .ring:nth-child(3) { animation-delay: 1.0s; }
  @keyframes pulseRing {
    0%   { transform: scale(0.6); opacity: 0.5; }
    100% { transform: scale(1.4); opacity: 0; }
  }
  .pulse-dot {
    width: 5px; height: 5px;
    border-radius: 50%;
    background: var(--text-dim);
    transition: background 0.3s, box-shadow 0.3s;
    z-index: 1;
  }
  .pulse-ring.active .pulse-dot {
    background: var(--accent);
    box-shadow: 0 0 6px var(--accent-glow);
  }

  .brand {
    display: flex;
    flex-direction: column;
    gap: 0;
  }
  .brand-name {
    font-size: 13px;
    font-weight: 600;
    color: var(--text-primary);
    letter-spacing: -0.2px;
  }
  .brand-sub {
    font-size: 10px;
    font-weight: 400;
    color: var(--text-muted);
    font-family: 'JetBrains Mono', monospace;
    letter-spacing: 0.04em;
  }

  .hud-right {
    display: flex;
    align-items: center;
    gap: 10px;
  }

  .lang-pair {
    display: flex;
    align-items: center;
    gap: 5px;
  }
  .lang-tag {
    font-size: 11px;
    font-weight: 500;
    padding: 3px 10px;
    border-radius: var(--radius-pill);
    letter-spacing: 0.03em;
    transition: all 0.2s;
  }
  .lang-tag.de {
    color: var(--de-accent);
    background: var(--de-bg);
    border: 1px solid var(--de-border);
  }
  .lang-tag.arrow {
    color: var(--text-dim);
    font-size: 10px;
    background: none;
    border: none;
    padding: 0;
  }
  .lang-tag.zh {
    color: var(--zh-accent);
    background: var(--zh-bg);
    border: 1px solid var(--zh-border);
  }

  .lang-tag.adv {
    color: var(--adv-accent);
    background: var(--adv-bg);
    border: 1px solid var(--adv-border);
    display: none;
  }
  .lang-tag.adv.visible { display: inline-block; }

  .status-indicator {
    display: flex;
    align-items: center;
    gap: 5px;
  }
  .status-label {
    font-size: 10px;
    font-family: 'JetBrains Mono', monospace;
    color: var(--text-muted);
    letter-spacing: 0.05em;
    text-transform: uppercase;
  }
  .status-label.live { color: var(--success); }
  .status-dot {
    width: 5px; height: 5px;
    border-radius: 50%;
    background: var(--danger);
    transition: background 0.3s, box-shadow 0.3s;
  }
  .status-dot.connected {
    background: var(--success);
    box-shadow: 0 0 6px var(--success-glow);
  }

  .clear-btn {
    font-size: 11px;
    font-weight: 500;
    padding: 3px 10px;
    border-radius: var(--radius-pill);
    border: 1px solid var(--border);
    background: transparent;
    color: var(--text-muted);
    cursor: pointer;
    transition: all 0.15s;
    line-height: 1.4;
  }
  .clear-btn:hover {
    background: var(--bg-hover);
    color: var(--text-secondary);
    border-color: var(--border-strong);
  }

  /* ═══════════ MAIN CONTENT ═══════════ */
  .main {
    flex: 1;
    display: flex;
    flex-direction: column;
    min-height: 0;
    position: relative;
  }

  /* History + current layout */
  .content {
    flex: 1;
    display: flex;
    flex-direction: column;
    position: relative;
    z-index: 1;
    overflow: hidden;
  }

  /* ─── History (scrolled past sentences) ─── */
  .history {
    flex-shrink: 0;
    max-height: 35%;
    overflow-y: auto;
    padding: 14px 24px 6px;
    mask-image: linear-gradient(to bottom, transparent, black 20px);
    -webkit-mask-image: linear-gradient(to bottom, transparent, black 20px);
  }
  .history::-webkit-scrollbar { width: 3px; }
  .history::-webkit-scrollbar-thumb { background: var(--border-strong); border-radius: 3px; }

  .history-item {
    padding: 6px 0;
    opacity: 0.4;
    transition: opacity 0.3s;
  }
  .history-item:hover { opacity: 0.6; }
  .history-de {
    font-size: 13px;
    color: var(--text-muted);
    line-height: 1.5;
    font-weight: 400;
  }
  .history-zh {
    font-size: 14px;
    color: var(--text-secondary);
    line-height: 1.5;
    font-weight: 400;
    margin-top: 1px;
  }

  /* ─── Divider ─── */
  .divider {
    height: 1px;
    margin: 0 24px;
    background: var(--border);
    flex-shrink: 0;
  }

  /* ─── Current sentence (hero) ─── */
  .current {
    flex: 1;
    display: flex;
    flex-direction: column;
    justify-content: center;
    padding: 24px 32px;
    min-height: 0;
    overflow-y: auto;
  }

  .current-block {
    margin-bottom: 18px;
  }

  .current-label {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    font-size: 11px;
    font-weight: 500;
    letter-spacing: 0.02em;
    text-transform: uppercase;
    margin-bottom: 6px;
    color: var(--text-muted);
  }
  .current-label.de-label { color: var(--de-accent); }
  .current-label.zh-label { color: var(--zh-accent); }
  .current-label .dot {
    width: 4px; height: 4px;
    border-radius: 50%;
    animation: blink 1.2s ease-in-out infinite;
  }
  .current-label.de-label .dot { background: var(--de-accent); }
  .current-label.zh-label .dot { background: var(--zh-accent); }
  @keyframes blink {
    0%, 100% { opacity: 1; }
    50% { opacity: 0.3; }
  }

  .current-de {
    font-size: 20px;
    font-weight: 400;
    color: var(--text-secondary);
    line-height: 1.5;
    letter-spacing: -0.2px;
  }
  .current-zh {
    font-size: 24px;
    font-weight: 600;
    color: var(--text-primary);
    line-height: 1.45;
    letter-spacing: -0.24px;
  }

  .cursor {
    display: inline-block;
    width: 2px;
    height: 1em;
    background: var(--accent);
    margin-left: 2px;
    vertical-align: text-bottom;
    animation: cursorBlink 0.8s steps(1) infinite;
  }
  @keyframes cursorBlink {
    0%, 50% { opacity: 1; }
    51%, 100% { opacity: 0; }
  }

  /* ─── Placeholder ─── */
  .placeholder {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 14px;
    flex: 1;
    text-align: center;
  }
  .placeholder-icon {
    width: 44px; height: 44px;
    border-radius: 50%;
    border: 1px solid var(--border-strong);
    display: flex; align-items: center; justify-content: center;
    color: var(--text-dim);
  }
  .placeholder-text {
    font-size: 14px;
    color: var(--text-muted);
    font-weight: 400;
  }
  .placeholder-sub {
    font-size: 12px;
    color: var(--text-dim);
  }

  /* ─── Advisor panel (AI suggestions) ─── */
  .advisor {
    flex-shrink: 0;
    background: var(--adv-bg);
    border-top: 1px solid var(--adv-border);
    max-height: 35%;
    overflow-y: auto;
    display: none;
  }
  .advisor.active {
    display: block;
  }

  .advisor-context {
    padding: 8px 24px 8px;
    border-bottom: 1px solid var(--adv-border);
  }
  .advisor-context-label {
    font-size: 10px;
    font-weight: 600;
    letter-spacing: 0.04em;
    text-transform: uppercase;
    color: var(--adv-accent);
    margin-bottom: 4px;
  }
  .advisor-context-text {
    font-size: 12px;
    color: var(--text-secondary);
    line-height: 1.5;
    max-height: 60px;
    overflow-y: auto;
    word-break: break-word;
  }
  .advisor-context-text::-webkit-scrollbar { width: 2px; }
  .advisor-context-text::-webkit-scrollbar-thumb { background: var(--border-strong); border-radius: 2px; }
  .advisor::-webkit-scrollbar { width: 3px; }
  .advisor::-webkit-scrollbar-thumb { background: var(--border-strong); border-radius: 3px; }

  .advisor-header {
    display: flex;
    align-items: center;
    gap: 7px;
    padding: 10px 24px 4px;
    font-size: 10px;
    font-weight: 600;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: var(--adv-accent);
  }
  .advisor-header svg {
    width: 13px; height: 13px;
    opacity: 0.8;
  }

  .advisor-item {
    padding: 8px 24px 10px;
    animation: slideUp 0.2s ease-out;
  }
  .advisor-item + .advisor-item {
    border-top: 1px solid var(--border);
  }
  .advisor-text {
    font-size: 14px;
    font-weight: 500;
    color: var(--text-primary);
    line-height: 1.55;
  }
  .advisor-text .de-phrase {
    color: var(--adv-accent);
    font-weight: 600;
  }

  /* ─── Waveform bar ─── */
  .waveform-bar {
    flex-shrink: 0;
    height: 40px;
    background: var(--bg-panel);
    border-top: 1px solid var(--border-soft);
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 2.5px;
    padding: 0 24px;
    overflow: hidden;
  }
  .bar {
    width: 2.5px;
    border-radius: 1.5px;
    background: var(--accent);
    opacity: 0.10;
    transition: height 0.1s ease, opacity 0.1s ease;
    height: 3px;
  }
  .bar.active {
    opacity: 0.5;
  }

  /* ─── Sentence appear animation ─── */
  @keyframes slideUp {
    from { opacity: 0; transform: translateY(6px); }
    to   { opacity: 1; transform: translateY(0); }
  }
  .animate-in {
    animation: slideUp 0.2s ease-out;
  }
</style>
</head>
<body>

<!-- HUD Bar -->
<div class="hud-bar">
  <div class="hud-left">
    <div class="pulse-ring" id="pulseRing">
      <div class="ring"></div>
      <div class="ring"></div>
      <div class="ring"></div>
      <div class="pulse-dot"></div>
    </div>
    <div class="brand">
      <span class="brand-name">LiveTranslate</span>
      <span class="brand-sub" id="statusText">OFFLINE</span>
    </div>
  </div>
  <div class="hud-right">
    <div class="lang-pair">
      <span class="lang-tag de">DE</span>
      <span class="lang-tag arrow">→</span>
      <span class="lang-tag zh">ZH</span>
      <span class="lang-tag adv" id="advBadge">ADVISOR</span>
    </div>
    <div class="status-indicator">
      <span class="status-label" id="statusLabel">offline</span>
      <div class="status-dot" id="dot"></div>
    </div>
    <button class="clear-btn" id="clearBtn" title="Clear history (C)">Clear</button>
  </div>
</div>

<!-- Main Content -->
<div class="main">
  <div class="content">
    <!-- Placeholder shown when no data yet -->
    <div class="placeholder" id="placeholder">
      <div class="placeholder-icon">
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5">
          <path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z"/>
          <path d="M19 10v2a7 7 0 0 1-14 0v-2"/>
          <line x1="12" y1="19" x2="12" y2="23"/>
          <line x1="8" y1="23" x2="16" y2="23"/>
        </svg>
      </div>
      <div class="placeholder-text">Waiting for audio…</div>
      <div class="placeholder-sub">等待音频…</div>
    </div>

    <!-- History (completed sentences) -->
    <div class="history" id="history" style="display:none;"></div>

    <!-- Divider -->
    <div class="divider" id="divider" style="display:none;"></div>

    <!-- Current sentence -->
    <div class="current" id="current" style="display:none;">
      <div class="current-block">
        <div class="current-label de-label"><span class="dot"></span>Deutsch</div>
        <div class="current-de" id="currentDe"></div>
      </div>
      <div class="current-block">
        <div class="current-label zh-label"><span class="dot"></span>中文</div>
        <div class="current-zh" id="currentZh"></div>
      </div>
    </div>
  </div>
</div>

<!-- Advisor Panel -->
<div class="advisor" id="advisor">
  <div class="advisor-header">
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
      <path d="M9 18h6"/>
      <path d="M10 22h4"/>
      <path d="M12 2a7 7 0 0 0-4 12.7V17h8v-2.3A7 7 0 0 0 12 2z"/>
    </svg>
    <span>AI Advisor</span>
  </div>
  <div class="advisor-context" id="advisorContext" style="display:none;">
    <div class="advisor-context-label">Case Background / 案件背景</div>
    <div class="advisor-context-text" id="advisorContextText"></div>
  </div>
  <div id="advisorItems"></div>
</div>

<!-- Waveform Bar -->
<div class="waveform-bar" id="waveform"></div>

<script>
const dot = document.getElementById('dot');
const statusLabel = document.getElementById('statusLabel');
const statusText = document.getElementById('statusText');
const pulseRing = document.getElementById('pulseRing');
const placeholder = document.getElementById('placeholder');
const historyEl = document.getElementById('history');
const divider = document.getElementById('divider');
const currentEl = document.getElementById('current');
const currentDe = document.getElementById('currentDe');
const currentZh = document.getElementById('currentZh');
const waveformEl = document.getElementById('waveform');
const advisorEl = document.getElementById('advisor');
const advisorItems = document.getElementById('advisorItems');
const advBadge = document.getElementById('advBadge');
const advisorContext = document.getElementById('advisorContext');
const advisorContextText = document.getElementById('advisorContextText');

// Build waveform bars
const BAR_COUNT = 60;
for (let i = 0; i < BAR_COUNT; i++) {
  const bar = document.createElement('div');
  bar.className = 'bar';
  waveformEl.appendChild(bar);
}
const bars = waveformEl.querySelectorAll('.bar');

// Sentence state
let sentences = {};  // sid -> { de, zh, isEnd }
let order = [];      // ordered sids

function render() {
  const hasData = order.length > 0;

  if (!hasData) return;

  placeholder.style.display = 'none';

  // Find the last non-ended sentence, or the last sentence if all ended
  let currentSid = null;
  for (let i = order.length - 1; i >= 0; i--) {
    if (!sentences[order[i]].isEnd) {
      currentSid = order[i];
      break;
    }
  }
  if (currentSid === null && order.length > 0) {
    currentSid = order[order.length - 1];
  }

  // History: all sentences except current
  const histSids = order.filter(s => s !== currentSid);
  if (histSids.length > 0) {
    historyEl.style.display = '';
    divider.style.display = '';
    historyEl.innerHTML = histSids.map(sid => {
      const s = sentences[sid];
      return '<div class="history-item">' +
        '<div class="history-de">' + esc(s.de) + '</div>' +
        '<div class="history-zh">' + esc(s.zh) + '</div>' +
      '</div>';
    }).join('');
    historyEl.scrollTop = historyEl.scrollHeight;
  } else {
    historyEl.style.display = 'none';
    divider.style.display = 'none';
  }

  // Current
  currentEl.style.display = '';
  const cur = sentences[currentSid];
  currentDe.textContent = cur.de || '';
  currentZh.textContent = cur.zh || '';

  // Show cursor on active (non-ended) sentence
  const existingCursor = currentZh.querySelector('.cursor');
  if (existingCursor) existingCursor.remove();
  if (!cur.isEnd && cur.zh) {
    const cursor = document.createElement('span');
    cursor.className = 'cursor';
    currentZh.appendChild(cursor);
  }
}

function esc(s) {
  const d = document.createElement('div');
  d.textContent = s;
  return d.innerHTML;
}

// Fake waveform animation
let waveActive = false;
let waveInterval = null;
function startWave() {
  if (waveActive) return;
  waveActive = true;
  waveInterval = setInterval(() => {
    bars.forEach((bar, i) => {
      const h = Math.random() * 26 + 3;
      bar.style.height = h + 'px';
      bar.classList.add('active');
    });
  }, 120);
}
function stopWave() {
  waveActive = false;
  if (waveInterval) { clearInterval(waveInterval); waveInterval = null; }
  bars.forEach(bar => {
    bar.style.height = '3px';
    bar.classList.remove('active');
  });
}

let lastMsgTime = 0;
let adviceList = [];  // [{sid, text}]

function renderAdvice() {
  if (adviceList.length === 0 && !advisorEl.classList.contains('active')) {
    return;
  }
  advisorItems.innerHTML = adviceList.map(a =>
    '<div class="advisor-item"><div class="advisor-text">' + esc(a.text) + '</div></div>'
  ).join('');
  advisorItems.scrollTop = advisorItems.scrollHeight;
}

function connect() {
  const ws = new WebSocket('ws://' + location.host + '/ws');
  ws.onopen = () => {
    dot.classList.add('connected');
    statusLabel.textContent = 'live';
    statusLabel.classList.add('live');
    statusText.textContent = 'STREAMING';
    pulseRing.classList.add('active');
  };
  ws.onclose = () => {
    dot.classList.remove('connected');
    statusLabel.textContent = 'offline';
    statusLabel.classList.remove('live');
    statusText.textContent = 'OFFLINE';
    pulseRing.classList.remove('active');
    stopWave();
    setTimeout(connect, 1000);
  };
  ws.onerror = () => ws.close();
  ws.onmessage = (e) => {
    lastMsgTime = Date.now();
    startWave();

    const d = JSON.parse(e.data);

    if (d.type === 'full') {
      // Initial snapshot: { type: "full", lines: [...], advice: [...], advisorContext: "..." }
      sentences = {};
      order = [];
      d.lines.forEach(l => {
        sentences[l.sid] = { de: l.de, zh: l.zh, isEnd: l.isEnd };
        order.push(l.sid);
      });
      if (d.advice) { adviceList = d.advice; renderAdvice(); }
      // Show advisor panel + badge if context was provided
      if (d.advisorContext) {
        advisorEl.classList.add('active');
        advBadge.classList.add('visible');
        advisorContext.style.display = '';
        advisorContextText.textContent = d.advisorContext;
      }
      render();
      return;
    }

    if (d.type === 'advice') {
      // { type: "advice", sid: N, text: "..." }
      adviceList.push({ sid: d.sid, text: d.text });
      if (adviceList.length > 20) adviceList = adviceList.slice(-20);
      renderAdvice();
      return;
    }

    // Incremental: { sid, de, zh, isEnd }
    if (d.sid == null) return;

    if (d.de != null || d.zh != null) {
      // Translation segment
      if (sentences[d.sid]) {
        if (d.de) sentences[d.sid].de = d.de;
        if (d.zh) sentences[d.sid].zh = d.zh;
        sentences[d.sid].isEnd = d.isEnd;
      } else {
        sentences[d.sid] = { de: d.de || '', zh: d.zh || '', isEnd: d.isEnd };
        order.push(d.sid);
      }
      render();
    }
  };
}

// Auto-stop waveform after 2s of silence
setInterval(() => {
  if (waveActive && Date.now() - lastMsgTime > 2000) {
    stopWave();
  }
}, 500);

// Clear all dialogue history and advice
function clearAll() {
  sentences = {};
  order = [];
  adviceList = [];
  historyEl.style.display = 'none';
  divider.style.display = 'none';
  currentEl.style.display = 'none';
  placeholder.style.display = '';
  advisorItems.innerHTML = '';
  stopWave();
}

document.getElementById('clearBtn').addEventListener('click', clearAll);
document.addEventListener('keydown', (e) => {
  if (e.key === 'c' || e.key === 'C') {
    if (document.activeElement.tagName !== 'INPUT' && document.activeElement.tagName !== 'TEXTAREA') {
      clearAll();
    }
  }
});

connect();
</script>
</body>
</html>
"""


@dataclass
class Line:
    sid: int
    de: str
    zh: str
    is_end: bool


class Overlay:
    def __init__(self, context: Optional[str] = None) -> None:
        self._lines: list[Line] = []
        self._advice: list[dict] = []  # [{sid, text}]
        self._context: Optional[str] = context
        self._ws_clients: set[web.WebSocketResponse] = set()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._queue: asyncio.Queue = asyncio.Queue()

    # ---- producer side (thread-safe) ----------------------------------

    def update(self, sid: int, de: str, zh: str, is_end: bool) -> None:
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._queue.put_nowait,
                                            (sid, de, zh, is_end))

    def stop(self) -> None:
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._queue.put_nowait, None)

    async def advise(self, sid: int, text: str) -> None:
        """Push an AI advice item to all connected browser clients."""
        self._advice.append({"sid": sid, "text": text})
        if len(self._advice) > 20:
            self._advice = self._advice[-20:]
        msg = json.dumps({"type": "advice", "sid": sid, "text": text})
        closed = []
        for ws in self._ws_clients:
            try:
                await ws.send_str(msg)
            except Exception:
                closed.append(ws)
        for ws in closed:
            self._ws_clients.discard(ws)

    # ---- web handlers -------------------------------------------------

    async def _handle_index(self, _req: web.Request) -> web.Response:
        return web.Response(text=HTML, content_type="text/html")

    async def _handle_ws(self, req: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(req)
        self._ws_clients.add(ws)
        # Send current state immediately.
        await ws.send_str(self._snapshot_json())
        try:
            async for _ in ws:
                pass  # we don't expect messages from the client
        finally:
            self._ws_clients.discard(ws)
        return ws

    # ---- internal -----------------------------------------------------

    def _apply(self, sid: int, de: str, zh: str, is_end: bool) -> None:
        for line in self._lines:
            if line.sid == sid:
                if de:
                    line.de = de
                if zh:
                    line.zh = zh
                line.is_end = is_end
                return
        self._lines.append(Line(sid=sid, de=de, zh=zh, is_end=is_end))
        if len(self._lines) > MAX_LINES:
            self._lines = self._lines[-MAX_LINES:]

    def _snapshot_json(self) -> str:
        payload: dict = {
            "type": "full",
            "lines": [
                {"sid": l.sid, "de": l.de, "zh": l.zh, "isEnd": l.is_end}
                for l in self._lines
            ],
            "advice": self._advice,
        }
        if self._context:
            payload["advisorContext"] = self._context
        return json.dumps(payload)

    async def _broadcast(self) -> None:
        msg = self._snapshot_json()
        closed = []
        for ws in self._ws_clients:
            try:
                await ws.send_str(msg)
            except Exception:
                closed.append(ws)
        for ws in closed:
            self._ws_clients.discard(ws)

    async def _drain_queue(self) -> None:
        try:
            while True:
                item = await self._queue.get()
                if item is None:
                    return
                self._apply(*item)
                # Drain any buffered items before broadcasting.
                pending = [item]
                while not self._queue.empty():
                    item = self._queue.get_nowait()
                    if item is None:
                        return
                    self._apply(*item)
                    pending.append(item)
                # Send incremental updates for each drained item.
                closed = []
                for sid, de, zh, is_end in pending:
                    msg = json.dumps({"sid": sid, "de": de, "zh": zh, "isEnd": is_end})
                    for ws in self._ws_clients:
                        try:
                            await ws.send_str(msg)
                        except Exception:
                            closed.append(ws)
                for ws in closed:
                    self._ws_clients.discard(ws)
        except asyncio.CancelledError:
            return

    # ---- public entry point -------------------------------------------

    async def serve(self) -> None:
        """Start the HTTP+WS server. Call from the asyncio event loop."""
        self._loop = asyncio.get_running_loop()
        app = web.Application()
        app.router.add_get("/", self._handle_index)
        app.router.add_get("/ws", self._handle_ws)

        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, HOST, PORT)
        await site.start()
        print(f"[ui] overlay at http://{HOST}:{PORT}")
        webbrowser.open(f"http://{HOST}:{PORT}")

        await self._drain_queue()

        await runner.cleanup()
