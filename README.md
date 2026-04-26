# NepseNotify — NEPSE Stock Alert System

A desktop application that monitors NEPSE stock prices and sends
Discord and Gmail notifications when your target price is hit.
Your PC does NOT need to be on — GitHub Actions runs the checks automatically.

## How to Run

```powershell
cd C:\Users\admin\Desktop\Nepse_Notifiy
venv\Scripts\Activate.ps1
python gui.py
```

## File Overview

| File | What it does |
|------|-------------|
| `gui.py` | Desktop GUI — 8 classes, all pages, Treeview, threading |
| `scraper.py` | Web scraping — fetches live prices from Sharesansar |
| `alerts.py` | Notifications — sends Discord webhook and Gmail SMTP |
| `config.py` | File storage — saves settings, logs triggered alerts |
| `supabase_manager.py` | Cloud database — reads/writes alerts to Supabase |
| `checker.py` | GitHub Actions — runs every 5 min during market hours |

## NEPSE Schedule

- **Trading Days**: Monday to Friday
- **Trading Hours**: 11:00 AM to 3:00 PM Nepal Time (UTC+5:45)
- **Weekend**: Saturday and Sunday — market closed

## CLO Coverage

### CLO 1 — Python + Cloud Integration
- Supabase cloud database stores alerts (accessible from anywhere)
- GitHub Actions server runs `checker.py` automatically (PC can be OFF)
- Discord webhook + Gmail SMTP for real-time phone notifications

### CLO 2 — Variables and Data Types
- `str`  : symbol names, URLs, credentials, messages
- `int`  : alert IDs, counts, millisecond timing constants
- `float`: stock prices, percentage calculations (`float(price)`)
- `bool` : `self._busy`, `self._running`, `db.is_connected()`
- `dict` : stock details, Supabase rows, Discord payload
- `list` : alerts list from Supabase, log lines, update queue items
- `set`  : unique symbols in `_fetch_prices()` and `_check()`
- `tuple`: (badge, color, detail) from `market_status()`

### CLO 3 — Loops and Flow Control
- `for icon, label, key in self.NAV` → creates 5 sidebar nav buttons
- `for i, (name, data) in enumerate(indices.items())` → renders index cards
- `for i, a in enumerate(alerts)` → populates Watchlist Treeview rows
- `for sym in syms` → fetches price for each unique stock symbol
- `for a in alerts` → checks each alert against live price in `_check()`
- `for i, key in enumerate(keys[:6])` → renders market summary cards
- `if/elif/else` → market status, alert triggering, input validation

### CLO 4 — Functions and Methods
- Every class has `__init__()` constructor
- Private methods (`_name`) handle internal logic
- Public methods (`name`) are called from other classes
- `show_toast()` — module-level function (no class needed, no state)
- `bind_mousewheel()` — reusable helper function

### CLO 5 — Exception Handling
- `ConnectionError` → caught when Sharesansar is unreachable
- `ValueError` → caught for invalid symbol or price input
- `RuntimeError` → caught for unexpected scraping failures
- `smtplib.SMTPAuthenticationError` → wrong Gmail App Password
- `json.JSONDecodeError` → corrupt config.json
- `queue.Empty` → normal — no pending price updates
- Broad `except Exception` in background threads to prevent crashes

### CLO 6 — Object-Oriented Programming
- **8 classes**: Sidebar, DashboardPage, LookupPage, AlertPage,
  WatchlistPage, SettingsPage, NepseNotifyApp, + show_toast function
- **Inheritance**: `Sidebar(tk.Frame)`, `NepseNotifyApp(tk.Tk)`
- **Constructors**: every class has `__init__` with `self` attributes
- **Encapsulation**: private `_methods` vs public `methods`
- **Composition**: NepseNotifyApp owns StockScraper, SupabaseManager etc.
- **Class constants**: `NAV`, `COLS`, `HDRS` in WatchlistPage

### Extra — Threading (beyond CLO, shown as bonus)
- Background threads fetch prices without freezing the GUI window
- Thread-safe queue pattern: bg thread puts data, main thread reads it
- `self.after(ms, fn)` schedules GUI updates safely on the main thread
- `_poll_queue()` runs every 200ms on main thread to drain the queue

## File Modes (CLO — config.py)

| Mode | Method | Purpose |
|------|--------|---------|
| `"w"` write  | `save()`      | Overwrites config.json with latest settings |
| `"r"` read   | `load()`      | Reads saved settings on app startup |
| `"a"` append | `log_alert()` | Adds one line to alert_log.txt per trigger |

## Architecture

```
gui.py (your PC)
    │
    ├── adds alert ──────────────► Supabase cloud DB
    │                                    │
    │                               checker.py
    │                            (GitHub Actions)
    │                                    │
    │                          fetches live price
    │                          from Sharesansar
    │                                    │
    │                          price hit target?
    │                                    │
    └── toast popup ◄─── YES ──── Discord + Gmail
```