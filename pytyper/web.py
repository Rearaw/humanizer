"""Local web interface for the pytyper."""

import hmac
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from dataclasses import asdict
from pathlib import Path

from flask import Flask, Response, jsonify, redirect, request

from . import clone, config, controller, settings, vscode, workspace

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = workspace.MAX_TOTAL_BYTES
try:
    app.json.sort_keys = False
except AttributeError:  # pragma: no cover - older Flask
    app.config["JSON_SORT_KEYS"] = False

REMOTE = {
    "token": "",
    "port": 0,
    "hostname": "",
    "bind": "127.0.0.1",
    "ips": [],
    "firewall": {},
}

FIREWALL_RULE = "Code Typer"
CREATE_NO_WINDOW = 0x08000000

LOGIN_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Code Typer - unlock</title>
<style>
  :root{color-scheme:dark}
  body{margin:0; min-height:100vh; display:grid; place-items:center;
       font-family:system-ui,-apple-system,"Segoe UI",sans-serif;
       background:radial-gradient(1200px 600px at 20% -10%, #1b2338, #0a0d14 60%); color:#e7ecf6}
  form{width:min(92vw,360px); background:#141926; border:1px solid #232c40; border-radius:16px;
       padding:22px; box-shadow:0 30px 80px rgba(0,0,0,.5)}
  h1{margin:0 0 6px; font-size:18px}
  p{margin:0 0 14px; font-size:12.5px; color:#8b97b1; line-height:1.5}
  input{width:100%; box-sizing:border-box; padding:11px 12px; border-radius:10px;
        border:1px solid #2a3448; background:#0f1420; color:#e7ecf6; font-size:14px}
  input:focus{outline:2px solid rgba(109,140,255,.45); border-color:#3d4a68}
  button{margin-top:12px; width:100%; padding:11px; border-radius:10px; border:0; cursor:pointer;
         background:linear-gradient(180deg,#6d8cff,#4a63d8); color:#08101f; font-weight:650; font-size:13.5px}
  .err{margin-top:10px; color:#ffb3bb; font-size:12px}
  code{font-family:ui-monospace,Consolas,monospace; font-size:11.5px; color:#9df5d3}
</style>
</head>
<body>
<form method="post" action="/login">
  <h1>Code Typer</h1>
  <p>This typer is shared on your network. Enter the access token printed in the
     terminal of the host PC (or shown in its <em>Remote access</em> card) to control it
     from this device. Keystrokes still go to the host PC.</p>
  <input name="token" type="password" placeholder="access token" autofocus autocomplete="current-password">
  <button type="submit">Unlock</button>
  <div class="err">__ERROR__</div>
</form>
</body>
</html>
"""


HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Code Typer</title>
<style>
:root{
  --bg:#0a0d14; --bg-soft:#0f131d; --card:#141926; --card-2:#1a2131;
  --line:#242c3f; --line-soft:#1c2333; --text:#e8ebf4; --muted:#8d96ab;
  --accent:#6d8cff; --accent-2:#43d6a5; --danger:#ff6b7a; --warn:#ffb454;
  --radius:18px; --mono:ui-monospace,"Cascadia Code","JetBrains Mono",Consolas,monospace;
}
*{box-sizing:border-box}
html,body{min-height:100%}
body{
  margin:0; color:var(--text); font-family:"Segoe UI Variable Text","Segoe UI",system-ui,-apple-system,sans-serif;
  background:
    radial-gradient(1100px 600px at 8% -10%, rgba(109,140,255,.18), transparent 60%),
    radial-gradient(900px 500px at 100% 0%, rgba(67,214,165,.12), transparent 55%),
    var(--bg);
}
body::before{
  content:""; position:fixed; inset:0; pointer-events:none; opacity:.35;
  background-image:linear-gradient(rgba(255,255,255,.025) 1px, transparent 1px),
                   linear-gradient(90deg, rgba(255,255,255,.025) 1px, transparent 1px);
  background-size:44px 44px; mask-image:radial-gradient(ellipse at 50% 0%, #000 40%, transparent 85%);
}
.wrap{position:relative; max-width:1380px; margin:0 auto; padding:26px 26px 48px}
.topbar{display:flex; align-items:center; justify-content:space-between; gap:18px; margin-bottom:22px}
.brand{display:flex; align-items:center; gap:14px}
.logo{
  width:46px; height:46px; border-radius:14px; display:grid; place-items:center; font-size:22px;
  background:linear-gradient(140deg, rgba(109,140,255,.35), rgba(67,214,165,.22));
  border:1px solid rgba(109,140,255,.45); box-shadow:0 10px 30px rgba(109,140,255,.18);
}
.brand h1{margin:0; font-size:20px; letter-spacing:.2px}
.brand p{margin:2px 0 0; color:var(--muted); font-size:12.5px}
.pills{display:flex; gap:8px; flex-wrap:wrap}
.pill{
  display:inline-flex; align-items:center; gap:8px; padding:7px 12px; border-radius:999px;
  background:rgba(255,255,255,.03); border:1px solid var(--line); color:var(--muted); font-size:12.5px;
}
.dot{width:8px; height:8px; border-radius:50%; background:var(--muted); box-shadow:0 0 0 3px rgba(255,255,255,.04)}
.dot.ok{background:var(--accent-2); box-shadow:0 0 10px rgba(67,214,165,.7)}
.dot.bad{background:var(--danger); box-shadow:0 0 10px rgba(255,107,122,.6)}
.dot.warn{background:var(--warn); box-shadow:0 0 10px rgba(255,180,84,.6)}
main{display:grid; grid-template-columns:minmax(0,1.08fr) minmax(0,.92fr); gap:18px; align-items:start}
.col{display:flex; flex-direction:column; gap:18px; min-width:0}
.card{
  background:linear-gradient(180deg, rgba(255,255,255,.035), rgba(255,255,255,0) 120px), var(--card);
  border:1px solid var(--line); border-radius:var(--radius); padding:18px;
  box-shadow:0 18px 45px rgba(0,0,0,.28);
}
.card-head{display:flex; align-items:center; justify-content:space-between; gap:12px; margin-bottom:14px}
.card-head h2{margin:0; font-size:14px; letter-spacing:.8px; text-transform:uppercase; color:#c9d1e6}
.muted{color:var(--muted); font-size:12.5px}
[hidden]{display:none !important}
.kv{display:flex; align-items:center; justify-content:space-between; gap:10px; padding:7px 0;
    border-bottom:1px solid var(--line-soft); font-size:12.5px}
.kv:last-of-type{border-bottom:0}
.kv>span:first-child{color:var(--muted); flex:0 0 auto}
.kv code{font-family:var(--mono); font-size:12px; color:#9df5d3; word-break:break-all; text-align:right}
code.cmd{display:block; margin-top:10px; padding:9px 11px; border-radius:9px; background:#0b101a;
         border:1px solid var(--line-soft); font-family:var(--mono); font-size:11.5px;
         color:#c6cfe4; word-break:break-all}
.dropzone{
  border:1.5px dashed #33405c; border-radius:14px; padding:26px 18px; text-align:center;
  background:rgba(109,140,255,.04); transition:border-color .18s, background .18s, transform .18s;
}
.dropzone.drag{border-color:var(--accent); background:rgba(109,140,255,.12); transform:translateY(-1px)}
.dz-icon{font-size:26px; margin-bottom:6px; color:var(--accent)}
.dropzone strong{font-size:14px}
.dropzone p{margin:4px 0}
.dz-actions{display:flex; gap:10px; justify-content:center; margin-top:14px; flex-wrap:wrap}
.or{display:flex; align-items:center; gap:10px; margin:15px 0 10px; color:var(--muted); font-size:10.5px; text-transform:uppercase; letter-spacing:1px}
.or::before,.or::after{content:""; flex:1; height:1px; background:var(--line-soft)}
.clone-row{display:grid; grid-template-columns:minmax(0,1fr) 140px auto; gap:8px}
.clone-row input{width:100%}
@media (max-width:560px){.clone-row{grid-template-columns:1fr}}
.btn{
  appearance:none; border:1px solid var(--line); background:var(--card-2); color:var(--text);
  padding:9px 14px; border-radius:10px; font-size:13px; cursor:pointer; font-family:inherit;
  transition:background .15s, border-color .15s, transform .05s, box-shadow .15s;
}
.btn:hover{background:#222a3d; border-color:#2f3a52}
.btn:active{transform:translateY(1px)}
.btn:disabled{opacity:.45; cursor:not-allowed}
.btn.primary{background:linear-gradient(180deg, #7c99ff, #5f7cf0); border-color:#7c99ff; color:#fff; box-shadow:0 10px 24px rgba(109,140,255,.3)}
.btn.accent{background:linear-gradient(180deg, #4fe0af, #35bd8f); border-color:#4fe0af; color:#04140e; font-weight:600; box-shadow:0 10px 24px rgba(67,214,165,.25)}
.btn.danger{color:#ffb3bb; border-color:#4a2630; background:rgba(255,107,122,.08)}
.btn.ghost{background:transparent}
.btn.mini{padding:6px 10px; border-radius:8px; font-size:12px}
.tools{display:flex; gap:8px; align-items:center; flex-wrap:wrap}
input[type=text],input[type=number],input.search{
  background:#0e1320; border:1px solid var(--line); color:var(--text); border-radius:9px;
  padding:8px 10px; font-size:13px; font-family:inherit; outline:none; transition:border-color .15s, box-shadow .15s;
}
input[type=text]:focus,input[type=number]:focus,input.search:focus{border-color:var(--accent); box-shadow:0 0 0 3px rgba(109,140,255,.18)}
input.search{width:170px}
.switch{display:inline-flex; align-items:center; gap:7px; font-size:12.5px; color:var(--muted); cursor:pointer; user-select:none}
.switch input{accent-color:var(--accent)}
.stats{display:flex; gap:8px; flex-wrap:wrap; margin-bottom:12px}
.chip{font-size:11.5px; color:var(--muted); border:1px solid var(--line-soft); background:#101522; padding:4px 9px; border-radius:999px}
.tree{max-height:430px; overflow:auto; border-top:1px solid var(--line-soft); padding-top:8px}
.row{display:flex; align-items:center; gap:8px; padding:7px 8px; border-radius:9px; cursor:pointer; border:1px solid transparent; font-size:13px}
.row:hover{background:rgba(255,255,255,.035)}
.row.selected{background:rgba(109,140,255,.14); border-color:rgba(109,140,255,.35)}
.row .icon{width:18px; text-align:center; opacity:.85}
.row .name{flex:1; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap}
.row .meta{font-size:11px; color:var(--muted); font-family:var(--mono)}
.row .star{color:var(--warn); font-size:11px}
.children{margin-left:14px; border-left:1px solid var(--line-soft); padding-left:6px}
.children[hidden]{display:none}
.chev{width:14px; color:var(--muted); transition:transform .15s; display:inline-block}
.row.collapsed .chev{transform:rotate(-90deg)}
.empty{padding:26px 10px; text-align:center; color:var(--muted); font-size:13px}
.status-pill{font-size:12px; padding:5px 11px; border-radius:999px; border:1px solid var(--line); color:var(--muted); text-transform:capitalize}
.status-pill.typing{color:#9df5d3; border-color:rgba(67,214,165,.45); background:rgba(67,214,165,.1)}
.status-pill.starting,.status-pill.paused{color:#ffd39a; border-color:rgba(255,180,84,.4); background:rgba(255,180,84,.09)}
.status-pill.done{color:#b8c8ff; border-color:rgba(109,140,255,.45); background:rgba(109,140,255,.12)}
.status-pill.error{color:#ffb3bb; border-color:rgba(255,107,122,.4); background:rgba(255,107,122,.1)}
.file-summary{display:flex; align-items:flex-start; justify-content:space-between; gap:12px; margin-bottom:12px}
.file-name{font-size:15px; font-weight:600; word-break:break-word}
.file-meta{color:var(--muted); font-size:12px; margin-top:3px}
.target-box{margin:0 0 12px; padding:10px 12px; border-radius:11px; border:1px solid rgba(67,214,165,.35); background:rgba(67,214,165,.08); font-size:12.5px}
.target-box code{font-family:var(--mono); color:#a8f3d9}
.controls{display:flex; gap:9px; flex-wrap:wrap; margin:6px 0 14px}
.progress{height:9px; border-radius:999px; background:#0d121d; border:1px solid var(--line-soft); overflow:hidden}
.progress > div{height:100%; width:0%; border-radius:999px; background:linear-gradient(90deg, #6d8cff, #43d6a5); transition:width .35s ease}
.progress-meta{display:flex; justify-content:space-between; color:var(--muted); font-size:12px; margin-top:7px}
.preview{margin-top:14px; border-top:1px solid var(--line-soft); padding-top:10px}
.preview summary{cursor:pointer; color:var(--muted); font-size:12.5px; user-select:none}
.preview pre{
  margin:10px 0 0; max-height:280px; overflow:auto; background:#0b0f18; border:1px solid var(--line-soft);
  border-radius:11px; padding:12px; font-family:var(--mono); font-size:12px; line-height:1.55; color:#cfd6e8;
  white-space:pre; tab-size:4;
}
.seg{display:inline-flex; background:#0e1320; border:1px solid var(--line); border-radius:10px; padding:3px}
.seg button{appearance:none; border:0; background:transparent; color:var(--muted); padding:6px 13px; border-radius:8px; font-size:12.5px; cursor:pointer; font-family:inherit}
.seg button.active{background:#232c41; color:var(--text); box-shadow:0 1px 0 rgba(255,255,255,.04) inset}
select{
  appearance:none; width:100%; background:#0e1320; border:1px solid var(--line); color:var(--text);
  border-radius:9px; padding:8px 10px; font-size:13px; font-family:inherit; outline:none; cursor:pointer;
  transition:border-color .15s, box-shadow .15s;
}
select:focus{border-color:var(--accent); box-shadow:0 0 0 3px rgba(109,140,255,.18)}
.presets{display:flex; gap:8px; flex-wrap:wrap; margin-bottom:14px}
.preset{
  border:1px solid var(--line); background:#101522; color:var(--muted); padding:7px 11px; border-radius:999px;
  font-size:12px; cursor:pointer; font-family:inherit; transition:.15s; text-align:left;
}
.preset:hover{border-color:var(--accent); color:var(--text)}
.preset.recommended{border-color:rgba(67,214,165,.45); color:#b7f6e2}
.preset small{display:block; font-size:10.5px; opacity:.75; margin-top:2px}
#settings-form{display:grid; grid-template-columns:1fr 1fr; gap:12px}
@media (max-width:700px){#settings-form{grid-template-columns:1fr}}
.field{display:block; border:1px solid var(--line-soft); background:#0f1420; border-radius:12px; padding:10px 12px}
.field-top{display:flex; justify-content:space-between; gap:8px; font-size:12.5px; color:#c6cfe4}
.field-top .rec{color:var(--muted); font-size:10.5px; font-family:var(--mono); white-space:nowrap}
.input-wrap{display:flex; align-items:center; gap:6px; margin-top:7px}
.input-wrap input{width:100%}
.input-wrap .unit{color:var(--muted); font-size:11.5px; min-width:38px; text-align:right; font-family:var(--mono)}
.help{margin:6px 0 0; font-size:11px; color:var(--muted); line-height:1.4}
.settings-actions{display:flex; justify-content:space-between; gap:10px; margin-top:14px; flex-wrap:wrap}
footer{margin-top:22px; color:#5f6980; font-size:11.5px; display:flex; justify-content:space-between; gap:12px; flex-wrap:wrap}
#toasts{position:fixed; right:20px; bottom:20px; display:flex; flex-direction:column; gap:9px; z-index:50; max-width:380px}
.toast{
  background:#161d2c; border:1px solid var(--line); border-left:3px solid var(--accent); border-radius:11px;
  padding:11px 14px; font-size:12.5px; box-shadow:0 16px 40px rgba(0,0,0,.45); animation:in .18s ease;
}
.toast.error{border-left-color:var(--danger)}
.toast.ok{border-left-color:var(--accent-2)}
@keyframes in{from{opacity:0; transform:translateY(6px)} to{opacity:1; transform:none}}
::-webkit-scrollbar{width:10px; height:10px}
::-webkit-scrollbar-thumb{background:#26304a; border-radius:999px; border:2px solid transparent; background-clip:content-box}
::-webkit-scrollbar-track{background:transparent}
@media (max-width:1080px){main{grid-template-columns:1fr}}
@media (max-width:560px){.wrap{padding:18px 14px 36px}.topbar{flex-direction:column; align-items:flex-start}}
.modal-backdrop{position:fixed; inset:0; background:rgba(4,7,12,.72); backdrop-filter:blur(4px); display:grid; place-items:center; z-index:80; padding:20px}
.modal-backdrop[hidden]{display:none}
.modal{width:min(430px,100%); background:linear-gradient(180deg, rgba(255,255,255,.04), transparent 120px), var(--card); border:1px solid var(--line); border-radius:16px; padding:20px; box-shadow:0 30px 80px rgba(0,0,0,.6)}
.modal h3{margin:0 0 4px; font-size:16px}
.modal p{margin:0 0 12px; color:var(--muted); font-size:12px}
.modal input{width:100%; margin-bottom:14px; font-family:var(--mono)}
.modal-actions{display:flex; justify-content:flex-end; gap:9px}
</style>
</head>
<body>
<div class="wrap">
  <header class="topbar">
    <div class="brand">
      <div class="logo">⌨</div>
      <div>
        <h1>Code Typer</h1>
        <p>Human-like typing through the Interception driver</p>
      </div>
    </div>
    <div class="pills">
      <span class="pill"><span class="dot" id="dot-driver"></span><span id="txt-driver">Driver: checking…</span></span>
      <span class="pill"><span class="dot" id="dot-vscode"></span><span id="txt-vscode">VS Code: checking…</span></span>
      <span class="pill" id="pill-remote" hidden><span class="dot ok"></span><span id="txt-remote">Remote: LAN</span></span>
    </div>
  </header>

  <main>
    <section class="col">
      <div class="card" id="remote-card">
        <div class="card-head">
          <h2>Remote access</h2>
          <span class="status-pill idle" id="remote-state">checking</span>
        </div>
        <div class="kv"><span>This PC</span><code id="remote-address">—</code></div>
        <div class="kv"><span>Link for other devices</span><code id="remote-url">—</code>
          <button class="btn mini" id="btn-copy-url" disabled>Copy</button></div>
        <div class="kv" id="remote-token-row"><span>Access token</span><code id="remote-token">—</code>
          <button class="btn mini" id="btn-copy-token">Copy</button></div>
        <div class="kv" id="remote-fw-row"><span>Firewall</span><span class="muted" id="remote-fw">—</span></div>
        <p class="muted" id="remote-note" style="margin:10px 0 0"></p>
        <code class="cmd" id="remote-cmd" hidden></code>
        <button class="btn mini" id="btn-copy-cmd" hidden style="margin-top:8px">Copy command</button>
      </div>

      <div class="card">
        <div class="card-head"><h2>Source</h2><span class="muted" id="ws-name"></span></div>
        <div class="dropzone" id="dropzone">
          <div class="dz-icon">⇪</div>
          <p><strong>Drop files or a whole folder</strong></p>
          <p class="muted">Source files are detected automatically — .py, .cpp and 40+ other languages.</p>
          <div class="dz-actions">
            <button class="btn" id="btn-files">Choose files</button>
            <button class="btn" id="btn-folder">Choose folder</button>
          </div>
          <input type="file" id="input-files" multiple hidden>
          <input type="file" id="input-folder" webkitdirectory directory multiple hidden>
        </div>
        <div class="or"><span>or clone from GitHub</span></div>
        <div class="clone-row">
          <input id="repo-url" type="text" placeholder="https://github.com/owner/repo" spellcheck="false">
          <input id="repo-branch" type="text" placeholder="branch (optional)" spellcheck="false">
          <button class="btn primary" id="btn-clone">Clone</button>
        </div>
        <p class="muted" id="clone-status" style="margin:8px 0 0"></p>
        <p class="muted" id="upload-status" style="margin:8px 0 0"></p>
      </div>

      <div class="card">
        <div class="card-head">
          <h2>Files</h2>
          <div class="tools">
            <input class="search" id="search" type="text" placeholder="Filter files…">
            <label class="switch"><input type="checkbox" id="only-recommended" checked> Recommended</label>
            <button class="btn mini" id="btn-new-file">+ File</button>
            <button class="btn mini" id="btn-new-folder">+ Folder</button>
          </div>
        </div>
        <div class="stats" id="stats"></div>
        <div class="tree" id="tree"></div>
      </div>
    </section>

    <section class="col">
      <div class="card">
        <div class="card-head"><h2>Session</h2><span class="status-pill idle" id="status-pill">idle</span></div>
        <div id="empty-run" class="empty">Upload a file or folder, then pick a file to retype.</div>
        <div id="run-body" hidden>
          <div class="file-summary">
            <div>
              <div class="file-name" id="sel-name">—</div>
              <div class="file-meta" id="sel-meta"></div>
            </div>
            <button class="btn primary" id="btn-open">Open in VS Code</button>
          </div>
          <div class="target-box" id="target-box" hidden>Typing into the new copy: <code id="target-name"></code></div>
          <div class="controls">
            <button class="btn accent" id="btn-start">Start typing</button>
            <button class="btn ghost" id="btn-pause" disabled>Pause</button>
            <button class="btn danger" id="btn-stop" disabled>Stop</button>
          </div>
          <div class="progress"><div id="bar"></div></div>
          <div class="progress-meta"><span id="counts">0 / 0 blocks</span><span id="mistakes">0 typos</span><span id="corrections">0 fixes</span><span id="elapsed">0:00</span></div>
          <p class="muted" id="run-message" style="margin:10px 0 0"></p>
          <details class="preview"><summary>Preview source</summary><pre id="preview"></pre></details>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <h2>Settings</h2>
          <div class="seg">
            <button data-tab="basic" class="active">Basic</button>
            <button data-tab="advanced">Advanced</button>
            <button data-tab="drunken">Drunken</button>
          </div>
        </div>
        <div class="presets" id="presets"></div>
        <div id="settings-form"></div>
        <div class="settings-actions">
          <button class="btn" id="btn-recommended">Restore recommended</button>
          <button class="btn accent" id="btn-save-settings">Save settings</button>
        </div>
      </div>
    </section>
  </main>

  <footer>
    <span id="foot-mode">Local only · 127.0.0.1 · keys are injected with the Interception driver</span>
    <span id="config-path"></span>
  </footer>
</div>
<div id="toasts"></div>
<div class="modal-backdrop" id="modal" hidden>
  <div class="modal">
    <h3 id="modal-title">New file</h3>
    <p id="modal-hint"></p>
    <input id="modal-input" type="text" spellcheck="false">
    <div class="modal-actions">
      <button class="btn" id="modal-cancel">Cancel</button>
      <button class="btn accent" id="modal-ok">Create</button>
    </div>
  </div>
</div>

<script>
const S = {
  schema: [], settings: {}, presets: [], workspace: null, vscode: {installed:false},
  status: {}, selected: null, preview: null, target: null, tab: "basic",
  onlyRecommended: true, search: "", selectedEmpty: false, remote: null,
};

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));

function toast(message, kind = "") {
  const node = document.createElement("div");
  node.className = "toast " + kind;
  node.textContent = message;
  $("toasts").appendChild(node);
  setTimeout(() => { node.style.opacity = "0"; setTimeout(() => node.remove(), 250); }, 4200);
}

async function api(url, body, method) {
  const options = { method: method || (body === undefined ? "GET" : "POST") };
  if (body !== undefined) {
    options.headers = { "Content-Type": "application/json" };
    options.body = JSON.stringify(body);
  }
  const response = await fetch(url, options);
  let data;
  try { data = await response.json(); } catch { data = { ok: false, error: "Invalid server response" }; }
  if (!response.ok || data.ok === false) throw new Error(data.error || data.message || ("HTTP " + response.status));
  return data;
}

function fmtSize(bytes) {
  if (bytes < 1024) return bytes + " B";
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " KB";
  return (bytes / 1048576).toFixed(1) + " MB";
}
function fmtClock(seconds) {
  seconds = Math.max(0, Math.floor(seconds));
  return Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
}

function targetStorageKey() {
  return "pytyper:v2:target:" + (S.workspace ? S.workspace.root : "") + ":" + (S.selected || "");
}
function loadStoredTarget() {
  try { return localStorage.getItem(targetStorageKey()) || null; } catch { return null; }
}
function setTarget(value) {
  S.target = value || null;
  try {
    if (S.target) localStorage.setItem(targetStorageKey(), S.target);
    else localStorage.removeItem(targetStorageKey());
  } catch { /* storage can be disabled */ }
  updateTargetBox();
}
function windowModeLabel() {
  const mode = S.settings.VSCODE_WINDOW_MODE || "zen";
  if (mode === "zen") return "Zen mode";
  if (mode === "fullscreen") return "full screen";
  return "a normal window";
}

/* ---------- upload ---------- */
async function uploadFiles(entries) {
  if (!entries.length) return;
  const form = new FormData();
  const tops = new Set();
  for (const entry of entries) {
    const path = entry.path || entry.file.name;
    form.append("files", entry.file, path);
    tops.add(path.split("/")[0]);
  }
  if (tops.size === 1) {
    const top = [...tops][0];
    const isFolder = entries.some(entry => (entry.path || entry.file.name).includes("/"));
    form.append("name", isFolder ? top : top.replace(/\.[^.]+$/, ""));
  }
  $("upload-status").textContent = "Uploading " + entries.length + " file(s)…";
  try {
    const response = await fetch("/api/upload", { method: "POST", body: form });
    const data = await response.json();
    if (!response.ok || !data.ok) throw new Error(data.error || "Upload failed");
    applyWorkspace(data.workspace);
    const skipped = data.workspace.skipped.length;
    $("upload-status").textContent = data.workspace.stats.files + " file(s) ready" + (skipped ? " · " + skipped + " skipped" : "");
    toast("Uploaded " + data.workspace.stats.files + " file(s)" + (skipped ? ", " + skipped + " skipped" : ""), "ok");
  } catch (error) {
    $("upload-status").textContent = "";
    toast(error.message, "error");
  }
}

function applyWorkspace(ws) {
  S.workspace = ws;
  S.selected = null;
  S.preview = null;
  S.selectedEmpty = false;
  setTarget(null);
  $("ws-name").textContent = ws.name;
  $("empty-run").hidden = false;
  $("run-body").hidden = true;
  $("sel-name").textContent = "—";
  $("sel-meta").textContent = "";
  updateButtons();
  if (ws.stats && ws.stats.recommended_files === 0) {
    S.onlyRecommended = false;
    $("only-recommended").checked = false;
  }
  renderStats();
  renderTree();
  const first = firstRecommended(ws.tree);
  if (first) selectFile(first);
}

async function cloneFromGitHub() {
  const url = $("repo-url").value.trim();
  const branch = $("repo-branch").value.trim();
  if (!url) return toast("Enter a GitHub repository URL", "error");
  const button = $("btn-clone");
  button.disabled = true;
  $("clone-status").textContent = "Cloning " + url + "…";
  try {
    const data = await api("/api/clone", { url, branch });
    applyWorkspace(data.workspace);
    $("upload-status").textContent = "";
    $("clone-status").textContent = data.workspace.stats.files + " files cloned via " + data.method;
    toast("Cloned " + data.workspace.name + " (" + data.method + ")", "ok");
  } catch (error) {
    $("clone-status").textContent = "";
    toast(error.message, "error");
  } finally {
    button.disabled = false;
  }
}

function entriesFromFileList(list) {
  return [...list].map(file => ({ file, path: file.webkitRelativePath || file.name }));
}

async function readEntry(entry, path, out) {
  if (!entry) return;
  if (entry.isFile) {
    const file = await new Promise((resolve, reject) => entry.file(resolve, reject));
    out.push({ file, path: path + entry.name });
  } else if (entry.isDirectory) {
    const reader = entry.createReader();
    let batch;
    do {
      batch = await new Promise((resolve, reject) => reader.readEntries(resolve, reject));
      for (const child of batch) await readEntry(child, path + entry.name + "/", out);
    } while (batch.length);
  }
}

async function handleDrop(event) {
  event.preventDefault();
  $("dropzone").classList.remove("drag");
  const items = [...(event.dataTransfer.items || [])];
  const roots = items.map(item => item.webkitGetAsEntry && item.webkitGetAsEntry()).filter(Boolean);
  if (!roots.length) return uploadFiles(entriesFromFileList(event.dataTransfer.files));
  const out = [];
  for (const root of roots) await readEntry(root, "", out);
  uploadFiles(out);
}

/* ---------- tree ---------- */
function countFiles(node) {
  if (node.type === "file") return 1;
  return (node.children || []).reduce((sum, child) => sum + countFiles(child), 0);
}

function collectRecommended(node, out) {
  if (node.type === "file") {
    if (node.recommended) out.push(node);
    return out;
  }
  for (const child of node.children || []) collectRecommended(child, out);
  return out;
}

const PRIORITY_EXTS = ["py", "cpp", "c", "h", "hpp", "cc", "cxx", "cs", "java",
  "js", "jsx", "ts", "tsx", "go", "rs", "rb", "php", "swift", "kt", "sql", "sh"];

function firstRecommended(node) {
  const files = collectRecommended(node, []);
  const rank = (path) => {
    const ext = (path.split(".").pop() || "").toLowerCase();
    const index = PRIORITY_EXTS.indexOf(ext);
    return index === -1 ? PRIORITY_EXTS.length : index;
  };
  files.sort((a, b) => rank(a.path) - rank(b.path) ||
    ((a.size === 0) - (b.size === 0)) ||
    a.path.localeCompare(b.path));
  return files.length ? files[0].path : null;
}

function filterTree(node) {
  if (node.type === "file") {
    if (S.onlyRecommended && !node.recommended) return null;
    if (S.search && !node.path.toLowerCase().includes(S.search)) return null;
    return node;
  }
  const children = (node.children || []).map(filterTree).filter(Boolean);
  if ((S.search || S.onlyRecommended) && !children.length) return null;
  return Object.assign({}, node, { children });
}

function countFiles(node) {
  if (node.type === "file") return 1;
  return (node.children || []).reduce((sum, child) => sum + countFiles(child), 0);
}

function filesLabel(node) {
  const count = countFiles(node);
  return count + (count === 1 ? " file" : " files");
}

function nodeElement(node, depth) {
  if (node.type === "dir") {
    const wrap = document.createElement("div");
    const row = document.createElement("div");
    row.className = "row";
    row.innerHTML = '<span class="chev">▾</span><span class="icon">📁</span>' +
      '<span class="name"></span><span class="meta">' + filesLabel(node) + "</span>";
    row.querySelector(".name").textContent = node.name;
    const kids = document.createElement("div");
    kids.className = "children";
    if (depth > 1) { kids.hidden = true; row.classList.add("collapsed"); }
    for (const child of node.children) kids.appendChild(nodeElement(child, depth + 1));
    row.addEventListener("click", () => {
      kids.hidden = !kids.hidden;
      row.classList.toggle("collapsed", kids.hidden);
    });
    wrap.append(row, kids);
    return wrap;
  }
  const row = document.createElement("div");
  row.className = "row" + (S.selected === node.path ? " selected" : "");
  row.innerHTML = '<span class="icon">' + (node.recommended ? "⭐" : "📄") + '</span>' +
    '<span class="name"></span><span class="meta">' + esc(node.language) + " · " + fmtSize(node.size) + "</span>";
  row.querySelector(".name").textContent = node.name;
  row.title = node.path;
  row.addEventListener("click", () => selectFile(node.path));
  return row;
}

function renderTree() {
  const treeEl = $("tree");
  treeEl.innerHTML = "";
  if (!S.workspace) {
    treeEl.innerHTML = '<div class="empty">No files yet — upload a file or folder above.</div>';
    return;
  }
  const filtered = filterTree(S.workspace.tree);
  if (!filtered || !filtered.children.length) {
    treeEl.innerHTML = '<div class="empty">No matching files. Try turning off “Recommended”.</div>';
    return;
  }
  for (const child of filtered.children) treeEl.appendChild(nodeElement(child, 1));
}

function renderStats() {
  if (!S.workspace) { $("stats").innerHTML = ""; return; }
  const stats = S.workspace.stats;
  const plural = (count, word) => count + " " + word + (count === 1 ? "" : "s");
  $("stats").innerHTML = [
    plural(stats.files, "file"),
    plural(stats.recommended_files, "recommended file"),
    plural(stats.code_files, "code file"),
    fmtSize(stats.bytes),
  ].map(text => '<span class="chip">' + text + "</span>").join("");
}

/* ---------- selection ---------- */
async function selectFile(path) {
  const changed = S.selected !== path;
  S.selected = path;
  if (changed) setTarget(loadStoredTarget());
  renderTree();
  try {
    const data = await api("/api/file?path=" + encodeURIComponent(path));
    S.preview = data.file;
    S.selectedEmpty = data.file.size === 0;
    $("empty-run").hidden = true;
    $("run-body").hidden = false;
    $("sel-name").textContent = data.file.name;
    $("sel-meta").textContent = data.file.language + " · " + data.file.lines + " lines · " +
      fmtSize(data.file.size) + (S.selectedEmpty ? " · empty file" : "");
    $("preview").textContent = data.file.content.length > 60000
      ? data.file.content.slice(0, 60000) + "\n… preview truncated …"
      : data.file.content;
    updateButtons();
  } catch (error) {
    toast(error.message, "error");
  }
}

function updateTargetBox() {
  $("target-box").hidden = !S.target;
  $("target-name").textContent = S.target || "";
}

/* ---------- actions ---------- */
async function openInVSCode(create) {
  if (!S.selected) return;
  $("btn-open").disabled = true;
  try {
    const data = await api("/api/vscode/open", { path: S.selected, create });
    if (data.file_rel) setTarget(data.file_rel);
    toast(data.opened_with === "vscode"
      ? "VS Code opened with a fresh copy in " + windowModeLabel()
      : "VS Code not found — created the file and opened Explorer", "ok");
    await refreshWorkspace();
  } catch (error) {
    toast(error.message, "error");
  } finally {
    $("btn-open").disabled = false;
  }
}

async function startTyping() {
  if (!S.selected) return;
  if (S.selectedEmpty) return toast("The selected file is empty — pick another file.", "error");
  $("btn-start").disabled = true;
  try {
    if (!S.target) {
      $("run-message").textContent = "Creating the retype copy in VS Code…";
      const info = await api("/api/vscode/open", { path: S.selected, create: true });
      if (info.file_rel) setTarget(info.file_rel);
    }
    const data = await api("/api/start", {
      path: S.selected,
      target: S.target,
      focus_vscode: true,
      prepare_target: true,
    });
    if (data.target_rel) setTarget(data.target_rel);
    S.status = Object.assign({}, S.status, {
      running: true, phase: "starting", percent: 0,
      message: "Preparing the VS Code window…",
    });
    updateStatus(S.status);
    toast("Started — VS Code will be focused and set to " + windowModeLabel(), "ok");
    refreshStatus();
  } catch (error) {
    toast(error.message, "error");
  } finally {
    updateButtons();
  }
}

async function control(action) {
  try {
    await api("/api/" + action, {});
    refreshStatus();
  } catch (error) {
    toast(error.message, "error");
  }
}

function askName(title, hint, example) {
  return new Promise(resolve => {
    $("modal-title").textContent = title;
    $("modal-hint").textContent = hint;
    const input = $("modal-input");
    input.value = example;
    $("modal").hidden = false;
    input.focus();
    input.select();

    const done = (value) => {
      $("modal").hidden = true;
      $("modal-ok").onclick = null;
      $("modal-cancel").onclick = null;
      input.onkeydown = null;
      $("modal").onclick = null;
      resolve(value);
    };
    $("modal-ok").onclick = () => done(input.value.trim() || null);
    $("modal-cancel").onclick = () => done(null);
    input.onkeydown = (event) => {
      if (event.key === "Enter") { event.preventDefault(); done(input.value.trim() || null); }
      if (event.key === "Escape") { event.preventDefault(); done(null); }
    };
    $("modal").onclick = (event) => { if (event.target === $("modal")) done(null); };
  });
}

async function createEntry(kind) {
  if (!S.workspace) return toast("Upload a workspace first", "error");
  const example = kind === "folder" ? "new_folder" : "new_file.py";
  const name = await askName(
    "New " + kind,
    "Path relative to " + S.workspace.name + " — folders are created automatically.",
    example);
  if (!name) return;
  try {
    const data = await api("/api/workspace/create", { path: name, kind });
    await refreshWorkspace();
    if (kind === "file") selectFile(data.path);
    toast("Created " + data.path, "ok");
  } catch (error) {
    toast(error.message, "error");
  }
}

/* ---------- settings ---------- */
function unitValue(entry) {
  const scale = entry.scale || 1;
  const raw = S.settings[entry.key];
  return Math.round((Number(raw) / scale) * 1000) / 1000;
}
function displayValue(entry, value) {
  const scale = entry.scale || 1;
  return Math.round((Number(value) / scale) * 1000) / 1000;
}

function renderPresets() {
  $("presets").innerHTML = "";
  for (const preset of S.presets) {
    const button = document.createElement("button");
    button.className = "preset" + (preset.recommended ? " recommended" : "");
    button.innerHTML = esc(preset.label) + "<small>" + esc(preset.hint) + "</small>";
    button.addEventListener("click", () => applyPreset(preset.name));
    $("presets").appendChild(button);
  }
}

function renderSettings() {
  const form = $("settings-form");
  form.innerHTML = "";
  for (const entry of S.schema.filter(item => item.group === S.tab)) {
    const field = document.createElement(entry.kind === "bool" ? "div" : "label");
    field.className = "field";
    if (entry.kind === "select") {
      const options = entry.options || [];
      const recommended = options.find(option => String(option.value) === String(entry.recommended));
      field.innerHTML =
        '<div class="field-top"><span>' + esc(entry.label) + '</span>' +
        '<span class="rec">rec ' + esc(recommended ? recommended.label : "") + "</span></div>" +
        '<div class="input-wrap"><select>' +
        options.map(option => '<option value="' + esc(option.value) + '">' +
          esc(option.label) + "</option>").join("") +
        "</select></div>" +
        '<p class="help">' + esc(entry.help) + "</p>";
      const select = field.querySelector("select");
      select.value = String(S.settings[entry.key] || entry.recommended);
      select.addEventListener("change", () => { S.settings[entry.key] = select.value; });
    } else if (entry.kind === "bool") {
      const on = S.settings[entry.key] !== false && S.settings[entry.key] !== "false";
      field.innerHTML =
        '<div class="field-top"><span>' + esc(entry.label) + '</span>' +
        '<span class="rec">rec ' + (entry.recommended ? "on" : "off") + "</span></div>" +
        '<label class="switch"><input type="checkbox"' + (on ? " checked" : "") +
        '><span>' + (on ? "enabled" : "disabled") + "</span></label>" +
        '<p class="help">' + esc(entry.help) + "</p>";
      const box = field.querySelector("input");
      const label = field.querySelector(".switch span");
      box.addEventListener("change", () => {
        S.settings[entry.key] = box.checked;
        label.textContent = box.checked ? "enabled" : "disabled";
      });
    } else {
      const rec = displayValue(entry, entry.recommended);
      field.innerHTML =
        '<div class="field-top"><span>' + esc(entry.label) + '</span>' +
        '<span class="rec">rec ' + rec + " " + esc(entry.unit) + "</span></div>" +
        '<div class="input-wrap"><input type="number" min="' + displayValue(entry, entry.min) +
        '" max="' + displayValue(entry, entry.max) + '" step="' + (entry.step / (entry.scale || 1)) +
        '"><span class="unit">' + esc(entry.unit) + "</span></div>" +
        '<p class="help">' + esc(entry.help) + "</p>";
      const input = field.querySelector("input");
      input.value = unitValue(entry);
      input.addEventListener("input", () => {
        S.settings[entry.key] = Math.round(Number(input.value) * (entry.scale || 1));
      });
    }
    form.appendChild(field);
  }
}

async function saveSettings() {
  try {
    const data = await api("/api/settings", S.settings);
    S.settings = data.settings;
    renderSettings();
    if (data.warnings.length) data.warnings.forEach(warning => toast(warning, "error"));
    toast("Settings saved", "ok");
  } catch (error) {
    toast(error.message, "error");
  }
}

async function applyPreset(name) {
  try {
    const data = await api("/api/settings/preset", { name });
    S.settings = data.settings;
    renderSettings();
    toast("Preset applied: " + name, "ok");
  } catch (error) {
    toast(error.message, "error");
  }
}

/* ---------- status ---------- */
function updateStatus(status) {
  S.status = status;
  const pill = $("status-pill");
  pill.textContent = status.phase || (status.running ? "running" : "idle");
  pill.className = "status-pill " + (status.phase || "idle");
  $("bar").style.width = (status.percent || 0) + "%";
  $("counts").textContent = (status.current || 0) + " / " + (status.total || 0) + " blocks";
  const typos = status.mistakes || 0;
  $("mistakes").textContent = typos + (typos === 1 ? " typo" : " typos");
  $("mistakes").title = status.last_mistake || "Words finished wrongly and then corrected";
  const fixes = status.corrections || 0;
  $("corrections").textContent = fixes + (fixes === 1 ? " fix" : " fixes");
  $("corrections").title = status.last_correction || "Lines retyped after auto-complete interference";
  $("run-message").textContent = status.message || "";
  if (status.phase === "paused") {
    $("btn-pause").textContent = "Resume";
  } else {
    $("btn-pause").textContent = "Pause";
  }
  updateButtons();
}

function updateButtons() {
  const running = !!S.status.running;
  const paused = !!S.status.paused;
  $("btn-start").disabled = running || !S.selected || S.selectedEmpty;
  $("btn-pause").disabled = !running;
  $("btn-stop").disabled = !running;
  $("btn-open").disabled = !S.selected;
  $("btn-pause").textContent = paused ? "Resume" : "Pause";
}

async function refreshStatus() {
  try {
    const status = await api("/api/status");
    const finished = status.phase === "done" || status.phase === "stopped";
    const wasFinished = S.status.phase === "done" || S.status.phase === "stopped";
    updateStatus(status);
    if (finished && !wasFinished) refreshWorkspace();
  } catch { /* server restarting */ }
}

function tickElapsed() {
  if (!S.status.started_at) { $("elapsed").textContent = "0:00"; return; }
  const end = S.status.finished_at || Date.now() / 1000;
  $("elapsed").textContent = fmtClock(end - S.status.started_at);
}

async function refreshWorkspace() {
  try {
    const data = await api("/api/state");
    S.workspace = data.workspace;
    S.vscode = data.vscode;
    S.remote = data.remote;
    if (S.workspace) $("ws-name").textContent = S.workspace.name;
    renderTree();
    renderStats();
    updatePills(data.driver);
    renderRemote(data.remote);
  } catch { /* ignore */ }
}

/* ---------- init ---------- */
async function copyText(text) {
  if (!text) return false;
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch { /* fall back below */ }
  try {
    const area = document.createElement("textarea");
    area.value = text;
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    const ok = document.execCommand("copy");
    area.remove();
    return ok;
  } catch {
    return false;
  }
}

function copyWithToast(text, label) {
  copyText(text).then(ok => toast(ok ? label + " copied" : "Copy failed — select it manually", ok ? "ok" : "error"));
}

function renderRemote(remote) {
  remote = remote || {};
  const enabled = !!remote.enabled;
  const pill = $("pill-remote");

  pill.hidden = !enabled;
  if (enabled) {
    $("txt-remote").textContent = "Remote on · " + (remote.address || "");
    pill.title = (remote.urls || []).join("\n");
  }

  const state = $("remote-state");
  state.textContent = enabled ? "remote on" : "local only";
  state.className = "status-pill " + (enabled ? "typing" : "idle");

  $("remote-address").textContent = remote.address || "no network address found";
  const url = enabled ? ((remote.urls || [])[0] || "") : "";
  $("remote-url").textContent = url || "not reachable from other devices";
  $("btn-copy-url").disabled = !url;
  $("remote-token-row").hidden = !enabled;
  $("remote-token").textContent = remote.token || "—";

  const rule = remote.firewall || {};
  let firewallText = "—";
  if (!enabled) firewallText = "not needed while local only";
  else if (rule.summary) firewallText = rule.summary;
  $("remote-fw").textContent = firewallText;
  $("remote-fw-row").hidden = !enabled;

  $("remote-note").textContent = enabled
    ? "Open the link on a phone or tablet on the same network, then accept the token. Keystrokes are still injected on this PC only."
    : "Other devices cannot reach this typer yet. Start it with the command below (or add --remote to run_web.py), then reopen this page.";

  const needsRule = enabled && rule.command && !rule.present && !rule.existing;
  const command = needsRule ? rule.command : (enabled ? "" : (remote.start_command || ""));
  $("remote-cmd").hidden = !command;
  $("btn-copy-cmd").hidden = !command;
  $("remote-cmd").textContent = command;

  $("foot-mode").textContent = enabled
    ? "Remote control on " + (remote.hostname || "this PC") + " (" + (remote.address || "") + ") · keystrokes are injected here only"
    : "Local only · 127.0.0.1 · keys are injected with the Interception driver";
}

function updatePills(driver) {
  const vs = S.vscode || {};
  $("dot-vscode").className = "dot " + (vs.installed ? "ok" : "bad");
  $("txt-vscode").textContent = vs.installed ? "VS Code detected" : "VS Code not found";
  const available = driver ? driver.available : null;
  $("dot-driver").className = "dot " + (available ? "ok" : (available === false ? "bad" : "warn"));
  $("txt-driver").textContent = available === false
    ? "Driver not available"
    : (available ? "Driver ready" : "Driver: checking…");
}

async function init() {
  try {
    const data = await api("/api/state");
    S.schema = data.schema;
    S.settings = data.settings;
    S.presets = data.presets;
    S.workspace = data.workspace;
    S.vscode = data.vscode;
    S.remote = data.remote;
    $("config-path").textContent = data.config_path ? "Settings: " + data.config_path : "";
    updatePills(data.driver);
    renderRemote(data.remote);
    renderPresets();
    renderSettings();
    if (S.workspace) {
      applyWorkspace(S.workspace);
    } else {
      renderStats();
      renderTree();
    }
    updateStatus(data.status);
    pollRemoteDiagnosis();
  } catch (error) {
    setTimeout(init, 1500);
  }
}

function pollRemoteDiagnosis() {
  let tries = 0;
  const tick = async () => {
    const rule = (S.remote && S.remote.firewall) || {};
    if (!rule.summary || rule.summary !== "checking..." || ++tries > 8) return;
    try {
      const data = await api("/api/state");
      S.remote = data.remote;
      renderRemote(data.remote);
    } catch { /* server busy */ }
    setTimeout(tick, 1200);
  };
  setTimeout(tick, 1200);
}

$("btn-files").addEventListener("click", () => $("input-files").click());
$("btn-folder").addEventListener("click", () => $("input-folder").click());
$("btn-clone").addEventListener("click", cloneFromGitHub);
$("repo-url").addEventListener("keydown", event => {
  if (event.key === "Enter") { event.preventDefault(); cloneFromGitHub(); }
});
$("input-files").addEventListener("change", event => uploadFiles(entriesFromFileList(event.target.files)));
$("input-folder").addEventListener("change", event => uploadFiles(entriesFromFileList(event.target.files)));

const dropzone = $("dropzone");
dropzone.addEventListener("dragover", event => { event.preventDefault(); dropzone.classList.add("drag"); });
dropzone.addEventListener("dragleave", () => dropzone.classList.remove("drag"));
dropzone.addEventListener("drop", handleDrop);

$("search").addEventListener("input", event => { S.search = event.target.value.trim().toLowerCase(); renderTree(); });
$("only-recommended").addEventListener("change", event => {
  S.onlyRecommended = event.target.checked;
  renderTree();
  if (!S.selected) {
    const first = S.workspace && firstRecommended(S.workspace.tree);
    if (first) selectFile(first);
  }
});

$("btn-open").addEventListener("click", () => openInVSCode(true));
$("btn-start").addEventListener("click", startTyping);
$("btn-pause").addEventListener("click", () => control(S.status.paused ? "resume" : "pause"));
$("btn-stop").addEventListener("click", () => control("stop"));
$("btn-new-file").addEventListener("click", () => createEntry("file"));
$("btn-new-folder").addEventListener("click", () => createEntry("folder"));
$("btn-save-settings").addEventListener("click", saveSettings);
$("btn-recommended").addEventListener("click", () => applyPreset("natural"));

$("btn-copy-url").addEventListener("click", () => copyWithToast($("remote-url").textContent, "Link"));
$("btn-copy-token").addEventListener("click", () => copyWithToast($("remote-token").textContent, "Token"));
$("btn-copy-cmd").addEventListener("click", () => copyWithToast($("remote-cmd").textContent, "Command"));

document.querySelectorAll(".seg button").forEach(button => {
  button.addEventListener("click", () => {
    document.querySelectorAll(".seg button").forEach(other => other.classList.remove("active"));
    button.classList.add("active");
    S.tab = button.dataset.tab;
    renderSettings();
  });
});

document.addEventListener("keydown", event => {
  if ((event.ctrlKey || event.metaKey) && event.key === "Enter") { event.preventDefault(); startTyping(); }
});

init();
setInterval(refreshStatus, 900);
setInterval(tickElapsed, 500);
</script>
</body>
</html>
"""


def _workspace():
    return workspace.get_current()


_driver_cache = {"at": 0.0, "data": None}


def _rel(path, ws):
    try:
        return Path(path).resolve().relative_to(ws.root.resolve()).as_posix()
    except (ValueError, OSError):
        return ""


def _driver_info():
    now = time.time()
    if _driver_cache["data"] is not None and now - _driver_cache["at"] < 5:
        return _driver_cache["data"]
    try:
        from . import devices
        keyboards, mice = devices.list_devices()
        data = {"available": bool(keyboards), "keyboards": keyboards, "mice": mice}
    except Exception as exc:
        data = {"available": False, "error": str(exc)}
    _driver_cache["at"] = now
    _driver_cache["data"] = data
    return data


def _lan_ips():
    """IPv4 addresses a phone or tablet on the same network can use, best first."""
    found = []

    def add(address):
        if not address or address.startswith(("127.", "169.254.", "0.")):
            return
        if address not in found:
            found.append(address)

    # The interface that carries the default route is the one other devices see.
    for target in ("8.8.8.8", "1.1.1.1"):
        try:
            probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                probe.connect((target, 80))
                add(probe.getsockname()[0])
            finally:
                probe.close()
        except OSError:
            pass
        if found:
            break

    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            add(info[4][0])
    except OSError:
        pass
    return found


def _netsh(*args):
    try:
        result = subprocess.run(["netsh", "advfirewall", "firewall", *args],
                                capture_output=True, text=True, timeout=15,
                                creationflags=CREATE_NO_WINDOW)
        return result.returncode, ((result.stdout or "") + (result.stderr or "")).strip()
    except (OSError, subprocess.SubprocessError) as exc:  # pragma: no cover - env dependent
        return 1, str(exc)


def _powershell(command, timeout=12):
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True, text=True, timeout=timeout,
            creationflags=CREATE_NO_WINDOW)
        return (result.stdout or "").strip()
    except (OSError, subprocess.SubprocessError):  # pragma: no cover - env dependent
        return ""


def _existing_program_rule(executable):
    """Find an inbound allow rule that already covers this Python build."""
    code, output = _netsh("show", "rule", "name=all", "dir=in", "verbose")
    if code != 0 or not output:
        return None
    wanted = os.path.basename(executable).lower()
    best = None
    for block in _RULE_SPLIT.split(output):
        fields = {}
        for line in block.splitlines():
            key, sep, value = line.partition(":")
            if sep:
                fields[key.strip().lower()] = value.strip()
        program = fields.get("program", "")
        if not program or os.path.basename(program).lower() != wanted:
            continue
        if fields.get("enabled", "").lower() != "yes":
            continue
        if fields.get("direction", "").lower() != "in":
            continue
        if fields.get("action", "").lower() != "allow":
            continue
        protocol = fields.get("protocol", "").lower()
        if protocol not in ("tcp", "any"):
            continue
        rule = {
            "name": fields.get("description") or fields.get("rule name") or wanted,
            "profiles": fields.get("profiles", ""),
            "protocol": protocol,
        }
        if "public" in rule["profiles"].lower() or "any" in rule["profiles"].lower():
            return rule
        best = best or rule
    return best


def _network_profile():
    """Name and category (public/private/domain) of the active connection."""
    output = _powershell(
        "Get-NetConnectionProfile | Where-Object { $_.IPv4Connectivity -ne 'Disconnected' } "
        "| Select-Object -First 1 | ForEach-Object { $_.Name + '|' + $_.NetworkCategory }")
    for line in reversed(output.splitlines()):
        name, _, category = line.partition("|")
        if category.strip():
            return name.strip(), category.strip().lower()
    return "", ""


_RULE_SPLIT = re.compile(r"(?m)^-{5,}\s*$")


def _firewall_summary(status):
    if status.get("added"):
        return "inbound rule added"
    if status.get("existing"):
        return f"allowed by the existing '{status['existing']}' rule"
    if status.get("category") == "public":
        network = status.get("network") or "this network"
        return f"blocked: '{network}' is set to Public - switch it to Private or add the rule"
    if status.get("error"):
        return "not allowed yet - add the rule below (needs Administrator)"
    return "unknown"


def ensure_firewall_rule(port, executable=None):
    """Check inbound TCP on `port`; try to add a rule; explain what is missing."""
    executable = executable or sys.executable
    name = f"{FIREWALL_RULE} {port}"
    command = (f'netsh advfirewall firewall add rule name="{name}" dir=in '
               f'action=allow protocol=TCP localport={port} profile=any')
    status = {"name": name, "port": port, "present": False, "added": False,
              "existing": "", "error": "", "network": "", "category": "",
              "command": command, "summary": ""}

    code, _output = _netsh("show", "rule", f"name={name}")
    if code == 0:
        status["present"] = True
        status["summary"] = "inbound rule present"
        return status

    code, output = _netsh("add", "rule", f"name={name}", "dir=in", "action=allow",
                          "protocol=TCP", f"localport={port}", "profile=any", "enable=yes")
    if code == 0:
        status.update({"present": True, "added": True})
        status["summary"] = _firewall_summary(status)
        return status
    status["error"] = output.splitlines()[-1] if output else "netsh could not add the rule"

    rule = _existing_program_rule(executable)
    if rule:
        status["existing"] = rule["name"]
        status["profiles"] = rule["profiles"]
        if "public" in rule["profiles"].lower() or "any" in rule["profiles"].lower():
            status["present"] = True
    if not status["present"]:
        status["network"], status["category"] = _network_profile()
    status["summary"] = _firewall_summary(status)
    return status


def _diagnose_firewall(port, executable):
    """Slow firewall probing, kept off the startup path."""
    try:
        status = ensure_firewall_rule(port, executable)
    except Exception as exc:  # pragma: no cover - defensive
        status = {"name": f"{FIREWALL_RULE} {port}", "port": port, "present": False,
                  "added": False, "existing": "", "error": str(exc),
                  "network": "", "category": "",
                  "command": (f'netsh advfirewall firewall add rule name="{FIREWALL_RULE} '
                              f'{port}" dir=in action=allow protocol=TCP localport={port} profile=any'),
                  "summary": "not allowed yet - add the rule below (needs Administrator)"}
    REMOTE["firewall"] = status
    summary = status.get("summary") or ""
    if summary:
        print(f"Firewall: {summary}")
    if not status.get("present") and not status.get("existing"):
        print(f"  run once as Administrator: {status.get('command')}")


def _token_path():
    return Path.home() / ".pytyper_token"


def _saved_token():
    try:
        return _token_path().read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _save_token(token):
    try:
        _token_path().write_text(token + "\n", encoding="utf-8")
    except OSError:  # pragma: no cover - read-only home
        pass


def configure_remote(port, token=None, bind="0.0.0.0", firewall=True):
    """Remember how the UI can be reached; enable tokens when it is remote."""
    remote = bind not in ("127.0.0.1", "localhost", "::1", "")
    token = (token or os.environ.get("TYPER_TOKEN") or "").strip() if remote else ""
    if remote:
        # Reuse the token so a phone's bookmarked link keeps working after a
        # restart instead of needing the new one from the terminal.
        token = token or _saved_token()
        if not token:
            token = secrets.token_urlsafe(9)
            _save_token(token)
    ips = _lan_ips()
    REMOTE.update({
        "token": token,
        "port": port,
        "hostname": socket.gethostname(),
        "bind": bind,
        "ips": ips,
        "firewall": ({"name": f"{FIREWALL_RULE} {port}", "port": port, "present": False,
                      "added": False, "existing": "", "error": "", "network": "",
                      "category": "", "command": "", "summary": "checking..."}
                     if remote else {}),
    })
    if remote and firewall:
        worker = threading.Thread(target=_diagnose_firewall, args=(port, sys.executable),
                                  daemon=True, name="pytyper-firewall")
        worker.start()
    return remote_info()


def remote_info():
    remote = REMOTE["bind"] not in ("127.0.0.1", "localhost", "::1", "")
    token = REMOTE["token"]
    port = REMOTE["port"]
    address = f"{REMOTE['ips'][0]}:{port}" if REMOTE["ips"] and port else ""
    plain = [f"http://{ip}:{port}/" for ip in REMOTE["ips"]] if port else []
    urls = [f"{url}?token={token}" if token else url for url in plain]
    return {
        "enabled": bool(remote and token),
        "reachable": remote,
        "token": token,
        "hostname": REMOTE["hostname"],
        "ip": REMOTE["ips"][0] if REMOTE["ips"] else "",
        "port": port,
        "address": address,
        "urls": urls,
        "plain_urls": plain,
        "ips": list(REMOTE["ips"]),
        "firewall": REMOTE["firewall"],
        "start_command": f"python run_web.py --remote --port {port or 5000}",
    }


def _client_is_local():
    address = (request.remote_addr or "").strip()
    return address.startswith("127.") or address in ("::1", "localhost")


def _supplied_token():
    return (request.args.get("token")
            or request.headers.get("X-Auth-Token")
            or request.cookies.get("typer_token")
            or "")


def _token_matches(value):
    token = REMOTE["token"]
    if not token:
        return True
    return hmac.compare_digest(str(value or ""), token)


@app.before_request
def _require_token():
    if not REMOTE["token"] or _client_is_local() or request.endpoint == "login":
        return None
    if _token_matches(_supplied_token()):
        return None
    if request.path.startswith("/api/"):
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    return Response(LOGIN_HTML.replace("__ERROR__", ""), mimetype="text/html", status=401)


@app.after_request
def _remember_token(response):
    supplied = request.args.get("token")
    if supplied and _token_matches(supplied):
        response.set_cookie("typer_token", supplied, max_age=60 * 60 * 24 * 30,
                            httponly=True, samesite="Lax")
    return response


@app.route("/login", methods=["GET", "POST"])
def login():
    error = ""
    if request.method == "POST":
        supplied = request.form.get("token", "")
        if _token_matches(supplied):
            response = redirect("/")
            response.set_cookie("typer_token", supplied, max_age=60 * 60 * 24 * 30,
                                httponly=True, samesite="Lax")
            return response
        error = "Wrong token. Check the terminal output of the typer."
    return Response(LOGIN_HTML.replace("__ERROR__", error), mimetype="text/html")


@app.route("/")
def index():
    return Response(HTML, mimetype="text/html")


@app.route("/api/state")
def api_state():
    ws = _workspace()
    return jsonify({
        "ok": True,
        "vscode": vscode.status(),
        "workspace": ws.summary() if ws else None,
        "status": controller.snapshot(),
        "settings": asdict(config.cfg),
        "schema": settings.schema(),
        "presets": settings.preset_list(),
        "config_path": config.loaded_path,
        "driver": _driver_info(),
        "remote": remote_info(),
    })


@app.route("/api/status")
def api_status():
    return jsonify(controller.snapshot())


@app.route("/api/upload", methods=["POST"])
def api_upload():
    files = request.files.getlist("files")
    if not files:
        return jsonify({"ok": False, "error": "No files were uploaded."}), 400
    try:
        ws = workspace.create_from_uploads(files, request.form.get("name", ""))
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    workspace.set_current(ws)
    return jsonify({"ok": True, "workspace": ws.summary()})


@app.route("/api/clone", methods=["POST"])
def api_clone():
    data = request.get_json(force=True) or {}
    try:
        repo, method = clone.clone(data.get("url", ""), data.get("branch", ""))
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 502
    workspace.set_current(repo)
    return jsonify({"ok": True, "workspace": repo.summary(), "method": method})


@app.route("/api/file")
def api_file():
    ws = _workspace()
    if ws is None:
        return jsonify({"ok": False, "error": "Upload a source file first."}), 400
    relative = request.args.get("path", "")
    try:
        return jsonify({"ok": True, "file": ws.read(relative)})
    except FileNotFoundError:
        return jsonify({"ok": False, "error": "File not found."}), 404
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@app.route("/api/workspace/create", methods=["POST"])
def api_workspace_create():
    ws = _workspace()
    if ws is None:
        return jsonify({"ok": False, "error": "Upload a workspace first."}), 400
    data = request.get_json(force=True) or {}
    kind = data.get("kind", "file")
    if kind not in ("file", "folder"):
        return jsonify({"ok": False, "error": "kind must be 'file' or 'folder'."}), 400
    try:
        path = ws.create(data.get("path", ""), kind)
    except FileExistsError:
        return jsonify({"ok": False, "error": "That path already exists."}), 409
    except (ValueError, OSError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return jsonify({"ok": True, "path": path, "workspace": ws.summary()})


@app.route("/api/vscode/open", methods=["POST"])
def api_vscode_open():
    ws = _workspace()
    if ws is None:
        return jsonify({"ok": False, "error": "Upload a workspace first."}), 400
    data = request.get_json(force=True) or {}
    relative = data.get("path", "")
    create = bool(data.get("create", False))
    try:
        target = ws.resolve(relative) if relative else ws.root
    except (ValueError, FileNotFoundError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    if create and target.is_dir():
        return jsonify({"ok": False, "error": "Select a file to create its retype copy."}), 400
    try:
        info = vscode.open_path(target, create_file=create, workspace_root=str(ws.root))
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500
    info["file_rel"] = _rel(info["file"], ws) if info.get("file") else ""
    info["vscode"] = vscode.status()
    info["ok"] = True
    return jsonify(info)


@app.route("/api/start", methods=["POST"])
def api_start():
    ws = _workspace()
    if ws is None:
        return jsonify({"ok": False, "error": "Upload a workspace first."}), 400
    data = request.get_json(force=True) or {}
    try:
        source = ws.resolve(data.get("path", ""))
    except (ValueError, FileNotFoundError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404
    if not source.is_file():
        return jsonify({"ok": False, "error": "Select a file to type."}), 400
    if source.stat().st_size == 0:
        return jsonify({"ok": False, "error": "The selected file is empty."}), 400

    target_rel = data.get("target") or ""
    target = None
    if target_rel:
        try:
            candidate = ws.resolve(target_rel)
            if candidate.is_file():
                target = candidate
        except (ValueError, FileNotFoundError):
            target = None

    opened = None
    if target is None and bool(data.get("prepare_target", True)):
        try:
            opened = vscode.open_path(source, create_file=True, workspace_root=str(ws.root))
        except Exception as exc:
            return jsonify({"ok": False, "error": f"Could not create the retype file: {exc}"}), 500
        if opened.get("file"):
            target = Path(opened["file"])
            target_rel = _rel(target, ws)

    if target is not None:
        retype_root = vscode.retype_root(target)
        if retype_root is not None:
            try:
                vscode.write_editor_settings(retype_root)
            except OSError:
                pass

    ok, error = controller.start(
        str(source),
        state_path=str(ws.root / ".typer_state.json"),
        keyboard=data.get("keyboard"),
        mouse=data.get("mouse"),
        start_delay_ms=data.get("start_delay_ms"),
        focus_vscode=bool(data.get("focus_vscode", True)),
        target_file=str(target) if target else "",
    )
    if not ok:
        return jsonify({"ok": False, "error": error}), 409
    return jsonify({
        "ok": True,
        "target": target_rel,
        "target_rel": target_rel,
        "opened_with": (opened or {}).get("opened_with", ""),
    })


@app.route("/api/pause", methods=["POST"])
def api_pause():
    controller.pause()
    return jsonify({"ok": True})


@app.route("/api/resume", methods=["POST"])
def api_resume():
    controller.resume()
    return jsonify({"ok": True})


@app.route("/api/stop", methods=["POST"])
def api_stop():
    controller.stop()
    return jsonify({"ok": True})


@app.route("/api/settings", methods=["GET"])
def api_get_settings():
    return jsonify({"ok": True, "settings": asdict(config.cfg)})


@app.route("/api/settings", methods=["POST"])
def api_set_settings():
    data = request.get_json(force=True) or {}
    warnings = settings.apply(data)
    config.save_config()
    return jsonify({"ok": True, "settings": asdict(config.cfg), "warnings": warnings})


@app.route("/api/settings/preset", methods=["POST"])
def api_settings_preset():
    data = request.get_json(force=True) or {}
    warnings = settings.apply_preset(data.get("name", ""))
    config.save_config()
    return jsonify({"ok": True, "settings": asdict(config.cfg), "warnings": warnings})


@app.errorhandler(413)
def too_large(_error):
    return jsonify({"ok": False, "error": "Upload is larger than 64 MB."}), 413


def run(host="", port=5000, open_browser=True, remote=True, token=None, firewall=True):
    if not config.loaded_path:
        config.load_config(os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json"))
    workspace.load_last()
    if not host:
        host = "0.0.0.0" if remote else "127.0.0.1"

    info = configure_remote(port, token, bind=host, firewall=firewall)
    local_url = f"http://127.0.0.1:{port}/"
    if open_browser:
        threading.Timer(1.0, lambda: webbrowser.open(local_url)).start()

    print(f"Code Typer web UI: {local_url}")
    if info["enabled"]:
        print("Remote control (typing still happens on this PC only):")
        for url in info["urls"]:
            print(f"  {url}")
        print(f"Access token: {info['token']}")
        print("Firewall: checking inbound access to this port…")
    else:
        print("Local only. To control this typer from another device run:")
        print(f"  {info['start_command']}")
        if info["address"]:
            print(f"  this PC on the network: {info['address']}")

    app.run(host=host, port=port, debug=False, threaded=True)
