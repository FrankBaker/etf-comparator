"""Parse the iShares fund download (the "_fund.xls" file).

Despite the .xls name it's an XML Spreadsheet 2003 (SpreadsheetML) file, so it
can be read with the standard library. Sheets used:

    Key Facts         TER, ISIN, net assets, launch date, use of income
    Holdings          full holdings list with an "as of" date
    Historical NAVs   daily NAV per share since launch (total return for Acc share classes)
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Optional

_NS = {"ss": "urn:schemas-microsoft-com:office:spreadsheet"}
_NAME = "{urn:schemas-microsoft-com:office:spreadsheet}Name"

# iShares writes "Sept" for September; strptime only knows "Sep".
_MONTH_FIX = {"Sept": "Sep"}


def parse_ishares_date(text: str) -> date:
    """'27/Nov/2026' or '25/Sept/2009' -> date."""
    d, m, y = text.strip().split("/")
    m = _MONTH_FIX.get(m, m)
    return datetime.strptime(f"{d}/{m}/{y}", "%d/%b/%Y").date()


def _to_float(text: Optional[str]) -> Optional[float]:
    """'USD 144,275,076,358' / '0.20%' / '6.07' -> float. Blank -> None."""
    if text is None:
        return None
    cleaned = re.sub(r"[^0-9.\-]", "", text)
    return float(cleaned) if cleaned not in ("", "-", ".") else None


def read_sheets(path: Path) -> dict[str, list[list[Optional[str]]]]:
    root = ET.parse(path).getroot()
    sheets: dict[str, list[list[Optional[str]]]] = {}
    for ws in root.findall("ss:Worksheet", _NS):
        rows = []
        for r in ws.findall("ss:Table/ss:Row", _NS):
            cells = []
            for c in r.findall("ss:Cell", _NS):
                d = c.find("ss:Data", _NS)
                cells.append(d.text.strip() if d is not None and d.text is not None else None)
            rows.append(cells)
        sheets[ws.get(_NAME)] = rows
    return sheets


@dataclass
class ISharesFund:
    name: str
    key_facts: dict[str, list[str]]
    holdings_as_of: date
    holdings: list[dict]                 # equity rows only
    non_equity_weight_pct: float         # cash, money market, collateral (futures carry 0 weight)
    nav: list[tuple[date, float]]        # ascending by date
    nav_currency: Optional[str] = None
    characteristics: dict[str, list[str]] = field(default_factory=dict)
    source: Optional[Path] = field(default=None, repr=False)

    def fact(self, key: str) -> Optional[str]:
        v = self.key_facts.get(key)
        return v[0] if v else None

    def fact_as_of(self, key: str) -> Optional[date]:
        v = self.key_facts.get(key)
        if v and len(v) > 1 and v[1] and v[1].startswith("as of"):
            return parse_ishares_date(v[1].replace("as of", "").strip())
        return None

    def characteristic(self, key: str) -> tuple[Optional[float], Optional[date]]:
        """(value, as-of date) from the Portfolio Characteristics sheet, e.g. 'P/E Ratio'."""
        v = self.characteristics.get(key)
        if not v:
            return None, None
        as_of = None
        if len(v) > 1 and v[1] and v[1].startswith("as of"):
            as_of = parse_ishares_date(v[1].replace("as of", "").strip())
        return _to_float(v[0]), as_of

    @property
    def pe_ratio(self) -> Optional[float]:
        return self.characteristic("P/E Ratio")[0]

    @property
    def pb_ratio(self) -> Optional[float]:
        return self.characteristic("P/B Ratio")[0]

    @property
    def valuation_date(self) -> Optional[date]:
        return self.characteristic("P/E Ratio")[1] or self.characteristic("P/B Ratio")[1]

    @property
    def isin(self) -> Optional[str]:
        return self.fact("ISIN")

    @property
    def ter_pct(self) -> Optional[float]:
        return _to_float(self.fact("Total Expense Ratio"))

    @property
    def fund_net_assets_millions(self) -> Optional[float]:
        v = _to_float(self.fact("Net Assets of Fund"))
        return round(v / 1e6) if v is not None else None

    @property
    def use_of_income(self) -> Optional[str]:
        v = self.fact("Use of Income")
        return v.lower() if v else None  # "accumulating" / "distributing"

    @property
    def launch_date(self) -> Optional[date]:
        v = self.fact("Share Class Launch Date") or self.fact("Fund Launch Date")
        return parse_ishares_date(v) if v else None


def _parse_key_facts(rows) -> dict[str, list[str]]:
    facts = {}
    for r in rows:
        vals = [c for c in r if c]
        if len(vals) >= 2:
            facts[vals[0]] = vals[1:]
    return facts


def _parse_holdings(rows) -> tuple[date, list[dict], float]:
    as_of = None
    header_idx = None
    for i, r in enumerate(rows):
        if r and r[0] == "as of" and len(r) > 1:
            as_of = parse_ishares_date(r[1])
        if r and r[0] == "Issuer Ticker":
            header_idx = i
            break
    if as_of is None or header_idx is None:
        raise ValueError("Holdings sheet: couldn't find 'as of' date and header row")

    header = rows[header_idx]
    col = {name: i for i, name in enumerate(header)}
    for required in ("Name", "Weight (%)", "Asset Class"):
        if required not in col:
            raise ValueError(f"Holdings sheet: missing column {required!r}")

    equity, other_weight = [], 0.0
    for r in rows[header_idx + 1:]:
        if len(r) < len(header) or not r[col["Name"]]:
            continue  # blank lines and the disclaimer at the bottom
        weight = _to_float(r[col["Weight (%)"]]) or 0.0
        if r[col["Asset Class"]] != "Equity":
            other_weight += weight
            continue
        equity.append(
            {
                "holding_name": r[col["Name"]],
                "holding_ticker": r[col["Issuer Ticker"]] if "Issuer Ticker" in col else None,
                "weight_pct": weight,
                "sector": r[col["Sector"]] if "Sector" in col else None,
                "country": None,  # not in this export
                "market_currency": r[col["Market Currency"]] if "Market Currency" in col else None,
            }
        )
    equity.sort(key=lambda h: h["weight_pct"], reverse=True)
    return as_of, equity, round(other_weight, 2)


def _parse_nav(rows) -> list[tuple[date, float]]:
    out = []
    for r in rows:
        if not r or not r[0] or not re.fullmatch(r"\d{1,2}/[A-Za-z]{3,4}/\d{4}", r[0]):
            continue
        v = _to_float(r[1] if len(r) > 1 else None)
        if v is not None:
            out.append((parse_ishares_date(r[0]), v))
    out.sort()
    return out


def load_ishares_fund(path: Path) -> ISharesFund:
    sheets = read_sheets(path)
    for needed in ("Key Facts", "Holdings", "Historical NAVs"):
        if needed not in sheets:
            raise ValueError(f"{path.name}: no {needed!r} sheet. Is this the iShares fund download?")

    header = sheets.get("Fund Header", [])
    name = header[0][0] if header and header[0] else path.stem
    facts = _parse_key_facts(sheets["Key Facts"])
    as_of, holdings, other = _parse_holdings(sheets["Holdings"])
    nav = _parse_nav(sheets["Historical NAVs"])
    return ISharesFund(
        name=name,
        key_facts=facts,
        holdings_as_of=as_of,
        holdings=holdings,
        non_equity_weight_pct=other,
        nav=nav,
        nav_currency=(facts.get("Share Class Currency") or [None])[0],
        characteristics=_parse_key_facts(sheets.get("Portfolio Characteristics", [])),
        source=path,
    )


# ---------------------------------------------------------------- US site holdings CSV

def load_ishares_us_holdings_csv(path: Path) -> ISharesFund:
    """iShares US 'Download latest fund holdings CSV data' file (e.g. URTH).

    Layout: a few preamble lines (fund name, 'Fund Holdings as of,"Nov 30, 2026"', ...), a blank line,
    a header row starting with Ticker,Name,..., the holdings, then disclaimer text. It carries no ISIN,
    key facts or NAV history; only holdings.
    """
    import csv as _csv
    import io

    text = path.read_text(encoding="utf-8-sig")
    lines = text.splitlines()
    name = lines[0].strip().strip('"') if lines else path.stem
    as_of = None
    header_idx = None
    for i, line in enumerate(lines[:40]):
        if line.startswith("Fund Holdings as of"):
            raw = line.split(",", 1)[1].strip().strip('"')
            as_of = datetime.strptime(raw, "%b %d, %Y").date()
        if line.startswith("Ticker,Name,"):
            header_idx = i
            break
    if as_of is None or header_idx is None:
        raise ValueError(f"{path.name}: not an iShares US holdings CSV (no 'Fund Holdings as of' / header row)")

    reader = _csv.DictReader(io.StringIO("\n".join(lines[header_idx:])))
    equity, other = [], 0.0
    for r in reader:
        if not r.get("Name") or r.get("Weight (%)") in (None, ""):
            continue  # disclaimer lines at the end
        try:
            w = float(r["Weight (%)"].replace(",", ""))
        except ValueError:
            continue
        if r.get("Asset Class") != "Equity":
            other += w
            continue
        equity.append({
            "holding_name": r["Name"],
            "holding_ticker": r.get("Ticker") or None,
            "weight_pct": w,
            "sector": r.get("Sector") or None,
            "country": r.get("Location") or None,
            "market_currency": r.get("Market Currency") or None,
        })
    if not equity:
        raise ValueError(f"{path.name}: no equity holdings found")
    equity.sort(key=lambda h: h["weight_pct"], reverse=True)
    return ISharesFund(name=name, key_facts={}, holdings_as_of=as_of, holdings=equity,
                       non_equity_weight_pct=round(other, 2), nav=[], source=path)
