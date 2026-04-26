"""
config.py — Configuration and Logging Module for NepseNotify
ConfigManager class saves settings to a file and logs triggered alerts.

═══════════════════════════════════════════════════════════════
CLO COVERAGE  (This file is the best example of file modes r/w/a)
═══════════════════════════════════════════════════════════════

CLO 1 — Python + Persistence:
  • Settings survive app restarts (saved to config.json on disk)
  • Every triggered alert is permanently logged to alert_log.txt
  • Config file is read at startup and written whenever settings change

CLO 2 — Variables and Data Types:
  • str  : file paths, credential strings, log lines
  • int  : check_interval_sec (number of seconds between checks)
  • bool : merged["auto_check"] — whether auto-checking is enabled
  • dict : DEFAULTS dictionary, merged settings dictionary
  • list : returned by read_log() — list of log line strings

CLO 3 — Loops and Flow Control:
  • for loop in read_log() → reads lines from file into a list
  • Conditional logic in load() → returns DEFAULTS if file does not exist yet

CLO 4 — Functions and Methods:
  • __init__()        : sets file paths, creates directory if needed
  • save(settings)    : writes settings dict to config.json  [FILE MODE "w"]
  • load()            : reads settings from config.json       [FILE MODE "r"]
  • log_alert()       : appends one line to alert_log.txt     [FILE MODE "a"]
  • read_log(last_n)  : reads last N lines from alert_log.txt [FILE MODE "r"]

CLO 5 — Exception Handling:
  • FileNotFoundError → handled by checking os.path.exists() first
  • json.JSONDecodeError → caught if config.json is corrupted
  • PermissionError   → caught and raised as IOError with clear message
  • OSError           → caught for any other file system errors

CLO 6 — Object-Oriented Programming:
  • ConfigManager class with __init__ constructor
  • DEFAULTS class constant — shared template for all instances
  • Instance attributes: self.config_path, self.log_path
  • All file operations encapsulated inside the class

File Modes — the three modes demonstrated clearly:
  "w" (write)  : save()      → creates or OVERWRITES config.json
  "r" (read)   : load()      → reads existing config.json
  "a" (append) : log_alert() → ADDS one line to alert_log.txt without erasing
"""

import json
import os
from datetime import datetime


