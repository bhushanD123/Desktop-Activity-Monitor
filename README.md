# Desktop Activity Monitor

Tracks which applications you use and for how long. Generates a CSV log
and an HTML report with per-app time breakdowns and optional screenshots.

## Features
- Active window detection (Windows / macOS / Linux)
- App categorization: Work, Browser, Entertainment, System, Other
- Screenshot on every app switch (saved as JPEG thumbnails)
- System tray icon with Stop / Open Report actions
- Auto-opens an HTML report when finished

## Requirements
Windows is the primary supported platform. macOS and Linux have partial support.

## Install
```bash
pip install psutil pillow pystray
```

## Run
```bash
python desktop_monitor.py          # runs until Ctrl-C
python desktop_monitor.py 30       # runs for 30 minutes
```

## Output
- `activity_log_YYYY-MM-DD_DayName.csv` — raw session log
- `activity_log_YYYY-MM-DD_DayName.html` — interactive report (auto-opens)
- `screenshots_YYYY-MM-DD_DayName/` — JPEG thumbnails per app switch

  
