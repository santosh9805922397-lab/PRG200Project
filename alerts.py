"""
alerts.py — Notification Module for NepseNotify
NotificationService class sends Discord and Gmail alerts when a price is hit.

═══════════════════════════════════════════════════════════════
CLO COVERAGE
═══════════════════════════════════════════════════════════════

CLO 1 — Python + External Services:
  • Discord webhook  : sends a message to your Discord channel via HTTP POST
  • Gmail SMTP       : sends a formatted HTML email via Gmail's mail server
  • Both work without a PC — called by checker.py on GitHub Actions server

CLO 2 — Variables and Data Types:
  • str  : discord_webhook URL, gmail credentials, message text
  • int  : discord_sent counter, gmail_sent counter, HTTP status codes
  • bool : return values from send_discord() and send_gmail()
  • list : self.errors — collects error strings from failed sends
  • dict : Discord payload (the message structure sent to Discord)

CLO 3 — Loops and Flow Control:
  • for loop (implicit) in _validate_gmail() → builds list of error strings
  • if/elif in send_discord()  → handles different HTTP error codes (401, 404, 429)
  • if/else in send_all()      → only sends if that channel is configured

CLO 4 — Functions and Methods:
  • __init__()           : stores credentials, sets up counters
  • _check_discord()     : private, validates webhook URL
  • _check_gmail()       : private, validates all 3 Gmail fields
  • is_discord_ready()   : public, returns True if webhook is set
  • is_gmail_ready()     : public, returns True if all Gmail fields are set
  • send_discord()       : public, sends Discord embed message
  • send_gmail()         : public, sends formatted HTML email
  • send_all()           : public, sends via all configured channels
  • get_stats()          : public, returns how many notifications sent

CLO 5 — Exception Handling:
  • requests.exceptions.Timeout      → raises ConnectionError
  • requests.exceptions.ConnectionError → raises ConnectionError
  • smtplib.SMTPAuthenticationError  → raises ValueError (wrong App Password)
  • smtplib.SMTPConnectError         → raises ConnectionError
  • smtplib.SMTPRecipientsRefused    → raises ValueError
  • ValueError, RuntimeError         → re-raised with clear messages

CLO 6 — Object-Oriented Programming:
  • NotificationService class with __init__ constructor
  • Instance attributes: discord_webhook, gmail_sender, discord_sent etc.
  • Private validation methods (_check_discord, _check_gmail)
  • Public send methods callable from checker.py and gui.py
"""

import smtplib
import requests
from email.mime.text    import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime


