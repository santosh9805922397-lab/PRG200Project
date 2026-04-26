"""
checker.py — GitHub Actions Alert Checker for NepseNotify
Runs automatically every 5 minutes on GitHub's servers during NEPSE hours.
Your PC does NOT need to be on — GitHub provides the computer for free.

How it works:
  1. GitHub Actions wakes up a fresh Ubuntu computer
  2. Downloads your code from the GitHub repository
  3. Installs Python packages (requests, supabase etc.)
  4. Runs this file (checker.py)
  5. The computer shuts down
  This repeats every 5 minutes during Mon-Fri 11AM-3PM Nepal Time.

═══════════════════════════════════════════════════════════════
CLO COVERAGE
═══════════════════════════════════════════════════════════════

CLO 1 — Python + Cloud + Automation:
  • Reads credentials from GitHub Secrets (environment variables)
  • Connects to Supabase to read your alerts
  • Scrapes live prices from Sharesansar
  • Sends Discord + Gmail notifications automatically

CLO 2 — Variables and Data Types:
  • str  : symbol, alert_type, environment variable values
  • float: target price, live price, percentage difference
  • int  : alert_id (explicit conversion), triggered_count
  • bool : triggered (True/False based on price comparison)
  • dict : each alert from Supabase is a dict
  • set  : symbols — unique stock symbols to avoid fetching same price twice

CLO 3 — Loops and Flow Control:
  • for sym in symbols    → fetches price for each unique symbol
  • for alert in alerts   → checks each alert against live price
  • if/elif for above/below alert type comparison
  • if not triggered → prints how far away the price is

CLO 4 — Functions and Methods:
  • is_nepse_open() → checks if current Nepal time is within trading hours
  • run()           → main function: connects, fetches, checks, notifies

CLO 5 — Exception Handling:
  • try/except around notifier.send_all() → notification failure does not stop checks
  • try/except around db.mark_triggered() → DB failure does not stop checks
  • try/except around scraper price fetch → one bad symbol does not stop others

CLO 6 — Object-Oriented Programming:
  • Uses StockScraper class from scraper.py
  • Uses NotificationService class from alerts.py
  • Uses SupabaseManager class from supabase_manager.py
  • Demonstrates how classes from different files work together

NEPSE Schedule (as per new government policy):
  Trading Days : Monday to Friday (Mon=0 Fri=4 in Python weekday numbering)
  Trading Hours: 11:00 AM to 3:00 PM Nepal Time (UTC+5:45)
  Weekend      : Saturday(5) and Sunday(6) — no checks on these days
"""

import os
from datetime import datetime, timezone, timedelta

from scraper          import StockScraper
from alerts           import NotificationService
from supabase_manager import SupabaseManager


# ── NEPSE schedule constants ──────────────────────────────────────────────────
NEPAL_TZ     = timezone(timedelta(hours=5, minutes=45))
TRADING_DAYS = {0, 1, 2, 3, 4}   # Mon=0 Tue=1 Wed=2 Thu=3 Fri=4
OPEN_HOUR    = 11
CLOSE_HOUR   = 15


def is_nepse_open() -> bool:
    """
    Returns True if NEPSE is currently open for trading.
    NEPSE: Monday to Friday, 11AM to 3PM Nepal Time (UTC+5:45).
    Saturday and Sunday are Nepal weekend — always returns False.
    """
    now     = datetime.now(NEPAL_TZ)
    weekday = now.weekday()   # Mon=0 ... Sun=6

    if weekday not in TRADING_DAYS:
        print(f"Not a trading day: {now.strftime('%A')} — Nepal weekend")
        return False

    open_t  = now.replace(hour=OPEN_HOUR,  minute=0, second=0, microsecond=0)
    close_t = now.replace(hour=CLOSE_HOUR, minute=0, second=0, microsecond=0)

    if not (open_t <= now < close_t):
        print(f"Market closed. Nepal time: {now.strftime('%H:%M %p')}")
        return False

    return True


