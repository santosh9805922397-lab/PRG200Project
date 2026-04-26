"""
gui.py — NepseNotify Desktop GUI
Tkinter desktop application with Supabase cloud integration.

NEPSE: Monday to Friday, 11AM-3PM Nepal Time (UTC+5:45).
See README.md for full CLO coverage breakdown.

Classes:
  show_toast()      — corner popup helper function
  Sidebar           — left navigation, live clock, market status
  DashboardPage     — market overview, auto-refreshes during market hours
  LookupPage        — search any NEPSE stock by symbol
  AlertPage         — add price alert, saves to Supabase cloud
  WatchlistPage     — Treeview of cloud alerts, auto price updates
  SettingsPage      — Discord, Gmail, Supabase configuration
  NepseNotifyApp    — main window, owns all pages and services
"""

# ── Standard library ──────────────────────────────────────────────────────────
import queue
import threading
import time
import webbrowser
from datetime import datetime, timezone, timedelta

# ── Third-party ───────────────────────────────────────────────────────────────
import tkinter as tk
from tkinter import ttk, messagebox

# ── Local modules ─────────────────────────────────────────────────────────────
from scraper          import StockScraper
from alerts           import NotificationService
from config           import ConfigManager
from supabase_manager import SupabaseManager

# ── Color palette — slightly lighter background for better readability ────────
BG      = "#12151f"   # main background  (slightly lighter than pure black)
SURFACE = "#1c2030"   # sidebar and header
CARD    = "#242838"   # card background
BORDER  = "#333850"   # dividers
ACCENT  = "#f0b429"   # golden yellow — brand color
GREEN   = "#34d672"   # success / market open  (brighter green)
RED     = "#ff5252"   # error / market closed  (brighter red)
BLUE    = "#60a5fa"   # external links         (lighter blue — more visible)
YELLOW  = "#fcd34d"   # pre-market / warning   (softer yellow)
FG      = "#e8edf5"   # primary text           (slightly softer white)
MUTED   = "#8896b0"   # secondary text         (lighter than before)

# ── Font definitions — bumped up one size for better readability ───────────────
F_SM   = ("Segoe UI", 10)           # was 9  — now readable without squinting
F_BODY = ("Segoe UI", 11)           # was 10 — comfortable reading size
F_BOLD = ("Segoe UI", 11, "bold")   # was 10
F_TTL  = ("Segoe UI", 13, "bold")   # was 12 — section headings stand out
F_LG   = ("Segoe UI", 15, "bold")   # was 14 — page titles clear
F_MONO = ("Consolas", 11)           # was 10 — stock symbols easier to read
F_MNB  = ("Consolas", 12, "bold")   # was 11
F_LOGO = ("Consolas", 17, "bold")   # was 16

# ── NEPSE schedule constants ───────────────────────────────────────────────────
# As per new government policy: Monday to Friday
NEPAL_TZ     = timezone(timedelta(hours=5, minutes=45))
TRADING_DAYS = {0, 1, 2, 3, 4}   # Mon=0 Tue=1 Wed=2 Thu=3 Fri=4
OPEN_HOUR    = 11
CLOSE_HOUR   = 15

# ── Refresh intervals (all in seconds or milliseconds — named so meaning is clear) ──
DASH_REFRESH     = 60     # seconds  — dashboard fetches new market data every 60s during market hours
WATCH_REFRESH    = 120    # seconds  — watchlist fetches new prices every 2 min

# ── Timing constants for tkinter .after() calls (milliseconds) ────────────────
# tkinter's after(ms, fn) needs milliseconds — naming them avoids confusion
MS_POLL_QUEUE    = 200    # ms — how often main thread checks for price results
MS_PRICE_LOOP    = 30000  # ms — how often price loop checks if refresh is needed
MS_STARTUP_DELAY = 500    # ms — wait for window to render before first Supabase load
MS_COUNT_REFRESH = 60000  # ms — how often sidebar alert count refreshes
MS_BANNER_UPDATE = 60000  # ms — how often market status banner refreshes
MS_SIDEBAR_TICK  = 30000  # ms — how often sidebar clock and status update
MS_SAVE_MSG_HIDE = 3000   # ms — how long "Settings saved" message stays visible


def open_url(url: str):
    """Open a URL in the default web browser."""
    try:
        webbrowser.open(str(url))
    except Exception:
        pass


def bind_mousewheel(widget, canvas):
    """
    Bind mouse wheel scrolling to a canvas widget.
    Called once for each scrollable area in the app.
    Windows uses MouseWheel event; Linux uses Button-4/5.
    """
    def _on_mousewheel(event):
        # Windows: event.delta is +/-120 per notch
        canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    def _on_linux_scroll_up(event):
        canvas.yview_scroll(-1, "units")

    def _on_linux_scroll_down(event):
        canvas.yview_scroll(1, "units")

    # Bind to the widget and all its children
    widget.bind("<MouseWheel>",     _on_mousewheel,       add="+")
    widget.bind("<Button-4>",       _on_linux_scroll_up,  add="+")
    widget.bind("<Button-5>",       _on_linux_scroll_down,add="+")
    canvas.bind("<MouseWheel>",     _on_mousewheel,       add="+")
    canvas.bind("<Button-4>",       _on_linux_scroll_up,  add="+")
    canvas.bind("<Button-5>",       _on_linux_scroll_down,add="+")


def nepal_now() -> datetime:
    """Returns the current datetime in Nepal Time (UTC+5:45)."""
    return datetime.now(NEPAL_TZ)


def market_status() -> tuple:
    """
    Returns (badge, color, detail) for the current NEPSE market state.
    NEPSE: Monday to Friday, 11AM-3PM Nepal Time.
    Saturday and Sunday are Nepal weekend — always closed.
    """
    now     = nepal_now()
    weekday = now.weekday()   # Mon=0 Tue=1 Wed=2 Thu=3 Fri=4 Sat=5 Sun=6
    day     = now.strftime("%A")

    # Nepal weekend
    if weekday == 5:
        return "● CLOSED", RED, "Saturday — Nepal Weekend"
    if weekday == 6:
        return "● CLOSED", RED, "Sunday — Nepal Weekend"

    # Trading day — check hours
    open_t  = now.replace(hour=OPEN_HOUR,  minute=0, second=0, microsecond=0)
    close_t = now.replace(hour=CLOSE_HOUR, minute=0, second=0, microsecond=0)

    if now < open_t:
        return "● PRE-MARKET", YELLOW, f"{day} — Opens 11:00 AM NPT"
    if now >= close_t:
        return "● CLOSED",     RED,    f"{day} — Closed 3:00 PM NPT"

    return "● OPEN", GREEN, f"{day} — Closes 3:00 PM NPT"


def show_toast(parent, message: str, kind: str = "info"):
    """
    Show a small corner popup that disappears after 3.5 seconds.
    A simple function — no class needed since there is no state to store.

    Args:
        parent:  Root tk.Tk window
        message: Text to display
        kind:    'info' | 'success' | 'error' | 'warning'
    """
    # dict lookup for color — demonstrates data structures
    color = {"info": BLUE, "success": GREEN,
             "error": RED, "warning": YELLOW}.get(str(kind), BLUE)

    win = tk.Toplevel(parent)
    win.overrideredirect(True)
    win.attributes("-topmost", True)
    win.configure(bg=SURFACE)

    sw = parent.winfo_screenwidth()
    sh = parent.winfo_screenheight()
    win.geometry(f"340x56+{sw-360}+{sh-84}")

    tk.Frame(win, bg=color, width=4).pack(side="left", fill="y")
    body = tk.Frame(win, bg=SURFACE, padx=14, pady=10)
    body.pack(fill="both", expand=True)
    tk.Label(body, text=str(message)[:80], bg=SURFACE, fg=FG,
             font=F_BODY, wraplength=285, justify="left").pack(anchor="w")

    win.after(3500, win.destroy)


