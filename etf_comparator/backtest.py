"""Total-return backtests in ZAR (or USD) from NAV and price files.

Series sources, in order of preference:
    data/nav/<TICKER>.csv      issuer NAV (total return for accumulating share classes)
    data/prices/<TICKER>.csv   exchange price (from scripts/fetch_prices.py):
        + data/distributions/<TICKER>.csv  -> close price with distributions reinvested
        otherwise                          -> Yahoo adjusted close
    For distributing funds whose Yahoo adjusted close carries no dividends (common on the
    JSE), the series is labelled "Price only (dividends missing)".
FX:
    data/fx/USDZAR.csv         rand per US dollar (FRED DEXSFUS)

Conventions:
    - Funds are aligned on the union of their trading days; a fund's last value is
      carried over its own market holidays (up to 5 days).
    - FX on a given day is the latest FRED fix on or before that day (up to 7 days old).
    - Volatility and Sharpe use weekly (Friday) returns. Daily returns would be distorted
      by the different closing times of the JSE, LSE NAV strike and the New York FX fix.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

from etf_comparator.metadata import DATA_DIR

NAV_DIR = DATA_DIR / "nav"
PRICES_DIR = DATA_DIR / "prices"
DISTRIBUTIONS_DIR = DATA_DIR / "distributions"
FX_DIR = DATA_DIR / "fx"
RATES_DIR = DATA_DIR / "rates"

# Risk-free (cash) rate per backtest currency: FRED series id and a plain description.
RISK_FREE_SERIES = {
    "USD": ("DTB3", "US 3-month Treasury bills"),
    "ZAR": ("INTGSTZAM193N", "SA treasury bills"),
}
EVENTS_CSV = DATA_DIR / "metadata" / "events.csv"

SUPPORTED_CURRENCIES = ("ZAR", "USD")
HOLIDAY_FILL_DAYS = 5
FX_MAX_AGE_DAYS = 7


@dataclass
class FundSeries:
    ticker: str
    values: pd.Series  # DatetimeIndex, ascending
    currency: str
    source: str  # "NAV" or "Price"


MISSING_DIVIDENDS = "Price only (dividends missing)"


def dividends_missing(close: pd.Series, adj_close: pd.Series, min_years: float = 3.0) -> bool:
    """True if Yahoo's adjusted close carries (almost) no dividends over a long history.

    A fund yielding even 1% a year would push adj/close at the start below ~0.97 after 3 years.
    """
    years = (close.index[-1] - close.index[0]).days / 365.25
    if years < min_years:
        return False
    ratio = (adj_close / close).iloc[0]
    return bool(ratio > 1 - 0.01 * years)


def reinvest_distributions(close: pd.Series, dist: pd.DataFrame) -> pd.Series:
    """Total-return index from closing prices plus cash distributions reinvested on the ex-date.

    dist: columns ex_date (datetime) and amount (same units as close).
    """
    factor = pd.Series(1.0, index=close.index)
    for ex, amt in zip(dist["ex_date"], dist["amount"]):
        if ex <= close.index[0] or ex > close.index[-1]:
            continue
        ex_day = close.index[close.index >= ex][0]
        factor.loc[ex_day:] *= 1 + amt / close.loc[ex_day]  # cash reinvested at the ex-date close
    return close * factor


def load_distributions(ticker: str, dist_dir: Path = DISTRIBUTIONS_DIR) -> Optional[pd.DataFrame]:
    """data/distributions/<TICKER>.csv with columns ex_date, cents_per_unit (JSE) or amount (major units)."""
    path = dist_dir / f"{ticker}.csv"
    if not path.exists():
        return None
    df = pd.read_csv(path, parse_dates=["ex_date"], dayfirst=False)
    if "amount" not in df.columns:
        if "cents_per_unit" not in df.columns:
            raise ValueError(f"{path.name}: needs ex_date and cents_per_unit (or amount) columns")
        df["amount"] = df["cents_per_unit"] / 100.0
    return df.dropna(subset=["ex_date", "amount"]).sort_values("ex_date")


def load_series(
    ticker: str,
    nav_dir: Path = NAV_DIR,
    prices_dir: Path = PRICES_DIR,
    dist_dir: Path = DISTRIBUTIONS_DIR,
    distributing: bool = False,
    basis: str = "total",
) -> FundSeries:
    """basis="total": dividends reinvested (default). basis="price": capital growth only.

    Accumulating funds reinvest inside the fund, so their NAV/price is the same on both bases.
    """
    if basis not in ("total", "price"):
        raise ValueError('basis must be "total" or "price"')
    nav = nav_dir / f"{ticker}.csv"
    if nav.exists():
        df = pd.read_csv(nav, parse_dates=["date"])
        values, source = df.set_index("date")["nav"], "NAV"
    else:
        px = prices_dir / f"{ticker}.csv"
        if not px.exists():
            raise FileNotFoundError(f"{ticker}: no NAV or price file. Run scripts/fetch_prices.py {ticker}")
        df = pd.read_csv(px, parse_dates=["date"])
        df = df.drop_duplicates("date", keep="last").sort_values("date").set_index("date")
        dist = load_distributions(ticker, dist_dir)
        if basis == "price" and distributing:
            values, source = df["close"], "Price only (distributions excluded)"
        elif dist is not None and len(dist):
            values = reinvest_distributions(df["close"].astype(float), dist)
            # Only trust the series from one payout interval before the first recorded distribution;
            # earlier history would silently miss dividends.
            gap = dist["ex_date"].diff().median() if len(dist) > 1 else pd.Timedelta(days=182)
            covered_from = dist["ex_date"].iloc[0] - gap
            source = "Price + distributions"
            if covered_from > values.index[0]:
                values = values.loc[covered_from:]
                source += f" (from {values.index[0].date()})"
        else:
            values, source = df["adj_close"], "Price"
            if distributing and dividends_missing(df["close"].astype(float), df["adj_close"].astype(float)):
                source = MISSING_DIVIDENDS
        df = df.reset_index()
    currencies = df["currency"].dropna().unique()
    if len(currencies) != 1:
        raise ValueError(f"{ticker}: expected one currency in file, found {list(currencies)}")
    values = values[~values.index.duplicated(keep="last")].sort_index().astype(float)
    values.name = ticker
    return FundSeries(ticker=ticker, values=values, currency=str(currencies[0]), source=source)


def load_fx(name: str = "USDZAR", fx_dir: Path = FX_DIR) -> pd.Series:
    path = fx_dir / f"{name}.csv"
    if not path.exists():
        raise FileNotFoundError(f"No FX file {path.name}. Run scripts/fetch_prices.py")
    s = pd.read_csv(path, parse_dates=["date"]).set_index("date")["rate"].sort_index().astype(float)
    return s[~s.index.duplicated(keep="last")]


def _fx_on(dates: pd.DatetimeIndex, usdzar: pd.Series) -> pd.Series:
    left = pd.DataFrame({"date": dates})
    right = usdzar.rename("rate").reset_index().rename(columns={"index": "date"})
    merged = pd.merge_asof(left, right, on="date", direction="backward",
                           tolerance=pd.Timedelta(days=FX_MAX_AGE_DAYS))
    return pd.Series(merged["rate"].to_numpy(), index=dates)


def convert(fund: FundSeries, target: str, usdzar: Optional[pd.Series]) -> pd.Series:
    """Express a fund's series in target currency (ZAR or USD)."""
    if target not in SUPPORTED_CURRENCIES:
        raise ValueError(f"target currency must be one of {SUPPORTED_CURRENCIES}")
    if fund.currency not in SUPPORTED_CURRENCIES:
        raise ValueError(f"{fund.ticker}: currency {fund.currency} not supported yet (need its FX series)")
    if fund.currency == target:
        return fund.values
    if usdzar is None:
        raise ValueError("USD/ZAR series needed for currency conversion")
    fx = _fx_on(fund.values.index, usdzar)
    out = fund.values * fx if target == "ZAR" else fund.values / fx
    out.name = fund.ticker
    return out.dropna()


