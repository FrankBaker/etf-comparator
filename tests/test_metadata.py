from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from etf_comparator.metadata import ETF, METADATA_CSV, validate_all

BASE = dict(
    ticker="TEST",
    yahoo_symbol="TEST.JO",
    name="Test ETF",
    issuer="Test",
    exchange="JSE",
    trading_currency="ZAR",
    domicile="ZA",
    structure="jse_local",
    distribution_policy="distributing",
)

HEADER = (
    "ticker,yahoo_symbol,name,issuer,exchange,trading_currency,domicile,structure,"
    "distribution_policy,ter_pct,underlying_ter_pct,underlying_fund,factsheet_date\n"
)


def write(tmp: Path, csv_body: str, holdings: dict[str, str] | None = None) -> tuple[Path, Path]:
    meta = tmp / "etfs.csv"
    meta.write_text(HEADER + csv_body)
    hdir = tmp / "holdings"
    hdir.mkdir()
    for rel, body in (holdings or {}).items():
        p = hdir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    return meta, hdir


def test_repo_metadata_has_no_errors():
    _, report = validate_all(METADATA_CSV)
    assert report.errors == []


def test_feeder_all_in_ter_and_flags():
    feeder = {**BASE, "structure": "jse_feeder", "underlying_fund": "X", "ter_pct": 0.2}
    etf = ETF(**feeder, underlying_ter_pct=0.07, ter_includes_underlying="N")
    assert etf.all_in_ter_pct == pytest.approx(0.27)
    # SA MDD TER is look-through: don't double count
    assert ETF(**feeder, underlying_ter_pct=0.07, ter_includes_underlying="Y").all_in_ter_pct == 0.2
    # Unknown whether TER includes the underlying fund: refuse to guess
    assert ETF(**feeder, underlying_ter_pct=0.07).all_in_ter_pct is None
    assert "ter_includes_underlying" in ETF(**feeder).missing_fields()
    assert not etf.uses_offshore_allowance
    assert not etf.us_estate_tax_exposure


def test_us_listed_flags():
    etf = ETF(**{**BASE, "exchange": "NYSE", "trading_currency": "USD", "domicile": "US", "structure": "us_listed"})
    assert etf.us_estate_tax_exposure
    assert etf.uses_offshore_allowance


@pytest.mark.parametrize(
    "override",
    [
        {"structure": "jse_feeder"},                       # feeder without underlying_fund
        {"exchange": "LSE"},                               # jse_local not on JSE
        {"structure": "us_listed", "exchange": "NYSE"},    # us_listed but domicile ZA
        {"ter_pct": 7},                                    # implausible TER
        {"trading_currency": "rand"},                      # bad currency
        {"distribution_policy": "reinvest"},               # bad enum
        {"isin": "ZAE00012345"},                           # 11-char ISIN
    ],
)
def test_invalid_rows_rejected(override):
    with pytest.raises(ValidationError):
        ETF(**{**BASE, **override})


def test_duplicate_ticker_and_orphan_holdings(tmp_path):
    row = "A,A.JO,A,I,JSE,ZAR,ZA,jse_local,distributing,,,,\n"
    meta, hdir = write(tmp_path, row + row, {"ZZZ/2026-10-31.csv": "holding_name,weight_pct\nX,1\n"})
    _, report = validate_all(meta, hdir, today=date(2026, 11, 30))
    assert any("duplicate ticker" in e for e in report.errors)
    assert any("no matching ticker" in e for e in report.errors)


def test_holdings_checks_and_staleness(tmp_path):
    row = "A,A.JO,A,I,JSE,ZAR,ZA,jse_local,distributing,0.1,,,2026-01-31\n"
    holdings = {
        "A/2026-01-31.csv": "holding_name,weight_pct\nBig,60\nBigger,50\n",  # sums to 110
        "A/bad-name.csv": "holding_name,weight_pct\nX,1\n",
    }
    meta, hdir = write(tmp_path, row, holdings)
    etfs, report = validate_all(meta, hdir, today=date(2026, 11, 30))
    assert any("over 100%" in e for e in report.errors)
    assert any("YYYY-MM-DD" in e for e in report.errors)
    assert any("factsheet_date" in w and "days old" in w for w in report.warnings)
    assert "A" in etfs


def test_top10(tmp_path):
    body = "holding_name,weight_pct\n" + "".join(f"H{i},{i}\n" for i in range(1, 13))
    row = "A,A.JO,A,I,JSE,ZAR,ZA,jse_local,distributing,,,,\n"
    meta, hdir = write(tmp_path, row, {"A/2026-11-30.csv": body})
    from etf_comparator.metadata import latest_holdings

    snap = latest_holdings("A", hdir)
    assert snap.top10_weight_pct == sum(range(3, 13))
    assert snap.top10[0]["holding_name"] == "H12"


def test_excel_sa_dates_accepted():
    etf = ETF(**BASE, factsheet_date="27/11/2026", inception_date="03/10/2014")
    assert etf.factsheet_date == date(2026, 11, 27)
    assert etf.inception_date == date(2014, 10, 3)
