"""
supabase_manager.py — Cloud Database Module for NepseNotify
SupabaseManager class connects to Supabase and stores alerts in the cloud.

Why cloud storage?
  If we stored alerts only on your PC (local database), GitHub Actions
  running on GitHub's server could not see them — it has no access to
  your PC's files. Supabase is an online database that both your PC
  (gui.py) and GitHub's server (checker.py) can read and write.

═══════════════════════════════════════════════════════════════
CLO COVERAGE
═══════════════════════════════════════════════════════════════

CLO 1 — Python + Cloud Database:
  • Connects to Supabase PostgreSQL cloud database
  • Alerts added in gui.py are immediately visible to checker.py on GitHub
  • Credentials loaded from environment variables (GitHub Secrets) or config

CLO 2 — Variables and Data Types:
  • str  : symbol, alert_type, URL, key, error messages
  • float: target_price (explicit conversion in add_alert)
  • int  : alert_id (explicit conversion in delete_alert, mark_triggered)
  • bool : is_active, is_triggered fields in database
  • dict : each database row returned as a Python dictionary
  • list : get_all_alerts() returns a list of dicts

CLO 3 — Loops and Flow Control:
  • list comprehension in get_all_alerts()    → converts rows to dicts
  • list comprehension in get_triggered_alerts() → converts rows to dicts
  • if/else in __init__() → checks if library is installed and credentials exist

CLO 4 — Functions and Methods:
  • __init__()            : constructor, reads credentials, connects
  • _connect()            : private, attempts Supabase connection
  • _require()            : private, raises error if not connected
  • is_connected()        : public, returns True/False
  • add_alert()           : public, inserts new alert row
  • get_all_alerts()      : public, returns list of active alerts
  • get_triggered_alerts(): public, returns last 50 triggered alerts
  • delete_alert(id)      : public, soft-deletes one alert
  • mark_triggered(id)    : public, marks alert as hit
  • clear_all()           : public, soft-deletes all active alerts

CLO 5 — Exception Handling:
  • ValueError  → raised for empty symbol or bad alert_type
  • RuntimeError → raised when not connected or database query fails
  • Exception   → broad catch in _connect() to handle library errors

CLO 6 — Object-Oriented Programming:
  • SupabaseManager class with __init__ constructor
  • TABLE class constant shared by all instances
  • Private methods (_connect, _require) for internal logic
  • Public methods for all database operations
  • Mutable list pattern [db] used in gui.py for easy instance swapping
"""

import os
from datetime import datetime

try:
    from supabase import create_client
    SUPABASE_AVAILABLE = True
except ImportError:
    SUPABASE_AVAILABLE = False


