"""Fetch exchange prices (Yahoo) and USD/ZAR (FRED) into data/ as CSV.

Network access happens only here, run from your own machine. The app reads the
CSV files and never calls Yahoo or FRED.
"""

from __future__ import annotations

import csv
import io
import json
import os
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from etf_comparator.metadata import DATA_DIR

PRICES_DIR = DATA_DIR / "prices"
FX_DIR = DATA_DIR / "fx"

FRED_USDZAR = "DEXSFUS"  # South African rand per US dollar, noon buying rate in New York
FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}&cosd=2000-01-01"
FRED_API_URL = "https://api.stlouisfed.org/fred/series/observations"
FRED_START = "2000-01-01"
YAHOO_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?period1=0&period2={end}&interval=1d&events=div%2Csplit"

# Yahoo quotes some exchanges in minor units.
MINOR_UNITS = {"ZAc": ("ZAR", 100.0), "GBp": ("GBP", 100.0), "GBX": ("GBP", 100.0), "ILA": ("ILS", 100.0)}

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
                  "(KHTML, like Gecko) Version/17.0 Safari/605.1.15",
    "Accept": "text/csv,application/json,text/plain,*/*",
    "Accept-Language": "en-GB,en;q=0.9",
}


def _ssl_context() -> ssl.SSLContext:
    """Use certifi's CA bundle when available.

    python.org builds of Python on macOS don't use the system keychain, so plain
    urllib fails with CERTIFICATE_VERIFY_FAILED until "Install Certificates" is run.
    """
    try:
        import certifi
    except ImportError:
        return ssl.create_default_context()
    return ssl.create_default_context(cafile=certifi.where())


def _get(url: str, timeout: float = 30, attempts: int = 2) -> bytes:
    """GET with a generous timeout and a few retries (FRED's CSV endpoint can be slow)."""
    req = urllib.request.Request(url, headers=_HEADERS)
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()) as resp:  # noqa: S310
                return resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code < 500:
                raise  # 4xx (bad key, rate limit, not found): retrying makes it worse
            if attempt == attempts:
                raise
            print(f"  retry   {url.split('?')[0]} ({exc}); attempt {attempt + 1} of {attempts}")
            time.sleep(5 * attempt)
        except (TimeoutError, OSError) as exc:  # URLError subclasses OSError
            if attempt == attempts:
                raise
            print(f"  retry   {url.split('?')[0]} ({exc}); attempt {attempt + 1} of {attempts}")
            time.sleep(5 * attempt)
    raise RuntimeError("unreachable")


# ---------------------------------------------------------------- FRED


def parse_fred_csv(text: str) -> list[tuple[date, float]]:
    """FRED fredgraph.csv -> [(date, value)], skipping missing values ('.' or blank)."""
    reader = csv.reader(io.StringIO(text))
    header = next(reader, None)
    if not header or len(header) < 2:
        raise ValueError("FRED: unexpected CSV header")
    out = []
    for row in reader:
        if len(row) < 2 or row[1].strip() in ("", "."):
            continue
        out.append((date.fromisoformat(row[0].strip()), float(row[1])))
    if not out:
        raise ValueError("FRED: no observations")
    return out


def parse_fred_api(payload: dict) -> list[tuple[date, float]]:
    """FRED API series/observations JSON -> [(date, value)], skipping missing ('.')."""
    if "error_message" in payload:
        raise ValueError(f"FRED API: {payload['error_message']}")
    out = [
        (date.fromisoformat(o["date"]), float(o["value"]))
        for o in payload.get("observations", [])
        if o.get("value") not in (None, "", ".")
    ]
    if not out:
        raise ValueError("FRED API: no observations")
    return out


def fetch_fred(series: str = FRED_USDZAR, api_key: Optional[str] = None) -> list[tuple[date, float]]:
    """Use the FRED API when FRED_API_KEY is set (reliable for scripts), else the CSV download."""
    api_key = api_key or os.environ.get("FRED_API_KEY")
    if api_key:
        query = urllib.parse.urlencode(
            {"series_id": series, "api_key": api_key, "file_type": "json", "observation_start": FRED_START}
        )
        try:
            return parse_fred_api(json.loads(_get(f"{FRED_API_URL}?{query}")))
        except urllib.error.HTTPError as exc:
            # FRED returns 400 with a JSON error_message for a bad key; never echo the key itself
            raise ValueError(f"FRED API HTTP {exc.code}: check FRED_API_KEY") from None
    return parse_fred_csv(_get(FRED_URL.format(series=series)).decode("utf-8"))


# ---------------------------------------------------------------- Yahoo


@dataclass
class PriceHistory:
    symbol: str
    currency: str  # after converting minor units, e.g. ZAR not ZAc
    rows: list[tuple[date, float, float]]  # (date, close, adj_close), ascending