class Sidebar(tk.Frame):
    """
    Left navigation sidebar.
    Inherits from tk.Frame — is placed directly inside the main window.
    Updates the live clock and market status every 30 seconds automatically.
    """

    # Navigation items — (icon, display_label, page_key)
    NAV = [
        ("📊", "Dashboard",    "dashboard"),
        ("🔍", "Stock Lookup", "lookup"),
        ("🔔", "Set Alert",    "alert"),
        ("📋", "Watchlist",    "watchlist"),
        ("⚙️",  "Settings",    "settings"),
    ]

    def __init__(self, parent, on_navigate, **kwargs):
        """
        Constructor.
        Args:
            parent:       Parent widget (main window frame)
            on_navigate:  Callback(page_key: str) when nav item clicked
        """
        super().__init__(parent, bg=SURFACE, width=200, **kwargs)
        self.pack_propagate(False)
        self._cb   = on_navigate
        self._btns = {}   # dict: page_key → Button widget
        self._build_sidebar_widgets()
        self._tick()      # start live Nepal time clock

    def _build_sidebar_widgets(self):
        """Private: build all sidebar widgets from top to bottom."""

        # ── Logo area (NO "NepseNotify" text here — it's in the header bar) ──
        lf = tk.Frame(self, bg=SURFACE, pady=16)
        lf.pack(fill="x")
        tk.Label(
            lf, text="NEPSE Alerts",
            bg=SURFACE, fg=ACCENT, font=F_TTL
        ).pack(padx=14, anchor="w")
        tk.Label(
            lf, text="Stock Alert System",
            bg=SURFACE, fg=MUTED, font=F_SM
        ).pack(padx=14, anchor="w")

        tk.Frame(self, bg=BORDER, height=1).pack(fill="x", padx=12)

        # ── Navigation menu ───────────────────────────────────────────────────
        tk.Label(
            self, text="MENU",
            bg=SURFACE, fg=MUTED,
            font=("Segoe UI",8,"bold")
        ).pack(anchor="w", padx=14, pady=(10,3))

        # Loop through NAV list to create buttons
        for icon, label, key in self.NAV:
            btn = tk.Button(
                self,
                text=f"  {icon}  {label}",
                bg=SURFACE, fg=FG,
                font=F_BODY, anchor="w",
                relief="flat", cursor="hand2",
                activebackground=CARD,
                activeforeground=ACCENT,
                command=lambda k=key: self.activate(k),
                padx=6, pady=9
            )
            btn.pack(fill="x", padx=6, pady=1)
            self._btns[key] = btn   # store in dict for later highlighting

        # ── Spacer pushes status section to the bottom ────────────────────────
        tk.Frame(self, bg=SURFACE).pack(fill="both", expand=True)
        tk.Frame(self, bg=BORDER, height=1).pack(fill="x", padx=12)

        # ── Market status ─────────────────────────────────────────────────────
        self._mkt_var = tk.StringVar(value="● Checking...")
        self._mkt_lbl = tk.Label(
            self,
            textvariable=self._mkt_var,
            bg=SURFACE, fg=MUTED,
            font=("Segoe UI",9,"bold"),
            pady=6
        )
        self._mkt_lbl.pack()

        self._detail_var = tk.StringVar(value="")
        tk.Label(
            self,
            textvariable=self._detail_var,
            bg=SURFACE, fg=MUTED,
            font=("Segoe UI",8),
            wraplength=184, justify="center"
        ).pack(pady=(0,3))

        # ── Live Nepal time clock ─────────────────────────────────────────────
        self._clock_var = tk.StringVar(value="")
        tk.Label(
            self,
            textvariable=self._clock_var,
            bg=SURFACE, fg=MUTED,
            font=("Consolas",9)
        ).pack(pady=(0,2))

        # ── Active alert count ────────────────────────────────────────────────
        self._count_var = tk.StringVar(value="0 active alerts")
        tk.Label(
            self,
            textvariable=self._count_var,
            bg=SURFACE, fg=MUTED,
            font=F_SM, pady=2
        ).pack()

        tk.Label(
            self, text="v1.0  •  Free & Open Source",
            bg=SURFACE, fg=MUTED,
            font=("Segoe UI",8), pady=8
        ).pack()

    def _tick(self):
        """Private: update clock and market status every 30 seconds."""
        try:
            now              = nepal_now()
            badge, col, det  = market_status()
            self._clock_var.set(f"NPT {now.strftime('%I:%M %p')}")
            self._mkt_var.set(badge)
            self._mkt_lbl.config(fg=col)
            self._detail_var.set(det)
        except Exception:
            pass
        self.after(MS_SIDEBAR_TICK, self._tick)   # schedule next tick

    def activate(self, key: str):
        """Public: highlight nav button and call navigation callback."""
        for k, btn in self._btns.items():   # loop dict
            btn.config(
                bg=CARD   if k == key else SURFACE,
                fg=ACCENT if k == key else FG
            )
        if self._cb:
            self._cb(key)

    def set_count(self, count: int):
        """Public: update active alert count shown at the bottom."""
        n = int(count)
        self._count_var.set(f"{n} active alert{'s' if n != 1 else ''}")