def run():
    """
    Main checker function.
    1. Checks if NEPSE is open — exits if not.
    2. Connects to Supabase — exits if fails.
    3. Fetches all active alerts.
    4. Gets live price for each unique symbol.
    5. Sends Discord + Gmail for any triggered alert.
    6. Marks triggered alerts in Supabase.
    """
    sep = "=" * 50
    print(f"\n{sep}")
    print(f"NepseNotify Checker")
    print(f"Run time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(sep)

    # Step 1 — check market hours
    if not is_nepse_open():
        print("NEPSE closed — nothing to do.")
        return

    print("NEPSE OPEN — checking alerts...")

    # Step 2 — load credentials from GitHub Secrets (environment variables)
    supabase_url    = str(os.environ.get("SUPABASE_URL",    ""))
    supabase_key    = str(os.environ.get("SUPABASE_KEY",    ""))
    discord_webhook = str(os.environ.get("DISCORD_WEBHOOK", ""))
    gmail_sender    = str(os.environ.get("GMAIL_SENDER",    ""))
    gmail_password  = str(os.environ.get("GMAIL_PASSWORD",  ""))
    gmail_recipient = str(os.environ.get("GMAIL_RECIPIENT", ""))

    # Step 3 — connect to Supabase
    db = SupabaseManager(url=supabase_url, key=supabase_key)
    if not db.is_connected():
        print("ERROR: Cannot connect to Supabase — check repository secrets.")
        return
    print("Supabase connected")

    # Step 4 — build services
    scraper  = StockScraper()
    notifier = NotificationService(
        discord_webhook    = discord_webhook,
        gmail_sender       = gmail_sender,
        gmail_app_password = gmail_password,
        gmail_recipient    = gmail_recipient,
    )

    # Step 5 — fetch active alerts
    try:
        alerts = db.get_all_alerts()   # list of dicts
    except Exception as e:
        print(f"ERROR fetching alerts: {e}")
        return

    if not alerts:
        print("No active alerts in Supabase.")
        return

    print(f"Found {len(alerts)} active alert(s)")

    # Step 6 — get unique symbols using set (avoids duplicate price fetches)
    symbols     = set(str(a["symbol"]) for a in alerts)
    live_prices = {}   # dict: symbol → float price

    for sym in symbols:   # loop through unique symbols
        try:
            price = scraper.get_live_price(sym)
            live_prices[sym] = float(price) if price else None
            print(f"  {sym}: Rs. {price}")
        except Exception as e:
            print(f"  {sym}: fetch error — {e}")
            live_prices[sym] = None

    # Step 7 — check each alert against live price
    triggered_count = 0

    for alert in alerts:   # loop through list of alert dicts
        alert_id   = int(alert["id"])                     # str → int
        symbol     = str(alert["symbol"])
        alert_type = str(alert["alert_type"])
        target     = float(alert.get("target_price") or 0)  # → float
        live       = live_prices.get(symbol)

        if live is None:
            continue

        # Check trigger condition
        triggered = (
            (alert_type == "above" and live >= target) or
            (alert_type == "below" and live <= target)
        )

        if triggered:
            triggered_count += 1
            msg = (
                f"NEPSE Alert: {symbol} hit Rs. {live:,.2f} — "
                f"{alert_type} your target Rs. {target:,.2f}"
            )
            print(f"\nTRIGGERED: {msg}")

            # Send notifications
            try:
                results = notifier.send_all(symbol, msg)
                print(f"Notifications: {results}")
            except Exception as e:
                print(f"Notification error: {e}")

            # Mark as triggered in Supabase
            try:
                db.mark_triggered(alert_id)
                print(f"Alert #{str(alert_id)} marked triggered")
            except Exception as e:
                print(f"DB update error: {e}")

        else:
            pct = float(abs(live - target) / target * 100) if target else 0.0
            print(f"  {symbol}: {pct:.1f}% away from target")

    print(f"\nDone. {triggered_count} alert(s) triggered.")
    print(f"{sep}\n")


if __name__ == "__main__":
    run()