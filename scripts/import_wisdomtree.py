"""Import WisdomTree fund-holdings CSVs (from the fund page's Holdings section).

    python scripts/import_wisdomtree.py downloads/fund-holdings-*-GGRA.csv downloads/fund-holdings-*-DGRA.csv
    python scripts/import_wisdomtree.py downloads/x.csv --ticker GGRA --as-of 2026-11-30

The file has three columns (Sector, Name, Weight as "4.56%") and no date, so the
snapshot is dated by --as-of, or else by the file's modification date (the day you
downloaded it). The ticker is taken from the end of the file name
("fund-holdings-1000422-GGRA.csv") unless --ticker is given.
Writes data/holdings/<TICKER>/<date>.csv.
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from etf_comparator.metadata import HOLDINGS_DIR, load_etfs  # noqa: E402

COLUMNS = ["holding_name", "holding_ticker", "weight_pct", "sector", "country"]


def parse_wisdomtree_holdings(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        missing = {"Name", "Weight"} - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"{path.name}: not a WisdomTree holdings file (missing {', '.join(sorted(missing))})")
        rows = []
        for r in reader:
            name = (r.get("Name") or "").strip()
            w = (r.get("Weight") or "").strip().rstrip("%").replace(",", "")
            if not name or not w:
                continue
            rows.append({"holding_name": name, "holding_ticker": "", "weight_pct": float(w),
                         "sector": (r.get("Sector") or "").strip(), "country": ""})
    if not rows:
        raise ValueError(f"{path.name}: no holdings found")
    rows.sort(key=lambda h: h["weight_pct"], reverse=True)
    return rows


def ticker_from_name(path: Path) -> str | None:
    m = re.search(r"-([A-Z0-9]{2,12})\.csv$", path.name)
    return m.group(1) if m else None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+", type=Path)
    ap.add_argument("--ticker", help="etfs.csv ticker (default: from the file name)")
    ap.add_argument("--as-of", type=date.fromisoformat, help="snapshot date YYYY-MM-DD (default: file date)")
    args = ap.parse_args()

    etfs = load_etfs()
    failed = False
    for path in args.files:
        ticker = args.ticker or ticker_from_name(path)
        if ticker not in etfs:
            print(f"ERROR     {path.name}: ticker {ticker!r} not in etfs.csv (use --ticker)")
            failed = True
            continue
        try:
            rows = parse_wisdomtree_holdings(path)
        except (ValueError, OSError) as exc:
            print(f"ERROR     {exc}")
            failed = True
            continue
        as_of = args.as_of or datetime.fromtimestamp(path.stat().st_mtime).date()
        out = HOLDINGS_DIR / ticker / f"{as_of.isoformat()}.csv"
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(out, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=COLUMNS, lineterminator="\n")
            w.writeheader()
            w.writerows(rows)
        total = sum(r["weight_pct"] for r in rows)
        top10 = sum(r["weight_pct"] for r in rows[:10])
        print(f"{ticker:<7} {len(rows)} holdings, weights sum {total:.1f}%, top-10 {top10:.1f}%  "
              f"-> {out.relative_to(HOLDINGS_DIR.parent.parent)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
