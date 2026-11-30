"""Fund-facts layout shared by the app and the PDF report."""

from __future__ import annotations

from typing import Optional

from etf_comparator.metadata import ETF, HoldingsSnapshot

FACT_SECTIONS: list[tuple[str, list[tuple[str, str]]]] = [
    ("Identity", [
        ("name", "Name"), ("issuer", "Issuer"), ("isin", "ISIN"), ("exchange", "Exchange"),
        ("yahoo_symbol", "Yahoo symbol"), ("trading_currency", "Trading currency"), ("base_currency", "Base currency"),
    ]),
    ("Structure", [
        ("domicile", "Domicile"), ("structure", "Structure"), ("underlying_fund", "Underlying fund"),
        ("index_name", "Index"), ("asset_class", "Asset class"), ("replication", "Replication"),
        ("distribution_policy", "Distributing / accumulating"), ("distribution_frequency", "Distribution frequency"),
    ]),
    ("Costs (% p.a.)", [
        ("ter_pct", "TER"), ("tic_pct", "TIC"), ("underlying_ter_pct", "Underlying fund TER"),
        ("ter_includes_underlying", "TER includes underlying"), ("_all_in_ter", "All-in TER"),
    ]),
    ("Size and age", [
        ("_aum", "Fund size (millions)"), ("inception_date", "Inception"),
    ]),
    ("South African investor", [
        ("tfsa_eligible", "TFSA eligible"), ("_offshore", "Uses offshore allowance"),
        ("_estate", "US estate tax exposure"), ("securities_lending", "Securities lending"),
    ]),
    ("Valuation", [
        ("pe_ratio", "P/E ratio"), ("pb_ratio", "P/B ratio"), ("valuation_date", "Valuation as of"),
    ]),
    ("Concentration", [
        ("_top10", "Top-10 weight %"), ("_n_holdings", "Holdings in snapshot"), ("_holdings_date", "Holdings as of"),
    ]),
    ("Source", [
        ("factsheet_date", "Factsheet date"), ("factsheet_url", "Factsheet"), ("notes", "Notes"),
    ]),
]


def fact_value(e: ETF, snap: Optional[HoldingsSnapshot], key: str) -> Optional[str]:
    """Display string for one fact, or None if blank."""
    if key in ("pe_ratio", "pb_ratio"):
        v = getattr(e, key)
        return None if v is None else f"{v:.1f}"
    if key in ("_all_in_ter", "ter_pct", "tic_pct", "underlying_ter_pct"):
        v = e.all_in_ter_pct if key == "_all_in_ter" else getattr(e, key)
        return None if v is None else f"{v:.2f}"
    if key == "_aum":
        return f"{e.aum_millions:,.0f} {e.aum_currency or ''}".strip() if e.aum_millions is not None else None
    if key == "_offshore":
        return "Yes" if e.uses_offshore_allowance else "No"
    if key == "_estate":
        return "YES" if e.us_estate_tax_exposure else "No"
    if key in ("_top10", "_n_holdings", "_holdings_date"):
        if snap is None:
            return None
        return {"_top10": f"{snap.top10_weight_pct:.1f}", "_n_holdings": str(len(snap.rows)),
                "_holdings_date": str(snap.as_of)}[key]
    v = getattr(e, key)
    if v is None:
        return None
    return str(v.value if hasattr(v, "value") else v)


def display_name(n: str) -> str:
    """iShares files spell names in capitals; make them readable."""
    return n.title() if n.isupper() else n