def build_panel(
    funds: list[FundSeries],
    currency: str = "ZAR",
    usdzar: Optional[pd.Series] = None,
    start: Optional[date] = None,
    end: Optional[date] = None,
) -> pd.DataFrame:
    """Aligned value panel over the period where every fund has data."""
    if not funds:
        raise ValueError("no funds selected")
    cols = [convert(f, currency, usdzar) for f in funds]
    panel = pd.concat(cols, axis=1).sort_index().ffill(limit=HOLIDAY_FILL_DAYS)
    common_start = max(c.first_valid_index() for c in cols)
    common_end = min(c.last_valid_index() for c in cols)
    panel = panel.loc[common_start:common_end]
    if start is not None:
        panel = panel.loc[pd.Timestamp(start):]
    if end is not None:
        panel = panel.loc[: pd.Timestamp(end)]
    panel = panel.dropna()
    if len(panel) < 2:
        raise ValueError("selected funds have no overlapping history in that period")
    return panel


def growth(panel: pd.DataFrame, base: float = 10_000.0) -> pd.DataFrame:
    return panel / panel.iloc[0] * base


def _drawdown(s: pd.Series) -> dict:
    running_max = s.cummax()
    dd = s / running_max - 1
    trough = dd.idxmin()
    peak = s.loc[:trough].idxmax()
    after = s.loc[trough:]
    recovered = after[after >= s.loc[peak]]
    recovery = recovered.index[0] if len(recovered) else None
    # longest stretch below a previous high
    underwater = dd < 0
    longest, run_start = 0, None
    for d, u in underwater.items():
        if u and run_start is None:
            run_start = d
        elif not u and run_start is not None:
            longest = max(longest, (d - run_start).days)
            run_start = None
    if run_start is not None:
        longest = max(longest, (s.index[-1] - run_start).days)
    return {
        "max_drawdown": float(dd.min()),
        "drawdown_peak": peak.date(),
        "drawdown_trough": trough.date(),
        "recovered_on": recovery.date() if recovery is not None else None,
        "longest_underwater_days": longest,
    }


