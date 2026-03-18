"""
Desktop Activity Monitor
========================
Monitors the currently active (foreground) window and tracks
how long the user spends in each application.

Features:
  - Screenshot on every app switch (saved to screenshots/ folder)
  - App categories: Work / Browser / System / Entertainment / Other
  - System tray icon with right-click menu (Stop / Open Report)
  - Auto HTML report in browser when stopped

Requirements (Windows):
    pip install psutil pillow pystray

Run:
    python desktop_monitor.py
    python desktop_monitor.py 30   # run for 30 minutes
"""

import time
import datetime
import collections
import platform
import sys
import os
import json
import webbrowser
import threading
import base64
import io

OS = platform.system()

# ── Optional imports ──────────────────────────────────────────────────────────
try:
    from PIL import ImageGrab, Image  # type: ignore[import]
    SCREENSHOT_AVAILABLE = True
except ImportError:
    SCREENSHOT_AVAILABLE = False

try:
    import pystray  # type: ignore[import]
    from PIL import Image as PilImage  # type: ignore[import]
    TRAY_AVAILABLE = True
except ImportError:
    TRAY_AVAILABLE = False

# ── App Categories ────────────────────────────────────────────────────────────
APP_CATEGORIES = {
    # Work / Dev
    "Code.exe":              "Work",
    "Cursor.exe":            "Work",
    "devenv.exe":            "Work",
    "pycharm64.exe":         "Work",
    "idea64.exe":            "Work",
    "notepad++.exe":         "Work",
    "notepad.exe":           "Work",
    "WINWORD.EXE":           "Work",
    "EXCEL.EXE":             "Work",
    "POWERPNT.EXE":          "Work",
    "Obsidian.exe":          "Work",
    "WindowsTerminal.exe":   "Work",
    "cmd.exe":               "Work",
    "powershell.exe":        "Work",
    "python.exe":            "Work",
    # Browsers
    "chrome.exe":            "Browser",
    "opera.exe":             "Browser",
    "firefox.exe":           "Browser",
    "msedge.exe":            "Browser",
    "brave.exe":             "Browser",
    # Entertainment
    "vlc.exe":               "Entertainment",
    "Spotify.exe":           "Entertainment",
    "Discord.exe":           "Entertainment",
    "steam.exe":             "Entertainment",
    # System
    "explorer.exe":          "System",
    "SearchHost.exe":        "System",
    "Taskmgr.exe":           "System",
    "geek64.exe":            "System",
    "OfficeClickToRun.exe":  "System",
    "msiexec.exe":           "System",
}

CATEGORY_COLORS = {
    "Work":          ("#0e2a1a", "#4af0c4"),
    "Browser":       ("#0e1a38", "#3a7bd5"),
    "Entertainment": ("#3a1a00", "#fb923c"),
    "System":        ("#2a2200", "#facc15"),
    "Other":         ("#1a1a2a", "#9ca3af"),
}

APP_COLORS = {
    "Code.exe":            ("#0e2a1a","#4af0c4"),
    "opera.exe":           ("#3a1a00","#fb923c"),
    "chrome.exe":          ("#0e1a38","#3a7bd5"),
    "explorer.exe":        ("#2a2200","#facc15"),
    "OfficeClickToRun.exe":("#2a1a3a","#c084fc"),
    "geek64.exe":          ("#1a2a1a","#86efac"),
    "SearchHost.exe":      ("#0e2a2a","#67e8f9"),
    "Cursor.exe":          ("#1a1a3a","#818cf8"),
    "WindowsTerminal.exe": ("#1a2a1a","#34d399"),
}

def get_category(app: str) -> str:
    return APP_CATEGORIES.get(app, "Other")

# ── Active window detection ───────────────────────────────────────────────────