class DashboardPage(tk.Frame):
    """
    Market dashboard page. Inherits from tk.Frame.
    Automatically loads when the app opens.
    Automatically refreshes every DASH_REFRESH seconds (5 min).
    Shows a market status banner with correct open/closed state.
    """

    def __init__(self, parent, scraper: StockScraper, **kwargs):
        """Constructor. Args: parent, scraper — StockScraper instance."""
        super().__init__(parent, bg=BG, **kwargs)
        self._scraper = scraper
        self._last    = 0.0     # float: timestamp of last successful load
        self._busy    = False   # bool: True while a load is in progress
        self._body    = None    # tk.Frame: scrollable content area
        self._msg     = None    # tk.Label: loading/error message
        self._build_dashboard_layout()

    def _build_dashboard_layout(self):
        """Private: build header, market banner, and scrollable body."""

        # Header row with title and refresh button
        hdr = tk.Frame(self, bg=BG, pady=14)
        hdr.pack(fill="x", padx=24)

        tk.Label(hdr, text="Market Dashboard",
                 bg=BG, fg=FG, font=F_LG).pack(side="left")

        right = tk.Frame(hdr, bg=BG)
        right.pack(side="right")

        self._btn = ttk.Button(
            right, text="Refresh",
            command=self._force_refresh
        )
        self._btn.pack(side="left", padx=(0,10))

        self._ts_var = tk.StringVar(value="")
        tk.Label(
            right, textvariable=self._ts_var,
            bg=BG, fg=MUTED, font=F_SM
        ).pack(side="left")

        # Market status banner — updates every 60s
        self._ban_var = tk.StringVar(value="")
        self._ban_lbl = tk.Label(
            self,
            textvariable=self._ban_var,
            font=("Segoe UI",9,"bold"),
            padx=16, pady=7
        )
        self._ban_lbl.pack(fill="x", padx=24, pady=(0,8))
        self._update_banner()

        # Scrollable content area
        canvas = tk.Canvas(self, bg=BG, highlightthickness=0)
        sb     = ttk.Scrollbar(self, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        canvas.pack(fill="both", expand=True)

        self._body = tk.Frame(canvas, bg=BG)
        bid = canvas.create_window((0,0), window=self._body, anchor="nw")

        self._body.bind(
            "<Configure>",
            lambda e: canvas.configure(scrollregion=canvas.bbox("all"))
        )
        canvas.bind(
            "<Configure>",
            lambda e: canvas.itemconfig(bid, width=e.width)
        )
        # Enable mouse wheel scrolling on dashboard
        bind_mousewheel(self._body, canvas)

        # Initial loading message
        self._msg = tk.Label(
            self._body,
            text="Loading market data...",
            bg=BG, fg=MUTED, font=F_BODY
        )
        self._msg.pack(pady=60)

        # Auto-load immediately on startup
        threading.Thread(target=self._load, daemon=True).start()

        # Start auto-refresh loop
        self._auto_loop()

    def _update_banner(self):
        """Private: update market status banner. Repeats every 60 seconds."""
        badge, col, detail = market_status()
        npt_str = nepal_now().strftime("%I:%M %p")

        bg_map = {GREEN: "#0a2218", YELLOW: "#221e0a", RED: "#220a0a"}
        bg_c   = bg_map.get(col, "#220a0a")

        self._ban_var.set(f"{badge}   {detail}   |   NPT: {npt_str}")
        self._ban_lbl.config(bg=bg_c, fg=col)
        self.after(MS_BANNER_UPDATE, self._update_banner)

    def _auto_loop(self):
        """
        Private: smart refresh loop.
        Checks every 30s if enough time passed to reload dashboard.
        During market hours: reload every 60s for live data.
        Outside market hours: reload every 5 min (data does not change).
        """
        market_open  = self._scraper.is_market_open()
        refresh_secs = DASH_REFRESH if market_open else 300
        if time.time() - self._last >= refresh_secs and not self._busy:
            threading.Thread(target=self._load, daemon=True).start()
        self.after(MS_PRICE_LOOP, self._auto_loop)

    def _force_refresh(self):
        """Private: user clicked Refresh — bypass cache and reload."""
        if not self._busy:
            self._last = 0
            # Show immediate feedback on main thread, then spawn bg load
            try:
                self._btn.config(state="disabled", text="Loading...")
                self._ts_var.set("Refreshing...")
            except Exception:
                pass
            threading.Thread(target=self._load, daemon=True).start()

    def on_show(self):
        """Public: called when dashboard tab is selected — refresh if stale."""
        if time.time() - self._last > DASH_REFRESH and not self._busy:
            threading.Thread(target=self._load, daemon=True).start()

    def _load(self):
        """
        Private: fetch all market data in a background thread and
        rebuild the scrollable content area.
        Uses force_refresh=True to bypass scraper cache.
        """
        if self._busy:
            return
        self._busy = True
        self._last = time.time()

        # These UI updates run from bg thread — schedule on main thread
        def _prep_ui():
            try:
                self._btn.config(state="disabled", text="Loading...")
                self._ts_var.set("Fetching...")
                for w in self._body.winfo_children():
                    w.destroy()
                self._msg = tk.Label(
                    self._body,
                    text="Fetching live market data...",
                    bg=BG, fg=MUTED, font=F_BODY
                )
                self._msg.pack(pady=50)
            except Exception:
                pass
        self.after(0, _prep_ui)
        time.sleep(0.1)  # brief pause for UI to update

        # Whether market is open affects displayed labels
        market_open = self._scraper.is_market_open()

        # ── NEPSE Indices ─────────────────────────────────────────────────────
        try:
            indices = self._scraper.get_nepse_indices()
            if indices:
                try:
                    self._msg.destroy()
                except Exception:
                    pass

                label_prefix = "" if market_open else "Last Session: "
                sec = self._section("NEPSE Indices")
                cf  = tk.Frame(sec, bg=BG)
                cf.pack(fill="x", pady=8)

                for i, (name, data) in enumerate(indices.items()):   # loop dict
                    card = tk.Frame(cf, bg=CARD, padx=16, pady=14)
                    card.grid(row=0, column=i, padx=5, sticky="nsew")
                    cf.columnconfigure(i, weight=1)

                    try:
                        chg = float(
                            str(data.get("Point Change","0")).replace(",","")
                        )
                    except ValueError:
                        chg = 0.0

                    col   = GREEN if chg >= 0 else RED
                    arrow = "▲" if chg >= 0 else "▼"

                    tk.Label(
                        card, text=name[:22],
                        bg=CARD, fg=MUTED, font=F_SM
                    ).pack(anchor="w")
                    tk.Label(
                        card,
                        text=f"{label_prefix}{data.get('Close','N/A')}",
                        bg=CARD, fg=FG, font=F_TTL
                    ).pack(anchor="w", pady=(4,2))
                    tk.Label(
                        card,
                        text=f"{arrow} {data.get('Point Change','')}  ({data.get('% Change','')})",
                        bg=CARD, fg=col, font=F_SM
                    ).pack(anchor="w")
                    tk.Label(
                        card,
                        text=f"Turnover: {data.get('Turnover','N/A')}",
                        bg=CARD, fg=MUTED,
                        font=("Segoe UI",8)
                    ).pack(anchor="w", pady=(2,0))

                # Show market closed notice when not live
                if not market_open:
                    badge, _, detail = market_status()
                    tk.Label(
                        sec,
                        text=f"Market Closed — Showing Last Session Data  |  {detail}",
                        bg=BG, fg=YELLOW, font=F_SM
                    ).pack(anchor="w", pady=(0,4))

        except ConnectionError as e:
            try:
                self._msg.config(
                    text=f"Network error — check your internet connection.\n\n{e}"
                )
            except Exception:
                pass
        except Exception as e:
            try:
                self._msg.config(
                    text=(
                        "Market data unavailable.\n\n"
                        "NEPSE trades Mon–Fri, 11AM–3PM Nepal Time.\n"
                        "Sat & Sun are Nepal weekend — no live data.\n\n"
                        f"Error: {e}"
                    )
                )
            except Exception:
                pass

        # ── Market Summary ────────────────────────────────────────────────────
        try:
            summary = self._scraper.get_market_summary()
            if summary:
                sec  = self._section("Market Summary")
                grid = tk.Frame(sec, bg=BG)
                grid.pack(fill="x", pady=8)
                skip = {"As of"}
                keys = [k for k in summary if k not in skip]

                for i, key in enumerate(keys[:6]):   # loop, max 6 items
                    c = tk.Frame(grid, bg=CARD, padx=14, pady=10)
                    c.grid(row=i//3, column=i%3, padx=5, pady=4, sticky="nsew")
                    grid.columnconfigure(i%3, weight=1)
                    tk.Label(c, text=key, bg=CARD, fg=MUTED,
                             font=F_SM).pack(anchor="w")
                    tk.Label(c, text=summary[key], bg=CARD, fg=FG,
                             font=F_BOLD).pack(anchor="w")

                if "As of" in summary:
                    tk.Label(
                        sec,
                        text=f"As of: {summary['As of']}",
                        bg=BG, fg=MUTED, font=F_SM
                    ).pack(anchor="w")
        except Exception:
            pass   # market summary is optional — silently skip

        # ── Top Gainers & Losers ──────────────────────────────────────────────
        try:
            gainers, losers = self._scraper.get_top_gainers_losers()
            sec = self._section("Top Gainers & Losers")
            tc  = tk.Frame(sec, bg=BG)
            tc.pack(fill="x", pady=8)
            tc.columnconfigure(0, weight=1)
            tc.columnconfigure(1, weight=1)

            for ci, (title, data, color) in enumerate([
                ("Top Gainers", gainers, GREEN),
                ("Top Losers",  losers,  RED)
            ]):
                f = tk.Frame(tc, bg=BG)
                f.grid(
                    row=0, column=ci,
                    padx=(0,6) if ci == 0 else (6,0),
                    sticky="nsew"
                )

                hf = tk.Frame(f, bg=BG)
                hf.pack(fill="x", pady=(0,5))
                tk.Frame(hf, bg=color, width=3).pack(
                    side="left", fill="y", padx=(0,8)
                )
                tk.Label(hf, text=title, bg=BG, fg=color,
                         font=F_BOLD).pack(side="left")

                for s in data[:5]:   # loop — show top 5
                    row = tk.Frame(f, bg=CARD, padx=12, pady=7)
                    row.pack(fill="x", pady=2)
                    tk.Label(row, text=str(s["symbol"]),
                             bg=CARD, fg=ACCENT,
                             font=F_MNB).pack(side="left")
                    tk.Label(row, text=f"{s['%chg']}%",
                             bg=CARD, fg=color,
                             font=F_BOLD).pack(side="right")
                    tk.Label(row, text=f"Rs. {s['ltp']}",
                             bg=CARD, fg=FG,
                             font=F_MONO).pack(side="right", padx=10)
        except Exception:
            pass   # gainers/losers is optional — silently skip

        # Quick Links section removed — user knows where to find data

        # Restore button — must run on main thread
        def _restore():
            try:
                ts = datetime.now().strftime("%I:%M %p")
                self._btn.config(state="normal", text="Refresh")
                self._ts_var.set(f"Updated {ts}")
            except Exception:
                pass
            self._busy = False
        self.after(0, _restore)

    def _section(self, title: str) -> tk.Frame:
        """Private: create a titled section with gold accent bar and divider."""
        f  = tk.Frame(self._body, bg=BG, pady=6)
        f.pack(fill="x", padx=24)

        hf = tk.Frame(f, bg=BG)
        hf.pack(fill="x", pady=(0,3))
        tk.Frame(hf, bg=ACCENT, width=3, height=18).pack(
            side="left", padx=(0,8)
        )
        tk.Label(hf, text=title, bg=BG, fg=FG,
                 font=F_TTL).pack(side="left")

        tk.Frame(f, bg=BORDER, height=1).pack(fill="x", pady=(2,4))
        return f


class LookupPage(tk.Frame):
    """
    Stock Lookup page. Inherits from tk.Frame.
    User types a symbol (e.g. NABIL), clicks Search.
    Shows live/last-close price, OHLCV, sector info, and external links.
    "Set Alert for X" button prefills AlertPage and switches tab.
    """

    def __init__(self, parent, scraper: StockScraper, on_set_alert, **kwargs):
        """
        Constructor.
        Args:
            scraper:       StockScraper instance
            on_set_alert:  Callback(symbol: str, price: float)
        """
        super().__init__(parent, bg=BG, **kwargs)
        self._scraper = scraper
        self._cb      = on_set_alert
        self._result  = {}   # dict: last fetched stock details
        self._build_search_form()

    def _build_search_form(self):
        """Private: build search bar and results container."""
        tk.Label(
            self, text="Stock Lookup",
            bg=BG, fg=FG, font=F_LG,
            pady=16, padx=24
        ).pack(anchor="w")

        # Search card
        card = tk.Frame(self, bg=CARD, padx=22, pady=16)
        card.pack(fill="x", padx=24, pady=(0,14))

        tk.Label(
            card,
            text="Enter a NEPSE stock symbol to view price and details",
            bg=CARD, fg=MUTED, font=F_SM
        ).pack(anchor="w")

        sr = tk.Frame(card, bg=CARD, pady=8)
        sr.pack(fill="x")

        self._sym = tk.StringVar()
        entry = tk.Entry(
            sr, textvariable=self._sym,
            bg=SURFACE, fg=FG, font=F_MNB,
            insertbackground=FG, relief="flat", width=14
        )
        entry.pack(side="left", ipady=9, padx=(0,8))
        entry.bind("<Return>", lambda _: self._search())
        entry.focus_set()

        ttk.Button(sr, text="Search",
                   command=self._search).pack(side="left")

        self._status_var = tk.StringVar(value="")
        tk.Label(
            sr, textvariable=self._status_var,
            bg=CARD, fg=MUTED, font=F_BODY
        ).pack(side="left", padx=12)

        self._area = tk.Frame(self, bg=BG)
        self._area.pack(fill="both", expand=True, padx=24)

    def _search(self):
        """Private: fetch stock details in a background thread."""
        sym = self._sym.get().strip().upper()
        if not sym:
            self._status_var.set("Enter a symbol first")
            return

        self._status_var.set("Searching...")
        for w in self._area.winfo_children():
            w.destroy()

        def _go():
            try:
                d = self._scraper.get_stock_details(sym, force_refresh=True)
                if d is None:
                    self._status_var.set(f"'{sym}' not found on NEPSE")
                    return
                self._result = d
                self._status_var.set("Found")
                self._show(d)
            except ConnectionError:
                self._status_var.set("Network error — check internet")
            except ValueError as e:
                self._status_var.set(str(e))
            except Exception as e:
                self._status_var.set(f"Error: {e}")

        threading.Thread(target=_go, daemon=True).start()

    def _show(self, d: dict):
        """Private: render the stock detail card from a details dict."""
        try:
            ltp  = float(str(d.get("Last Traded Price","0")).replace(",",""))
            prev = float(str(d.get("Prev.Closing","0")).replace(",",""))
            chg  = float(ltp - prev)
            pct  = float(chg / prev * 100) if prev else 0.0
            col  = GREEN if chg >= 0 else RED
            arr  = "▲" if chg >= 0 else "▼"
        except Exception:
            ltp = chg = pct = 0.0
            col = MUTED
            arr = "–"

        card = tk.Frame(self._area, bg=CARD, padx=22, pady=18)
        card.pack(fill="x", pady=(0,10))

        # Top row — symbol (left) and price (right)
        top = tk.Frame(card, bg=CARD)
        top.pack(fill="x")

        L = tk.Frame(top, bg=CARD)
        L.pack(side="left")
        tk.Label(L, text=str(d.get("Symbol","")),
                 bg=CARD, fg=ACCENT,
                 font=("Consolas",20,"bold")).pack(anchor="w")
        tk.Label(L, text=str(d.get("Company fullform","")),
                 bg=CARD, fg=FG, font=F_BODY).pack(anchor="w")
        tk.Label(
            L,
            text=f"Sector: {d.get('Sector','N/A')}   •   Registrar: {d.get('Share Registrar','N/A')}",
            bg=CARD, fg=MUTED, font=F_SM
        ).pack(anchor="w", pady=(4,0))

        R = tk.Frame(top, bg=CARD)
        R.pack(side="right", anchor="ne")

        price_label = (
            "Live Price" if self._scraper.is_market_open() else "Last Close"
        )
        tk.Label(
            R,
            text=f"{price_label}: Rs. {d.get('Last Traded Price','N/A')}",
            bg=CARD, fg=FG,
            font=("Segoe UI",16,"bold")
        ).pack(anchor="e")
        tk.Label(
            R, text=f"{arr} {chg:+.2f}  ({pct:+.2f}%)",
            bg=CARD, fg=col, font=F_TTL
        ).pack(anchor="e")

        tk.Frame(card, bg=BORDER, height=1).pack(fill="x", pady=10)

        # OHLCV stats grid — list of tuples, loop
        stats = [
            ("Open",       d.get("Open",        "N/A")),
            ("High",       d.get("High",         "N/A")),
            ("Low",        d.get("Low",          "N/A")),
            ("Volume",     d.get("Volume",       "N/A")),
            ("Prev Close", d.get("Prev.Closing", "N/A")),
            ("Pt Change",  d.get("Pt Change",    "N/A")),
            ("% Change",   d.get("% Change",     "N/A")),
            ("Updated",    d.get("As of",        "N/A")),
        ]
        grid = tk.Frame(card, bg=CARD)
        grid.pack(fill="x")
        for i, (lbl, val) in enumerate(stats):   # loop
            c = tk.Frame(grid, bg=SURFACE, padx=10, pady=8)
            c.grid(row=i//4, column=i%4, padx=3, pady=3, sticky="nsew")
            grid.columnconfigure(i%4, weight=1)
            tk.Label(c, text=lbl, bg=SURFACE, fg=MUTED,
                     font=F_SM).pack(anchor="w")
            tk.Label(c, text=str(val), bg=SURFACE, fg=FG,
                     font=F_BOLD).pack(anchor="w")

        tk.Frame(card, bg=BORDER, height=1).pack(fill="x", pady=10)

        # External links row
        sym = str(d.get("Symbol",""))
        lr  = tk.Frame(card, bg=CARD)
        lr.pack(fill="x")
        for lbl, url in [
            ("Chart",       f"https://nepsealpha.com/trading/chart?symbol={sym}"),
            ("Merolagani",  f"https://merolagani.com/CompanyDetail.aspx?symbol={sym}"),
            ("Sharesansar", f"https://www.sharesansar.com/company/{sym}"),
        ]:
            tk.Button(
                lr, text=f"  {lbl}",
                bg=SURFACE, fg=BLUE, font=F_SM,
                relief="flat", cursor="hand2", padx=10, pady=5,
                command=lambda u=url: open_url(u)
            ).pack(side="left", padx=(0,6))

        # Set Alert button
        ttk.Button(
            self._area,
            text=f"Set Alert for {sym}",
            command=lambda: self._cb(sym, ltp) if self._cb else None
        ).pack(anchor="w", pady=8)

    def prefill(self, symbol: str):
        """Public: set symbol and auto-trigger search."""
        self._sym.set(str(symbol).upper())
        self._search()


class AlertPage(tk.Frame):
    """
    Set Alert page. Inherits from tk.Frame.
    Live price fetches automatically when user tabs out of symbol field.
    Add Alert button is disabled when Supabase is not connected.
    Alerts are saved to Supabase cloud — accessible from GitHub Actions.
    """

    def __init__(self, parent, scraper: StockScraper,
                 db_ref: list, on_added, **kwargs):
        """
        Constructor.
        Args:
            db_ref:   Mutable list [SupabaseManager] — swappable by Settings
            on_added: Callback() when alert successfully added
        """
        super().__init__(parent, bg=BG, **kwargs)
        self._scraper = scraper
        self._db_ref  = db_ref
        self._cb      = on_added

        # Form field variables
        self._sym   = tk.StringVar()
        self._price = tk.StringVar()
        self._type  = tk.StringVar(value="above")
        self._note  = tk.StringVar()
        self._live  = tk.StringVar(value="")
        self._msg   = tk.StringVar(value="")

        self._build_alert_form()

    def _build_alert_form(self):
        """Private: construct form layout."""
        tk.Label(
            self, text="Set Price Alert",
            bg=BG, fg=FG, font=F_LG,
            pady=16, padx=24
        ).pack(anchor="w")

        # Connection status label
        self._conn_var = tk.StringVar(value="")
        self._conn_lbl = tk.Label(
            self, textvariable=self._conn_var,
            bg=BG, font=("Segoe UI",9,"bold"),
            padx=24, pady=4
        )
        self._conn_lbl.pack(anchor="w")
        self._refresh_conn()

        # Main form card
        card = tk.Frame(self, bg=CARD, padx=26, pady=22)
        card.pack(fill="x", padx=24, pady=8)

        # Symbol field — price auto-fetches on FocusOut
        tk.Label(card, text="Stock Symbol  *",
                 bg=CARD, fg=MUTED, font=F_SM).pack(anchor="w")
        sr = tk.Frame(card, bg=CARD, pady=6)
        sr.pack(fill="x", pady=(0,12))

        entry = tk.Entry(
            sr, textvariable=self._sym,
            bg=SURFACE, fg=FG, font=F_MNB,
            insertbackground=FG, relief="flat", width=14
        )
        entry.pack(side="left", ipady=9, padx=(0,8))
        entry.bind("<FocusOut>", lambda _: self._auto_fetch())

        # Live price display — auto-populated
        tk.Label(
            sr, textvariable=self._live,
            bg=CARD, fg=ACCENT, font=F_MONO
        ).pack(side="left", padx=8)

        # Alert type radio buttons — loop through options
        tk.Label(card, text="Alert Type  *",
                 bg=CARD, fg=MUTED, font=F_SM).pack(anchor="w")
        tr = tk.Frame(card, bg=CARD)
        tr.pack(fill="x", pady=(4,12))
        for lbl, val in [
            ("Price goes ABOVE target", "above"),
            ("Price goes BELOW target", "below")
        ]:
            tk.Radiobutton(
                tr, text=lbl,
                variable=self._type, value=val,
                bg=CARD, fg=FG,
                selectcolor=SURFACE,
                activebackground=CARD,
                activeforeground=ACCENT,
                font=F_BODY
            ).pack(side="left", padx=(0,20))

        # Target price entry
        tk.Label(card, text="Target Price (Rs.)  *",
                 bg=CARD, fg=MUTED, font=F_SM).pack(anchor="w")
        tk.Entry(
            card, textvariable=self._price,
            bg=SURFACE, fg=FG, font=F_MONO,
            insertbackground=FG, relief="flat", width=16
        ).pack(anchor="w", ipady=9, pady=(4,12))

        # Optional note
        tk.Label(card, text="Note  (optional)",
                 bg=CARD, fg=MUTED, font=F_SM).pack(anchor="w")
        tk.Entry(
            card, textvariable=self._note,
            bg=SURFACE, fg=FG, font=F_BODY,
            insertbackground=FG, relief="flat", width=40
        ).pack(anchor="w", ipady=7, pady=(4,16))

        # Submit row — button + status message
        sr2 = tk.Frame(card, bg=CARD)
        sr2.pack(fill="x")
        self._btn = ttk.Button(
            sr2, text="Add Alert to Cloud",
            command=self._submit
        )
        self._btn.pack(side="left")

        self._msg_lbl = tk.Label(
            sr2, textvariable=self._msg,
            bg=CARD, fg=GREEN, font=F_BODY
        )
        self._msg_lbl.pack(side="left", padx=12)

        # Info box explaining how cloud alerts work
        info = tk.Frame(self, bg="#161c2e", padx=18, pady=12)
        info.pack(fill="x", padx=24, pady=8)
        tk.Label(
            info,
            text=(
                "Alert saves to Supabase cloud.\n"
                "GitHub Actions checks every 5 min during market hours.\n"
                "Discord + Gmail sent when price is hit. PC can be OFF."
            ),
            bg="#161c2e", fg=MUTED, font=F_SM,
            justify="left"
        ).pack(anchor="w")

    def _refresh_conn(self):
        """Private: update connection label and enable/disable submit button."""
        db = self._db_ref[0] if self._db_ref else None
        if db and db.is_connected():
            self._conn_var.set("Cloud Connected — alerts sync to Supabase")
            self._conn_lbl.config(fg=GREEN)
            # Enable button when connected
            try:
                self._btn.config(state="normal")
            except AttributeError:
                pass   # button not yet built
        else:
            self._conn_var.set("Not connected to Supabase — go to Settings to connect")
            self._conn_lbl.config(fg=RED)
            # Disable button when not connected
            try:
                self._btn.config(state="disabled")
            except AttributeError:
                pass

    def _auto_fetch(self):
        """Private: auto-fetch live price when user tabs out of symbol field."""
        sym = self._sym.get().strip().upper()
        if not sym:
            return
        self._live.set("Fetching...")

        def _go():
            try:
                p = self._scraper.get_live_price(sym, force_refresh=True)
                if p:
                    label = "Live" if self._scraper.is_market_open() else "Last Close"
                    self._live.set(f"{label}: Rs. {float(p):,.2f}")
                    if not self._price.get():
                        self._price.set(f"{float(p):.2f}")
                else:
                    self._live.set("Symbol not found on NEPSE")
            except ConnectionError:
                self._live.set("Network error")
            except Exception:
                self._live.set("Could not fetch price")

        threading.Thread(target=_go, daemon=True).start()

    def _submit(self):
        """Private: validate form inputs and save alert to Supabase."""
        sym   = self._sym.get().strip().upper()
        atype = self._type.get()
        note  = self._note.get().strip()

        # Validate inputs
        if not sym:
            self._set_msg("Stock symbol is required", RED)
            return
        try:
            target = float(str(self._price.get()).replace(",",""))
        except ValueError:
            self._set_msg("Enter a valid number for target price", RED)
            return
        if target <= 0:
            self._set_msg("Target price must be greater than 0", RED)
            return

        db = self._db_ref[0]
        if not db or not db.is_connected():
            self._set_msg("Not connected to Supabase — check Settings", RED)
            return

        self._btn.config(state="disabled")
        self._set_msg("Validating...", MUTED)

        def _go():
            try:
                # Confirm symbol exists on NEPSE before saving
                p = self._scraper.get_live_price(sym)
                if p is None:
                    self._set_msg(f"'{sym}' not found on NEPSE", RED)
                    self._btn.config(state="normal")
                    return

                db.add_alert(sym, atype, target, note)
                self._set_msg(
                    f"Alert added — {sym} {atype} Rs. {target:,.2f}", GREEN
                )
                # Clear form after success
                self._sym.set("")
                self._price.set("")
                self._note.set("")
                self._live.set("")
                self._btn.config(state="normal")

                if self._cb:
                    self._cb()

            except ValueError as e:
                self._set_msg(str(e), RED)
                self._btn.config(state="normal")
            except RuntimeError as e:
                self._set_msg(f"Database error: {e}", RED)
                self._btn.config(state="normal")
            except Exception as e:
                self._set_msg(f"Error: {e}", RED)
                self._btn.config(state="normal")

        threading.Thread(target=_go, daemon=True).start()

    def _set_msg(self, text: str, color: str):
        """Private: update status message with given color."""
        self._msg.set(str(text))
        self._msg_lbl.config(fg=color)

    def prefill(self, symbol: str, price: float):
        """Public: pre-fill form from LookupPage result."""
        self._sym.set(str(symbol).upper())
        self._price.set(f"{float(price):.2f}")
        label = "Live" if self._scraper.is_market_open() else "Last Close"
        self._live.set(f"{label}: Rs. {float(price):,.2f}")
        self._refresh_conn()


class WatchlistPage(tk.Frame):
    """
    Watchlist page. Inherits from tk.Frame.
    Automatically loads alerts from Supabase on startup.
    Prices update every WATCH_REFRESH seconds (2 min) around the clock.
    When market is closed, column header says "Last Close" not "Live Price".
    No manual refresh needed on app open.
    """

    COLS = ("symbol", "type", "target", "price", "status", "notes")

    def __init__(self, parent, scraper: StockScraper,
                 db_ref: list, **kwargs):
        """Constructor. Args: scraper, db_ref — mutable list [SupabaseManager]."""
        super().__init__(parent, bg=BG, **kwargs)
        self._scraper = scraper
        self._db_ref  = db_ref
        self._busy    = False   # bool: True while price fetch in progress
        self._last_p  = 0.0    # float: timestamp of last price fetch

        # Thread-safe queue: background thread puts results here,
        # main thread reads via _poll_queue() called via after()
        self._q = queue.Queue()

        self._build_treeview()

        # Auto-load alerts on startup (main thread, 500ms delay so UI renders)
        self.after(MS_STARTUP_DELAY, self.refresh)

        # Start price auto-update loop
        self._price_loop()

        # Start polling queue for results from background threads
        self._poll_queue()

    def _build_treeview(self):
        """Private: build header, Treeview with scrollbars, and history box."""

        # Header row
        hdr = tk.Frame(self, bg=BG, pady=14, padx=24)
        hdr.pack(fill="x")
        tk.Label(hdr, text="Watchlist",
                 bg=BG, fg=FG, font=F_LG).pack(side="left")

        right = tk.Frame(hdr, bg=BG)
        right.pack(side="right")
        ttk.Button(
            right, text="Refresh Alerts",
            command=lambda: threading.Thread(
                target=self.refresh, daemon=True).start()
        ).pack(side="left", padx=(0,4))
        ttk.Button(
            right, text="Remove Selected",
            command=self._delete
        ).pack(side="left", padx=(0,4))
        ttk.Button(
            right, text="Clear All",
            command=self._clear
        ).pack(side="left")

        # Status line — shows last update time and market status
        self._upd_var = tk.StringVar(
            value="Loading alerts from cloud..."
        )
        tk.Label(
            self, textvariable=self._upd_var,
            bg=BG, fg=MUTED, font=F_SM, padx=24
        ).pack(anchor="w")

        self._count_var = tk.StringVar(value="")
        tk.Label(
            self, textvariable=self._count_var,
            bg=BG, fg=MUTED, font=F_SM, padx=24
        ).pack(anchor="w")

        # Treeview container with grid layout
        tf = tk.Frame(self, bg=BG, padx=24)
        tf.pack(fill="both", expand=True, pady=6)
        tf.rowconfigure(0, weight=1)
        tf.columnconfigure(0, weight=1)

        self.tree = ttk.Treeview(
            tf,
            columns=self.COLS,
            show="headings",
            selectmode="browse"
        )

        # Column definitions — will update "price" header based on market state
        self._col_defs = {
            "symbol": ("Symbol",      90,  "center"),
            "type":   ("Alert Type",  110, "center"),
            "target": ("Target Rs.",  100, "e"),
            "price":  ("Price",       110, "e"),    # updated dynamically
            "status": ("Status",      130, "center"),
            "notes":  ("Note",        160, "w"),
        }

        # Set headings and column widths using a loop
        for col, (h, w, a) in self._col_defs.items():
            self.tree.heading(col, text=h,
                              command=lambda c=col: self._sort(c))
            self.tree.column(col, width=w, anchor=a, minwidth=40)

        vsb = ttk.Scrollbar(tf, orient="vertical",   command=self.tree.yview)
        hsb = ttk.Scrollbar(tf, orient="horizontal",  command=self.tree.xview)
        self.tree.configure(
            yscrollcommand=vsb.set,
            xscrollcommand=hsb.set
        )

        self.tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")

        # Row colour tags
        self.tree.tag_configure("hit",  foreground=GREEN)
        self.tree.tag_configure("ok",   foreground=FG)
        self.tree.tag_configure("warn", foreground=RED)
        self.tree.tag_configure("odd",  background=CARD)
        self.tree.tag_configure("even", background=SURFACE)

        # Double-click to delete
        self.tree.bind("<Double-1>", lambda e: self._delete())

        # Triggered history section
        tk.Label(
            self, text="Triggered History",
            bg=BG, fg=MUTED, font=F_BOLD,
            padx=24, pady=6
        ).pack(anchor="w")

        self._hist = tk.Text(
            self, height=4,
            bg=SURFACE, fg=MUTED,
            font=("Consolas",9),
            relief="flat",
            state="disabled",
            padx=16, pady=8
        )
        self._hist.pack(fill="x", padx=24, pady=(0,12))

    def _update_price_header(self):
        """Private: set price column header based on market open/closed state."""
        if self._scraper.is_market_open():
            self.tree.heading("price", text="Live Price")
        else:
            self.tree.heading("price", text="Last Close")

    def refresh(self):
        """
        Public: reload alert list from Supabase cloud and populate Treeview.
        Called automatically on startup and after adding/deleting alerts.
        """
        # Clear existing rows
        for item in self.tree.get_children():
            self.tree.delete(item)

        db = self._db_ref[0] if self._db_ref else None
        if not db or not db.is_connected():
            self._count_var.set("Not connected to Supabase — go to Settings")
            self._upd_var.set("")
            return

        try:
            alerts = db.get_all_alerts()   # list of dicts from Supabase
        except RuntimeError as e:
            self._count_var.set(f"Error loading: {e}")
            return
        except Exception as e:
            self._count_var.set(f"Unexpected error: {e}")
            return

        # Update price column header to reflect market state
        self._update_price_header()

        # Populate Treeview — loop through alert list
        for i, a in enumerate(alerts):
            tag  = "odd" if i % 2 == 0 else "even"
            sym  = str(a["symbol"])
            at   = str(a["alert_type"])
            tgt  = float(a.get("target_price") or 0)   # str/None → float
            note = str(a.get("notes") or "")

            self.tree.insert(
                "", "end",
                iid=str(a["id"]),
                values=(
                    sym,
                    "Above" if at == "above" else "Below",
                    f"Rs. {tgt:,.2f}",
                    "Loading...",   # will be updated by _fetch_prices
                    "Pending",
                    note
                ),
                tags=(tag,)
            )

        n = int(len(alerts))
        self._count_var.set(
            f"{n} active alert{'s' if n != 1 else ''} in cloud"
        )
        self._load_hist()

        # Capture Treeview snapshot on main thread BEFORE spawning bg thread
        # _fetch_prices will read self._snapshot (plain Python list, thread-safe)
        self._snapshot = []
        for iid in self.tree.get_children():
            vals = self.tree.item(iid)["values"]
            if vals:
                self._snapshot.append((iid, list(vals)))

        # Now safe to spawn background thread — no tkinter calls inside
        threading.Thread(target=self._fetch_prices, daemon=True).start()

    def _price_loop(self):
        """Private: auto-update prices every WATCH_REFRESH seconds (24/7)."""
        now = time.time()
        if now - self._last_p >= WATCH_REFRESH and not self._busy:
            # Capture snapshot on main thread before bg thread starts
            self._snapshot = []
            for iid in self.tree.get_children():
                vals = self.tree.item(iid)["values"]
                if vals:
                    self._snapshot.append((iid, list(vals)))
            if self._snapshot:
                threading.Thread(target=self._fetch_prices, daemon=True).start()
        self.after(MS_PRICE_LOOP, self._price_loop)   # check again in 30s

    def _fetch_prices(self):
        """
        Background thread: fetch prices and put results in self._q.
        Never calls tkinter directly — main thread reads queue via _poll_queue().
        """
        if self._busy:
            return
        self._busy   = True
        self._last_p = time.time()

        # Read snapshot captured by main thread before this bg thread started
        snapshot = getattr(self, "_snapshot", [])
        if not snapshot:
            self._busy = False
            return

        # Fetch one price per unique symbol — loop through set
        syms = set(str(r[1][0]) for r in snapshot)
        live = {}   # dict: symbol → price
        for sym in syms:
            try:
                p = self._scraper.get_live_price(sym, force_refresh=True)
                live[sym] = float(p) if p else None
            except Exception:
                live[sym] = None

        market_open = self._scraper.is_market_open()

        # Calculate display values for each row (pure Python, no tkinter)
        updates = []
        for iid, vals in snapshot:
            sym  = str(vals[0])
            tlbl = str(vals[1])
            tstr = str(vals[2])
            lp   = live.get(sym)
            try:
                target = float(tstr.replace("Rs.","").replace(",","").strip())
            except ValueError:
                target = 0.0

            if lp is not None:
                ps  = f"Rs. {lp:,.2f}"
                hit = (("Above" in tlbl and lp >= target) or
                       ("Below" in tlbl and lp <= target))
                if hit:
                    st, tag = "TRIGGERED", "hit"
                else:
                    pct = float(abs(lp-target)/target*100) if target else 0.0
                    st, tag = f"{pct:.1f}% away", "ok"
            else:
                ps, st, tag = "N/A", "No data", "warn"

            updates.append((iid, (vals[0],vals[1],vals[2],ps,st,vals[5]), tag))

        ts       = datetime.now().strftime("%I:%M %p")
        note     = "Live" if market_open else "Last Close (market closed)"
        hdr_text = "Live Price" if market_open else "Last Close"
        status   = f"Prices: {note}  •  Updated {ts}  •  Auto every 2 min"

        # Put all results in queue — _poll_queue() on main thread reads this
        self._q.put(("prices", updates, hdr_text, status))

    def _poll_queue(self):
        """
        Main thread: drain the result queue and apply tkinter updates.
        Called every 200ms via after() — completely safe because it
        runs on the main thread inside the tkinter event loop.
        """
        try:
            while True:
                msg = self._q.get_nowait()
                kind = msg[0]
                if kind == "prices":
                    _, updates, hdr_text, status = msg
                    for iid, new_vals, tag in updates:
                        try:
                            self.tree.item(iid, values=new_vals, tags=(tag,))
                        except Exception:
                            pass
                    try:
                        self.tree.heading("price", text=hdr_text)
                        self._upd_var.set(status)
                    except Exception:
                        pass
                    self._busy = False
        except queue.Empty:
            pass
        # Schedule next poll in 200ms (main thread only)
        self.after(MS_POLL_QUEUE, self._poll_queue)

    def _load_hist(self):
        """Private: populate the triggered history text widget."""
        self._hist.config(state="normal")
        self._hist.delete("1.0", "end")

        try:
            db = self._db_ref[0]
            if db and db.is_connected():
                triggered = db.get_triggered_alerts()
                if triggered:
                    for t in triggered:   # loop
                        sym   = str(t["symbol"])
                        atype = str(t["alert_type"])
                        price = float(t.get("target_price") or 0)
                        ts    = str(t.get("triggered_at","N/A"))[:19]
                        self._hist.insert(
                            "end",
                            f"[{ts}]  {sym}  {atype}  Rs.{price:,.2f}\n"
                        )
                else:
                    self._hist.insert("end", "No triggered alerts yet.")
            else:
                self._hist.insert("end", "Not connected to Supabase.")
        except Exception as e:
            self._hist.insert("end", f"Could not load history: {e}")

        self._hist.config(state="disabled")

    def _delete(self):
        """Private: soft-delete the selected alert from Supabase."""
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo(
                "No Selection",
                "Click an alert row first, then click Remove Selected."
            )
            return

        iid = sel[0]
        sym = str(self.tree.item(iid)["values"][0])

        if not messagebox.askyesno(
            "Remove Alert",
            f"Remove the alert for {sym}?\nThis will delete it from Supabase."
        ):
            return

        try:
            self._db_ref[0].delete_alert(int(iid))   # str → int conversion
            self.tree.delete(iid)
            n = int(len(self.tree.get_children()))
            self._count_var.set(
                f"{n} active alert{'s' if n != 1 else ''} in cloud"
            )
        except RuntimeError as e:
            messagebox.showerror("Database Error", str(e))
        except Exception as e:
            messagebox.showerror("Error", str(e))

    def _clear(self):
        """Private: soft-delete ALL active alerts from Supabase."""
        if not messagebox.askyesno(
            "Clear All",
            "Remove ALL active alerts from Supabase?\nThis cannot be undone."
        ):
            return
        try:
            n = self._db_ref[0].clear_all()
            self.refresh()
            messagebox.showinfo("Done", f"Removed {str(int(n))} alert(s).")
        except RuntimeError as e:
            messagebox.showerror("Database Error", str(e))
        except Exception as e:
            messagebox.showerror("Error", str(e))

    def _sort(self, col: str):
        """Private: sort Treeview rows when column heading clicked."""
        items = [
            (self.tree.set(i, col), i)
            for i in self.tree.get_children()
        ]
        items.sort()
        for idx, (_, i) in enumerate(items):
            self.tree.move(i, "", idx)


class SettingsPage(tk.Frame):
    """
    Settings page. Inherits from tk.Frame.
    Uses ConfigManager for file r/w operations (demonstrates file modes).
    Updating Supabase here propagates to all other pages via db_ref list.
    """

    def __init__(self, parent, config: ConfigManager,
                 db_ref: list, notifier_ref: list, **kwargs):
        """
        Constructor.
        Args:
            config:       ConfigManager (handles r/w/a file operations)
            db_ref:       Mutable list [SupabaseManager] — shared with all pages
            notifier_ref: Mutable list [NotificationService] — shared with checker
        """
        super().__init__(parent, bg=BG, **kwargs)
        self._config       = config
        self._db_ref       = db_ref
        self._notifier_ref = notifier_ref

        # Load saved settings — file mode "r"
        saved = self._config.load()
        self._wh  = tk.StringVar(value=saved.get("discord_webhook",    ""))
        self._gs  = tk.StringVar(value=saved.get("gmail_sender",       ""))
        self._gp  = tk.StringVar(value=saved.get("gmail_app_password", ""))
        self._gr  = tk.StringVar(value=saved.get("gmail_recipient",    ""))
        self._su  = tk.StringVar(value=saved.get("supabase_url",       ""))
        self._sk  = tk.StringVar(value=saved.get("supabase_key",       ""))
        self._msg = tk.StringVar(value="")

        self._build_settings_form()

    # ── Private layout helpers ────────────────────────────────────────────────

    def _field(self, parent, label, var, hide=False):
        """Private: create a labelled Entry field."""
        tk.Label(
            parent, text=label,
            bg=CARD, fg=MUTED, font=F_SM
        ).pack(anchor="w", pady=(0,2))
        tk.Entry(
            parent, textvariable=var,
            bg=SURFACE, fg=FG, font=F_BODY,
            insertbackground=FG, relief="flat",
            width=48,
            show="●" if hide else ""
        ).pack(anchor="w", ipady=7, pady=(0,12))

    def _section(self, parent, title):
        """Private: create a titled settings section card."""
        f = tk.Frame(parent, bg=CARD, padx=22, pady=18)
        f.pack(fill="x", padx=24, pady=6)
        tk.Label(f, text=title, bg=CARD, fg=FG,
                 font=F_TTL).pack(anchor="w")
        tk.Frame(f, bg=BORDER, height=1).pack(fill="x", pady=(8,12))
        return f

    def _build_settings_form(self):
        """Private: build scrollable settings page with three sections."""
        tk.Label(
            self, text="Settings",
            bg=BG, fg=FG, font=F_LG,
            pady=16, padx=24
        ).pack(anchor="w")

        canvas = tk.Canvas(self, bg=BG, highlightthickness=0)
        sb     = ttk.Scrollbar(self, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        canvas.pack(fill="both", expand=True)

        body = tk.Frame(canvas, bg=BG)
        bid  = canvas.create_window((0,0), window=body, anchor="nw")
        body.bind(
            "<Configure>",
            lambda e: canvas.configure(scrollregion=canvas.bbox("all"))
        )
        canvas.bind(
            "<Configure>",
            lambda e: canvas.itemconfig(bid, width=e.width)
        )
        # Enable mouse wheel scrolling on settings page
        bind_mousewheel(body, canvas)

        # ── Discord section ───────────────────────────────────────────────────
        d = self._section(body, "Discord Webhook")
        self._field(d, "Webhook URL", self._wh)
        ttk.Button(d, text="Test Discord",
                   command=self._test_discord).pack(anchor="w")

        # ── Gmail section ─────────────────────────────────────────────────────
        g = self._section(body, "Gmail  (App Password)")
        self._field(g, "Sender Email", self._gs)
        self._field(g, "App Password  (16 characters)", self._gp, hide=True)
        self._field(g, "Send Alerts To", self._gr)
        ttk.Button(g, text="Test Gmail",
                   command=self._test_gmail).pack(anchor="w")

        # ── Supabase section ──────────────────────────────────────────────────
        s = self._section(body, "Supabase  (Cloud Database)")
        self._field(s, "Project URL", self._su)
        self._field(s, "Anon Public Key", self._sk, hide=True)

        self._supa_st = tk.StringVar(value="")
        tk.Label(
            s, textvariable=self._supa_st,
            bg=CARD, font=("Segoe UI",9,"bold")
        ).pack(anchor="w", pady=(0,8))
        self._refresh_supa()

        br3 = tk.Frame(s, bg=CARD)
        br3.pack(anchor="w")
        ttk.Button(br3, text="Connect Supabase",
                   command=self._save_supa).pack(side="left", padx=(0,6))
        ttk.Button(br3, text="Test Connection",
                   command=self._test_supa).pack(side="left")

        # ── Single Save All button covers Discord + Gmail credentials ─────────
        tk.Frame(body, bg=BORDER, height=1).pack(fill="x", padx=24, pady=(12,0))
        save_row = tk.Frame(body, bg=BG, padx=24, pady=14)
        save_row.pack(fill="x")
        ttk.Button(save_row, text="💾  Save All Settings",
                   command=self._save).pack(side="left", padx=(0,12))
        tk.Label(save_row, textvariable=self._msg,
                 bg=BG, fg=GREEN, font=F_BODY).pack(side="left")

    def _refresh_supa(self):
        """Private: update the Supabase connection status label."""
        db = self._db_ref[0] if self._db_ref else None
        if db and db.is_connected():
            self._supa_st.set("Status: Connected")
        else:
            self._supa_st.set("Status: Not connected")

    def _save(self):
        """Private: save Discord and Gmail credentials. File mode 'w'."""
        cfg = {
            "discord_webhook":    self._wh.get().strip(),
            "gmail_sender":       self._gs.get().strip(),
            "gmail_app_password": self._gp.get().replace(" ",""),
            "gmail_recipient":    self._gr.get().strip(),
            "supabase_url":       self._su.get().strip(),
            "supabase_key":       self._sk.get().strip(),
        }
        try:
            self._config.save(cfg)   # file mode "w" inside ConfigManager
            # Rebuild NotificationService with updated credentials
            self._notifier_ref[0] = NotificationService(
                discord_webhook    = cfg["discord_webhook"],
                gmail_sender       = cfg["gmail_sender"],
                gmail_app_password = cfg["gmail_app_password"],
                gmail_recipient    = cfg["gmail_recipient"],
            )
            self._msg.set("Settings saved")
            self.after(MS_SAVE_MSG_HIDE, lambda: self._msg.set(""))
        except IOError as e:
            messagebox.showerror("Save Error", str(e))
        except Exception as e:
            messagebox.showerror("Error", str(e))

    def _save_supa(self):
        """Private: connect to Supabase with new credentials and save."""
        url = self._su.get().strip()
        key = self._sk.get().strip()
        if not url or not key:
            messagebox.showwarning("Missing", "Enter both URL and Key.")
            return
        try:
            db = SupabaseManager(url=url, key=key)
            if db.is_connected():
                self._db_ref[0] = db   # update shared reference
                saved = self._config.load()
                saved["supabase_url"] = url
                saved["supabase_key"] = key
                self._config.save(saved)
                self._supa_st.set("Status: Connected")
                self._msg.set("Supabase connected and saved")
                self.after(MS_SAVE_MSG_HIDE, lambda: self._msg.set(""))
            else:
                self._supa_st.set("Status: Connection failed")
                messagebox.showerror(
                    "Failed",
                    "Could not connect. Check your URL and Key."
                )
        except Exception as e:
            messagebox.showerror("Supabase Error", str(e))

    def _test_supa(self):
        """Private: test Supabase connection in background thread."""
        def _go():
            try:
                db = SupabaseManager(
                    url=self._su.get().strip(),
                    key=self._sk.get().strip()
                )
                if db.is_connected():
                    n = len(db.get_all_alerts())
                    messagebox.showinfo(
                        "Connected",
                        f"Supabase connected!\nFound {n} active alert(s)."
                    )
                else:
                    messagebox.showerror(
                        "Failed", "Could not connect. Check URL and Key."
                    )
            except Exception as e:
                messagebox.showerror("Error", str(e))
        threading.Thread(target=_go, daemon=True).start()

    def _test_discord(self):
        """Private: send a test Discord message in background thread."""
        wh = self._wh.get().strip()
        if not wh:
            messagebox.showwarning("Missing", "Enter webhook URL first.")
            return
        def _go():
            try:
                n = NotificationService(discord_webhook=wh)
                if n.send_discord("TEST", "NepseNotify — Discord is working!"):
                    messagebox.showinfo("Success", "Check your Discord channel!")
            except Exception as e:
                messagebox.showerror("Discord Error", str(e))
        threading.Thread(target=_go, daemon=True).start()

    def _test_gmail(self):
        """Private: send a test Gmail in background thread."""
        gs = self._gs.get().strip()
        gp = self._gp.get().replace(" ","")
        gr = self._gr.get().strip()
        if not all([gs, gp, gr]):
            messagebox.showwarning("Missing", "Fill all three Gmail fields first.")
            return
        def _go():
            try:
                n = NotificationService(
                    gmail_sender=gs,
                    gmail_app_password=gp,
                    gmail_recipient=gr
                )
                if n.send_gmail("TEST", "NepseNotify — Gmail is working!"):
                    messagebox.showinfo("Success", f"Test email sent to {gr}!")
            except Exception as e:
                messagebox.showerror("Gmail Error", str(e))
        threading.Thread(target=_go, daemon=True).start()


class NepseNotifyApp(tk.Tk):
    """
    Main application window. Inherits from tk.Tk — it IS the window itself.

    Responsibilities:
      - Creates all service instances (StockScraper, ConfigManager, etc.)
      - Creates all 5 page frames and stores them in self._pages dict
      - Registers WM_DELETE_WINDOW for clean shutdown (no error on close)
      - Starts background alert checker thread
      - Routes navigation between pages

    Usage:
        app = NepseNotifyApp()
        app.mainloop()
    """

    def __init__(self):
        """
        Constructor — sets up window, loads config, creates all services
        and page frames, registers shutdown handler, starts checker thread.
        """
        super().__init__()
        self.title("NepseNotify — NEPSE Stock Alert System")
        self.geometry("1080x700")
        self.minsize(860, 560)
        self.configure(bg=BG)

        # Flag to signal background threads to stop on close
        self._running = True

        # ── Register clean shutdown handler ───────────────────────────────────
        # This prevents the ugly KeyboardInterrupt/TclError on window close
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        # ── Service objects (OOP composition pattern) ─────────────────────────
        self._scraper = StockScraper()
        self._config  = ConfigManager()

        # Load saved config — file mode "r" inside ConfigManager
        saved = self._config.load()

        # Supabase cloud database connection
        self._db = SupabaseManager(
            url=saved.get("supabase_url",""),
            key=saved.get("supabase_key","")
        )
        # Mutable list — allows SettingsPage to swap the instance
        self._db_ref = [self._db]

        # Notification service (Discord + Gmail)
        self._notifier = NotificationService(
            discord_webhook    = saved.get("discord_webhook",    ""),
            gmail_sender       = saved.get("gmail_sender",       ""),
            gmail_app_password = saved.get("gmail_app_password", ""),
            gmail_recipient    = saved.get("gmail_recipient",    ""),
        )
        # Mutable list — allows SettingsPage to rebuild with new credentials
        self._notifier_ref = [self._notifier]

        # Build UI
        self._apply_styles()
        self._build_main_window()

        # Start background alert checker
        self._start_checker()

    def _on_close(self):
        """
        Private: clean shutdown handler.
        Called when user clicks the X button or presses Alt+F4.
        Sets _running=False to stop background threads, then destroys window.
        This prevents KeyboardInterrupt and TclError on exit.
        """
        self._running = False
        try:
            self.destroy()
        except Exception:
            pass

    def _apply_styles(self):
        """Private: configure ttk widget styles for the dark theme."""
        s = ttk.Style(self)
        s.theme_use("clam")
        s.configure(
            ".", background=BG, foreground=FG,
            font=F_BODY, borderwidth=0
        )
        s.configure(
            "TButton",
            background=ACCENT, foreground=BG,
            font=F_BOLD, relief="flat", padding=(12,6)
        )
        s.map("TButton", background=[
            ("active",   "#d4a017"),
            ("disabled", MUTED)
        ])
        s.configure(
            "TScrollbar",
            background=SURFACE, troughcolor=BG,
            borderwidth=0, arrowcolor=MUTED
        )
        s.configure(
            "Treeview",
            background=SURFACE, foreground=FG,
            fieldbackground=SURFACE, rowheight=28,
            borderwidth=0, font=F_BODY
        )
        s.configure(
            "Treeview.Heading",
            background=CARD, foreground=ACCENT,
            font=F_BOLD, relief="flat"
        )
        s.map("Treeview",
              background=[("selected", BORDER)],
              foreground=[("selected", ACCENT)])

    def _build_main_window(self):
        """Private: build header bar, sidebar, page container, status bar."""

        # ── Top header bar ────────────────────────────────────────────────────
        # "NepseNotify" appears ONCE here — not in sidebar
        hdr = tk.Frame(self, bg=SURFACE, height=50)
        hdr.pack(fill="x", side="top")
        hdr.pack_propagate(False)

        tk.Label(
            hdr, text="NepseNotify",
            bg=SURFACE, fg=ACCENT, font=F_LOGO,
            padx=16
        ).pack(side="left", pady=10)

        # Cloud connection status — top right
        self._cloud_var = tk.StringVar(
            value="Cloud Connected" if self._db.is_connected()
            else "Cloud Disconnected"
        )
        self._cloud_lbl = tk.Label(
            hdr,
            textvariable=self._cloud_var,
            bg=SURFACE,
            fg=GREEN if self._db.is_connected() else RED,
            font=F_SM
        )
        self._cloud_lbl.pack(side="right", padx=16)

        # ── Main content area ─────────────────────────────────────────────────
        main = tk.Frame(self, bg=BG)
        main.pack(fill="both", expand=True)

        # Sidebar on the left
        self._sidebar = Sidebar(main, on_navigate=self._navigate)
        self._sidebar.pack(side="left", fill="y")

        # Thin vertical separator
        tk.Frame(main, bg=BORDER, width=1).pack(side="left", fill="y")

        # Page container takes all remaining space
        self._container = tk.Frame(main, bg=BG)
        self._container.pack(fill="both", expand=True)

        # ── Create all page instances ─────────────────────────────────────────
        self._pages = {
            "dashboard": DashboardPage(
                self._container,
                scraper=self._scraper
            ),
            "lookup": LookupPage(
                self._container,
                scraper=self._scraper,
                on_set_alert=self._go_alert
            ),
            "alert": AlertPage(
                self._container,
                scraper=self._scraper,
                db_ref=self._db_ref,
                on_added=self._on_added
            ),
            "watchlist": WatchlistPage(
                self._container,
                scraper=self._scraper,
                db_ref=self._db_ref
            ),
            "settings": SettingsPage(
                self._container,
                config=self._config,
                db_ref=self._db_ref,
                notifier_ref=self._notifier_ref
            ),
        }

        # ── Status bar at the bottom ──────────────────────────────────────────
        sb = tk.Frame(self, bg=SURFACE, height=28)
        sb.pack(fill="x", side="bottom")
        sb.pack_propagate(False)

        self._status_var = tk.StringVar(value="Ready")
        tk.Label(
            sb, textvariable=self._status_var,
            bg=SURFACE, fg=MUTED, font=F_SM,
            padx=12
        ).pack(side="left", pady=4)

        tk.Label(
            sb,
            text="Data: Sharesansar & Merolagani  •  Alerts: Supabase Cloud",
            bg=SURFACE, fg=MUTED, font=F_SM, padx=12
        ).pack(side="right", pady=4)

        # ── Show dashboard first ──────────────────────────────────────────────
        self._navigate("dashboard")
        self._sidebar.activate("dashboard")

        # Start periodic alert count refresh
        self._refresh_count()

    def _navigate(self, key: str):
        """Private: show the selected page and hide all others."""
        for k, page in self._pages.items():
            if k == key:
                page.pack(fill="both", expand=True)
                # Trigger stale-check when switching to dashboard
                if k == "dashboard" and hasattr(page, "on_show"):
                    page.on_show()
            else:
                page.pack_forget()
        self._status_var.set(key.title())

    def _go_alert(self, symbol: str, price: float):
        """Private: prefill AlertPage from LookupPage and switch to it."""
        self._pages["alert"].prefill(str(symbol), float(price))
        self._navigate("alert")
        self._sidebar.activate("alert")

    def _on_added(self):
        """Private: called after an alert is successfully added."""
        self._pages["watchlist"].refresh()
        self._refresh_count()
        show_toast(self, "Alert added to cloud", "success")

    def _refresh_count(self):
        """Private: update sidebar alert count every 60 seconds."""
        if not self._running:
            return
        db = self._db_ref[0]
        if db and db.is_connected():
            try:
                self._sidebar.set_count(len(db.get_all_alerts()))
            except Exception:
                pass
        self.after(MS_COUNT_REFRESH, self._refresh_count)

    def _start_checker(self):
        """
        Private: start background thread that checks alerts every 5 min.
        STRICTLY only runs during NEPSE trading hours: Mon-Fri, 11AM-3PM NPT.
        Watchlist price updates run separately (24/7) in WatchlistPage.
        """
        def _loop():
            last_check = 0.0
            while self._running:   # stop when _on_close sets _running=False
                try:
                    now     = nepal_now()
                    weekday = now.weekday()
                    hour    = now.hour

                    # Only fire during NEPSE trading hours
                    in_trading_hours = (
                        weekday in TRADING_DAYS and
                        OPEN_HOUR <= hour < CLOSE_HOUR
                    )

                    if in_trading_hours and (time.time() - last_check >= 300):
                        last_check = time.time()
                        self._check()

                except Exception:
                    pass   # never crash the background thread

                time.sleep(30)   # check every 30s whether to run

        threading.Thread(target=_loop, daemon=True).start()

    def _check(self):
        """
        Private: check all cloud alerts against fresh live prices.
        Only called during NEPSE trading hours (Mon-Fri, 11AM-3PM NPT).
        Uses force_refresh=True to bypass scraper cache.
        Sends notifications and marks triggered alerts in Supabase.
        """
        db = self._db_ref[0]
        if not db or not db.is_connected():
            return

        try:
            alerts = db.get_all_alerts()   # list of dicts
        except Exception:
            return

        if not alerts:
            return

        # Collect unique symbols using set (avoids duplicate price fetches)
        syms = set(str(a["symbol"]) for a in alerts)
        live = {}   # dict: symbol → float price

        for sym in syms:   # loop
            try:
                p = self._scraper.get_live_price(sym, force_refresh=True)
                live[sym] = float(p) if p else None
            except ConnectionError:
                live[sym] = None
            except Exception:
                live[sym] = None

        notifier = self._notifier_ref[0]

        for a in alerts:   # loop
            aid   = int(a["id"])            # explicit int conversion
            sym   = str(a["symbol"])
            atype = str(a["alert_type"])
            tgt   = float(a.get("target_price") or 0)   # explicit float
            lp    = live.get(sym)

            if lp is None:
                continue

            hit = (
                (atype == "above" and lp >= tgt) or
                (atype == "below" and lp <= tgt)
            )

            if hit:
                msg = (
                    f"NEPSE Alert: {sym} hit Rs. {lp:,.2f} — "
                    f"{atype} target Rs. {tgt:,.2f}"
                )
                # Send Discord + Gmail
                try:
                    notifier.send_all(sym, msg)
                except Exception:
                    pass

                # Mark as triggered in Supabase
                try:
                    db.mark_triggered(aid)
                except Exception:
                    pass

                # Append to local log — file mode "a"
                try:
                    self._config.log_alert(sym, atype, tgt, lp)
                except Exception:
                    pass

                # UI updates MUST run on main thread via .after()
                self.after(
                    0,
                    lambda m=msg: show_toast(self, m, "success")
                )
                self.after(0, self._pages["watchlist"].refresh)
                self.after(0, self._refresh_count)


# ── Entry point ───────────────────────────────────────────────────────────────
if __name__ == "__main__":
    try:
        app = NepseNotifyApp()
        app.mainloop()
    except KeyboardInterrupt:
        pass   # clean exit if user presses Ctrl+C in terminal