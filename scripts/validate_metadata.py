"""Validate data/metadata/etfs.csv and data/holdings/.

Usage:
    python scripts/validate_metadata.py            # errors fail, warnings print
    python scripts/validate_metadata.py --strict   # warnings fail too
    python scripts/validate_metadata.py --summary  # also print a table of derived fields
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from etf_comparator.metadata import latest_holdings, validate_all  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--strict", action="store_true", help="treat warnings as errors")
    parser.add_argument("--summary", action="store_true", help="print derived fields per ETF")
    args = parser.parse_args()

    etfs, report = validate_all()

    for e in report.errors:
        print(f"ERROR   {e}")
    for w in report.warnings:
        print(f"WARNING {w}")

    if args.summary and etfs:
        print()
        print(f"{'Ticker':<8} {'Struct':<15} {'Dom':<4} {'Policy':<13} {'All-in TER':>10} {'Top10 %':>8} {'US estate':>9} {'Offshore':>8}")
        for t, etf in etfs.items():
            snap = latest_holdings(t)
            ter = f"{etf.all_in_ter_pct:.2f}" if etf.all_in_ter_pct is not None else "-"
            top10 = f"{snap.top10_weight_pct:.1f}" if snap else "-"
            print(
                f"{t:<8} {etf.structure.value:<15} {etf.domicile:<4} {etf.distribution_policy.value:<13} "
                f"{ter:>10} {top10:>8} {'YES' if etf.us_estate_tax_exposure else 'no':>9} "
                f"{'yes' if etf.uses_offshore_allowance else 'no':>8}"
            )

    print()
    print(f"{len(etfs)} ETFs loaded, {len(report.errors)} errors, {len(report.warnings)} warnings")

    if report.errors or (args.strict and report.warnings):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
