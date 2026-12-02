"""Import iShares fund downloads: holdings snapshot, NAV history, key-facts check.

Download the file from the fund's iShares page (Holdings -> Download), save it in
downloads/, then:

    python scripts/import_ishares.py downloads/*.xls
    python scripts/import_ishares.py downloads/*.xls --update-metadata
    python scripts/import_ishares.py downloads/URTH_holdings.csv     # iShares US holdings CSV

US-site holdings CSVs carry no ISIN, so they are matched to etfs.csv by fund name
(or pass --ticker). They give holdings only: no NAV history or key facts.

The ETF is matched to etfs.csv by ISIN, so file names don't matter.

Writes:
    data/holdings/<TICKER>/<as-of>.csv   equity holdings (cash/futures summarised in the output)
    data/nav/<TICKER>.csv                full daily NAV history (date,nav,currency)

Without --update-metadata, differences between the file's Key Facts and etfs.csv
are only reported. With it, ter_pct, aum_millions, aum_currency,
factsheet_date, pe_ratio, pb_ratio and valuation_date are updated in etfs.csv. Identity fields (ISIN, policy, launch
date) are never changed automatically; mismatches there are reported as errors.
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from etf_comparator.ishares import ISharesFund, load_ishares_fund, load_ishares_us_holdings_csv  # noqa: E402
from etf_comparator.metadata import DATA_DIR, HOLDINGS_DIR, METADATA_CSV  # noqa: E402

NAV_DIR = DATA_DIR / "nav"
VALUATION_COLUMNS = ["pe_ratio", "pb_ratio", "valuation_date"]
HOLDINGS_COLUMNS = ["holding_name", "holding_ticker", "weight_pct", "sector", "country", "market_currency"]


def read_metadata(path: Path) -> tuple[list[str], list[dict]]:
    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        return list(reader.fieldnames or []), list(reader)


def write_metadata(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def write_holdings(ticker: str, fund: ISharesFund, holdings_dir: Path) -> Path:
    out = holdings_dir / ticker / f"{fund.holdings_as_of.isoformat()}.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=HOLDINGS_COLUMNS, lineterminator="\n")
        w.writeheader()
        for h in fund.holdings:
            w.writerow({k: ("" if h.get(k) is None else h[k]) for k in HOLDINGS_COLUMNS})
    return out


def write_nav(ticker: str, fund: ISharesFund, nav_dir: Path) -> Path:
    out = nav_dir / f"{ticker}.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["date", "nav", "currency"])
        for d, v in fund.nav:
            w.writerow([d.isoformat(), v, fund.nav_currency or ""])
    return out


def _fmt(v) -> str:
    return "(blank)" if v in (None, "") else str(v)


def compare_and_update(row: dict, fund: ISharesFund, update: bool) -> tuple[list[str], list[str]]:
    """Return (errors, changes). Mutates row only when update=True."""
    errors, changes = [], []

    if fund.use_of_income and row.get("distribution_policy") and fund.use_of_income != row["distribution_policy"]:
        errors.append(f"distribution_policy: etfs.csv says {row['distribution_policy']}, file says {fund.use_of_income}")
    if fund.launch_date and row.get("inception_date") and fund.launch_date.isoformat() != row["inception_date"]:
        errors.append(f"inception_date: etfs.csv {row['inception_date']}, file {fund.launch_date}")

    as_of = fund.fact_as_of("Net Assets of Fund") or fund.holdings_as_of
    proposed = {
        "ter_pct": f"{fund.ter_pct:.2f}" if fund.ter_pct is not None else None,
        "aum_millions": str(fund.fund_net_assets_millions) if fund.fund_net_assets_millions is not None else None,
        "aum_currency": (fund.fact("Net Assets of Fund") or "").split(" ")[0] or None,
        "factsheet_date": as_of.isoformat(),
        "pe_ratio": f"{fund.pe_ratio:.2f}" if fund.pe_ratio is not None else None,
        "pb_ratio": f"{fund.pb_ratio:.2f}" if fund.pb_ratio is not None else None,
        "valuation_date": fund.valuation_date.isoformat() if fund.valuation_date else None,
    }
    for key, new in proposed.items():
        if new is None:
            continue
        old = row.get(key) or ""
        same = old == new
        if not same and key in ("ter_pct", "pe_ratio", "pb_ratio") and old:
            try:
                same = abs(float(old) - float(new)) < 1e-9
            except ValueError:
                same = False
        if not same:
            changes.append(f"{key}: {_fmt(old)} -> {new}")
            if update:
                row[key] = new
    return errors, changes


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--update-metadata", action="store_true", help="write TER/AUM/factsheet_date into etfs.csv")
    parser.add_argument("--ticker", help="etfs.csv ticker for a US holdings CSV whose fund name doesn't match")
    args = parser.parse_args()

    fieldnames, rows = read_metadata(METADATA_CSV)
    for col in VALUATION_COLUMNS:  # older etfs.csv files predate these columns
        if col not in fieldnames:
            fieldnames.insert(fieldnames.index("notes") if "notes" in fieldnames else len(fieldnames), col)
    by_isin = {r["isin"]: r for r in rows if r.get("isin")}
    failed = False
    metadata_changed = False

    for path in args.files:
        print(f"\n== {path.name}")
        us_csv = path.suffix.lower() == ".csv"
        try:
            fund = load_ishares_us_holdings_csv(path) if us_csv else load_ishares_fund(path)
        except Exception as exc:  # noqa: BLE001 - report and carry on with other files
            print(f"  ERROR could not read file: {exc}")
            failed = True
            continue

        if us_csv:
            by_ticker = {r["ticker"]: r for r in rows}
            by_name = {r["name"].strip().lower(): r for r in rows}
            row = by_ticker.get(args.ticker) if args.ticker else by_name.get(fund.name.strip().lower())
            if row is None:
                print(f"  ERROR '{fund.name}' doesn't match a name in etfs.csv; rerun with --ticker <TICKER>")
                failed = True
                continue
        else:
            row = by_isin.get(fund.isin)
            if row is None:
                print(f"  ERROR ISIN {fund.isin} ({fund.name}) is not in etfs.csv. Add a row for it first.")
                failed = True
                continue
        ticker = row["ticker"]
        print(f"  {fund.name}  ->  {ticker}" + ("" if us_csv else f"  (ISIN {fund.isin})"))

        hpath = write_holdings(ticker, fund, HOLDINGS_DIR)
        top10 = sum(h["weight_pct"] for h in fund.holdings[:10])
        print(
            f"  holdings  {len(fund.holdings)} equities as of {fund.holdings_as_of}, "
            f"top-10 {top10:.1f}%, cash/other {fund.non_equity_weight_pct:.2f}%  -> {hpath.relative_to(DATA_DIR.parent)}"
        )

        if us_csv:
            print("  (US holdings CSV: holdings only; prices come from scripts/fetch_prices.py)")
            continue

        if fund.use_of_income == "distributing" or row.get("distribution_policy") == "distributing":
            # A distributing share class's NAV drops on each payout: it is not a total-return series.
            print("  NAV       skipped: distributing share class (NAV excludes paid-out dividends); "
                  "the backtest uses Yahoo adjusted prices instead")
            npath = None
        else:
            npath = write_nav(ticker, fund, NAV_DIR) if fund.nav else None
        if npath is not None:
            print(
                f"  NAV       {len(fund.nav)} days {fund.nav[0][0]} .. {fund.nav[-1][0]} ({fund.nav_currency})"
                f"  -> {npath.relative_to(DATA_DIR.parent)}"
            )

        errors, changes = compare_and_update(row, fund, args.update_metadata)
        for e in errors:
            print(f"  ERROR     {e}")
        failed |= bool(errors)
        if changes:
            verb = "updated" if args.update_metadata else "differs (use --update-metadata to apply)"
            for c in changes:
                print(f"  metadata  {verb}: {c}")
            metadata_changed |= args.update_metadata
        else:
            print("  metadata  matches etfs.csv")

    if metadata_changed:
        write_metadata(METADATA_CSV, fieldnames, rows)
        print(f"\netfs.csv updated. Run: python scripts/validate_metadata.py --summary")

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
