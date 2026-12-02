"""Download exchange prices (Yahoo) and USD/ZAR (FRED) into data/.

Run on your own machine; the hosted app only reads the files this writes.

    python scripts/fetch_prices.py              # FX + every ETF without an issuer NAV file
    python scripts/fetch_prices.py --all        # FX + every ETF in etfs.csv
    python scripts/fetch_prices.py STXWDM       # FX + just these tickers
    python scripts/fetch_prices.py --fx-only    # just USD/ZAR
    python scripts/fetch_prices.py --fx-file ~/Downloads/DEXSFUS.csv
                                                # use a FRED CSV downloaded in the browser

USD/ZAR and the cash rates used for Sharpe ratios (US 3-month T-bills, SA treasury
bills -> data/rates/) use the FRED API if FRED_API_KEY is set in the environment (recommended;
free key from fred.stlouisfed.org), otherwise FRED's CSV download.

Writes data/fx/USDZAR.csv and data/prices/<TICKER>.csv (date, close, adj_close, currency).
Prices quoted in cents/pence on Yahoo are converted to rand/pounds.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from etf_comparator.metadata import load_etfs  # noqa: E402
from etf_comparator.prices import (  # noqa: E402
    FRED_USDZAR,
    FRED_URL,
    fetch_fred,
    parse_fred_csv,
    fetch_yahoo,
    largest_daily_moves,
    summarise,
    write_fx,
    write_prices,
)
from etf_comparator.backtest import NAV_DIR, RATES_DIR, RISK_FREE_SERIES, dividends_missing  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("tickers", nargs="*", help="tickers from etfs.csv (default: those without NAV files)")
    parser.add_argument("--all", action="store_true", help="fetch prices for every ETF, even those with NAV files")
    parser.add_argument("--skip-fx", action="store_true")
    parser.add_argument("--fx-only", action="store_true", help="fetch USD/ZAR only, no ETF prices")
    parser.add_argument("--fx-file", type=Path, help="FRED DEXSFUS CSV downloaded manually, instead of fetching")
    args = parser.parse_args()

    etfs = load_etfs()
    failed = False

    if not args.skip_fx:
        try:
            if args.fx_file:
                rows = parse_fred_csv(args.fx_file.expanduser().read_text(encoding="utf-8-sig"))
                origin = args.fx_file.name
            else:
                rows = fetch_fred(FRED_USDZAR)
                origin = f"FRED {FRED_USDZAR}" + (" via API" if os.environ.get("FRED_API_KEY") else "")
            path = write_fx("USDZAR", rows)
            print(f"USD/ZAR   {summarise(rows)} ({origin})  -> {path.relative_to(path.parents[2])}")
            for d, ch in largest_daily_moves(rows, 0.08):
                print(f"  check   USD/ZAR moved {ch:+.1%} on {d}")
        except Exception as exc:  # noqa: BLE001
            print(f"ERROR     USD/ZAR: {exc}")
            print("          Workaround: download " + FRED_URL.format(series=FRED_USDZAR))
            print("          in your browser, then: python scripts/fetch_prices.py --fx-file ~/Downloads/<file>.csv")
            failed = True

    if not args.skip_fx:
        for ccy, (series_id, label) in RISK_FREE_SERIES.items():
            try:
                rows = fetch_fred(series_id)
                RATES_DIR.mkdir(parents=True, exist_ok=True)
                path = RATES_DIR / f"{ccy}.csv"
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write("date,rate_pct\n")
                    fh.writelines(f"{d.isoformat()},{v}\n" for d, v in rows)
                print(f"{ccy} cash  {summarise(rows)} ({label}, FRED {series_id})  -> data/rates/{ccy}.csv")
            except Exception as exc:  # noqa: BLE001
                print(f"ERROR     {ccy} risk-free rate ({series_id}): {exc}")
                failed = True

    if args.fx_only:
        return 1 if failed else 0

    if args.tickers:
        unknown = [t for t in args.tickers if t not in etfs]
        if unknown:
            print(f"ERROR     not in etfs.csv: {', '.join(unknown)}")
            return 1
        tickers = args.tickers
    elif args.all:
        tickers = list(etfs)
    else:
        tickers = [t for t in etfs if not (NAV_DIR / f"{t}.csv").exists()]

    for i, t in enumerate(tickers):
        if i:
            time.sleep(2)  # be polite; Yahoo rate-limits bursts
        sym = etfs[t].yahoo_symbol
        try:
            hist = fetch_yahoo(sym)
        except Exception as exc:  # noqa: BLE001
            print(f"ERROR     {t} ({sym}): {exc}")
            failed = True
            continue
        path = write_prices(t, hist)
        adj = [(d, a) for d, _, a in hist.rows]
        print(f"{t:<9} {summarise(adj)} in {hist.currency}  -> {path.relative_to(path.parents[2])}")
        if hist.currency != etfs[t].trading_currency and not (etfs[t].trading_currency == "GBX" and hist.currency == "GBP"):
            print(f"  check   Yahoo currency {hist.currency} differs from etfs.csv trading_currency {etfs[t].trading_currency}")
        for d, ch in largest_daily_moves(adj):
            print(f"  check   {t} moved {ch:+.1%} on {d} - bad tick or unit change?")
        if etfs[t].distribution_policy.value == "distributing":
            import pandas as pd
            idx = pd.to_datetime([d for d, _, _ in hist.rows])
            close = pd.Series([c for _, c, _ in hist.rows], index=idx)
            adjs = pd.Series([a for _, _, a in hist.rows], index=idx)
            if dividends_missing(close, adjs):
                print(f"  check   {t}: Yahoo's adjusted prices carry almost no dividends. "
                      f"Add data/distributions/{t}.csv for a true total return.")

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
