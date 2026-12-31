"""Clean, campus-ready localhost printing utility UI for Agent One (stdlib only)."""

from __future__ import annotations

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
from typing import Any
import webbrowser

from .api_client import PairingError, pair_device_with_code
from .config import (
    AgentConfig,
    derive_pair_device_url,
    has_agent_token,
    is_placeholder_gateway_url,
    load_config,
    load_public_backend_defaults,
    save_config,
    store_agent_token,
)
from .logging_utils import redact_sensitive_text
from .printer_windows import find_printer, list_windows_printers, suggest_xerox_printers
from .status_store import (
    AgentRuntimeStatus,
    find_running_agent_pids,
    infer_last_job_from_logs,
    read_recent_log_lines,
    read_runtime_status,
    write_runtime_status,
)

DEFAULT_STATUS_PORT = 8787

_DIAGNOSTIC_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Agent One — Campus Printing Utility</title>
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet" />
  <style>
    :root {
      --bg: #080B0A;
      --sidebar: #0B100E;
      --surface: #111815;
      --surface-elev: #151F1B;
      --subtle: #0D1411;
      --border: rgba(255, 255, 255, 0.08);
      --border-strong: rgba(52, 211, 153, 0.32);
      --text: #F2F7F5;
      --secondary: #B4C2BC;
      --muted: #84968F;
      --brand: #10B981;
      --teal: #2DD4BF;
      --ok-fg: #6EE7B7;
      --ok-bg: rgba(16, 185, 129, 0.14);
      --ok-bd: rgba(52, 211, 153, 0.32);
      --warn-fg: #FCD34D;
      --warn-bg: rgba(245, 158, 11, 0.12);
      --warn-bd: rgba(251, 191, 36, 0.30);
      --err-fg: #FCA5A5;
      --err-bg: rgba(239, 68, 68, 0.12);
      --err-bd: rgba(248, 113, 113, 0.30);
      --sans: "Inter", "Segoe UI", system-ui, sans-serif;
      --mono: "JetBrains Mono", ui-monospace, Consolas, monospace;
    }
    @keyframes pulse {
      0%, 100% { box-shadow: 0 0 0 0 rgba(52, 211, 153, 0.55); }
      50% { box-shadow: 0 0 0 6px rgba(52, 211, 153, 0); }
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      min-height: 100vh;
      background:
        radial-gradient(ellipse 70% 45% at 75% -10%, rgba(16, 185, 129, 0.14), transparent 62%),
        radial-gradient(ellipse 50% 35% at 15% 100%, rgba(45, 212, 191, 0.07), transparent 60%),
        var(--bg);
      color: var(--text);
      font-family: var(--sans);
      font-size: 14px;
      line-height: 1.5;
    }
    .app-shell {
      display: grid;
      grid-template-columns: 236px minmax(0, 1fr);
      min-height: 100vh;
    }
    aside.sidebar {
      background: var(--sidebar);
      border-right: 1px solid var(--border);
      padding: 22px 16px;
      display: flex;
      flex-direction: column;
      gap: 24px;
    }
    .brand { display: flex; align-items: center; gap: 11px; padding: 0 6px; }
    .brand-icon {
      width: 38px; height: 38px; border-radius: 10px;
      background: linear-gradient(135deg, #10B981, #0D9488);
      color: #04150E; font-weight: 800; font-size: 15px;
      display: inline-flex; align-items: center; justify-content: center;
      box-shadow: 0 0 20px rgba(16, 185, 129, 0.35);
      flex-shrink: 0;
    }
    .brand-name { font-size: 15px; font-weight: 700; letter-spacing: -0.02em; }
    .brand-sub { font-size: 11px; color: var(--muted); }
    .nav-group-label {
      font-size: 10px; font-weight: 600; text-transform: uppercase;
      letter-spacing: 0.09em; color: var(--muted);
      padding: 0 10px 6px;
    }
    .nav-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 4px; }
    .nav-btn {
      width: 100%; height: 38px; padding: 0 12px;
      border-radius: 10px; border: 1px solid transparent;
      background: transparent; color: var(--secondary);
      font-family: var(--sans); font-size: 13px; font-weight: 500;
      display: flex; align-items: center; gap: 10px;
      cursor: pointer; text-align: left;
      transition: all 140ms ease;
    }
    .nav-btn:hover { background: rgba(255,255,255,0.04); color: var(--text); }
    .nav-btn.active {
      background: rgba(16, 185, 129, 0.14);
      border-color: rgba(52, 211, 153, 0.30);
      color: #6EE7B7;
      box-shadow: 0 0 18px rgba(16, 185, 129, 0.12);
    }
    .nav-dot { width: 7px; height: 7px; border-radius: 50%; background: currentColor; opacity: 0.75; }
    .sidebar-foot {
      margin-top: auto;
      padding: 12px;
      border-radius: 12px;
      background: rgba(16, 185, 129, 0.07);
      border: 1px solid rgba(52, 211, 153, 0.2);
      font-size: 12px;
      color: var(--secondary);
    }
    .sidebar-foot strong { color: #6EE7B7; display: block; margin-bottom: 2px; font-size: 12px; }
    main.content {
      padding: 28px 32px 44px;
      max-width: 1080px;
      width: 100%;
      margin: 0 auto;
      display: flex;
      flex-direction: column;
      gap: 20px;
    }
    .topbar {
      display: flex; flex-wrap: wrap; align-items: center;
      justify-content: space-between; gap: 14px;
    }
    h1 { margin: 0; font-size: 24px; font-weight: 700; letter-spacing: -0.03em; }
    .sub { font-size: 13px; color: var(--muted); margin-top: 3px; }
    .actions { display: flex; gap: 8px; flex-wrap: wrap; }
    .btn {
      height: 36px; padding: 0 15px; border-radius: 10px;
      font-family: var(--sans); font-size: 13px; font-weight: 600;
      border: 1px solid var(--border); background: rgba(255,255,255,0.04); color: var(--text);
      cursor: pointer; transition: all 140ms ease;
    }
    .btn:hover:not(:disabled) { background: rgba(16,185,129,0.10); border-color: var(--border-strong); }
    .btn.primary {
      background: linear-gradient(135deg, #10B981, #0D9488);
      border-color: rgba(52, 211, 153, 0.45);
      color: #04150E;
      box-shadow: 0 6px 20px rgba(16, 185, 129, 0.28);
    }
    .btn.primary:hover:not(:disabled) {
      background: linear-gradient(135deg, #34D399, #14B8A6);
      transform: translateY(-1px);
    }
    .btn.danger { color: var(--err-fg); border-color: var(--err-bd); background: rgba(239,68,68,0.06); }
    .btn.danger:hover:not(:disabled) { background: var(--err-bg); }
    .btn:disabled { opacity: 0.4; cursor: not-allowed; }
    .notice {
      display: none; padding: 13px 16px; border-radius: 12px; font-size: 13px;
      border: 1px solid var(--warn-bd); background: var(--warn-bg); color: var(--warn-fg);
    }
    .notice.show { display: block; }
    .notice.err { border-color: var(--err-bd); background: var(--err-bg); color: var(--err-fg); }
    .toast { font-size: 12px; color: #6EE7B7; min-height: 18px; }
    .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(205px, 1fr)); gap: 16px; }
    .card {
      background: linear-gradient(180deg, rgba(21, 31, 27, 0.94), rgba(13, 19, 17, 0.96));
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 20px 22px;
      box-shadow: 0 12px 30px rgba(0,0,0,0.42), inset 0 1px 0 rgba(255,255,255,0.05);
      transition: border-color 180ms ease, transform 180ms ease;
    }
    .card:hover { border-color: rgba(52, 211, 153, 0.28); }
    .label {
      font-size: 11px; font-weight: 600; text-transform: uppercase;
      letter-spacing: 0.08em; color: var(--muted);
    }
    .val { margin-top: 10px; font-size: 20px; font-weight: 700; letter-spacing: -0.02em; word-break: break-word; }
    .meta { margin-top: 5px; font-size: 12px; color: var(--secondary); }
    .badge {
      display: inline-flex; align-items: center; gap: 7px; margin-top: 10px;
      padding: 4px 12px; border-radius: 999px; font-size: 12px; font-weight: 600;
      border: 1px solid var(--border); background: rgba(255,255,255,0.04); color: var(--secondary);
    }
    .dot { width: 8px; height: 8px; border-radius: 50%; background: #84968F; }
    .ok { color: var(--ok-fg); background: var(--ok-bg); border-color: var(--ok-bd); }
    .ok .dot { background: #34D399; animation: pulse 2s ease-in-out infinite; }
    .warn { color: var(--warn-fg); background: var(--warn-bg); border-color: var(--warn-bd); }
    .warn .dot { background: #FBBF24; }
    .err { color: var(--err-fg); background: var(--err-bg); border-color: var(--err-bd); }
    .err .dot { background: #F87171; }
    .split { display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 16px; }
    .list { list-style: none; margin: 14px 0 0; padding: 0; display: flex; flex-direction: column; gap: 8px; }
    .list li {
      display: flex; align-items: center; justify-content: space-between; gap: 10px;
      padding: 11px 14px; border-radius: 12px;
      background: var(--subtle); border: 1px solid var(--border);
      font-size: 13px;
    }
    .list-sub { font-size: 11px; color: var(--muted); font-family: var(--mono); margin-top: 2px; }
    .empty { margin: 14px 0 0; font-size: 13px; color: var(--muted); }
    .view-section { display: none; flex-direction: column; gap: 16px; }
    .view-section.active { display: flex; }
    .logbox {
      margin-top: 12px; padding: 14px; border-radius: 12px;
      background: #060908; border: 1px solid var(--border); color: #CBD5D1;
      font-family: var(--mono); font-size: 11px; line-height: 1.6;
      max-height: 280px; overflow-y: auto; white-space: pre-wrap; word-break: break-word;
    }
    .log-err { color: #FCA5A5; }
    .log-warn { color: #FCD34D; }
    .kv-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px; margin-top: 12px; }
    .kv { padding: 10px 12px; border-radius: 10px; background: var(--subtle); border: 1px solid var(--border); }
    .kv span { display: block; font-size: 11px; color: var(--muted); }
    .kv strong { font-family: var(--mono); font-size: 12px; color: #6EE7B7; }
    .form-grid { display: flex; flex-direction: column; gap: 16px; margin-top: 14px; }
    .field { display: flex; flex-direction: column; gap: 6px; }
    .field label { font-size: 12px; font-weight: 600; color: var(--secondary); }
    .field .hint { font-size: 12px; color: var(--muted); }
    .input, .select {
      width: 100%; height: 42px; padding: 0 13px; border-radius: 10px;
      border: 1px solid var(--border); background: #080C0A; color: var(--text);
      font-family: var(--sans); font-size: 14px; outline: none;
      transition: border-color 140ms ease, box-shadow 140ms ease;
    }
    .input.code-input {
      font-family: var(--mono); font-size: 18px; letter-spacing: 0.14em;
      text-transform: uppercase; max-width: 240px;
    }
    .input:focus, .select:focus {
      border-color: rgba(52, 211, 153, 0.55);
      box-shadow: 0 0 0 3px rgba(16, 185, 129, 0.16);
    }
    .mode-row { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 10px; }
    .mode-opt {
      display: flex; align-items: flex-start; gap: 10px; padding: 12px 14px;
      border-radius: 12px; border: 1px solid var(--border); background: var(--subtle);
      cursor: pointer; transition: border-color 140ms ease, background 140ms ease;
    }
    .mode-opt:has(input:checked) {
      border-color: rgba(52, 211, 153, 0.48); background: rgba(16, 185, 129, 0.08);
    }
    .mode-opt input { margin-top: 3px; accent-color: #10B981; }
    .mode-opt strong { display: block; font-size: 13px; color: var(--text); }
    .mode-opt span { display: block; font-size: 11px; color: var(--muted); margin-top: 2px; }
    details.adv {
      border: 1px solid var(--border); border-radius: 12px; padding: 10px 14px;
      background: rgba(255,255,255,0.02);
    }
    details.adv summary {
      cursor: pointer; font-size: 12px; font-weight: 600; color: var(--secondary);
    }
    .setup-msg {
      padding: 11px 14px; border-radius: 10px; font-size: 13px; display: none;
    }
    .setup-msg.show { display: block; }
    .setup-msg.ok { background: var(--ok-bg); border: 1px solid var(--ok-bd); color: var(--ok-fg); }
    .setup-msg.err { background: var(--err-bg); border: 1px solid var(--err-bd); color: var(--err-fg); }
    .toast.err { color: var(--err-fg); }
    @media (max-width: 780px) {
      .app-shell { grid-template-columns: 1fr; }
      aside.sidebar {
        border-right: none;
        border-bottom: 1px solid var(--border);
        padding: 14px 16px;
        gap: 12px;
      }
      .nav-list { flex-direction: row; flex-wrap: wrap; }
      .nav-btn { width: auto; flex: 1 1 auto; justify-content: center; }
      .sidebar-foot { display: none; }
      main.content { padding: 20px 16px 36px; }
    }
  </style>
</head>
<body>
  <div class="app-shell">
    <aside class="sidebar">
      <div class="brand">
        <div class="brand-icon" aria-hidden="true">A1</div>
        <div>
          <div class="brand-name">Agent One</div>
          <div class="brand-sub">Campus Printing Desk</div>
        </div>
      </div>

      <div>
        <div class="nav-group-label">Desk</div>
        <ul class="nav-list">
          <li><button type="button" class="nav-btn active" data-view="overview" onclick="switchView('overview')"><span class="nav-dot"></span>Overview</button></li>
          <li><button type="button" class="nav-btn" data-view="setup" onclick="switchView('setup')"><span class="nav-dot"></span>First-Time Setup</button></li>
          <li><button type="button" class="nav-btn" data-view="queue" onclick="switchView('queue')"><span class="nav-dot"></span>Print Queue</button></li>
          <li><button type="button" class="nav-btn" data-view="printer" onclick="switchView('printer')"><span class="nav-dot"></span>Printer</button></li>
        </ul>
      </div>

      <div>
        <div class="nav-group-label">Admin</div>
        <ul class="nav-list">
          <li><button type="button" class="nav-btn" data-view="diagnostics" onclick="switchView('diagnostics')"><span class="nav-dot"></span>Developer Diagnostics</button></li>
        </ul>
      </div>

      <div class="sidebar-foot">
        <strong>Automatic Mode</strong>
        Listening continuously for student print orders.
      </div>
    </aside>

    <main class="content">
      <div class="topbar">
        <div>
          <h1 id="pageTitle">Printing Overview</h1>
          <div class="sub">Real-time status for the college printing desk &middot; Updates every 3 seconds</div>
        </div>
        <div class="actions">
          <button class="btn primary" id="btnStart" onclick="control('start')">Start</button>
          <button class="btn" id="btnRestart" onclick="control('restart')">Restart</button>
          <button class="btn danger" id="btnStop" onclick="control('stop')">Stop</button>
          <button class="btn" onclick="loadStatus()">Refresh</button>
        </div>
      </div>

      <div class="notice" id="alertBanner" role="status"></div>
      <div class="toast" id="actionMsg"></div>

      <!-- OVERVIEW -->
      <section class="view-section active" id="view-overview">
        <div class="grid">
          <div class="card">
            <div class="label">Service Status</div>
            <div id="agentBadge" class="badge"><span class="dot"></span>Checking&hellip;</div>
            <div class="meta" id="agentNote">&mdash;</div>
          </div>

          <div class="card">
            <div class="label">Printer Connection</div>
            <div id="prBadge" class="badge"><span class="dot"></span>Checking&hellip;</div>
            <div class="meta" id="prConn">&mdash;</div>
          </div>

          <div class="card">
            <div class="label">Selected Printer</div>
            <div class="val" id="prName" style="font-size:17px;">&mdash;</div>
            <div class="meta" id="prType">&mdash;</div>
          </div>

          <div class="card">
            <div class="label">Pending Jobs</div>
            <div class="val" id="pendingVal">0</div>
            <div class="meta" id="pendingNote">Waiting for new orders</div>
          </div>
        </div>

        <div class="split">
          <div class="card">
            <div class="label">Currently Processing</div>
            <div class="val" id="jobVal">No active job</div>
            <div class="meta" id="jobMeta">Ready to receive the next student order</div>
          </div>

          <div class="card">
            <div class="label">Recently Completed</div>
            <ul class="list" id="recentList"></ul>
            <p class="empty" id="recentEmpty">No completed print jobs recorded yet.</p>
          </div>
        </div>
      </section>

      <!-- FIRST-TIME SETUP (ONE-TIME DEVICE PAIRING) -->
      <section class="view-section" id="view-setup">
        <div class="card">
          <div class="label">Secure One-Time Pairing</div>
          <div class="val" style="margin-top:6px;">Connect this PC to Agent One</div>
          <div class="meta">Enter the 8-character pairing code generated by your administrator. It expires in 10 minutes and works only once. After pairing, this PC reconnects automatically using Windows Credential Manager.</div>

          <div class="form-grid">
            <div class="field">
              <label for="pairCode">One-Time Pairing Code</label>
              <input id="pairCode" class="input code-input" type="text" maxlength="9" placeholder="ABCD-EFGH" autocomplete="off" spellcheck="false" />
              <div class="hint" id="setupStatusHint">Not paired yet.</div>
            </div>

            <div class="field">
              <label for="setupPrinter">Select Printer</label>
              <select id="setupPrinter" class="select"></select>
              <div class="hint">Connected Windows printers are detected automatically.</div>
            </div>

            <div class="field">
              <label>Printing Mode</label>
              <div class="mode-row">
                <label class="mode-opt">
                  <input type="radio" name="setupMode" value="production" checked />
                  <div>
                    <strong>Physical Printer (Shop / Live)</strong>
                    <span>Recommended for Xerox printers connected via USB, LAN, or Wi-Fi.</span>
                  </div>
                </label>
                <label class="mode-opt">
                  <input type="radio" name="setupMode" value="testing" />
                  <div>
                    <strong>Test Mode (Simulation)</strong>
                    <span>Allows testing with Microsoft Print to PDF (no physical paper output).</span>
                  </div>
                </label>
              </div>
            </div>

            <details class="adv" id="advServerDetails">
              <summary id="advSummary">Server Connection (Pre-configured)</summary>
              <div class="field" style="margin-top:12px;">
                <label for="setupGatewayUrl">Server URL</label>
                <input id="setupGatewayUrl" class="input" type="url" placeholder="https://your-project.supabase.co/functions/v1/agent-gateway" autocomplete="off" />
                <div class="hint">Only the public server address is stored here — never any secret key.</div>
              </div>
            </details>

            <div id="setupMsg" class="setup-msg" role="status"></div>

            <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center;">
              <button type="button" class="btn primary" id="btnPairSubmit" onclick="submitPairing()">Pair &amp; Start Agent One</button>
              <button type="button" class="btn" onclick="loadPrinters()">Rescan Printers</button>
            </div>
          </div>
        </div>
      </section>

      <!-- PRINT QUEUE -->
      <section class="view-section" id="view-queue">
        <div class="card">
          <div class="label">Active Print Job</div>
          <div class="val" id="qActiveVal">No active job</div>
          <div class="meta" id="qActiveMeta">New orders start printing automatically in the order they arrive.</div>
        </div>
        <div class="card">
          <div class="label">Recent Order History</div>
          <ul class="list" id="qRecentList"></ul>
          <p class="empty" id="qRecentEmpty">No completed print jobs recorded yet.</p>
        </div>
      </section>

      <!-- PRINTER -->
      <section class="view-section" id="view-printer">
        <div class="grid">
          <div class="card">
            <div class="label">Selected Printer</div>
            <div class="val" id="pDetailName" style="font-size:18px;">&mdash;</div>
            <div class="meta" id="pDetailConn">&mdash;</div>
          </div>
          <div class="card">
            <div class="label">Connection Health</div>
            <div id="pDetailBadge" class="badge"><span class="dot"></span>Checking&hellip;</div>
            <div class="meta" id="pDetailType">&mdash;</div>
          </div>
        </div>
      </section>

      <!-- DEVELOPER DIAGNOSTICS (HIDDEN FROM NORMAL VIEWS) -->
      <section class="view-section" id="view-diagnostics">
        <div class="card">
          <div class="label">Developer Diagnostics</div>
          <div class="meta">Internal system telemetry for troubleshooting only.</div>
          <div class="kv-grid">
            <div class="kv"><span>Process ID(s)</span><strong id="devPids">&mdash;</strong></div>
            <div class="kv"><span>Instance ID</span><strong id="devInst">&mdash;</strong></div>
            <div class="kv"><span>Backend Link</span><strong id="devSb">&mdash;</strong></div>
            <div class="kv"><span>Last Heartbeat</span><strong id="devLastOk">&mdash;</strong></div>
          </div>
          <div class="label" style="margin-top: 18px;">Recent Technical Logs</div>
          <div class="logbox" id="logBox">No log lines available.</div>
        </div>
      </section>
    </main>
  </div>

  <script>
    const TITLES = {
      overview: 'Printing Overview',
      setup: 'First-Time Setup',
      queue: 'Print Queue',
      printer: 'Printer Status',
      diagnostics: 'Developer Diagnostics',
    };
    let setupAutoOpened = false;
    let printersLoaded = false;

    function switchView(name) {
      document.querySelectorAll('.nav-btn').forEach(b => b.classList.toggle('active', b.dataset.view === name));
      document.querySelectorAll('.view-section').forEach(s => s.classList.toggle('active', s.id === 'view-' + name));
      document.getElementById('pageTitle').textContent = TITLES[name] || 'Printing Overview';
      if (name === 'setup' && !printersLoaded) {
        loadPrinters();
      }
    }

    async function loadPrinters(preferredName) {
      const sel = document.getElementById('setupPrinter');
      try {
        const r = await fetch('/api/setup/printers', { cache: 'no-store' });
        const d = await r.json();
        const items = d.printers || [];
        printersLoaded = true;
        if (!items.length) {
          sel.innerHTML = '<option value="">No Windows printers detected yet</option>';
          return;
        }
        sel.innerHTML = items.map(p => {
          const tag = p.is_xerox ? ' [Xerox]' : (p.connection_type === 'virtual' ? ' [Test Only]' : '');
          const label = p.name + ' — ' + p.connection_label + ' (' + p.display_status + ')' + tag;
          return '<option value="' + escapeHtml(p.name) + '">' + escapeHtml(label) + '</option>';
        }).join('');
        const target = preferredName || d.suggested_name || '';
        if (target) {
          for (const opt of sel.options) {
            if (opt.value === target) { opt.selected = true; break; }
          }
        }
      } catch {
        sel.innerHTML = '<option value="">Could not list printers</option>';
      }
    }

    function showSetupMsg(text, ok) {
      const el = document.getElementById('setupMsg');
      el.textContent = text;
      el.className = 'setup-msg show ' + (ok ? 'ok' : 'err');
    }

    async function submitPairing() {
      const btn = document.getElementById('btnPairSubmit');
      const codeInput = document.getElementById('pairCode');
      const code = codeInput.value.trim();
      const printerName = document.getElementById('setupPrinter').value;
      const modeEl = document.querySelector('input[name="setupMode"]:checked');
      const mode = modeEl ? modeEl.value : 'production';
      const gatewayUrl = document.getElementById('setupGatewayUrl').value.trim();

      if (!code) {
        showSetupMsg('Please enter the 8-character pairing code from your administrator.', false);
        return;
      }

      btn.disabled = true;
      btn.textContent = 'Pairing…';
      showSetupMsg('Connecting securely to pair this PC…', true);
      try {
        const r = await fetch('/api/setup/pair', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            pairing_code: code,
            printer_name: printerName,
            environment: mode,
            agent_gateway_url: gatewayUrl,
          }),
        });
        const d = await r.json();
        if (d.ok) {
          codeInput.value = '';
          showSetupMsg(d.message || 'Paired successfully! Starting Agent One…', true);
          setupAutoOpened = true;
          await loadStatus();
          setTimeout(() => switchView('overview'), 900);
        } else {
          showSetupMsg(d.message || 'Pairing failed. Please check the code and try again.', false);
        }
      } catch {
        showSetupMsg('Unable to reach the local Agent One service. Please try again.', false);
      } finally {
        btn.disabled = false;
        btn.textContent = 'Pair & Start Agent One';
      }
    }

    function setBadge(id, cls, label) {
      const el = document.getElementById(id);
      el.className = 'badge ' + (cls || '');
      el.innerHTML = '<span class="dot"></span>' + escapeHtml(label);
    }

    function escapeHtml(s) {
      return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
    }

    function renderList(listId, emptyId, items) {
      const ul = document.getElementById(listId);
      const em = document.getElementById(emptyId);
      if (items.length) {
        em.style.display = 'none';
        ul.innerHTML = items.map(it =>
          '<li><div><strong>' + escapeHtml(it.order_number) + '</strong><div class="list-sub">' + escapeHtml(it.time) + '</div></div>' +
          '<span class="badge ok" style="margin:0;padding:3px 10px;font-size:11px;">' + escapeHtml(it.label) + '</span></li>'
        ).join('');
      } else {
        em.style.display = 'block';
        ul.innerHTML = '';
      }
    }

    async function loadStatus() {
      try {
        const r = await fetch('/api/status', { cache: 'no-store' });
        const d = await r.json();

        const running = d.running;
        const setupRequired = Boolean(d.setup_required);
        setBadge('agentBadge', running ? 'ok' : (setupRequired ? 'warn' : 'err'), running ? 'Running' : (setupRequired ? 'Setup Needed' : 'Stopped'));
        document.getElementById('agentNote').textContent = running
          ? (d.supabase_connected === false ? 'Reconnecting automatically…' : 'Listening for student orders')
          : (setupRequired ? 'Complete First-Time Setup to connect' : 'Click Start to resume printing');
        document.getElementById('btnStart').disabled = running;
        document.getElementById('btnStop').disabled = !running;

        document.getElementById('setupStatusHint').textContent = d.token_configured
          ? 'This PC is already paired. Enter a new code only if you want to re-pair.'
          : 'Not paired yet. Ask your administrator for a 10-minute pairing code.';

        const advUrl = document.getElementById('setupGatewayUrl');
        if (!advUrl.value && d.gateway_url_configured && d.agent_gateway_url) {
          advUrl.value = d.agent_gateway_url;
        }
        document.getElementById('advSummary').textContent = d.gateway_url_configured
          ? 'Server Connection (Pre-configured)'
          : 'Server Connection (Required — click to enter URL)';
        if (!d.gateway_url_configured) {
          document.getElementById('advServerDetails').open = true;
        }

        if (setupRequired && !setupAutoOpened) {
          setupAutoOpened = true;
          switchView('setup');
          loadPrinters(d.printer_name || '');
        }

        const prOk = d.printer_detected && (d.printer_status === 'Ready' || d.printer_status === 'Busy');
        const prCls = !d.printer_detected ? 'err' : (prOk ? (d.is_simulated_printer ? 'warn' : 'ok') : 'err');
        const prLbl = d.printer_detected ? d.printer_status : 'Not Connected';
        const prTypeLbl = d.printer_detected
          ? (d.is_simulated_printer ? 'Test printer (no physical paper)' : 'Physical printer')
          : 'Printer not detected';

        setBadge('prBadge', prCls, prLbl);
        setBadge('pDetailBadge', prCls, prLbl);
        document.getElementById('prConn').textContent = d.printer_connection_label || 'Check printer power or cable';
        document.getElementById('pDetailConn').textContent = d.printer_connection_label || 'Check printer power or cable';
        document.getElementById('prName').textContent = d.printer_name || 'No printer selected';
        document.getElementById('pDetailName').textContent = d.printer_name || 'No printer selected';
        document.getElementById('prType').textContent = prTypeLbl;
        document.getElementById('pDetailType').textContent = prTypeLbl;

        const pending = d.pending_orders_count;
        document.getElementById('pendingVal').textContent =
          pending !== null && pending !== undefined ? String(pending) : '—';
        document.getElementById('pendingNote').textContent = d.current_job
          ? 'Processing current job'
          : (pending === 0 ? 'No jobs waiting' : 'Orders waiting in line');

        let activeTitle = 'No active job';
        let activeMeta = 'Ready to receive the next student order';
        if (d.current_job) {
          const j = d.current_job;
          const modeLabel = j.print_mode === 'colour' ? 'Colour' : 'Black & White';
          const sideLabel = j.print_sides === 'double' ? 'Double-sided' : 'Single-sided';
          activeTitle = j.order_number;
          activeMeta = j.document_page_count + ' page(s) · ' + j.copies + ' copy/copies · ' + modeLabel + ' · ' + sideLabel;
        }
        document.getElementById('jobVal').textContent = activeTitle;
        document.getElementById('jobMeta').textContent = activeMeta;
        document.getElementById('qActiveVal').textContent = activeTitle;
        document.getElementById('qActiveMeta').textContent = activeMeta;

        const items = d.recently_completed || [];
        renderList('recentList', 'recentEmpty', items);
        renderList('qRecentList', 'qRecentEmpty', items);

        const banner = document.getElementById('alertBanner');
        if (d.friendly_alert) {
          banner.textContent = d.friendly_alert.message;
          banner.className = 'notice show' + (d.friendly_alert.level === 'error' ? ' err' : '');
        } else {
          banner.className = 'notice';
        }

        document.getElementById('devPids').textContent = (d.pids && d.pids.length) ? d.pids.join(', ') : 'None';
        document.getElementById('devInst').textContent = d.agent_instance_id || '—';
        document.getElementById('devSb').textContent = d.supabase_connected === true ? 'Connected' : (d.supabase_connected === false ? 'Disconnected' : 'Unknown');
        document.getElementById('devLastOk').textContent = d.supabase_last_ok_at || '—';
        const logBox = document.getElementById('logBox');
        logBox.innerHTML = (d.recent_logs && d.recent_logs.length)
          ? d.recent_logs.map(l => '<div class="' + (l.includes('| ERROR') ? 'log-err' : (l.includes('| WARNING') ? 'log-warn' : '')) + '">' + escapeHtml(l) + '</div>').join('')
          : 'No log lines yet.';
      } catch {
        const banner = document.getElementById('alertBanner');
        banner.textContent = 'Unable to refresh status right now. Please try again.';
        banner.className = 'notice show err';
      }
    }

    async function control(action) {
      const msg = document.getElementById('actionMsg');
      msg.className = 'toast';
      msg.textContent = action === 'start' ? 'Starting service…' : (action === 'stop' ? 'Stopping service…' : 'Restarting service…');
      try {
        const r = await fetch('/api/control/' + action, { method: 'POST' });
        const d = await r.json();
        if (d.ok) {
          msg.textContent = d.message || (action === 'start' ? 'Printing service started.' : (action === 'stop' ? 'Printing service stopped.' : 'Printing service restarted.'));
        } else {
          msg.className = 'toast err';
          msg.textContent = d.message || 'Could not complete that action. Please check Developer Diagnostics.';
          if (d.setup_required) {
            switchView('setup');
            loadPrinters();
          }
        }
      } catch {
        msg.className = 'toast err';
        msg.textContent = 'Unable to reach the printing service right now.';
      }
      setTimeout(loadStatus, 1000);
    }

    loadStatus();
    setInterval(loadStatus, 3000);
  </script>
</body>
</html>
"""


def _extract_recently_completed(lines: list[str], limit: int = 5) -> list[dict[str, str]]:
    """Extracts safe completed-order entries from recent logs (no paths or internal details)."""
    completed_re = re.compile(
        r"^(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}).*?(?:\[SIMULATED PRINTING\]|Completed)\s+order=(\S+)"
    )
    seen: set[str] = set()
    items: list[dict[str, str]] = []
    for line in reversed(lines):
        if "spool_job_id=" not in line:
            continue
        if "ERROR" in line:
            continue
        m = completed_re.search(line)
        if not m:
            continue
        ts, order_no = m.group(1), m.group(2)
        if order_no in seen:
            continue
        seen.add(order_no)
        is_sim = "[SIMULATED PRINTING]" in line
        items.append(
            {
                "order_number": order_no,
                "time": ts,
                "label": "Processed (Test)" if is_sim else "Processed",
            }
        )
        if len(items) >= limit:
            break
    return items


def _build_friendly_alert(
    running: bool,
    supabase_connected: bool | None,
    printer_detected: bool,
    printer_status: str,
    setup_required: bool = False,
    gateway_url_configured: bool = True,
    token_configured: bool = True,
) -> dict[str, str] | None:
    if setup_required:
        if not gateway_url_configured:
            return {
                "level": "warning",
                "message": "First-time setup required: configure the server URL and enter a pairing code in First-Time Setup.",
            }
        if not token_configured:
            return {
                "level": "warning",
                "message": "First-time setup required: enter your one-time pairing code in First-Time Setup to connect this PC.",
            }
    if not running:
        return {
            "level": "warning",
            "message": "The printing service is currently stopped. Click Start above to resume automatic printing.",
        }
    if supabase_connected is False:
        return {
            "level": "warning",
            "message": "Unable to connect right now. Reconnecting automatically — saved orders are safe.",
        }
    if not printer_detected:
        return {
            "level": "error",
            "message": "The selected printer is not connected. Please check the printer power and cable.",
        }
    if printer_status in ("Offline", "Paused", "Error"):
        return {
            "level": "warning",
            "message": f"The selected printer is currently {printer_status}. Orders will resume automatically once it is ready.",
        }
    return None


def _read_boot_log_tail(log_dir: Path, limit: int = 20) -> list[str]:
    boot_log = log_dir / "agent_boot.log"
    if not boot_log.exists():
        return []
    try:
        lines = boot_log.read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception:
        return []
    return [redact_sensitive_text(line) for line in lines[-limit:] if line.strip()]


def collect_status_snapshot(config: AgentConfig) -> dict[str, Any]:
    pids = find_running_agent_pids()
    running = len(pids) > 0
    stored = read_runtime_status(config.log_dir)
    recent_logs, recent_errors = read_recent_log_lines(config.log_dir, limit=60)
    boot_tail = _read_boot_log_tail(config.log_dir, limit=20)
    if boot_tail:
        recent_logs = (recent_logs + ["--- agent_boot.log ---"] + boot_tail)[-80:]
    fallback_job, fallback_err = infer_last_job_from_logs(recent_logs)

    gateway_url_configured = not is_placeholder_gateway_url(config.agent_gateway_url)
    token_configured = has_agent_token(config)
    setup_required = (not gateway_url_configured) or (not token_configured)

    printer = find_printer(config.printer_name) if config.printer_name else None
    printer_detected = printer is not None
    printer_status = printer.display_status if printer else "Not Detected"

    current_job = stored.get("current_job") if running else None
    if running and current_job is None and stored.get("state") != "running":
        current_job = fallback_job

    supabase_connected = stored.get("supabase_connected")
    if supabase_connected is None and running and any("Claimed order=" in l for l in recent_logs):
        supabase_connected = True

    return {
        "running": running,
        "pids": pids,
        "setup_required": setup_required,
        "gateway_url_configured": gateway_url_configured,
        "token_configured": token_configured,
        "agent_gateway_url": config.agent_gateway_url if gateway_url_configured else "",
        "environment": config.environment,
        "agent_instance_id": stored.get("agent_instance_id"),
        "started_at": stored.get("started_at"),
        "updated_at": stored.get("updated_at"),
        "supabase_connected": supabase_connected,
        "supabase_last_ok_at": stored.get("supabase_last_ok_at"),
        "supabase_error": stored.get("supabase_error"),
        "printer_name": config.printer_name,
        "printer_detected": printer_detected,
        "printer_status": printer_status,
        "printer_connection_label": printer.connection_label if printer else "",
        "is_simulated_printer": (printer.connection_type == "virtual") if printer else False,
        "pending_orders_count": stored.get("pending_orders_count"),
        "pending_orders_note": stored.get(
            "pending_orders_note",
            "Updated on each idle queue poll",
        ),
        "current_job": current_job,
        "recently_completed": _extract_recently_completed(recent_logs, limit=5),
        "friendly_alert": _build_friendly_alert(
            running=running,
            supabase_connected=supabase_connected,
            printer_detected=printer_detected,
            printer_status=printer_status,
            setup_required=setup_required,
            gateway_url_configured=gateway_url_configured,
            token_configured=token_configured,
        ),
        "last_error": stored.get("last_error") or fallback_err,
        "recent_errors": recent_errors,
        "recent_logs": recent_logs,
    }


def _stop_agent_processes(config: AgentConfig) -> tuple[bool, str]:
    pids = find_running_agent_pids()
    if not pids:
        stored = read_runtime_status(config.log_dir)
        status = AgentRuntimeStatus(
            state="stopped",
            pid=None,
            started_at=stored.get("started_at"),
            supabase_connected=stored.get("supabase_connected"),
            supabase_last_ok_at=stored.get("supabase_last_ok_at"),
            printer_name=config.printer_name,
        )
        write_runtime_status(config.log_dir, status)
        return True, "Printing service is already stopped."

    for pid in pids:
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            capture_output=True,
            text=True,
            check=False,
        )

    deadline = time.monotonic() + 5.0
    remaining = find_running_agent_pids()
    while remaining and time.monotonic() < deadline:
        time.sleep(0.25)
        remaining = find_running_agent_pids()

    if remaining:
        return False, "Could not stop the printing service cleanly."

    stored = read_runtime_status(config.log_dir)
    write_runtime_status(
        config.log_dir,
        AgentRuntimeStatus(
            state="stopped",
            pid=None,
            started_at=stored.get("started_at"),
            supabase_connected=stored.get("supabase_connected"),
            supabase_last_ok_at=stored.get("supabase_last_ok_at"),
            printer_name=config.printer_name,
        ),
    )
    return True, "Printing service stopped cleanly."


def _start_agent_process(config: AgentConfig, config_path: Path) -> tuple[bool, str, bool]:
    """Returns (ok, message, setup_required)."""
    if is_placeholder_gateway_url(config.agent_gateway_url):
        return (
            False,
            "First-time setup required: server URL is not configured. Complete First-Time Setup to connect this PC.",
            True,
        )
    if not has_agent_token(config):
        return (
            False,
            "First-time setup required: this PC is not paired yet. Enter your one-time pairing code in First-Time Setup.",
            True,
        )

    existing = find_running_agent_pids()
    if existing:
        return True, "Printing service is already running.", False

    agent_root = config_path.resolve().parent
    config.log_dir.mkdir(parents=True, exist_ok=True)
    boot_log = config.log_dir / "agent_boot.log"

    exe_path = str(Path(sys.executable).resolve())
    if getattr(sys, "frozen", False):
        launch_cmd = [exe_path, "--config", str(config_path.resolve()), "run"]
    else:
        launch_cmd = [exe_path, "-m", "agent_one.cli", "--config", str(config_path.resolve()), "run"]

    creation_flags = 0
    if sys.platform == "win32":
        creation_flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP

    with boot_log.open("ab") as log_handle:
        subprocess.Popen(
            launch_cmd,
            cwd=str(agent_root),
            stdout=log_handle,
            stderr=log_handle,
            stdin=subprocess.DEVNULL,
            creationflags=creation_flags,
            close_fds=True,
        )

    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        time.sleep(0.4)
        if find_running_agent_pids():
            return True, "Printing service started.", False

    stored = read_runtime_status(config.log_dir)
    last_err = stored.get("last_error")
    if last_err:
        return False, f"Printing service could not start: {last_err}", False
    return False, "Printing service could not start. Check Developer Diagnostics for details.", False


def _complete_pairing_from_ui(
    config_ref: list[AgentConfig],
    config_path: Path,
    payload: dict[str, Any],
) -> tuple[bool, str]:
    current = config_ref[0]
    defaults = load_public_backend_defaults()

    pairing_code = str(payload.get("pairing_code") or "").strip()
    printer_name = str(payload.get("printer_name") or "").strip()
    mode = str(payload.get("environment") or "production").strip().lower()
    if mode not in ("production", "testing"):
        mode = "production"

    raw_gw = str(payload.get("agent_gateway_url") or "").strip()
    if not raw_gw:
        raw_gw = current.agent_gateway_url
    if is_placeholder_gateway_url(raw_gw) and defaults.get("agent_gateway_url"):
        raw_gw = defaults["agent_gateway_url"]
    if is_placeholder_gateway_url(raw_gw):
        return False, "Please enter a valid server URL under Server Connection before pairing."

    pair_url = derive_pair_device_url(raw_gw, current.pair_device_url or defaults.get("pair_device_url", ""))
    if not pair_url:
        return False, "Could not determine the pairing endpoint from the server URL."

    driver_name = ""
    if printer_name:
        pr = find_printer(printer_name)
        if pr is not None:
            driver_name = pr.driver_name

    pub_key = current.supabase_publishable_key or defaults.get("supabase_publishable_key", "")

    try:
        result = pair_device_with_code(
            pair_url=pair_url,
            pairing_code=pairing_code,
            printer_name=printer_name,
            driver_name=driver_name,
            publishable_key=pub_key,
        )
    except PairingError as exc:
        return False, str(exc)

    # Save individual per-device token strictly inside Windows Credential Manager (DPAPI)
    store_agent_token(current.credential_service, current.credential_account, result.device_token)

    # Persist strictly non-secret settings to agent_config.json
    raw_cfg: dict[str, Any] = {}
    if config_path.exists():
        try:
            loaded = json.loads(config_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                raw_cfg = loaded
        except Exception:
            raw_cfg = {}

    raw_cfg["environment"] = mode
    raw_cfg["allow_virtual_test_printer"] = mode == "testing"
    raw_cfg["agent_gateway_url"] = (result.agent_gateway_url or raw_gw).rstrip("/")
    raw_cfg["pair_device_url"] = pair_url
    if printer_name:
        raw_cfg["printer_name"] = printer_name
    if pub_key:
        raw_cfg["supabase_publishable_key"] = pub_key
    save_config(config_path, raw_cfg)

    updated = load_config(config_path)
    config_ref[0] = updated

    start_ok, start_msg, _ = _start_agent_process(updated, config_path)
    if start_ok:
        return True, f"Paired as '{result.device_label}'. Printing service is now running."
    return True, f"Paired as '{result.device_label}', but service did not start automatically: {start_msg}"


def run_status_server(
    config: AgentConfig,
    config_path: Path,
    host: str = "127.0.0.1",
    port: int = DEFAULT_STATUS_PORT,
    open_browser: bool = True,
) -> None:
    if host not in ("127.0.0.1", "localhost"):
        raise ValueError("Status UI must bind strictly to 127.0.0.1 / localhost.")

    config_ref: list[AgentConfig] = [config]
    url = f"http://{host}:{port}/"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, _format: str, *_args: Any) -> None:
            return

        def _send_json(self, body: dict[str, Any], code: int = 200) -> None:
            raw = json.dumps(body).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _read_json_body(self) -> dict[str, Any]:
            length_raw = self.headers.get("Content-Length", "0").strip()
            length = int(length_raw) if length_raw.isdigit() else 0
            if length <= 0 or length > 65536:
                return {}
            data = json.loads(self.rfile.read(length).decode("utf-8"))
            return data if isinstance(data, dict) else {}

        def do_GET(self) -> None:
            if self.path == "/" or self.path.startswith("/?"):
                raw = _DIAGNOSTIC_HTML.encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return

            if self.path == "/api/status":
                self._send_json(collect_status_snapshot(config_ref[0]))
                return

            if self.path == "/api/setup/printers":
                printers = list_windows_printers()
                xerox_names = {p.name for p in suggest_xerox_printers(printers)}
                suggested_name = next(iter(xerox_names), "")
                if not suggested_name and printers:
                    suggested_name = printers[0].name
                self._send_json(
                    {
                        "printers": [
                            {
                                "name": p.name,
                                "connection_type": p.connection_type,
                                "connection_label": p.connection_label,
                                "display_status": p.display_status,
                                "is_xerox": p.name in xerox_names,
                            }
                            for p in printers
                        ],
                        "suggested_name": suggested_name,
                    }
                )
                return

            self.send_error(HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:
            if self.path == "/api/setup/pair":
                try:
                    payload = self._read_json_body()
                except Exception:
                    self._send_json({"ok": False, "message": "Invalid setup request."}, 400)
                    return
                ok, message = _complete_pairing_from_ui(config_ref, config_path, payload)
                self._send_json({"ok": ok, "message": message}, 200 if ok else 400)
                return
            if self.path == "/api/control/start":
                ok, message, setup_req = _start_agent_process(config_ref[0], config_path)
                self._send_json({"ok": ok, "message": message, "setup_required": setup_req})
                return
            if self.path == "/api/control/stop":
                ok, message = _stop_agent_processes(config_ref[0])
                self._send_json({"ok": ok, "message": message})
                return
            if self.path == "/api/control/restart":
                stop_ok, stop_msg = _stop_agent_processes(config_ref[0])
                if not stop_ok:
                    self._send_json({"ok": False, "message": stop_msg})
                    return
                time.sleep(0.4)
                ok, message, setup_req = _start_agent_process(config_ref[0], config_path)
                self._send_json({"ok": ok, "message": message, "setup_required": setup_req})
                return
            self.send_error(HTTPStatus.NOT_FOUND)

    try:
        server = ThreadingHTTPServer((host, port), Handler)
    except OSError as exc:
        if open_browser:
            print(f"Agent One Status UI is already running. Opening {url} ...", flush=True)
            webbrowser.open(url)
            return
        raise RuntimeError(f"Could not bind Status UI on {host}:{port}: {exc}") from exc

    print(
        f"Agent One Campus Printing Utility running at {url} (Ctrl+C to stop)\n"
        f"Keep this window open while using the UI.",
        flush=True,
    )
    if open_browser:
        threading.Timer(0.35, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
