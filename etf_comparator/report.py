"""PDF reports (reportlab for layout, matplotlib for charts)."""

from __future__ import annotations

import io
from datetime import date
from typing import Optional
from xml.sax.saxutils import escape

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.ticker import FuncFormatter, PercentFormatter  # noqa: E402
from reportlab.lib import colors  # noqa: E402
from reportlab.lib.pagesizes import A4, landscape  # noqa: E402
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet  # noqa: E402
from reportlab.lib.units import mm  # noqa: E402
from reportlab.platypus import (  # noqa: E402
    Image,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from etf_comparator.backtest import Event, growth, rolling_cagr  # noqa: E402
from etf_comparator.facts import FACT_SECTIONS, display_name, fact_value  # noqa: E402
from etf_comparator.metadata import ETF, HoldingsSnapshot  # noqa: E402

INK = colors.HexColor("#191919")
INK_2 = colors.HexColor("#666666")
RULE = colors.HexColor("#d9d9d9")
BAND = colors.HexColor("#f5f5f5")

_styles = getSampleStyleSheet()
H1 = ParagraphStyle("h1", parent=_styles["Heading1"], fontSize=16, spaceAfter=2, textColor=INK)
H2 = ParagraphStyle("h2", parent=_styles["Heading2"], fontSize=12, spaceBefore=8, spaceAfter=4, textColor=INK)
BODY = ParagraphStyle("body", parent=_styles["BodyText"], fontSize=8.5, leading=11, textColor=INK)
SMALL = ParagraphStyle("small", parent=BODY, fontSize=7.5, leading=9.5, textColor=INK_2)
CELL = ParagraphStyle("cell", parent=BODY, fontSize=7.5, leading=9.5)
CELL_B = ParagraphStyle("cellb", parent=CELL, fontName="Helvetica-Bold")

DISCLAIMER = (
    "Past performance is not a reliable indicator of future results. Figures are calculated from issuer NAVs, "
    "exchange prices and FRED exchange rates and may differ from issuer-published returns. Not financial advice."
)


def _p(text, style=CELL) -> Paragraph:
    return Paragraph(escape("" if text is None else str(text)), style)


def _header(title: str, subtitle: str) -> list:
    return [Paragraph(escape(title), H1), Paragraph(escape(subtitle), SMALL), Spacer(1, 4 * mm)]


def _footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 7)
    canvas.setFillColor(INK_2)
    canvas.drawString(doc.leftMargin, 8 * mm, f"ETF Comparator  ·  generated {date.today().isoformat()}")
    canvas.drawRightString(doc.pagesize[0] - doc.rightMargin, 8 * mm, f"Page {doc.page}")
    canvas.restoreState()