class SupabaseManager:
    """
    Manages all Supabase cloud database operations for NepseNotify.
    Reads credentials from constructor args or environment variables.

    Usage:
        db = SupabaseManager(url="https://x.supabase.co", key="eyJ...")
        db.add_alert("NABIL", "above", 530.0)
        alerts = db.get_all_alerts()
    """

    TABLE = "alerts"

    def __init__(self, url: str = "", key: str = ""):
        """
        Constructor — connects to Supabase using URL and anon key.
        Falls back to SUPABASE_URL / SUPABASE_KEY environment variables
        (used by GitHub Actions via repository secrets).
        """
        self.url       = str(url).strip() or str(os.environ.get("SUPABASE_URL", ""))
        self.key       = str(key).strip() or str(os.environ.get("SUPABASE_KEY", ""))
        self.client    = None
        self.connected = False
        self._error    = ""
        self._connect()

    def _connect(self):
        """Private: attempt connection to Supabase."""
        if not SUPABASE_AVAILABLE:
            self._error = "supabase library not installed — run: pip install supabase"
            return
        if not self.url or not self.key:
            self._error = "SUPABASE_URL and SUPABASE_KEY are required"
            return
        try:
            self.client    = create_client(self.url, self.key)
            self.connected = True
        except Exception as e:
            self._error = str(e)

    def _require(self):
        """Private: raise RuntimeError if not connected."""
        if not self.connected:
            raise RuntimeError(f"Supabase not connected: {self._error}")

    def is_connected(self) -> bool:
        """Returns True if connected to Supabase."""
        return bool(self.connected)

    def add_alert(
        self,
        symbol:       str,
        alert_type:   str,
        target_price: float,
        notes:        str = ""
    ) -> dict:
        """
        Insert a new alert. Returns the created row as a dict.

        Raises:
            ValueError   — invalid inputs
            RuntimeError — not connected or DB error
        """
        self._require()

        # Input validation + type conversion
        if not symbol:
            raise ValueError("Symbol cannot be empty")
        symbol       = str(symbol).strip().upper()
        alert_type   = str(alert_type).strip().lower()
        target_price = float(target_price)   # explicit float conversion

        valid_types = {"above", "below"}   # set for O(1) lookup
        if alert_type not in valid_types:
            raise ValueError(f"alert_type must be 'above' or 'below'")
        if target_price <= 0:
            raise ValueError(f"target_price must be > 0, got {target_price}")

        row = {
            "symbol":       symbol,
            "alert_type":   alert_type,
            "target_price": target_price,
            "notes":        str(notes or ""),
            "is_active":    True,
            "is_triggered": False,
        }

        try:
            resp = self.client.table(self.TABLE).insert(row).execute()
            if resp.data:
                return dict(resp.data[0])
            raise RuntimeError("No data returned from Supabase insert")
        except (ValueError, RuntimeError):
            raise
        except Exception as e:
            raise RuntimeError(f"add_alert failed: {e}") from e

    def get_all_alerts(self) -> list:
        """
        Returns list of dicts — all active, non-triggered alerts.
        Ordered newest first.
        """
        self._require()
        try:
            resp = (
                self.client.table(self.TABLE)
                .select("*")
                .eq("is_active",    True)
                .eq("is_triggered", False)
                .order("created_at", desc=True)
                .execute()
            )
            # Loop: convert each Supabase row → plain dict
            return [dict(row) for row in (resp.data or [])]
        except Exception as e:
            raise RuntimeError(f"get_all_alerts failed: {e}") from e

    def get_triggered_alerts(self) -> list:
        """Returns list of dicts — last 50 triggered alerts, newest first."""
        self._require()
        try:
            resp = (
                self.client.table(self.TABLE)
                .select("*")
                .eq("is_triggered", True)
                .order("triggered_at", desc=True)
                .limit(50)
                .execute()
            )
            return [dict(row) for row in (resp.data or [])]
        except Exception as e:
            raise RuntimeError(f"get_triggered_alerts failed: {e}") from e

    def delete_alert(self, alert_id: int) -> bool:
        """
        Soft-delete an alert (marks is_active=False).
        Returns True if successful.
        """
        self._require()
        alert_id = int(alert_id)   # explicit int conversion
        try:
            resp = (
                self.client.table(self.TABLE)
                .update({"is_active": False})
                .eq("id", alert_id)
                .execute()
            )
            return bool(resp.data)
        except Exception as e:
            raise RuntimeError(f"delete_alert failed: {e}") from e

    def mark_triggered(self, alert_id: int) -> bool:
        """
        Mark alert as triggered — sets is_triggered=True, is_active=False,
        and records triggered_at timestamp.
        """
        self._require()
        alert_id = int(alert_id)   # explicit int conversion
        try:
            resp = (
                self.client.table(self.TABLE)
                .update({
                    "is_triggered": True,
                    "is_active":    False,
                    "triggered_at": datetime.now().isoformat(),
                })
                .eq("id", alert_id)
                .execute()
            )
            return bool(resp.data)
        except Exception as e:
            raise RuntimeError(f"mark_triggered failed: {e}") from e

    def clear_all(self) -> int:
        """
        Soft-delete all active alerts.
        Returns count of alerts cleared.
        """
        self._require()
        try:
            resp = (
                self.client.table(self.TABLE)
                .update({"is_active": False})
                .eq("is_active", True)
                .execute()
            )
            return int(len(resp.data or []))   # explicit int conversion
        except Exception as e:
            raise RuntimeError(f"clear_all failed: {e}") from e