class NotificationService:
    """
    Sends price alert notifications via Discord webhook and Gmail SMTP.

    Usage:
        n = NotificationService(
            discord_webhook    = "https://discord.com/api/webhooks/...",
            gmail_sender       = "you@gmail.com",
            gmail_app_password = "abcdabcdabcdabcd",
            gmail_recipient    = "you@gmail.com"
        )
        n.send_all("NABIL", "NABIL hit Rs. 530")
    """

    DISCORD_PREFIX  = "https://discord.com/api/webhooks/"
    SMTP_HOST       = "smtp.gmail.com"
    SMTP_PORT       = 465
    REQUEST_TIMEOUT = 10

    def __init__(
        self,
        discord_webhook:    str = "",
        gmail_sender:       str = "",
        gmail_app_password: str = "",
        gmail_recipient:    str = ""
    ):
        """
        Constructor — stores credentials as instance attributes.
        App Password spaces are stripped automatically.
        """
        self.discord_webhook    = str(discord_webhook).strip()
        self.gmail_sender       = str(gmail_sender).strip()
        self.gmail_app_password = str(gmail_app_password).replace(" ", "")
        self.gmail_recipient    = str(gmail_recipient).strip()

        self.discord_sent = 0    # int: count of Discord messages sent
        self.gmail_sent   = 0    # int: count of emails sent
        self.errors       = []   # list: error strings from failed sends

    # ── Private validation ───────────────────────────────────────────────────

    def _check_discord(self) -> str:
        """Private: validate and return webhook URL or raise ValueError."""
        url = self.discord_webhook
        if not url:
            raise ValueError("Discord webhook URL is not configured")
        if not url.startswith(self.DISCORD_PREFIX):
            raise ValueError(
                f"Invalid webhook — must start with {self.DISCORD_PREFIX}"
            )
        return url

    def _check_gmail(self) -> tuple:
        """
        Private: validate Gmail credentials.
        Returns (sender, password, recipient) or raises ValueError.
        """
        errors = []   # list to collect validation errors
        s = self.gmail_sender
        p = self.gmail_app_password
        r = self.gmail_recipient

        if not s or "@" not in s:
            errors.append("Invalid sender email address")
        if not p or len(p) != 16:
            errors.append(f"App Password must be 16 chars, got {len(p)}")
        if not r or "@" not in r:
            errors.append("Invalid recipient email address")

        if errors:
            raise ValueError("; ".join(errors))
        return s, p, r

    # ── Public methods ───────────────────────────────────────────────────────

    def is_discord_ready(self) -> bool:
        """Returns True if Discord webhook is configured."""
        return bool(self.discord_webhook)

    def is_gmail_ready(self) -> bool:
        """Returns True if all Gmail credentials are set."""
        return bool(
            self.gmail_sender and
            self.gmail_app_password and
            self.gmail_recipient
        )

    def send_discord(self, symbol: str, message: str) -> bool:
        """
        Send an alert embed to a Discord channel via webhook.

        Args:
            symbol:  Stock ticker e.g. 'NABIL'
            message: Alert text

        Returns:
            True on success.

        Raises:
            ValueError      — not configured or bad webhook
            ConnectionError — network failure
            RuntimeError    — unexpected error
        """
        url       = self._check_discord()
        symbol    = str(symbol).strip().upper()
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        payload = {
            "username": "NepseNotify",
            "embeds": [{
                "title":       f"NEPSE Alert — {symbol}",
                "description": str(message),
                "color":       15844367,   # int: golden yellow
                "footer":      {"text": f"NepseNotify • {timestamp}"},
                "fields": [
                    {"name": "Stock", "value": f"`{symbol}`", "inline": True},
                    {"name": "Time",  "value": timestamp,     "inline": True},
                ],
            }]
        }

        try:
            resp = requests.post(
                url, json=payload,
                timeout=self.REQUEST_TIMEOUT,
                headers={"Content-Type": "application/json"}
            )
            if resp.status_code in (200, 204):
                self.discord_sent += 1
                return True

            code = int(resp.status_code)   # int conversion
            if code == 401:
                raise ValueError("Discord webhook token is invalid")
            if code == 404:
                raise ValueError("Discord webhook not found — may be deleted")
            if code == 429:
                raise RuntimeError("Discord rate limit hit")
            raise RuntimeError(f"Discord HTTP {str(code)}: {resp.text[:80]}")

        except requests.exceptions.Timeout:
            raise ConnectionError("Discord request timed out")
        except requests.exceptions.ConnectionError:
            raise ConnectionError("Cannot reach Discord — check internet")
        except (ValueError, RuntimeError):
            raise
        except Exception as e:
            raise RuntimeError(f"Unexpected Discord error: {e}") from e

    def send_gmail(self, symbol: str, message: str) -> bool:
        """
        Send an HTML alert email via Gmail SMTP.

        Args:
            symbol:  Stock ticker
            message: Alert text

        Returns:
            True on success.

        Raises:
            ValueError      — bad credentials or inputs
            ConnectionError — SMTP connection failure
            RuntimeError    — unexpected error
        """
        sender, password, recipient = self._check_gmail()
        symbol    = str(symbol).strip().upper()
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        subject   = f"NepseNotify Alert — {symbol}"

        html = f"""
        <html><body style="margin:0;padding:0;background:#0f1117;
                            font-family:'Segoe UI',Arial,sans-serif">
          <div style="max-width:520px;margin:40px auto;background:#20232f;
                      border-radius:12px;border:1px solid #2d3144">
            <div style="background:#f0b429;padding:22px 28px;
                        border-radius:12px 12px 0 0">
              <div style="font-size:1.3rem;font-weight:700;
                          color:#0f1117;font-family:monospace">
                NepseNotify
              </div>
              <div style="font-size:.75rem;color:#3d2e00;
                          text-transform:uppercase;letter-spacing:2px">
                NEPSE Alert System
              </div>
            </div>
            <div style="padding:28px">
              <div style="font-size:.7rem;color:#64748b;
                          text-transform:uppercase;letter-spacing:1.5px">
                Alert Triggered
              </div>
              <div style="font-size:1.6rem;font-weight:700;
                          color:#f0b429;font-family:monospace;margin:10px 0">
                {symbol}
              </div>
              <div style="color:#f1f5f9;line-height:1.6;background:#0f1117;
                          padding:14px;border-radius:8px;
                          border-left:3px solid #f0b429">
                {message}
              </div>
              <div style="margin-top:20px;font-size:.8rem;color:#64748b">
                Triggered at: <strong style="color:#f1f5f9">{timestamp}</strong>
              </div>
              <div style="margin-top:18px">
                <a href="https://nepsealpha.com/trading/chart?symbol={symbol}"
                   style="background:#f0b429;color:#0f1117;padding:9px 18px;
                          border-radius:8px;text-decoration:none;
                          font-weight:700;font-size:.85rem;margin-right:8px">
                  View Chart
                </a>
                <a href="https://merolagani.com/CompanyDetail.aspx?symbol={symbol}"
                   style="background:#2d3144;color:#f1f5f9;padding:9px 18px;
                          border-radius:8px;text-decoration:none;font-size:.85rem">
                  Merolagani
                </a>
              </div>
            </div>
            <div style="background:#0f1117;padding:14px 28px;text-align:center;
                        border-radius:0 0 12px 12px;font-size:.75rem;
                        color:#64748b">
              Sent by NepseNotify &bull; Data: Sharesansar &amp; Merolagani
            </div>
          </div>
        </body></html>
        """

        plain = (
            f"NepseNotify Alert — {symbol}\n"
            f"{'='*40}\n{message}\n\n"
            f"Triggered at: {timestamp}\n"
            f"Chart: https://nepsealpha.com/trading/chart?symbol={symbol}"
        )

        msg            = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"]    = f"NepseNotify <{sender}>"
        msg["To"]      = recipient
        msg.attach(MIMEText(plain, "plain"))
        msg.attach(MIMEText(html,  "html"))

        try:
            with smtplib.SMTP_SSL(self.SMTP_HOST, self.SMTP_PORT, timeout=15) as srv:
                try:
                    srv.login(sender, password)
                except smtplib.SMTPAuthenticationError:
                    raise ValueError(
                        "Gmail login failed — check your App Password and "
                        "ensure 2-Step Verification is enabled."
                    )
                srv.sendmail(sender, recipient, msg.as_string())
                self.gmail_sent += 1
                return True

        except ValueError:
            raise
        except smtplib.SMTPConnectError:
            raise ConnectionError("Cannot connect to Gmail SMTP server")
        except smtplib.SMTPRecipientsRefused:
            raise ValueError(f"Recipient refused: {recipient}")
        except smtplib.SMTPException as e:
            raise RuntimeError(f"SMTP error: {e}") from e
        except (ConnectionRefusedError, TimeoutError):
            raise ConnectionError("Gmail SMTP connection failed or timed out")
        except Exception as e:
            raise RuntimeError(f"Unexpected Gmail error: {e}") from e

    def send_all(self, symbol: str, message: str) -> dict:
        """
        Send via all configured channels.
        Returns dict: {"discord": True/False/None, "gmail": True/False/None}
        None means that channel is not configured.
        """
        results = {"discord": None, "gmail": None}

        if self.is_discord_ready():
            try:
                results["discord"] = self.send_discord(symbol, message)
            except Exception as e:
                results["discord"] = False
                self.errors.append(f"Discord: {e}")

        if self.is_gmail_ready():
            try:
                results["gmail"] = self.send_gmail(symbol, message)
            except Exception as e:
                results["gmail"] = False
                self.errors.append(f"Gmail: {e}")

        return results

    def get_stats(self) -> dict:
        """Returns session notification stats as a dict."""
        return {
            "discord_sent": int(self.discord_sent),
            "gmail_sent":   int(self.gmail_sent),
            "total":        int(self.discord_sent + self.gmail_sent),
            "errors":       list(self.errors),
        }