def _table_style(header_rows: int = 1) -> TableStyle:
    return TableStyle([
        ("FONTNAME", (0, 0), (-1, header_rows - 1), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("TEXTCOLOR", (0, 0), (-1, -1), INK),
        ("LINEBELOW", (0, header_rows - 1), (-1, header_rows - 1), 0.8, INK),
        ("LINEBELOW", (0, header_rows), (-1, -1), 0.25, RULE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
    ])


# ------------------------------------------------------------------ charts


_MPL_DASH = {"solid": "-", "dash": (0, (5, 2)), "dot": (0, (1, 1.5)), "dashdot": (0, (5, 1.5, 1, 1.5)),
             "longdash": (0, (9, 2)), "longdashdot": (0, (9, 2, 1, 2))}


def _chart(df: pd.DataFrame, colours: dict[str, str], title: str, yfmt, width_mm: float, height_mm: float,
           events: Optional[list[Event]] = None, dashes: Optional[dict[str, str]] = None) -> Image:
    fig, ax = plt.subplots(figsize=(width_mm / 25.4, height_mm / 25.4), dpi=200)
    for t in df.columns:
        ax.plot(df.index, df[t], color=colours.get(t, "#257de0"), linewidth=1.1, label=t,
                linestyle=_MPL_DASH.get((dashes or {}).get(t, "solid"), "-"))
    for ev in events or []:
        ts = pd.Timestamp(ev.when)
        if ev.ticker in df.columns and df.index[0] <= ts <= df.index[-1]:
            ax.axvline(ts, color="#666666", linewidth=0.7, linestyle=":")
            ax.annotate(f"{ev.ticker}: fund change", (ts, 1), xycoords=("data", "axes fraction"),
                        ha="right", va="top", fontsize=6, color="#666666", xytext=(-2, -2),
                        textcoords="offset points")
    ax.set_title(title, loc="left", fontsize=8.5, color="#191919", pad=16)
    ax.yaxis.set_major_formatter(yfmt)
    ax.grid(axis="y", color="#e6e6e6", linewidth=0.5)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color("#bdbdbd")
    ax.tick_params(labelsize=6.5, colors="#666666", length=0)
    ax.xaxis.set_major_locator(mdates.AutoDateLocator(maxticks=8))
    ax.xaxis.set_major_formatter(mdates.ConciseDateFormatter(ax.xaxis.get_major_locator()))
    ax.legend(loc="lower left", ncol=min(len(df.columns), 6), fontsize=6.5, frameon=False,
              bbox_to_anchor=(0, 1.0), handlelength=1.5, borderaxespad=0.2)
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    buf.seek(0)
    return Image(buf, width=width_mm * mm, height=height_mm * mm)


def _pct(x, dp=1) -> str:
    return "" if pd.isna(x) else f"{x * 100:.{dp}f}%"


# ------------------------------------------------------------------ backtest


def backtest_pdf(
    panel: pd.DataFrame,
    m: pd.DataFrame,
    currency: str,
    rf_pct: float,
    sources: dict[str, str],
    colours: dict[str, str],
    events: list[Event],
    basis_label: str = "total return",
    rf_label: Optional[str] = None,
    dashes: Optional[dict[str, str]] = None,
) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm,
                            topMargin=14 * mm, bottomMargin=16 * mm, title="ETF backtest")
    w = (A4[0] - doc.leftMargin - doc.rightMargin) / mm
    sym = "R" if currency == "ZAR" else "$"
    story = _header(
        f"ETF backtest: {', '.join(panel.columns)}",
        f"{panel.index[0].date()} to {panel.index[-1].date()}  ·  {currency}, {basis_label}  ·  "
        f"Sharpe uses a risk-free rate of {rf_pct:.2f}% p.a." + (f" ({rf_label})" if rf_label else ""),
    )

    g = growth(panel)
    story.append(_chart(g, colours, f"Growth of {sym}10,000", FuncFormatter(lambda v, _: f"{sym}{v:,.0f}"),
                        w, 72, events, dashes))
    story.append(Spacer(1, 3 * mm))

    head = ["ETF", "Total return", "CAGR", "Volatility", "Sharpe", "Max drawdown", "Peak to trough",
            "Recovered", "Longest below high"]
    rows = [[_p(h, CELL_B) for h in head]]
    for t, r in m.iterrows():
        rows.append([
            t, _pct(r["total_return"], 0), _pct(r["cagr"]), _pct(r["volatility"]),
            "" if pd.isna(r["sharpe"]) else f"{r['sharpe']:.2f}", _pct(r["max_drawdown"]),
            f"{r['drawdown_peak']} to {r['drawdown_trough']}", str(r["recovered_on"] or "not yet"),
            f"{r['longest_underwater_days'] / 30.44:.0f} months",
        ])
    widths = [17, 16, 14, 16, 13, 19, 40, 21, 20]
    t = Table(rows, colWidths=[x * w / sum(widths) * mm for x in widths])
    t.setStyle(_table_style())
    for c in range(1, 6):
        t.setStyle(TableStyle([("ALIGN", (c, 0), (c, -1), "RIGHT")]))
    story += [t, Spacer(1, 4 * mm)]

    dd = panel / panel.cummax() - 1
    story.append(_chart(dd, colours, "Drawdown from previous high", PercentFormatter(1.0, decimals=0), w, 54,
                        dashes=dashes))
    roll = rolling_cagr(panel, years=3).dropna(how="all")
    if not roll.empty:
        story.append(_chart(roll, colours, "Rolling 3-year return (annualised)", PercentFormatter(1.0, decimals=0),
                            w, 54, dashes=dashes))

    src = "; ".join(f"{k}: {v}" for k, v in sources.items())
    story += [
        Spacer(1, 3 * mm),
        Paragraph(escape(f"Sources: {src}. NAV = issuer net asset value; Price = exchange price, which includes "
                         "any premium or discount to NAV. USD converted to ZAR at the FRED USD/ZAR fix on or before "
                         "each date. Volatility and Sharpe use weekly returns. " + DISCLAIMER), SMALL),
    ]
    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    return buf.getvalue()


# ------------------------------------------------------------------ fund facts


def _top10_block(t: str, snap: Optional[HoldingsSnapshot], width_mm: float) -> Table:
    if snap is None:
        rows = [[_p(t, CELL_B), ""], [_p("No holdings snapshot", SMALL), ""]]
    else:
        rows = [[_p(f"{t}  (as of {snap.as_of})", CELL_B), ""]]
        rows += [[_p(f"{i}. {display_name(h['holding_name'])}"), f"{h['weight_pct']:.2f}%"]
                 for i, h in enumerate(snap.top10, start=1)]
        rows.append([_p("Top 10 total", CELL_B), f"{snap.top10_weight_pct:.1f}%"])
    tbl = Table(rows, colWidths=[(width_mm - 16) * mm, 16 * mm])
    style = _table_style()
    style.add("ALIGN", (1, 0), (1, -1), "RIGHT")
    style.add("FONTNAME", (1, -1), (1, -1), "Helvetica-Bold")
    tbl.setStyle(style)
    return tbl


def facts_pdf(tickers: list[str], etfs: dict[str, ETF], snaps: dict[str, Optional[HoldingsSnapshot]],
              overlaps: Optional[dict] = None) -> bytes:
    buf = io.BytesIO()
    page = landscape(A4)
    doc = SimpleDocTemplate(buf, pagesize=page, leftMargin=12 * mm, rightMargin=12 * mm,
                            topMargin=12 * mm, bottomMargin=16 * mm, title="ETF fund facts")
    w = (page[0] - doc.leftMargin - doc.rightMargin) / mm
    story = _header(f"ETF fund facts: {', '.join(tickers)}",
                    "Top 10 holdings and fund facts from issuer factsheets and holdings files. "
                    "Blank cells have not been verified.")

    # Top 10: up to 4 side by side per row
    story.append(Paragraph("Top 10 holdings", H2))
    per_row = 4
    col_w = w / per_row
    for i in range(0, len(tickers), per_row):
        chunk = tickers[i:i + per_row]
        blocks = [_top10_block(t, snaps.get(t), col_w - 4) for t in chunk]
        blocks += [""] * (per_row - len(blocks))
        row = Table([blocks], colWidths=[col_w * mm] * per_row)
        row.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        story += [row, Spacer(1, 3 * mm)]

    # Overlap grid
    if overlaps is not None and len(tickers) >= 2:
        story.append(Paragraph("Holdings overlap", H2))
        rows = [[""] + [_p(t, CELL_B) for t in tickers]]
        for a in tickers:
            cells = [_p(a, CELL_B)]
            for b in tickers:
                o = overlaps.get((a, b))
                cells.append("-" if a == b else "n/a" if o is None
                             else (f">={o.pct:.0f}%" if o.lower_bound else f"{o.pct:.0f}%"))
            rows.append(cells)
        cw = min(22, (w - 20) / len(tickers))
        tbl = Table(rows, colWidths=[20 * mm] + [cw * mm] * len(tickers), hAlign="LEFT")
        style = _table_style()
        style.add("ALIGN", (1, 0), (-1, -1), "CENTER")
        tbl.setStyle(style)
        story += [tbl, Paragraph(escape("Share of each pair's portfolios held in common. '>=' marks a minimum: one "
                                        "fund has only its top 10 holdings on file."), SMALL)]

    # Facts: fields as rows, ETFs as columns. Up to 5 ETFs per table.
    story.append(PageBreak())
    story.append(Paragraph("Fund facts", H2))
    label_w = 42
    per_table = 5
    for i in range(0, len(tickers), per_table):
        chunk = tickers[i:i + per_table]
        val_w = (w - label_w) / len(chunk)
        rows = [[""] + [_p(t, CELL_B) for t in chunk]]
        bands = []
        for section, fields in FACT_SECTIONS:
            bands.append(len(rows))
            rows.append([_p(section, CELL_B)] + [""] * len(chunk))
            for key, label in fields:
                rows.append([_p(label, SMALL)] +
                            [_p(fact_value(etfs[t], snaps.get(t), key)) for t in chunk])
        tbl = Table(rows, colWidths=[label_w * mm] + [val_w * mm] * len(chunk), repeatRows=1)
        style = _table_style()
        for b in bands:
            style.add("BACKGROUND", (0, b), (-1, b), BAND)
            style.add("SPAN", (0, b), (-1, b))
        tbl.setStyle(style)
        story += [tbl, Spacer(1, 4 * mm)]

    story.append(Paragraph(escape(DISCLAIMER), SMALL))
    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    return buf.getvalue()
