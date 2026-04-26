"""
scraper.py — Web Scraping Module for NepseNotify
StockScraper class fetches all live NEPSE data from Sharesansar and Merolagani.

NEPSE Schedule (as per new government policy):
  Trading Days : Monday to Friday
  Trading Hours: 11:00 AM to 3:00 PM Nepal Time (UTC+5:45)
  Weekend      : Saturday and Sunday — market CLOSED

═══════════════════════════════════════════════════════════════
CLO COVERAGE
═══════════════════════════════════════════════════════════════

CLO 1 — Python + Real Data:
  • Scrapes live stock prices from sharesansar.com (no paid API needed)
  • Uses requests library for HTTP and BeautifulSoup for HTML parsing
  • is_market_open() uses Nepal timezone to check correct trading hours

CLO 2 — Variables and Data Types:
  • str   : stock symbols, URLs, page content
  • float : stock prices (converted from "1,234.56" string format)
  • dict  : index data, stock details returned as dictionaries
  • bool  : is_market_open() return value

CLO 3 — Loops and Flow Control:
  • for loop in get_live_price()        → searches every row in HTML table
  • for loop in get_stock_details()     → searches every row for matching symbol
  • for loop in get_nepse_indices()     → reads each index row from table
  • for loop in get_market_summary()   → reads label-value pairs
  • for loop in get_top_gainers_losers() → parses each stock row

CLO 4 — Functions and Methods:
  • __init__()              : constructor, sets up HTTP session and cache
  • _fetch(url)             : private, downloads one webpage
  • _get_live_soup()        : private, returns cached page or fresh fetch
  • _to_float(value)        : private, converts "1,234.56" → 1234.56
  • get_live_price(symbol)  : public, returns price for one stock
  • get_stock_details()     : public, returns full stock info dict
  • get_nepse_indices()     : public, returns all NEPSE index data
  • get_market_summary()    : public, returns market-wide statistics
  • get_top_gainers_losers(): public, returns top 5 gainers and losers

CLO 5 — Exception Handling:
  • requests.exceptions.Timeout      → raises ConnectionError with clear message
  • requests.exceptions.ConnectionError → raises ConnectionError
  • requests.exceptions.HTTPError    → raises ConnectionError with status code
  • ValueError, TypeError            → caught in _to_float(), returns default

CLO 6 — Object-Oriented Programming:
  • StockScraper class with __init__ constructor
  • Class constants (BASE_LIVE, CACHE_TTL etc.) shared by all instances
  • Private methods (_fetch, _get_live_soup, _to_float, _clean_symbol)
  • Public methods (get_live_price, is_market_open etc.)
  • Caching: self._live_soup and self._cache_time as instance attributes

Why web scraping instead of an API?
  NEPSE does not have a free public API.
  We scrape the HTML of sharesansar.com — the same page you see in a browser.
  BeautifulSoup makes it easy to find specific data inside the HTML.
"""

import time
from datetime import datetime, timezone, timedelta

# ── Third-party ───────────────────────────────────────────────────────────────
import requests
import regex
from bs4 import BeautifulSoup