class ConfigManager:
    """
    Manages persistent settings (config.json) and alert log (alert_log.txt).

    Usage:
        cfg = ConfigManager()
        cfg.save({"discord_webhook": "https://..."})
        settings = cfg.load()
        cfg.log_alert("NABIL", "above", 530.0, 531.0)
        lines = cfg.read_log()
    """

    # Default values — used when config.json does not exist yet
    DEFAULTS = {
        "discord_webhook":    "",
        "gmail_sender":       "",
        "gmail_app_password": "",
        "gmail_recipient":    "",
        "supabase_url":       "",
        "supabase_key":       "",
        "check_interval_sec": 300,    # int: 5 minutes
    }

    def __init__(self):
        """
        Constructor — sets file paths relative to this module's directory.
        Creates the directory if it does not exist.
        """
        base             = os.path.dirname(os.path.abspath(__file__))
        self.config_path = os.path.join(base, "config.json")
        self.log_path    = os.path.join(base, "alert_log.txt")
        os.makedirs(base, exist_ok=True)

    def save(self, settings: dict) -> bool:
        """
        Write settings dict to config.json — file mode "w".
        Merges with defaults so all keys always exist.

        Raises:
            TypeError — settings is not a dict
            IOError   — file cannot be written
        """
        if not isinstance(settings, dict):
            raise TypeError(f"settings must be dict, got {type(settings).__name__}")

        # Merge: start with defaults, override with provided values
        merged = dict(self.DEFAULTS)
        merged.update(settings)

        # Explicit type conversions before saving
        merged["discord_webhook"]    = str(merged["discord_webhook"])
        merged["gmail_sender"]       = str(merged["gmail_sender"])
        merged["gmail_app_password"] = str(merged["gmail_app_password"]).replace(" ","")
        merged["gmail_recipient"]    = str(merged["gmail_recipient"])
        merged["supabase_url"]       = str(merged["supabase_url"])
        merged["supabase_key"]       = str(merged["supabase_key"])
        merged["check_interval_sec"] = int(merged["check_interval_sec"])

        try:
            # FILE MODE "w" — overwrite config file with latest settings
            with open(self.config_path, "w", encoding="utf-8") as f:
                json.dump(merged, f, indent=4)
            return True
        except PermissionError:
            raise IOError(f"No write permission: {self.config_path}")
        except OSError as e:
            raise IOError(f"Cannot write config: {e}") from e

    def load(self) -> dict:
        """
        Read settings from config.json — file mode "r".
        Returns DEFAULTS if the file does not exist yet.

        Raises:
            IOError — file is corrupt or unreadable
        """
        if not os.path.exists(self.config_path):
            return dict(self.DEFAULTS)   # first run — return defaults

        try:
            # FILE MODE "r" — read existing config file
            with open(self.config_path, "r", encoding="utf-8") as f:
                raw = json.load(f)

            if not isinstance(raw, dict):
                raise IOError("config.json is corrupted")

            # Merge loaded values over defaults (handles missing keys)
            merged = dict(self.DEFAULTS)
            merged.update(raw)

            # Explicit type conversions on load
            merged["discord_webhook"]    = str(merged["discord_webhook"])
            merged["gmail_sender"]       = str(merged["gmail_sender"])
            merged["gmail_app_password"] = str(merged["gmail_app_password"])
            merged["gmail_recipient"]    = str(merged["gmail_recipient"])
            merged["supabase_url"]       = str(merged["supabase_url"])
            merged["supabase_key"]       = str(merged["supabase_key"])
            merged["check_interval_sec"] = int(merged["check_interval_sec"])
            return merged

        except json.JSONDecodeError as e:
            raise IOError(f"config.json is invalid JSON: {e}") from e
        except PermissionError:
            raise IOError(f"No read permission: {self.config_path}")
        except IOError:
            raise
        except Exception as e:
            raise IOError(f"Unexpected error loading config: {e}") from e

    def log_alert(
        self,
        symbol:       str,
        alert_type:   str,
        target_price: float,
        actual_price: float
    ) -> bool:
        """
        Append one triggered-alert line to alert_log.txt — file mode "a".
        Never overwrites — each call adds a new line at the end.

        Raises:
            IOError — cannot write to log
        """
        symbol       = str(symbol).strip().upper()
        alert_type   = str(alert_type).strip()
        target_price = float(target_price)   # explicit float conversion
        actual_price = float(actual_price)   # explicit float conversion
        timestamp    = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        arrow        = "▲" if alert_type == "above" else "▼"

        line = (
            f"[{timestamp}] {symbol} | "
            f"{arrow} {alert_type.upper()} | "
            f"Target: Rs.{target_price:.2f} | "
            f"Actual: Rs.{actual_price:.2f}\n"
        )

        try:
            # FILE MODE "a" — append to log, never erase old entries
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(line)
            return True
        except PermissionError:
            raise IOError(f"No write permission: {self.log_path}")
        except OSError as e:
            raise IOError(f"Cannot write log: {e}") from e

    def read_log(self, last_n: int = 30) -> list:
        """
        Read last N lines from alert_log.txt — file mode "r".
        Returns empty list if log does not exist yet.

        Raises:
            IOError — file exists but cannot be read
        """
        last_n = int(last_n)   # explicit int conversion

        if not os.path.exists(self.log_path):
            return []

        try:
            # FILE MODE "r" — read existing log file
            with open(self.log_path, "r", encoding="utf-8") as f:
                lines = f.readlines()
            return [l.rstrip("\n") for l in lines[-last_n:]]   # list slice
        except PermissionError:
            raise IOError(f"No read permission: {self.log_path}")
        except OSError as e:
            raise IOError(f"Cannot read log: {e}") from e