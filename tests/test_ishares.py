from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pytest

from etf_comparator.ishares import load_ishares_fund, parse_ishares_date

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from import_ishares import compare_and_update  # noqa: E402


def _row(*cells):
    inner = "".join(
        f'<ss:Cell><ss:Data ss:Type="String">{c}</ss:Data></ss:Cell>' if c is not None else "<ss:Cell/>"
        for c in cells
    )
    return f"<ss:Row>{inner}</ss:Row>"


def _sheet(name, rows):
    return f'<ss:Worksheet ss:Name="{name}"><ss:Table>{"".join(rows)}</ss:Table></ss:Worksheet>'


HOLD_HDR = ("Issuer Ticker", "Name", "Sector", "Asset Class", "Market Value", "Weight (%)",
            "Notional Value", "Nominal", "Market Currency")


def make_file(tmp_path: Path, ter="0.20%", use="Accumulating") -> Path:
    holdings = [_row("All"), _row("as of", "27/Nov/2026"), _row(*HOLD_HDR)]
    holdings += [_row(f"T{i}", f"CO {i}", "Tech", "Equity", "USD 1", f"{i}.00", "1", "1", "USD") for i in range(1, 13)]
    holdings += [_row("USD", "USD CASH", "Cash and/or Derivatives", "Cash", "USD 1", "0.30", "1", "1", "USD"),
                 _row("ESZ6", "S&amp;P500 EMINI", "Cash and/or Derivatives", "Futures", "USD 0", "0.00", "9", "1", "USD"),
                 _row(), _row("Detailed Holdings and Analytics contains ...")]
    xml = (
        '<?xml version="1.0"?><ss:Workbook xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">'
        + _sheet("Fund Header", [_row("Test Fund UCITS ETF")])
        + _sheet("Key Facts", [
            _row("Net Assets of Fund", "USD 144,275,076,358", "as of 27/Nov/2026"),
            _row("Share Class Launch Date", "25/Sept/2009"),
            _row("Share Class Currency", "USD"),
            _row("Total Expense Ratio", ter),
            _row("ISIN", "IE00B4L5Y983"),
            _row("Use of Income", use),
        ])
        + _sheet("Portfolio Characteristics", [
            _row("Number of Holdings", "1252", "as of 27/Nov/2026"),
            _row("P/E Ratio", "24.01", "as of 27/Nov/2026"),
            _row("P/B Ratio", "3.89", "as of 27/Nov/2026"),
        ])
        + _sheet("Holdings", holdings)
        + _sheet("Historical NAVs", [_row(None, "Historical NAVs"), _row("27/Nov/2026", "139.31"),
                                     _row("26/Nov/2026", "137.31"), _row(), _row("The figures shown ...")])
        + "</ss:Workbook>"
    )
    p = tmp_path / "fund.xls"
    p.write_text(xml)
    return p


def test_parse_dates_including_sept():
    assert parse_ishares_date("25/Sept/2009") == date(2009, 9, 25)
    assert parse_ishares_date("27/Nov/2026") == date(2026, 11, 27)


def test_load_fund(tmp_path):
    f = load_ishares_fund(make_file(tmp_path))
    assert f.isin == "IE00B4L5Y983"
    assert f.ter_pct == pytest.approx(0.20)
    assert f.fund_net_assets_millions == 144275
    assert f.use_of_income == "accumulating"
    assert f.launch_date == date(2009, 9, 25)
    assert f.holdings_as_of == date(2026, 11, 27)
    assert len(f.holdings) == 12                       # cash and futures excluded
    assert f.holdings[0]["holding_name"] == "CO 12"    # sorted by weight
    assert f.non_equity_weight_pct == pytest.approx(0.30)
    assert f.nav == [(date(2026, 11, 26), 137.31), (date(2026, 11, 27), 139.31)]  # ascending
    assert f.nav_currency == "USD"
    assert f.pe_ratio == pytest.approx(24.01) and f.pb_ratio == pytest.approx(3.89)
    assert f.valuation_date == date(2026, 11, 27)


def test_compare_reports_then_updates(tmp_path):
    f = load_ishares_fund(make_file(tmp_path, ter="0.15%"))
    row = {"ter_pct": "0.20", "aum_millions": "1", "aum_currency": "USD", "factsheet_date": "2026-01-01",
           "distribution_policy": "accumulating", "inception_date": "2009-09-25"}
    errors, changes = compare_and_update(row, f, update=False)
    assert errors == [] and row["ter_pct"] == "0.20"   # report only
    assert any(c.startswith("ter_pct") for c in changes)
    compare_and_update(row, f, update=True)
    assert row["ter_pct"] == "0.15" and row["aum_millions"] == "144275" and row["factsheet_date"] == "2026-11-27"
    assert row["pe_ratio"] == "24.01" and row["pb_ratio"] == "3.89" and row["valuation_date"] == "2026-11-27"


def test_identity_mismatch_is_error(tmp_path):
    f = load_ishares_fund(make_file(tmp_path, use="Distributing"))
    row = {"distribution_policy": "accumulating", "inception_date": "2009-09-25"}
    errors, _ = compare_and_update(row, f, update=True)
    assert any("distribution_policy" in e for e in errors)
    assert row["distribution_policy"] == "accumulating"  # never auto-changed


def test_rejects_non_ishares_file(tmp_path):
    p = tmp_path / "x.xls"
    p.write_text('<?xml version="1.0"?><ss:Workbook xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet"></ss:Workbook>')
    with pytest.raises(ValueError, match="iShares fund download"):
        load_ishares_fund(p)