def parse_yahoo_chart(payload: dict, symbol: str) -> PriceHistory:
    chart = payload.get("chart") or {}
    if chart.get("error"):
        raise ValueError(f"Yahoo {symbol}: {chart['error']}")
    result = (chart.get("result") or [None])[0]
    if not result or not result.get("timestamp"):
        raise ValueError(f"Yahoo {symbol}: no price data returned")

    meta = result.get("meta", {})
    raw_ccy = meta.get("currency") or ""
    ccy, divisor = MINOR_UNITS.get(raw_ccy, (raw_ccy, 1.0))
    offset = timedelta(seconds=meta.get("gmtoffset") or 0)

    closes = result["indicators"]["quote"][0].get("close") or []
    adj = ((result["indicators"].get("adjclose") or [{}])[0]).get("adjclose") or closes

    by_date: dict[date, tuple[float, float]] = {}
    for ts, c, a in zip(result["timestamp"], closes, adj):
        if c is None or a is None or c <= 0 or a <= 0:
            continue  # Yahoo leaves gaps as null
        d = (datetime.fromtimestamp(ts, tz=timezone.utc) + offset).date()
        by_date[d] = (round(c / divisor, 6), round(a / divisor, 6))  # last bar of a day wins
    rows = [(d, c, a) for d, (c, a) in sorted(by_date.items())]
    if not rows:
        raise ValueError(f"Yahoo {symbol}: all prices empty")
    return PriceHistory(symbol=symbol, currency=ccy, rows=rows)


def _fetch_yahoo_direct(symbol: str) -> PriceHistory:
    end = int(datetime.now(tz=timezone.utc).timestamp())
    payload = json.loads(_get(YAHOO_URL.format(symbol=symbol, end=end)))
    return parse_yahoo_chart(payload, symbol)


def _fetch_yahoo_yfinance(symbol: str) -> PriceHistory:
    """Via the yfinance library, which handles Yahoo's cookie/crumb handshake (plain requests get 429)."""
    import yfinance as yf

    tk = yf.Ticker(symbol)
    df = tk.history(period="max", interval="1d", auto_adjust=False, actions=False)
    if df is None or df.empty:
        raise ValueError(f"Yahoo {symbol}: no price data returned (yfinance)")
    meta = getattr(tk, "history_metadata", None) or {}
    raw_ccy = meta.get("currency") or ""
    ccy, divisor = MINOR_UNITS.get(raw_ccy, (raw_ccy, 1.0))
    adj_col = "Adj Close" if "Adj Close" in df.columns else "Close"
    by_date: dict[date, tuple[float, float]] = {}
    for ts, c, a in zip(df.index, df["Close"], df[adj_col]):
        if c is None or a is None or c != c or a != a or c <= 0 or a <= 0:  # c != c catches NaN
            continue
        d = ts.date()  # index is in the exchange's own time zone
        by_date[d] = (round(float(c) / divisor, 6), round(float(a) / divisor, 6))
    rows = [(d, c, a) for d, (c, a) in sorted(by_date.items())]
    if not rows:
        raise ValueError(f"Yahoo {symbol}: all prices empty (yfinance)")
    if not ccy:
        raise ValueError(f"Yahoo {symbol}: currency not reported; can't tell rand from cents")
    return PriceHistory(symbol=symbol, currency=ccy, rows=rows)


def fetch_yahoo(symbol: str) -> PriceHistory:
    """Prefer yfinance when installed; fall back to the direct chart API."""
    try:
        import yfinance  # noqa: F401
    except ImportError:
        return _fetch_yahoo_direct(symbol)
    return _fetch_yahoo_yfinance(symbol)


# ---------------------------------------------------------------- writers


def write_prices(ticker: str, hist: PriceHistory, prices_dir: Path = PRICES_DIR) -> Path:
    out = prices_dir / f"{ticker}.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["date", "close", "adj_close", "currency"])
        for d, c, a in hist.rows:
            w.writerow([d.isoformat(), c, a, hist.currency])
    return out


def write_fx(name: str, rows: list[tuple[date, float]], fx_dir: Path = FX_DIR) -> Path:
    out = fx_dir / f"{name}.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["date", "rate"])
        for d, v in rows:
            w.writerow([d.isoformat(), v])
    return out


def largest_daily_moves(rows: list[tuple[date, float]], threshold: float = 0.15) -> list[tuple[date, float]]:
    """Day-on-day moves bigger than threshold, a cheap check for bad ticks or missed unit changes."""
    out = []
    for (d0, v0), (d1, v1) in zip(rows, rows[1:]):
        ch = v1 / v0 - 1
        if abs(ch) > threshold:
            out.append((d1, round(ch, 4)))
    return out


def summarise(rows: list[tuple[date, float]]) -> Optional[str]:
    if not rows:
        return None
    return f"{len(rows)} days {rows[0][0]} .. {rows[-1][0]}"
