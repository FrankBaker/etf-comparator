from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from etf_comparator.backtest import (
    FundSeries,
    dividends_missing,
    reinvest_distributions,
    build_panel,
    convert,
    growth,
    load_events,
    metrics,
    rolling_cagr,
)


def bdays(start, n):
    return pd.bdate_range(start, periods=n)


def fund(ticker, idx, values, ccy="USD"):
    return FundSeries(ticker, pd.Series(values, index=idx, name=ticker, dtype=float), ccy, "NAV")


def test_convert_usd_to_zar_uses_latest_fix_on_or_before():
    idx = pd.DatetimeIndex(["2026-01-05", "2026-01-06", "2026-01-07"])
    f = fund("A", idx, [10, 10, 10])
    fx = pd.Series([18.0, 19.0], index=pd.DatetimeIndex(["2026-01-02", "2026-01-06"]))  # no fix on 7th
    z = convert(f, "ZAR", fx)
    assert list(z) == [180.0, 190.0, 190.0]
    assert list(convert(fund("B", idx, [180, 190, 190], "ZAR"), "USD", fx)) == [10.0, 10.0, 10.0]


def test_convert_drops_days_when_fx_too_stale():
    idx = pd.DatetimeIndex(["2026-01-05", "2026-02-05"])
    fx = pd.Series([18.0], index=pd.DatetimeIndex(["2026-01-05"]))
    assert len(convert(fund("A", idx, [1, 1]), "ZAR", fx)) == 1


def test_panel_common_period_and_holiday_fill():
    a = fund("A", bdays("2020-01-01", 300), np.linspace(100, 130, 300))
    b_idx = bdays("2020-03-02", 200).delete(10)          # B starts later and misses a day
    b = fund("B", b_idx, np.linspace(50, 60, 199))
    p = build_panel([a, b], currency="USD")
    assert p.index[0] == pd.Timestamp("2020-03-02")      # common start
    assert p.index[-1] == b_idx[-1]                       # common end
    assert not p.isna().any().any()
    assert b_idx[10 - 1] < bdays("2020-03-02", 200)[10] < b_idx[10]  # the gap is filled
    assert pd.Timestamp(bdays("2020-03-02", 200)[10]) in p.index


def test_no_overlap_is_error():
    a = fund("A", bdays("2020-01-01", 10), range(1, 11))
    b = fund("B", bdays("2021-01-01", 10), range(1, 11))
    with pytest.raises(ValueError):
        build_panel([a, b], currency="USD")


def test_metrics_cagr_drawdown_recovery():
    idx = pd.DatetimeIndex(["2020-01-01", "2020-07-01", "2021-01-01", "2022-01-01", "2022-01-03"])
    p = pd.DataFrame({"A": [100.0, 50.0, 80.0, 121.0, 121.0]}, index=idx)
    m = metrics(p).loc["A"]
    years = (idx[-1] - idx[0]).days / 365.25
    assert m["total_return"] == pytest.approx(0.21)
    assert m["cagr"] == pytest.approx(1.21 ** (1 / years) - 1)
    assert m["max_drawdown"] == pytest.approx(-0.5)
    assert m["drawdown_peak"] == date(2020, 1, 1)
    assert m["drawdown_trough"] == date(2020, 7, 1)
    assert m["recovered_on"] == date(2022, 1, 1)


def test_metrics_never_recovered():
    p = pd.DataFrame({"A": [100.0, 80.0, 90.0]}, index=pd.DatetimeIndex(["2020-01-01", "2020-06-01", "2021-01-01"]))
    assert metrics(p).loc["A", "recovered_on"] is None


def test_rolling_cagr():
    idx = pd.date_range("2020-01-01", "2024-01-01", freq="D")
    values = 100 * 1.10 ** ((idx - idx[0]).days / 365.25)   # steady 10% a year
    r = rolling_cagr(pd.DataFrame({"A": values}, index=idx), years=3)["A"]
    assert r.loc[:"2022-12-31"].isna().all()
    assert r.iloc[-1] == pytest.approx(0.10, abs=1e-3)


def test_growth_starts_at_base():
    p = pd.DataFrame({"A": [2.0, 3.0]}, index=pd.DatetimeIndex(["2020-01-01", "2020-01-02"]))
    assert list(growth(p)["A"]) == [10_000.0, 15_000.0]


def test_events_file_loads():
    ev = load_events()
    assert any(e.ticker == "STXWDM" for e in ev)