def metrics(panel: pd.DataFrame, rf_annual: float = 0.0) -> pd.DataFrame:
    """One row per fund. Returns are decimals (0.12 = 12%)."""
    weekly = panel.resample("W-FRI").last().pct_change().dropna(how="all")
    rows = {}
    for t in panel.columns:
        s = panel[t]
        years = (s.index[-1] - s.index[0]).days / 365.25
        total = s.iloc[-1] / s.iloc[0] - 1
        cagr = (1 + total) ** (1 / years) - 1 if years > 0 else np.nan
        vol = weekly[t].std() * np.sqrt(52) if len(weekly) > 2 else np.nan
        sharpe = (cagr - rf_annual) / vol if vol and vol > 0 else np.nan
        rows[t] = {
            "start": s.index[0].date(),
            "end": s.index[-1].date(),
            "years": round(years, 2),
            "total_return": total,
            "cagr": cagr,
            "volatility": vol,
            "sharpe": sharpe,
            **_drawdown(s),
        }
    return pd.DataFrame.from_dict(rows, orient="index")


def rolling_cagr(panel: pd.DataFrame, years: int = 3) -> pd.DataFrame:
    """Annualised return over the trailing `years` at each date (NaN until enough history)."""
    offset = pd.DateOffset(years=years)
    past_dates = panel.index - offset
    past = panel.reindex(past_dates, method="ffill")
    past.index = panel.index
    past[panel.index - offset < panel.index[0]] = np.nan
    return (panel / past) ** (1 / years) - 1


def tracking_gap(panel: pd.DataFrame, a: str, b: str) -> float:
    """Annualised CAGR difference a - b over the panel period (e.g. feeder vs direct)."""
    m = metrics(panel[[a, b]])
    return float(m.loc[a, "cagr"] - m.loc[b, "cagr"])


@dataclass
class Event:
    ticker: str
    when: date
    description: str


def load_events(path: Path = EVENTS_CSV) -> list[Event]:
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8-sig") as fh:
        return [
            Event(r["ticker"].strip(), date.fromisoformat(r["date"].strip()), r["description"].strip())
            for r in csv.DictReader(fh)
            if r.get("ticker") and r.get("date")
        ]


# ---------------------------------------------------------------- risk-free rate


def load_rates(currency: str, rates_dir: Path = RATES_DIR) -> Optional[pd.Series]:
    """Annual cash rate in % for the currency (data/rates/<CCY>.csv), or None if not fetched yet."""
    path = rates_dir / f"{currency}.csv"
    if not path.exists():
        return None
    s = pd.read_csv(path, parse_dates=["date"]).set_index("date")["rate_pct"].sort_index().astype(float)
    return s[~s.index.duplicated(keep="last")]


@dataclass
class CashReturn:
    cagr: float                # annualised return of rolling cash at the historical rates (decimal)
    last_rate_date: date       # latest observation used
    carried_forward_days: int  # days at the end of the period beyond the last observation


def cash_return(rates_pct: pd.Series, start: pd.Timestamp, end: pd.Timestamp) -> CashReturn:
    """Grow 1 unit of cash day by day at the prevailing annual rate between start and end.

    Monthly or patchy series are carried forward to each day; the period before the first
    observation uses the first value.
    """
    days = pd.date_range(start, end, freq="D")
    daily = rates_pct.reindex(rates_pct.index.union(days)).sort_index().ffill().bfill().reindex(days)
    growth = float(np.prod(1 + daily.iloc[1:].to_numpy() / 100 / 365))
    years = (end - start).days / 365.25
    cagr = growth ** (1 / years) - 1 if years > 0 else 0.0
    last = rates_pct.index[rates_pct.index <= end].max() if (rates_pct.index <= end).any() else rates_pct.index[0]
    return CashReturn(cagr=cagr, last_rate_date=last.date(), carried_forward_days=max(0, (end - last).days))