def get_active_window():
    """Return (app_name, window_title) of the currently focused window."""
    try:
        if OS == "Windows":
            import ctypes
            import psutil  # type: ignore[import]

            hwnd = ctypes.windll.user32.GetForegroundWindow()  # type: ignore[attr-defined]
            length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)  # type: ignore[attr-defined]
            buf = ctypes.create_unicode_buffer(length + 1)
            ctypes.windll.user32.GetWindowTextW(hwnd, buf, length + 1)  # type: ignore[attr-defined]
            title = buf.value or "Unknown"

            pid = ctypes.c_ulong()
            ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))  # type: ignore[attr-defined]
            try:
                proc = psutil.Process(pid.value)
                app = proc.name()
            except Exception:
                app = "Unknown"
            return app, title

        elif OS == "Darwin":
            try:
                from AppKit import NSWorkspace  # type: ignore[import]
            except ImportError:
                return "Error", "AppKit not available"
            import subprocess
            active_app = NSWorkspace.sharedWorkspace().activeApplication()
            app = active_app.get("NSApplicationName", "Unknown")
            script = (
                'tell application "System Events" to get name of '
                'first window of (first process whose frontmost is true)'
            )
            result = subprocess.run(["osascript", "-e", script],
                                    capture_output=True, text=True, timeout=1)
            title = result.stdout.strip() or app
            return app, title

        elif OS == "Linux":
            try:
                from Xlib import display as xdisplay, X  # type: ignore[import]
            except ImportError:
                return "Error", "Xlib not available"
            d = xdisplay.Display()
            root = d.screen().root
            NET_ACTIVE = d.intern_atom("_NET_ACTIVE_WINDOW")
            WM_NAME    = d.intern_atom("_NET_WM_NAME")
            WM_CLASS   = d.intern_atom("WM_CLASS")
            active_id  = root.get_full_property(NET_ACTIVE, X.AnyPropertyType)
            if not active_id or not active_id.value:
                return "Unknown", "Unknown"
            window = d.create_resource_object("window", active_id.value[0])
            name_prop = window.get_full_property(WM_NAME, 0)
            title = name_prop.value.decode("utf-8", errors="replace") if name_prop else "Unknown"
            class_prop = window.get_full_property(WM_CLASS, X.AnyPropertyType)
            if class_prop:
                parts = class_prop.value.split(b"\x00")
                app = parts[1].decode("utf-8", errors="replace") if len(parts) > 1 else "Unknown"
            else:
                app = "Unknown"
            return app, title

        else:
            return "Unsupported OS", "Unsupported OS"

    except Exception as e:
        return "Error", str(e)


# ── Screenshot helper ─────────────────────────────────────────────────────────

def take_screenshot(screenshots_dir: str, app: str, ts: float) -> str:
    """
    Capture screen, save as JPEG thumbnail, return relative path.
    Returns empty string if screenshot fails.
    """
    if not SCREENSHOT_AVAILABLE:
        return ""
    try:
        img = ImageGrab.grab()
        img.thumbnail((480, 270))  # 16:9 thumbnail
        safe_app = app.replace(".exe", "").replace(" ", "_")
        ts_str   = datetime.datetime.fromtimestamp(ts).strftime("%H%M%S")
        fname    = f"{ts_str}_{safe_app}.jpg"
        fpath    = os.path.join(screenshots_dir, fname)
        img.save(fpath, "JPEG", quality=60)
        return fname
    except Exception:
        return ""


# ── HTML Report Generator ─────────────────────────────────────────────────────