def test_reinvest_distributions():
    idx = pd.DatetimeIndex(["2026-01-05", "2026-01-06", "2026-01-07"])
    close = pd.Series([100.0, 98.0, 98.0], index=idx)          # drops by the 2.00 paid out
    dist = pd.DataFrame({"ex_date": pd.to_datetime(["2026-01-06"]), "amount": [2.0]})
    tr = reinvest_distributions(close, dist)
    assert list(tr) == pytest.approx([100.0, 100.0, 100.0])   # total return flat, as it should be


def test_dividends_missing_detection():
    idx = pd.date_range("2015-01-01", "2025-01-01", freq="B")
    close = pd.Series(100.0, index=idx)
    assert dividends_missing(close, close)                      # adj == close over 10 years
    adj = close * np.linspace(0.6, 1.0, len(idx))               # ~5%/yr of dividends
    assert not dividends_missing(close, adj)
    short = close.iloc[:300]
    assert not dividends_missing(short, short)                  # too short to judge


def test_series_truncated_to_distribution_coverage(tmp_path):
    from etf_comparator.backtest import load_series
    idx = pd.bdate_range("2015-01-01", "2024-12-31")
    (tmp_path / "prices").mkdir(); (tmp_path / "dist").mkdir(); (tmp_path / "nav").mkdir()
    pd.DataFrame({"date": idx.date, "close": 10.0, "adj_close": 10.0, "currency": "ZAR"}).to_csv(
        tmp_path / "prices" / "X.csv", index=False)
    pd.DataFrame({"ex_date": ["2022-01-19", "2022-04-20", "2022-07-20"], "cents_per_unit": [5, 5, 5]}).to_csv(
        tmp_path / "dist" / "X.csv", index=False)
    f = load_series("X", tmp_path / "nav", tmp_path / "prices", tmp_path / "dist", distributing=True)
    assert f.values.index[0] >= pd.Timestamp("2021-10-01")
    assert f.source.startswith("Price + distributions (from 2021-10")
    assert f.values.iloc[-1] == pytest.approx(10 * 1.005 ** 3)


def test_price_basis_excludes_distributions(tmp_path):
    from etf_comparator.backtest import load_series
    idx = pd.bdate_range("2020-01-01", periods=600)
    (tmp_path / "prices").mkdir(); (tmp_path / "nav").mkdir(); (tmp_path / "dist").mkdir()
    close = np.full(len(idx), 10.0)
    adj = np.linspace(7.0, 10.0, len(idx))  # dividends worth ~40% over the period
    pd.DataFrame({"date": idx.date, "close": close, "adj_close": adj, "currency": "USD"}).to_csv(
        tmp_path / "prices" / "D.csv", index=False)
    tr = load_series("D", tmp_path / "nav", tmp_path / "prices", tmp_path / "dist", distributing=True)
    px = load_series("D", tmp_path / "nav", tmp_path / "prices", tmp_path / "dist", distributing=True, basis="price")
    assert tr.values.iloc[-1] / tr.values.iloc[0] == pytest.approx(10 / 7)
    assert px.values.iloc[-1] / px.values.iloc[0] == pytest.approx(1.0)
    assert px.source.startswith("Price only")
    # accumulating fund: identical on both bases
    acc = load_series("D", tmp_path / "nav", tmp_path / "prices", tmp_path / "dist", distributing=False, basis="price")
    assert acc.values.iloc[-1] == pytest.approx(10.0) and acc.source == "Price"


def test_cash_return_constant_and_monthly_rates():
    from etf_comparator.backtest import cash_return
    rates = pd.Series([5.0], index=pd.DatetimeIndex(["2000-01-01"]))
    cr = cash_return(rates, pd.Timestamp("2020-01-01"), pd.Timestamp("2025-01-01"))
    assert cr.cagr == pytest.approx(np.exp(0.05 * 365 / 365.25) - 1, abs=2e-4)   # daily compounding of 5%
    assert cr.carried_forward_days > 365 * 5 - 5
    # 0% for the first half, 10% for the second: about 5% a year overall
    monthly = pd.Series([0.0, 10.0], index=pd.DatetimeIndex(["2020-01-01", "2021-01-01"]))
    cr2 = cash_return(monthly, pd.Timestamp("2020-01-01"), pd.Timestamp("2022-01-01"))
    assert 0.045 < cr2.cagr < 0.055
    assert cr2.last_rate_date == date(2021, 1, 1)
