from __future__ import annotations

from datetime import date

import pytest

from etf_comparator.prices import largest_daily_moves, parse_fred_api, parse_fred_csv, parse_yahoo_chart


def test_fred_skips_missing_and_handles_both_headers():
    for header in ("observation_date,DEXSFUS", "DATE,DEXSFUS"):
        rows = parse_fred_csv(f"{header}\n2026-11-25,17.10\n2026-11-26,.\n2026-11-27,\n2026-11-28,17.25\n")
        assert rows == [(date(2026, 11, 25), 17.10), (date(2026, 11, 28), 17.25)]


def test_fred_empty_is_error():
    with pytest.raises(ValueError):
        parse_fred_csv("observation_date,DEXSFUS\n2026-11-26,.\n")


def _yahoo(currency, ts, close, adj=None, gmtoffset=7200):
    ind = {"quote": [{"close": close}]}
    if adj is not None:
        ind["adjclose"] = [{"adjclose": adj}]
    return {"chart": {"result": [{"meta": {"currency": currency, "gmtoffset": gmtoffset},
                                   "timestamp": ts, "indicators": ind}], "error": None}}


def test_yahoo_cents_converted_and_nulls_skipped():
    # 07:00 UTC timestamps; JSE gmtoffset +2h keeps them on the same local date
    ts = [1795935600, 1796022000, 1796108400]  # 2026-11-28, 29, 30 07:00 UTC
    h = parse_yahoo_chart(_yahoo("ZAc", ts, [11640.0, None, 11700.0], [11640.0, None, 11700.0]), "STXWDM.JO")
    assert h.currency == "ZAR"
    assert [r[1] for r in h.rows] == [116.40, 117.00]
    assert h.rows[0][0] < h.rows[1][0]


def test_yahoo_without_adjclose_falls_back_to_close():
    h = parse_yahoo_chart(_yahoo("USD", [1795935600], [100.0]), "X")
    assert h.rows[0][1:] == (100.0, 100.0)


def test_yahoo_error_payload():
    with pytest.raises(ValueError, match="Not Found"):
        parse_yahoo_chart({"chart": {"result": None, "error": {"code": "Not Found"}}}, "BAD")


def test_largest_daily_moves_flags_unit_change():
    rows = [(date(2026, 1, 1), 116.4), (date(2026, 1, 2), 11640.0), (date(2026, 1, 5), 11650.0)]
    assert largest_daily_moves(rows) == [(date(2026, 1, 2), 99.0)]


def test_fred_api_json():
    payload = {"observations": [{"date": "2026-11-26", "value": "."}, {"date": "2026-11-27", "value": "17.2"}]}
    assert parse_fred_api(payload) == [(date(2026, 11, 27), 17.2)]
    with pytest.raises(ValueError, match="api_key"):
        parse_fred_api({"error_code": 400, "error_message": "Bad Request. The value for variable api_key is not registered."})