def generate_html_report(sessions: list, usage: dict, log_file: str,
                          date_str: str, screenshots_dir: str) -> str:

    rows_data = []
    for s in sessions:
        rows_data.append({
            "app":      s["app"],
            "title":    s["title"],
            "time":     datetime.datetime.fromtimestamp(s["start"]).strftime("%H:%M:%S"),
            "dur":      round(s["duration"], 2),
            "cat":      get_category(s["app"]),
            "shot":     s.get("screenshot", ""),
        })

    rows_json   = json.dumps(rows_data, ensure_ascii=False)
    totals_json = json.dumps(
        {app: round(secs, 2) for app, secs in
         sorted(usage.items(), key=lambda x: x[1], reverse=True)},
        ensure_ascii=False
    )

    # Category totals
    cat_totals: dict = collections.defaultdict(float)
    for s in sessions:
        cat_totals[get_category(s["app"])] += s["duration"]
    cat_json = json.dumps(
        {c: round(v, 2) for c, v in
         sorted(cat_totals.items(), key=lambda x: x[1], reverse=True)},
        ensure_ascii=False
    )

    grand_total = sum(usage.values())
    gm, gs      = divmod(int(grand_total), 60)
    shots_rel   = os.path.basename(screenshots_dir)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>Activity Report — {date_str}</title>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{font-family:'Consolas',monospace;background:#0d0f14;color:#e8eaf0;padding:28px 32px}}
.header{{display:flex;align-items:center;justify-content:space-between;margin-bottom:6px}}
.header h1{{font-size:20px;color:#4af0c4;letter-spacing:3px}}
.header .meta{{font-size:11px;color:#6b7280;text-align:right;line-height:1.8}}
.tabs{{display:flex;gap:0;margin:18px 0 0;border-bottom:2px solid #1c2030}}
.tab{{padding:8px 22px;font-size:12px;cursor:pointer;color:#6b7280;border-bottom:2px solid transparent;margin-bottom:-2px;letter-spacing:1px;text-transform:uppercase}}
.tab.active{{color:#4af0c4;border-bottom-color:#4af0c4}}
.tab-content{{display:none;padding-top:18px}}.tab-content.active{{display:block}}
.cards{{display:flex;flex-wrap:wrap;gap:12px;margin-bottom:20px}}
.card{{background:#151820;border:1px solid #1c2030;border-radius:6px;padding:12px 18px;min-width:140px}}
.card-label{{font-size:10px;color:#6b7280;text-transform:uppercase;letter-spacing:1px}}
.card-val{{font-size:22px;font-weight:bold;margin-top:3px}}
.card-sub{{font-size:10px;color:#6b7280;margin-top:2px}}
.section-title{{font-size:11px;color:#6b7280;text-transform:uppercase;letter-spacing:2px;margin-bottom:10px}}
.usage-row{{display:flex;align-items:center;gap:10px;margin-bottom:7px;font-size:12px}}
.usage-app{{width:190px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
.usage-track{{flex:1;height:8px;background:#1c2030;border-radius:4px;overflow:hidden}}
.usage-fill{{height:100%;border-radius:4px}}
.usage-time{{width:75px;text-align:right;color:#facc15;font-weight:bold}}
.usage-pct{{width:42px;text-align:right;color:#6b7280;font-size:11px}}
.two-col{{display:grid;grid-template-columns:1fr 1fr;gap:24px;margin-bottom:20px}}
.filters{{display:flex;gap:10px;margin-bottom:14px;flex-wrap:wrap;align-items:center}}
.filters input,.filters select{{background:#1c2030;border:1px solid #2a3040;color:#e8eaf0;padding:7px 12px;font-family:monospace;font-size:12px;border-radius:4px;outline:none}}
.filters input{{width:230px}}
.filters label{{font-size:11px;color:#6b7280;display:flex;align-items:center;gap:5px}}
table{{width:100%;border-collapse:collapse;font-size:12px}}
thead th{{background:#151820;color:#4af0c4;text-align:left;padding:10px 12px;border-bottom:2px solid #1c2030;text-transform:uppercase;letter-spacing:1px;font-size:11px;cursor:pointer;user-select:none;white-space:nowrap}}
thead th:hover{{color:#3a7bd5}}
tbody tr{{border-bottom:1px solid #151820;transition:background .1s}}
tbody tr:hover{{background:#151820}}
td{{padding:8px 12px;vertical-align:middle}}
.badge{{display:inline-block;padding:2px 9px;border-radius:3px;font-size:11px;font-weight:bold;white-space:nowrap}}
.cat-badge{{display:inline-block;padding:1px 7px;border-radius:10px;font-size:10px;white-space:nowrap}}
.title-cell{{color:#a0aec0;max-width:300px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
.dur{{color:#facc15;font-weight:bold;white-space:nowrap}}
.time-cell{{color:#6b7280;white-space:nowrap}}
.bar-wrap{{display:flex;align-items:center;gap:6px}}
.mini-bar{{height:6px;border-radius:3px;min-width:2px}}
tfoot td{{background:#151820;color:#4af0c4;font-weight:bold;padding:10px 12px;border-top:2px solid #2a3040}}
.no-results{{text-align:center;padding:40px;color:#6b7280}}
/* Screenshots */
.shots-grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:14px}}
.shot-card{{background:#151820;border:1px solid #1c2030;border-radius:6px;overflow:hidden;cursor:pointer;transition:border-color .2s}}
.shot-card:hover{{border-color:#4af0c4}}
.shot-card img{{width:100%;display:block;aspect-ratio:16/9;object-fit:cover;background:#0d0f14}}
.shot-info{{padding:8px 10px}}
.shot-app{{font-size:11px;font-weight:bold}}
.shot-time{{font-size:10px;color:#6b7280;margin-top:2px}}
/* Lightbox */
#lightbox{{display:none;position:fixed;inset:0;background:#000a;z-index:999;align-items:center;justify-content:center}}
#lightbox.show{{display:flex}}
#lightbox img{{max-width:90vw;max-height:88vh;border-radius:6px;border:1px solid #2a3040}}
#lightbox-close{{position:absolute;top:18px;right:24px;font-size:24px;color:#fff;cursor:pointer;background:none;border:none}}
.footer{{margin-top:20px;font-size:10px;color:#374151;text-align:center}}
</style>
</head>
<body>

<div class="header">
  <h1>◈ ACTIVITY REPORT</h1>
  <div class="meta">
    Date: {date_str}<br>
    Log: {os.path.basename(log_file)}<br>
    Total tracked: {gm}m {gs:02d}s
  </div>
</div>

<div class="tabs">
  <div class="tab active" onclick="showTab('overview')">Overview</div>
  <div class="tab" onclick="showTab('events')">Events</div>
  <div class="tab" onclick="showTab('screenshots')">Screenshots</div>
</div>

<!-- OVERVIEW TAB -->
<div class="tab-content active" id="tab-overview">
  <div class="cards" id="cards"></div>
  <div class="two-col">
    <div>
      <div class="section-title">Time per application</div>
      <div id="appBars"></div>
    </div>
    <div>
      <div class="section-title">Time per category</div>
      <div id="catBars"></div>
    </div>
  </div>
</div>

<!-- EVENTS TAB -->
<div class="tab-content" id="tab-events">
  <div class="filters">
    <input type="text" id="search" placeholder="🔍  Filter by app or title…" oninput="render()">
    <select id="appFilter" onchange="render()"><option value="">All Apps</option></select>
    <select id="catFilter" onchange="render()"><option value="">All Categories</option></select>

  </div>
  <table>
    <thead><tr>
      <th onclick="sortBy('i')">#</th>
      <th onclick="sortBy('time')">Time ↕</th>
      <th onclick="sortBy('app')">Application ↕</th>
      <th onclick="sortBy('cat')">Category ↕</th>
      <th>Window Title</th>
      <th onclick="sortBy('dur')">Duration ↕</th>
      <th>Bar</th>
    </tr></thead>
    <tbody id="tbody"></tbody>
    <tfoot><tr id="tfoot"></tr></tfoot>
  </table>
</div>

<!-- SCREENSHOTS TAB -->
<div class="tab-content" id="tab-screenshots">
  <div class="shots-grid" id="shotsGrid"></div>
  <p id="noShots" style="color:#6b7280;font-size:13px;display:none">
    No screenshots captured. Make sure <code>pillow</code> is installed: <code>pip install pillow</code>
  </p>
</div>

<!-- Lightbox -->
<div id="lightbox" onclick="closeLightbox()">
  <button id="lightbox-close" onclick="closeLightbox()">✕</button>
  <img id="lightbox-img" src="" alt="">
</div>

<div class="footer">Generated by Desktop Activity Monitor &nbsp;•&nbsp; {datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")}</div>

<script>
const ROWS = {rows_json};
const TOTALS = {totals_json};
const CAT_TOTALS = {cat_json};
const SHOTS_DIR = "{shots_rel}";
const MAX_DUR = Math.max(...ROWS.map(r=>r.dur), 1);
const GRAND = Object.values(TOTALS).reduce((a,b)=>a+b, 0);

const APP_COLORS = {{
  "Code.exe":["#0e2a1a","#4af0c4"],"opera.exe":["#3a1a00","#fb923c"],
  "chrome.exe":["#0e1a38","#3a7bd5"],"explorer.exe":["#2a2200","#facc15"],
  "OfficeClickToRun.exe":["#2a1a3a","#c084fc"],"geek64.exe":["#1a2a1a","#86efac"],
  "SearchHost.exe":["#0e2a2a","#67e8f9"],"Cursor.exe":["#1a1a3a","#818cf8"],
  "WindowsTerminal.exe":["#1a2a1a","#34d399"],
}};
const CAT_COLORS = {{
  "Work":["#0e2a1a","#4af0c4"],"Browser":["#0e1a38","#3a7bd5"],
  "Entertainment":["#3a1a00","#fb923c"],"System":["#2a2200","#facc15"],
  "Other":["#1a1a2a","#9ca3af"],
}};
const PALETTE=["#4af0c4","#3a7bd5","#fb923c","#facc15","#c084fc","#86efac","#67e8f9","#f472b6","#fbbf24","#a78bfa"];
const _cm={{}};let _pi=0;
function appColor(a){{return APP_COLORS[a]||(_cm[a]||(_cm[a]=["#1a1a2a",PALETTE[_pi++%PALETTE.length]]));}}
function catColor(c){{return CAT_COLORS[c]||["#1a1a2a","#9ca3af"];}}
function fmtDur(s){{return s>=60?`${{Math.floor(s/60)}}m ${{(s%60).toFixed(0)}}s`:`${{s.toFixed(2)}}s`;}}

// Tabs
function showTab(name){{
  document.querySelectorAll('.tab-content').forEach(el=>el.classList.remove('active'));
  document.querySelectorAll('.tab').forEach(el=>el.classList.remove('active'));
  document.getElementById('tab-'+name).classList.add('active');
  event.target.classList.add('active');
}}

// Cards
const topApp = Object.keys(TOTALS)[0]||'—';
const gm=Math.floor(GRAND/60),gs=Math.round(GRAND%60);
[
  ["Total Time",`${{gm}}m ${{String(gs).padStart(2,'0')}}s`,"tracked","#4af0c4"],
  ["Events",ROWS.length,"window switches","#3a7bd5"],
  ["Apps",Object.keys(TOTALS).length,"unique","#fb923c"],
  ["Top App",topApp,fmtDur(TOTALS[topApp]||0),"#facc15"],
  ["Screenshots",ROWS.filter(r=>r.shot).length,"captured","#c084fc"],
].forEach(([label,val,sub,color])=>{{
  document.getElementById('cards').innerHTML+=`<div class="card" style="border-color:${{color}}44">
    <div class="card-label" style="color:${{color}}">${{label}}</div>
    <div class="card-val" style="color:${{color}}">${{val}}</div>
    <div class="card-sub">${{sub}}</div></div>`;
}});

// App bars
Object.entries(TOTALS).forEach(([app,secs])=>{{
  const [bg,fg]=appColor(app);
  document.getElementById('appBars').innerHTML+=`<div class="usage-row">
    <div class="usage-app"><span class="badge" style="background:${{bg}};color:${{fg}}">${{app}}</span></div>
    <div class="usage-track"><div class="usage-fill" style="width:${{(secs/GRAND*100).toFixed(1)}}%;background:${{fg}}"></div></div>
    <div class="usage-time">${{fmtDur(secs)}}</div>
    <div class="usage-pct">${{(secs/GRAND*100).toFixed(1)}}%</div></div>`;
}});

// Cat bars
const catGrand=Object.values(CAT_TOTALS).reduce((a,b)=>a+b,0);
Object.entries(CAT_TOTALS).forEach(([cat,secs])=>{{
  const [bg,fg]=catColor(cat);
  document.getElementById('catBars').innerHTML+=`<div class="usage-row">
    <div class="usage-app"><span class="cat-badge" style="background:${{bg}};color:${{fg}};border:1px solid ${{fg}}44">${{cat}}</span></div>
    <div class="usage-track"><div class="usage-fill" style="width:${{(secs/catGrand*100).toFixed(1)}}%;background:${{fg}}"></div></div>
    <div class="usage-time">${{fmtDur(secs)}}</div>
    <div class="usage-pct">${{(secs/catGrand*100).toFixed(1)}}%</div></div>`;
}});

// Populate filters
const appSel=document.getElementById('appFilter');
Object.keys(TOTALS).forEach(app=>{{const o=document.createElement('option');o.value=app;o.textContent=app;appSel.appendChild(o);}});
const catSel=document.getElementById('catFilter');
Object.keys(CAT_TOTALS).forEach(cat=>{{const o=document.createElement('option');o.value=cat;o.textContent=cat;catSel.appendChild(o);}});

// Table — use named properties from ROWS objects (fixes Object.values ordering bug)
let sortCol='i',sortAsc=true;
function sortBy(col){{sortCol===col?sortAsc=!sortAsc:(sortCol=col,sortAsc=true);render();}}
function render(){{
  const q  = document.getElementById('search').value.toLowerCase();
  const aF = document.getElementById('appFilter').value;
  const cF = document.getElementById('catFilter').value;

  // Filter using named keys
  let rows = ROWS.map((r,i)=>Object.assign({{_i:i}},r)).filter(r=>
    (!q  || r.app.toLowerCase().includes(q) || r.title.toLowerCase().includes(q)) &&
    (!aF || r.app === aF) &&
    (!cF || r.cat === cF)
  );

  if(sortCol==='i')    rows.sort((a,b)=>sortAsc?a._i-b._i:b._i-a._i);
  if(sortCol==='time') rows.sort((a,b)=>sortAsc?a.time.localeCompare(b.time):b.time.localeCompare(a.time));
  if(sortCol==='app')  rows.sort((a,b)=>sortAsc?a.app.localeCompare(b.app):b.app.localeCompare(a.app));
  if(sortCol==='cat')  rows.sort((a,b)=>sortAsc?a.cat.localeCompare(b.cat):b.cat.localeCompare(a.cat));
  if(sortCol==='dur')  rows.sort((a,b)=>sortAsc?a.dur-b.dur:b.dur-a.dur);

  const tbody=document.getElementById('tbody');
  if(!rows.length){{
    tbody.innerHTML=`<tr><td colspan="7" class="no-results">No matching records</td></tr>`;
    document.getElementById('tfoot').innerHTML='';
    return;
  }}
  let tot=0;
  tbody.innerHTML=rows.map((r,n)=>{{
    tot+=r.dur;
    const [bg,fg]=appColor(r.app);
    const [cbg,cfg]=catColor(r.cat);
    const bw=Math.round((r.dur/MAX_DUR)*100);
    return `<tr>
      <td class="time-cell">${{n+1}}</td>
      <td class="time-cell">${{r.time}}</td>
      <td><span class="badge" style="background:${{bg}};color:${{fg}}">${{r.app}}</span></td>
      <td><span class="cat-badge" style="background:${{cbg}};color:${{cfg}};border:1px solid ${{cfg}}44">${{r.cat}}</span></td>
      <td class="title-cell" title="${{r.title}}">${{r.title}}</td>
      <td class="dur">${{fmtDur(r.dur)}}</td>
      <td><div class="bar-wrap"><div class="mini-bar" style="width:${{bw}}px;background:${{fg}}"></div><span style="font-size:10px;color:#6b7280">${{r.dur.toFixed(1)}}s</span></div></td>
    </tr>`;
  }}).join('');
  const tm=Math.floor(tot/60),ts2=Math.round(tot%60);
  document.getElementById('tfoot').innerHTML=
    `<td></td><td colspan="4">Showing ${{rows.length}} of ${{ROWS.length}} events</td><td>${{tm}}m ${{String(ts2).padStart(2,'0')}}s</td><td></td>`;
}}
render();

// Screenshots grid — use named property r.shot (fixes empty screenshots tab)
const shots = ROWS.filter(r => r.shot && r.shot.length > 0);
if(!shots.length){{
  document.getElementById('noShots').style.display = 'block';
}} else {{
  const grid = document.getElementById('shotsGrid');
  shots.forEach(r => {{
    const [bg,fg] = appColor(r.app);
    const imgSrc  = SHOTS_DIR + '/' + r.shot;
    grid.innerHTML += `<div class="shot-card" onclick="openLightbox('${{imgSrc}}')">
      <img src="${{imgSrc}}" alt="${{r.app}}" loading="lazy"
           onerror="this.style.background='#1c2030';this.removeAttribute('src')">
      <div class="shot-info">
        <div class="shot-app"><span class="badge" style="background:${{bg}};color:${{fg}};font-size:10px">${{r.app}}</span></div>
        <div class="shot-time">${{r.time}} &nbsp;|&nbsp; ${{r.title.substring(0,45)}}</div>
      </div></div>`;
  }});
}}

function openLightbox(src){{document.getElementById('lightbox-img').src=src;document.getElementById('lightbox').classList.add('show');}}
function closeLightbox(){{document.getElementById('lightbox').classList.remove('show');}}
</script>
</body>
</html>"""


# ── System Tray ───────────────────────────────────────────────────────────────

def make_tray_icon():
    """Create a simple 64x64 teal circle icon for the tray."""
    try:
        img = PilImage.new("RGBA", (64, 64), (0, 0, 0, 0))
        from PIL import ImageDraw
        draw = ImageDraw.Draw(img)
        draw.ellipse([8, 8, 56, 56], fill=(74, 240, 196, 255))
        draw.ellipse([20, 20, 44, 44], fill=(13, 15, 20, 255))
        return img
    except Exception:
        return PilImage.new("RGBA", (64, 64), (74, 240, 196, 255))


# ── Monitor class ─────────────────────────────────────────────────────────────

class DesktopMonitor:
    def __init__(self, interval: float = 1.0, log_file: str = None):  # type: ignore[assignment]
        self.interval = interval
        today         = datetime.datetime.now()
        self.day_name = today.strftime("%A")
        self.date_str = today.strftime("%Y-%m-%d")

        if log_file is None:
            log_file = f"activity_log_{self.date_str}_{self.day_name}.csv"
        self.log_file = log_file

        # Screenshots folder next to the CSV
        base_dir = os.path.dirname(os.path.abspath(log_file)) or "."
        self.screenshots_dir = os.path.join(
            base_dir,
            f"screenshots_{self.date_str}_{self.day_name}"
        )
        if SCREENSHOT_AVAILABLE:
            os.makedirs(self.screenshots_dir, exist_ok=True)

        self.usage    = collections.defaultdict(float)
        self.sessions: list = []
        self._current = None
        self._since: float = 0.0
        self._running = False
        self._tray    = None

        with open(self.log_file, "w", encoding="utf-8-sig") as f:
            f.write("timestamp,app,title,category,duration_sec,screenshot\n")

    # ── internals ─────────────────────────────────────────────────────────────

    def _flush_current(self, now: float, screenshot: str = "") -> None:
        if self._current is None:
            return
        app, title = self._current
        duration   = now - self._since
        category   = get_category(app)
        self.usage[app] += duration
        self.sessions.append({
            "app": app, "title": title, "category": category,
            "start": self._since, "end": now, "duration": duration,
            "screenshot": screenshot,
        })
        ts = datetime.datetime.fromtimestamp(self._since).strftime("%Y-%m-%d %H:%M:%S")
        safe_title = title.replace(",", ";")
        with open(self.log_file, "a", encoding="utf-8-sig") as f:
            f.write(f"{ts},{app},{safe_title},{category},{duration:.2f},{screenshot}\n")

    def _print_status(self, app: str, title: str, category: str) -> None:
        now_str = datetime.datetime.now().strftime("%H:%M:%S")
        cat_pad = f"[{category}]".ljust(16)
        print(f"[{now_str}]  {cat_pad}  {app}  |  {title}")

    # ── tray setup ────────────────────────────────────────────────────────────

    def _setup_tray(self) -> None:
        if not TRAY_AVAILABLE:
            return
        try:
            icon_img = make_tray_icon()

            def on_stop(icon, item):
                self._running = False
                icon.stop()

            def on_report(icon, item):
                self.open_html_report()

            menu = pystray.Menu(
                pystray.MenuItem("Desktop Monitor  ●  Running", lambda i, it: None, enabled=False),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Open Report", on_report),
                pystray.MenuItem("Stop Monitoring", on_stop),
            )
            self._tray = pystray.Icon("DesktopMonitor", icon_img,
                                      "Desktop Monitor — Running", menu)
            tray_thread = threading.Thread(target=self._tray.run, daemon=True)
            tray_thread.start()
            print("System tray icon active — right-click it to stop or open report.")
        except Exception as e:
            print(f"Tray icon unavailable: {e}")

    # ── public API ────────────────────────────────────────────────────────────

    def start(self, duration_minutes: float = None) -> None:  # type: ignore[assignment]
        self._running = True
        deadline = (time.time() + duration_minutes * 60) if duration_minutes else None

        print("=" * 60)
        print("  Desktop Activity Monitor  (Ctrl-C to stop)")
        if SCREENSHOT_AVAILABLE:
            print(f"  Screenshots -> {self.screenshots_dir}")
        else:
            print("  Screenshots: install pillow  (pip install pillow)")
        print("=" * 60)

        self._setup_tray()

        try:
            while self._running:
                now = time.time()
                app, title = get_active_window()

                if self._current != (app, title):
                    # Take screenshot of the OLD window before switching
                    shot = ""
                    if SCREENSHOT_AVAILABLE and self._current is not None:
                        shot = take_screenshot(self.screenshots_dir, self._current[0], self._since)

                    self._flush_current(now, screenshot=shot)
                    self._current = (app, title)
                    self._since   = now
                    self._print_status(app, title, get_category(app))

                if deadline and now >= deadline:
                    break

                time.sleep(self.interval)

        except KeyboardInterrupt:
            print("\n\nStopped by user.")
        finally:
            # Final screenshot
            shot = ""
            if SCREENSHOT_AVAILABLE and self._current is not None:
                shot = take_screenshot(self.screenshots_dir, self._current[0], self._since)
            self._flush_current(time.time(), screenshot=shot)
            self._running = False
            if self._tray:
                try:
                    self._tray.stop()
                except Exception:
                    pass
            self.print_summary()
            self.open_html_report()

    def print_summary(self) -> None:
        print("\n" + "=" * 60)
        print("  SUMMARY -- Time spent per application")
        print("=" * 60)
        if not self.usage:
            print("  No data recorded.")
            return
        total = sum(self.usage.values())

        # Group by category
        cat_totals: dict = collections.defaultdict(float)
        for app, secs in self.usage.items():
            cat_totals[get_category(app)] += secs

        print("\n  By Category:")
        for cat, secs in sorted(cat_totals.items(), key=lambda x: x[1], reverse=True):
            pct = secs / total * 100
            m, s = divmod(int(secs), 60)
            print(f"    {cat:<16} {m:>3}m {s:02d}s  {pct:5.1f}%")

        print("\n  By Application:")
        for app, secs in sorted(self.usage.items(), key=lambda x: x[1], reverse=True):
            m, s = divmod(int(secs), 60)
            pct  = secs / total * 100
            bar  = "#" * int(pct / 2)
            cat  = get_category(app)
            print(f"    {app:<30} {m:>3}m {s:02d}s  {pct:5.1f}%  [{cat}]  {bar}")

        print("-" * 60)
        tm, ts = divmod(int(total), 60)
        print(f"  {'TOTAL':<30} {tm:>3}m {ts:02d}s  100.0%")
        print("=" * 60)

    def open_html_report(self) -> None:
        if not self.sessions:
            print("\nNo sessions to report.")
            return
        html_file = self.log_file.replace(".csv", ".html")
        html = generate_html_report(
            self.sessions, dict(self.usage),
            self.log_file, self.date_str,
            self.screenshots_dir,
        )
        with open(html_file, "w", encoding="utf-8") as f:
            f.write(html)
        print(f"\nCSV log    : {self.log_file}")
        print(f"HTML report: {html_file}")
        if SCREENSHOT_AVAILABLE:
            print(f"Screenshots: {self.screenshots_dir}")
        print("\nOpening report in browser...")
        webbrowser.open(f"file:///{os.path.abspath(html_file)}")

    def get_stats(self) -> dict:
        return dict(self.usage)


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    if not SCREENSHOT_AVAILABLE:
        print("[!] pillow not installed — screenshots disabled.  pip install pillow")
    if not TRAY_AVAILABLE:
        print("[!] pystray not installed — tray icon disabled.   pip install pystray pillow")

    duration = None
    if len(sys.argv) > 1:
        try:
            duration = float(sys.argv[1])
            print(f"Monitoring for {duration} minute(s)...")
        except ValueError:
            print("Usage: python desktop_monitor.py [duration_in_minutes]")
            sys.exit(1)

    monitor = DesktopMonitor(interval=1.0)
    monitor.start(duration_minutes=duration)