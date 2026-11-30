"""Load and validate hand-maintained ETF metadata and holdings snapshots.

Data layout (relative to the repo root):
    data/metadata/etfs.csv                  one row per ETF
    data/holdings/<TICKER>/<YYYY-MM-DD>.csv holdings snapshots, file name = as-of date
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
METADATA_CSV = DATA_DIR / "metadata" / "etfs.csv"
HOLDINGS_DIR = DATA_DIR / "holdings"

STALE_AFTER_DAYS = 100


class Exchange(str, Enum):
    JSE = "JSE"
    LSE = "LSE"
    NYSE = "NYSE"
    NASDAQ = "NASDAQ"
    XETRA = "XETRA"
    OTHER = "OTHER"


class Structure(str, Enum):
    JSE_LOCAL = "jse_local"
    JSE_FEEDER = "jse_feeder"
    OFFSHORE_UCITS = "offshore_ucits"
    US_LISTED = "us_listed"
    OTHER = "other"


class AssetClass(str, Enum):
    EQUITY = "equity"
    BOND = "bond"
    PROPERTY = "property"
    MULTI_ASSET = "multi_asset"
    COMMODITY = "commodity"
    MONEY_MARKET = "money_market"


class Replication(str, Enum):
    PHYSICAL_FULL = "physical_full"
    PHYSICAL_SAMPLED = "physical_sampled"
    SYNTHETIC = "synthetic"


class DistributionPolicy(str, Enum):
    DISTRIBUTING = "distributing"
    ACCUMULATING = "accumulating"


class DistributionFrequency(str, Enum):
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    SEMI_ANNUAL = "semi_annual"
    ANNUAL = "annual"
    NONE = "none"


class YesNo(str, Enum):
    Y = "Y"
    N = "N"


# Fields that are optional in the CSV but should be filled in eventually.
COMPLETENESS_FIELDS = (
    "isin",
    "index_name",
    "asset_class",
    "replication",
    "ter_pct",
    "tic_pct",
    "inception_date",
    "tfsa_eligible",
    "factsheet_url",
    "factsheet_date",
)

_CCY = re.compile(r"^[A-Z]{3}$")
_ISO2 = re.compile(r"^[A-Z]{2}$")
_ISIN = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")


class ETF(BaseModel):
    """One row of etfs.csv. Blank CSV cells arrive as None."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    ticker: str
    yahoo_symbol: str
    name: str
    issuer: str
    isin: Optional[str] = None
    exchange: Exchange
    trading_currency: str
    base_currency: Optional[str] = None
    domicile: str
    structure: Structure
    underlying_fund: Optional[str] = None
    index_name: Optional[str] = None
    asset_class: Optional[AssetClass] = None
    replication: Optional[Replication] = None
    distribution_policy: DistributionPolicy
    distribution_frequency: Optional[DistributionFrequency] = None
    ter_pct: Optional[float] = Field(default=None, ge=0, le=5)
    tic_pct: Optional[float] = Field(default=None, ge=0, le=5)
    underlying_ter_pct: Optional[float] = Field(default=None, ge=0, le=5)
    ter_includes_underlying: Optional[YesNo] = None
    aum_millions: Optional[float] = Field(default=None, ge=0)
    aum_currency: Optional[str] = None
    inception_date: Optional[date] = None
    tfsa_eligible: Optional[YesNo] = None
    securities_lending: Optional[YesNo] = None
    factsheet_url: Optional[str] = None
    factsheet_date: Optional[date] = None
    pe_ratio: Optional[float] = Field(default=None, gt=0, le=500)
    pb_ratio: Optional[float] = Field(default=None, gt=0, le=100)
    valuation_date: Optional[date] = None
    notes: Optional[str] = None

    @field_validator("inception_date", "factsheet_date", "valuation_date", mode="before")
    @classmethod
    def _dates(cls, v):
        """Accept YYYY-MM-DD, and DD/MM/YYYY as written by Excel with South African settings."""
        if isinstance(v, str):
            m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", v.strip())
            if m:
                d, mth, y = map(int, m.groups())
                return date(y, mth, d)
        return v

    @field_validator("ticker")
    @classmethod
    def _ticker(cls, v: str) -> str:
        if not re.fullmatch(r"[A-Z0-9.\-]+", v):
            raise ValueError("ticker must be upper-case letters/digits (no spaces)")
        return v

    @field_validator("trading_currency", "base_currency", "aum_currency")
    @classmethod
    def _ccy(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not _CCY.fullmatch(v):
            raise ValueError("currency must be a 3-letter ISO code, e.g. ZAR, USD, GBX")
        return v

    @field_validator("domicile")
    @classmethod
    def _domicile(cls, v: str) -> str:
        if not _ISO2.fullmatch(v):
            raise ValueError("domicile must be a 2-letter ISO country code, e.g. ZA, IE, US")
        return v

    @field_validator("isin")
    @classmethod
    def _isin(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not _ISIN.fullmatch(v):
            raise ValueError("ISIN must be 12 characters: 2 letters, 9 alphanumerics, 1 digit")
        return v

    @model_validator(mode="after")
    def _cross_checks(self) -> "ETF":
        if self.structure == Structure.JSE_FEEDER and not self.underlying_fund:
            raise ValueError("jse_feeder requires underlying_fund")
        if self.structure in (Structure.JSE_LOCAL, Structure.JSE_FEEDER) and self.exchange != Exchange.JSE:
            raise ValueError(f"structure {self.structure.value} requires exchange JSE")
        if self.structure == Structure.US_LISTED and self.domicile != "US":
            raise ValueError("us_listed structure requires domicile US")
        if self.factsheet_date and self.factsheet_date > date.today():
            raise ValueError("factsheet_date is in the future")
        return self

    # ---- derived fields (never stored in the CSV) ----

    @property
    def all_in_ter_pct(self) -> Optional[float]:
        """TER including any underlying fund. SA MDD TERs are already look-through."""
        if self.ter_pct is None:
            return None
        if self.structure != Structure.JSE_FEEDER or self.ter_includes_underlying == YesNo.Y:
            return self.ter_pct
        if self.ter_includes_underlying is None or self.underlying_ter_pct is None:
            return None  # can't state the all-in cost honestly
        return round(self.ter_pct + self.underlying_ter_pct, 4)

    @property
    def us_estate_tax_exposure(self) -> bool:
        return self.domicile == "US"

    @property
    def uses_offshore_allowance(self) -> bool:
        return self.exchange != Exchange.JSE

    def missing_fields(self) -> list[str]:
        skip = set()
        if self.domicile != "ZA":
            skip.add("tic_pct")  # TIC is an SA disclosure; UCITS factsheets don't publish it
        if self.structure == Structure.JSE_FEEDER:
            skip.add("replication")  # belongs to the underlying fund
        missing = [f for f in COMPLETENESS_FIELDS if f not in skip and getattr(self, f) is None]
        if self.structure == Structure.JSE_FEEDER:
            if self.ter_includes_underlying is None:
                missing.append("ter_includes_underlying")
            elif self.ter_includes_underlying == YesNo.N and self.underlying_ter_pct is None:
                missing.append("underlying_ter_pct")
        return missing


@dataclass
class HoldingsSnapshot:
    ticker: str
    as_of: date
    path: Path
    rows: list[dict] = field(default_factory=list)

    @property
    def top10(self) -> list[dict]:
        return sorted(self.rows, key=lambda r: r["weight_pct"], reverse=True)[:10]

    @property
    def top10_weight_pct(self) -> float:
        return round(sum(r["weight_pct"] for r in self.top10), 2)

    @property
    def total_weight_pct(self) -> float:
        return round(sum(r["weight_pct"] for r in self.rows), 2)


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def _blank_to_none(row: dict) -> dict:
    return {k: (v.strip() if isinstance(v, str) and v.strip() else None) for k, v in row.items()}


def _format_validation_error(prefix: str, exc: ValidationError) -> list[str]:
    out = []
    for e in exc.errors():
        loc = ".".join(str(p) for p in e["loc"]) or "row"
        out.append(f"{prefix} {loc}: {e['msg']}")
    return out


def load_etfs(path: Path = METADATA_CSV, report: Optional[Report] = None) -> dict[str, ETF]:
    """Return {ticker: ETF}. Invalid rows are skipped and recorded in report.errors."""
    report = report if report is not None else Report()
    etfs: dict[str, ETF] = {}
    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        for line_no, raw in enumerate(reader, start=2):  # header is line 1
            row = _blank_to_none(raw)
            label = f"etfs.csv line {line_no} ({row.get('ticker') or '?'})"
            try:
                etf = ETF(**row)
            except ValidationError as exc:
                report.errors.extend(_format_validation_error(label, exc))
                continue
            if etf.ticker in etfs:
                report.errors.append(f"{label}: duplicate ticker {etf.ticker}")
                continue
            etfs[etf.ticker] = etf
    return etfs


def load_holdings_snapshot(path: Path, report: Optional[Report] = None) -> Optional[HoldingsSnapshot]:
    report = report if report is not None else Report()
    label = f"holdings {path.parent.name}/{path.name}"
    try:
        as_of = date.fromisoformat(path.stem)
    except ValueError:
        report.errors.append(f"{label}: file name must be YYYY-MM-DD.csv")
        return None

    rows: list[dict] = []
    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        if not reader.fieldnames or not {"holding_name", "weight_pct"} <= set(reader.fieldnames):
            report.errors.append(f"{label}: needs columns holding_name and weight_pct")
            return None
        for line_no, raw in enumerate(reader, start=2):
            row = _blank_to_none(raw)
            if not row.get("holding_name"):
                report.errors.append(f"{label} line {line_no}: holding_name is blank")
                continue
            try:
                row["weight_pct"] = float(row["weight_pct"])
            except (TypeError, ValueError):
                report.errors.append(f"{label} line {line_no}: weight_pct is not a number")
                continue
            if row["weight_pct"] < 0:
                report.errors.append(f"{label} line {line_no}: negative weight")
                continue
            rows.append(row)

    snap = HoldingsSnapshot(ticker=path.parent.name, as_of=as_of, path=path, rows=rows)
    if snap.total_weight_pct > 100.5:
        report.errors.append(f"{label}: weights sum to {snap.total_weight_pct}% (over 100%)")
    return snap


def latest_holdings(ticker: str, holdings_dir: Path = HOLDINGS_DIR, report: Optional[Report] = None) -> Optional[HoldingsSnapshot]:
    folder = holdings_dir / ticker
    if not folder.is_dir():
        return None
    files = sorted(folder.glob("*.csv"))
    if not files:
        return None
    return load_holdings_snapshot(files[-1], report)


def validate_all(
    metadata_csv: Path = METADATA_CSV,
    holdings_dir: Path = HOLDINGS_DIR,
    today: Optional[date] = None,
) -> tuple[dict[str, ETF], Report]:
    """Validate metadata and every holdings snapshot. Returns (etfs, report)."""
    today = today or date.today()
    report = Report()
    etfs = load_etfs(metadata_csv, report)

    for t, etf in etfs.items():
        missing = etf.missing_fields()
        if missing:
            report.warnings.append(f"{t}: incomplete, missing {', '.join(missing)}")
        if etf.factsheet_date and (today - etf.factsheet_date).days > STALE_AFTER_DAYS:
            report.warnings.append(f"{t}: factsheet_date {etf.factsheet_date} is over {STALE_AFTER_DAYS} days old")
        if etf.ter_pct is not None and etf.tic_pct is not None and etf.tic_pct < etf.ter_pct:
            report.warnings.append(f"{t}: TIC ({etf.tic_pct}) is lower than TER ({etf.ter_pct}), check factsheet")

    if holdings_dir.is_dir():
        for folder in sorted(p for p in holdings_dir.iterdir() if p.is_dir()):
            if folder.name not in etfs:
                report.errors.append(f"holdings/{folder.name}: no matching ticker in etfs.csv")
            for f in sorted(folder.glob("*.csv")):
                load_holdings_snapshot(f, report)

    for t in etfs:
        snap = latest_holdings(t, holdings_dir, Report())  # errors already reported above
        if snap is None:
            report.warnings.append(f"{t}: no holdings snapshot")
        elif (today - snap.as_of).days > STALE_AFTER_DAYS:
            report.warnings.append(f"{t}: latest holdings snapshot {snap.as_of} is over {STALE_AFTER_DAYS} days old")

    return etfs, report
