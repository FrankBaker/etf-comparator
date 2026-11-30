from __future__ import annotations

import numpy as np
import pandas as pd

from etf_comparator.backtest import Event, metrics
from etf_comparator.metadata import ETF
from etf_comparator.report import backtest_pdf, facts_pdf


def test_backtest_pdf_builds():
    idx = pd.bdate_range("2020-01-01", periods=900)
    p = pd.DataFrame({"A": np.linspace(100, 150, 900), "B": np.linspace(100, 130, 900)}, index=idx)
    pdf = backtest_pdf(p, metrics(p), "ZAR", 0.0, {"A": "NAV", "B": "Price"}, {"A": "#257de0", "B": "#f47230"},
                       [Event("A", idx[100].date(), "switch")])
    assert pdf.startswith(b"%PDF") and len(pdf) > 10_000


def test_facts_pdf_builds_without_holdings():
    e = ETF(ticker="A", yahoo_symbol="A.JO", name="A & B <Fund>", issuer="I", exchange="JSE",
            trading_currency="ZAR", domicile="ZA", structure="jse_local", distribution_policy="distributing")
    pdf = facts_pdf(["A"], {"A": e}, {"A": None})
    assert pdf.startswith(b"%PDF")
