from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from etf_comparator.ishares import load_ishares_us_holdings_csv
from etf_comparator.metadata import HoldingsSnapshot
from etf_comparator.overlap import company_key, overlap, overlap_matrix


def snap(t, rows):
    return HoldingsSnapshot(t, date(2026, 11, 30), Path(f"{t}.csv"),
                            [{"holding_name": n, "weight_pct": w} for n, w in rows])


def test_company_key_matches_issuer_spellings():
    assert company_key("APPLE") == company_key("Apple Inc.")
    assert company_key("JPMORGAN CHASE & CO") == company_key("JPMorgan Chase & Co.")
    assert company_key("EXXONMOBIL HOLDINGS CORP") == company_key("ExxonMobil Holdings Corp.")
    assert company_key("ALPHABET CLASS A") != company_key("ALPHABET CLASS C")
    assert company_key("Woolworths Holdings Ltd") != company_key("WOOLWORTHS GROUP")
    assert company_key("Merck & Co Inc/NJ") == company_key("MERCK & CO INC")
    assert company_key("Coca-Cola Co/The") == company_key("COCA-COLA")


def test_overlap_is_sum_of_minimum_weights():
    a = snap("A", [("Apple", 6.0), ("Microsoft", 4.0), ("Shell", 1.0)] + [(f"X{i}", 1.0) for i in range(40)])
    b = snap("B", [("Apple Inc.", 2.0), ("Microsoft Corp", 5.0), ("Nestle", 3.0)] + [(f"Y{i}", 1.0) for i in range(40)])
    o = overlap("A", a, "B", b)
    assert o.pct == pytest.approx(6.0)          # min(6,2) + min(4,5)
    assert not o.lower_bound
    assert o.shared[0][0] == "Microsoft"        # largest overlap first


def test_top10_snapshot_gives_lower_bound_and_matrix_is_symmetric():
    full = snap("F", [(f"C{i}", 2.0) for i in range(50)])
    top10 = snap("T", [(f"C{i}", 3.0) for i in range(10)])
    m = overlap_matrix({"F": full, "T": top10, "N": None})
    assert m[("F", "T")].lower_bound and m[("F", "T")].pct == pytest.approx(20.0)
    assert m[("T", "F")].pct == m[("F", "T")].pct
    assert m[("F", "N")] is None


def test_us_holdings_csv(tmp_path):
    p = tmp_path / "URTH_holdings.csv"
    p.write_text(
        'iShares MSCI World ETF\n'
        'Fund Holdings as of,"Nov 30, 2026"\n'
        'Inception Date,"Jan 10, 2012"\n'
        '\n'
        'Ticker,Name,Sector,Asset Class,Market Value,Weight (%),Notional Value,Quantity,Price,Location,'
        'Exchange,Currency,FX Rate,Market Currency,Accrual Date\n'
        '"AAPL","APPLE","Information Technology","Equity","575,976,054.00","5.96","1","1","354.00",'
        '"United States","NASDAQ","USD","1.00","USD","-"\n'
        '"NVDA","NVIDIA","Information Technology","Equity","389,377,925.55","4.03","1","1","152.55",'
        '"United States","NASDAQ","USD","1.00","USD","-"\n'
        '"USD","USD CASH","Cash and/or Derivatives","Cash","1","0.20","1","1","1","United States","-","USD","1","USD","-"\n'
        '\n'
        '"The content contained herein is owned or licensed by BlackRock"\n'
    )
    f = load_ishares_us_holdings_csv(p)
    assert f.name == "iShares MSCI World ETF"
    assert f.holdings_as_of == date(2026, 11, 30)
    assert [h["holding_ticker"] for h in f.holdings] == ["AAPL", "NVDA"]
    assert f.holdings[0]["country"] == "United States"
    assert f.non_equity_weight_pct == pytest.approx(0.20)
    assert f.nav == []


def test_wisdomtree_holdings_csv(tmp_path):
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    from import_wisdomtree import parse_wisdomtree_holdings, ticker_from_name
    p = tmp_path / "fund-holdings-1000494-DGRA.csv"
    p.write_text("Sector,Name,Weight\nIT,Apple Inc,6.31%\nIT,Microsoft Corp,7.40%\nEnergy,NOV Inc,0.01%\n")
    rows = parse_wisdomtree_holdings(p)
    assert [r["holding_name"] for r in rows] == ["Microsoft Corp", "Apple Inc", "NOV Inc"]
    assert rows[0]["weight_pct"] == pytest.approx(7.40)
    assert ticker_from_name(p) == "DGRA"