class StockScraper:
    """
    Fetches live and last-close NEPSE market data by scraping
    Sharesansar.com and Merolagani.com.

    The class uses a persistent requests.Session for efficiency and a
    120-second in-memory cache on the live-trading page.
    Pass force_refresh=True to bypass cache and get fresh data.

    Usage:
        scraper = StockScraper()
        price = scraper.get_live_price("NABIL")
        price = scraper.get_live_price("NABIL", force_refresh=True)
    """

    # ── Class constants (shared by all instances) ─────────────────────────────
    BASE_LIVE    = "https://www.sharesansar.com/live-trading"
    BASE_MARKET  = "https://www.sharesansar.com/market"
    BASE_SUMMARY = "https://www.sharesansar.com/market-summary"
    BASE_COMPANY = "https://www.sharesansar.com/company"
    BASE_MERO    = "https://merolagani.com/LatestMarket.aspx"

    TIMEOUT   = 15    # seconds before giving up on any HTTP request
    CACHE_TTL = 120   # seconds before the live-page cache expires (2 min)

    # NEPSE schedule — as per new government policy (Mon-Fri)
    NEPAL_TZ     = timezone(timedelta(hours=5, minutes=45))
    TRADING_DAYS = {0, 1, 2, 3, 4}   # Mon=0 Tue=1 Wed=2 Thu=3 Fri=4
    OPEN_HOUR    = 11
    CLOSE_HOUR   = 15

    def __init__(self):
        """
        Constructor — creates one persistent HTTP session with browser
        headers and initialises the live-page cache to empty.

        Using a Session (instead of requests.get each time) is faster
        because it reuses the underlying TCP connection.
        """
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "en-US,en;q=0.9",
        })

        # Cache attributes — store the fetched page so we don't
        # re-download it on every price check
        self._live_soup  = None   # BeautifulSoup object of live page
        self._cache_time = 0.0    # float: Unix timestamp of last fetch

    # ── Private helpers ───────────────────────────────────────────────────────

    def _fetch(self, url: str) -> BeautifulSoup:
        """
        Private: HTTP GET a URL and return its BeautifulSoup.
        Converts all requests exceptions into clear ConnectionError or RuntimeError.
        """
        try:
            resp = self.session.get(url, timeout=self.TIMEOUT)
            resp.raise_for_status()
            return BeautifulSoup(resp.text, "lxml")
        except requests.exceptions.Timeout:
            raise ConnectionError(f"Request timed out ({self.TIMEOUT}s): {url}")
        except requests.exceptions.ConnectionError:
            raise ConnectionError(f"No internet — cannot reach: {url}")
        except requests.exceptions.HTTPError as e:
            code = str(e.response.status_code)
            raise ConnectionError(f"HTTP {code} error: {url}")
        except Exception as e:
            raise RuntimeError(f"Unexpected fetch error: {e}")

    def _get_live_soup(self, force_refresh: bool = False) -> BeautifulSoup:
        """
        Private: return the live-trading page BeautifulSoup.
        Uses cache if fresh (< CACHE_TTL seconds old) unless force_refresh=True.

        force_refresh=True is used by:
          - Dashboard manual Refresh button
          - Background alert checker
          - Watchlist price update loop
        """
        now = time.time()
        cache_valid = (
            self._live_soup is not None and
            (now - self._cache_time) < self.CACHE_TTL
        )
        if cache_valid and not force_refresh:
            return self._live_soup   # return cached soup

        # Cache miss or forced — re-fetch from Sharesansar
        self._live_soup  = self._fetch(self.BASE_LIVE)
        self._cache_time = now
        return self._live_soup

    def _to_float(self, value: str, default: float = 0.0) -> float:
        """
        Private: safely convert str → float, stripping commas.
        e.g. "1,234.56" → 1234.56
        Returns default if conversion fails.
        """
        try:
            return float(str(value).replace(",", "").strip())
        except (ValueError, TypeError):
            return default

    def _clean_symbol(self, symbol: str) -> str:
        """Private: normalise stock symbol — strip whitespace and uppercase."""
        return str(symbol).strip().upper()

    # ── Public: market schedule ───────────────────────────────────────────────

    def is_market_open(self) -> bool:
        """
        Returns True if NEPSE is currently open for trading.
        NEPSE: Monday to Friday, 11:00 AM to 3:00 PM Nepal Time.
        Saturday and Sunday are Nepal weekend — always returns False.
        """
        now     = datetime.now(self.NEPAL_TZ)
        weekday = now.weekday()   # Mon=0 Tue=1 Wed=2 Thu=3 Fri=4 Sat=5 Sun=6

        if weekday not in self.TRADING_DAYS:
            return False

        open_t  = now.replace(hour=self.OPEN_HOUR,  minute=0, second=0, microsecond=0)
        close_t = now.replace(hour=self.CLOSE_HOUR, minute=0, second=0, microsecond=0)
        return open_t <= now < close_t

    def get_market_status(self) -> tuple:
        """
        Returns (badge_text, color_hex, detail_text) for the current market state.
        Used by the GUI sidebar clock and dashboard banner.

        Returns:
            tuple of (str, str, str) — badge, color, detail
        """
        now     = datetime.now(self.NEPAL_TZ)
        weekday = now.weekday()
        day     = now.strftime("%A")

        # Weekend — Saturday(5) and Sunday(6)
        if weekday == 5:
            return "● CLOSED", "#ef4444", "Saturday — Nepal Weekend"
        if weekday == 6:
            return "● CLOSED", "#ef4444", "Sunday — Nepal Weekend"

        # Trading day — check time
        open_t  = now.replace(hour=self.OPEN_HOUR,  minute=0, second=0, microsecond=0)
        close_t = now.replace(hour=self.CLOSE_HOUR, minute=0, second=0, microsecond=0)

        if now < open_t:
            return "● PRE-MARKET", "#fbbf24", f"{day} — Opens 11:00 AM NPT"
        if now >= close_t:
            return "● CLOSED",     "#ef4444", f"{day} — Closed 3:00 PM NPT"

        return "● OPEN", "#22c55e", f"{day} — Closes 3:00 PM NPT"

    def get_price_label(self) -> str:
        """
        Returns a label string for the price column in the Watchlist.
        Shows "Live Price" during market hours, "Last Close" otherwise.
        This is more honest than always saying "Live Rs."
        """
        if self.is_market_open():
            return "Live Price"
        return "Last Close"

    # ── Public: price and stock data ──────────────────────────────────────────

    def get_live_price(
        self, symbol: str, force_refresh: bool = False
    ) -> float | None:
        """
        Returns the last traded price of a stock as a float.
        Returns None if symbol is not found in today's table.

        Note: Sharesansar shows last-close prices when market is closed.
        Use is_market_open() to know if the price is truly "live".

        Args:
            symbol:        Stock ticker e.g. "NABIL"
            force_refresh: If True, bypass cache and re-fetch the page

        Raises:
            ValueError      — empty symbol
            ConnectionError — network failure
            RuntimeError    — page structure changed
        """
        if not symbol:
            raise ValueError("Symbol cannot be empty")
        symbol = self._clean_symbol(symbol)

        try:
            soup  = self._get_live_soup(force_refresh=force_refresh)
            tbody = soup.find("tbody")
            if tbody is None:
                raise RuntimeError("Live trading table not found on Sharesansar")

            # Loop every row in the table to find matching symbol
            for row in tbody.find_all("tr"):
                cells = row.find_all("td")
                if len(cells) < 3:
                    continue
                if cells[1].text.strip().upper() == symbol:
                    return self._to_float(cells[2].text)   # str → float

            return None   # symbol not listed

        except (ValueError, ConnectionError, RuntimeError):
            raise
        except Exception as e:
            raise RuntimeError(f"get_live_price failed for {symbol}: {e}")

    def get_stock_details(
        self, symbol: str, force_refresh: bool = False
    ) -> dict | None:
        """
        Returns a full details dict for a stock, or None if not found.
        Fetches both live-trading page and company detail page.

        Dict keys: Symbol, Last Traded Price, Pt Change, % Change,
                   Open, High, Low, Volume, Prev.Closing, As of,
                   Sector, Share Registrar, Company fullform.

        Args:
            symbol:        Stock ticker
            force_refresh: Force fresh fetch of live page
        """
        if not symbol:
            raise ValueError("Symbol cannot be empty")
        symbol = self._clean_symbol(symbol)

        try:
            soup_live = self._get_live_soup(force_refresh=force_refresh)
            soup_comp = self._fetch(f"{self.BASE_COMPANY}/{symbol}")
        except ConnectionError:
            raise

        # Extract company info — optional, skip silently if page changed
        company = ""
        sector  = "N/A"
        reg     = "N/A"
        try:
            tag = soup_comp.find("h1", style=lambda s: s and "font-size: 20px" in s)
            if tag:
                company = regex.sub(r"\s*\(.*?\)", "", tag.text.strip()).strip()
            divs = soup_comp.find_all("div", class_="row")
            if len(divs) >= 6:
                cols = divs[5].find_all("div", class_="col-md-12")
                if len(cols) >= 2:
                    hdgs = cols[1].find_all("h4")
                    if len(hdgs) >= 3:
                        s_tag = hdgs[1].find("span", class_="text-org")
                        r_tag = hdgs[2].find("span", class_="text-org")
                        sector = s_tag.text.strip() if s_tag else "N/A"
                        reg    = r_tag.text.strip()  if r_tag else "N/A"
        except Exception:
            pass   # company page structure changed — use defaults

        # Page timestamp
        ts_tag  = soup_live.find(id="dDate")
        updated = ts_tag.text.strip() if ts_tag else "N/A"

        # Search live table for matching symbol
        tbody = soup_live.find("tbody")
        if tbody is None:
            raise RuntimeError("Live trading table not found")

        for row in tbody.find_all("tr"):   # loop all rows
            cells = row.find_all("td")
            if len(cells) < 10:
                continue
            if cells[1].text.strip().upper() == symbol:
                return {
                    "Symbol":            cells[1].text.strip(),
                    "Last Traded Price": cells[2].text.strip(),
                    "Pt Change":         cells[3].text.strip(),
                    "% Change":          cells[4].text.strip(),
                    "Open":              cells[5].text.strip(),
                    "High":              cells[6].text.strip(),
                    "Low":               cells[7].text.strip(),
                    "Volume":            cells[8].text.strip(),
                    "Prev.Closing":      cells[9].text.strip(),
                    "As of":             updated,
                    "Sector":            sector,
                    "Share Registrar":   reg,
                    "Company fullform":  company,
                }
        return None

    # ── Public: market overview data ──────────────────────────────────────────

    def get_nepse_indices(self) -> dict:
        """
        Returns a dict of main NEPSE indices.
        Keys are index names; values are dicts with OHLC and change data.

        Note: Returns last-session data when market is closed.
        """
        try:
            soup   = self._fetch(self.BASE_MARKET)
            tables = soup.find_all(
                "table",
                class_="table table-bordered table-striped table-hover"
            )
            if not tables:
                raise RuntimeError("No index tables found on Sharesansar market page")

            indices = {}   # dict: index_name → data dict
            for row in tables[0].find_all("tr")[1:]:   # loop rows, skip header
                cells = row.find_all("td")
                if len(cells) < 8:
                    continue
                indices[cells[0].text.strip()] = {
                    "Open":         cells[1].text.strip(),
                    "High":         cells[2].text.strip(),
                    "Low":          cells[3].text.strip(),
                    "Close":        cells[4].text.strip(),
                    "Point Change": cells[5].text.strip(),
                    "% Change":     cells[6].text.strip(),
                    "Turnover":     cells[7].text.strip(),
                }
            return indices

        except (ConnectionError, RuntimeError):
            raise
        except Exception as e:
            raise RuntimeError(f"get_nepse_indices failed: {e}")

    def get_market_summary(self) -> dict:
        """
        Returns a dict of overall market statistics with 'As of' timestamp.
        """
        try:
            soup    = self._fetch(self.BASE_SUMMARY)
            updated = "N/A"
            cont    = soup.find("div", id="market_symmary_data")
            if cont:
                h5 = cont.find("h5")
                if h5:
                    span = h5.find("span")
                    if span:
                        updated = span.text.strip()

            tds = soup.find_all("td")
            if len(tds) < 12:
                raise RuntimeError("Market summary table structure changed")

            # Build dict from label-value pairs in a loop
            summary = {"As of": updated}
            for i in range(0, 12, 2):
                summary[tds[i].text.strip()] = tds[i + 1].text.strip()
            return summary

        except (ConnectionError, RuntimeError):
            raise
        except Exception as e:
            raise RuntimeError(f"get_market_summary failed: {e}")

    def get_top_gainers_losers(self) -> tuple:
        """
        Returns (gainers, losers) tuple — each a list of stock dicts.
        Keys: symbol, ltp, %chg, high, low, open, qty, turnover.
        """
        try:
            soup = self._fetch(self.BASE_MERO)
            col  = soup.find("div", class_="col-md-4 hidden-xs hidden-sm")
            if col is None:
                raise RuntimeError("Gainers/losers section not found on Merolagani")

            tables = col.find_all("table")
            if len(tables) < 2:
                raise RuntimeError("Expected 2 tables (gainers + losers)")

            def _parse(table) -> list:
                """Inner function: parse one table into list of dicts."""
                result = []
                for row in table.find_all("tr")[1:]:   # loop rows, skip header
                    cells = row.find_all("td")
                    if len(cells) < 8:
                        continue
                    result.append({
                        "symbol":   cells[0].text.strip(),
                        "ltp":      cells[1].text.strip(),
                        "%chg":     cells[2].text.strip(),
                        "high":     cells[3].text.strip(),
                        "low":      cells[4].text.strip(),
                        "open":     cells[5].text.strip(),
                        "qty":      cells[6].text.strip(),
                        "turnover": cells[7].text.strip(),
                    })
                return result

            return _parse(tables[0]), _parse(tables[1])   # tuple of two lists

        except (ConnectionError, RuntimeError):
            raise
        except Exception as e:
            raise RuntimeError(f"get_top_gainers_losers failed: {e}")