"""ETF Comparator: Shiny for Python app.

Run locally:  shiny run --reload app.py
"""

from __future__ import annotations

from datetime import date

import pandas as pd
import plotly.graph_objects as go
from shiny import App, reactive, render, req, ui
from shinywidgets import output_widget, render_widget

from etf_comparator.backtest import (
    FX_DIR,
    NAV_DIR,
    PRICES_DIR,
    build_panel,
    growth,
    load_events,
    load_fx,
    load_series,
    metrics,
    rolling_cagr,
)
from etf_comparator.metadata import latest_holdings, validate_all

etfs, report = validate_all()
events = load_events()

# Fixed categorical order (validated palette): colour follows the ETF, never its rank.
PALETTE = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
COLOURS = {t: PALETTE[i % len(PALETTE)] for i, t in enumerate(etfs)}
TEXT_2 = "#666666"
GRID = "#e6e6e6"


def has_series(t: str) -> bool:
    return (NAV_DIR / f"{t}.csv").exists() or (PRICES_DIR / f"{t}.csv").exists()


AVAILABLE = [t for t in etfs if has_series(t)]
MISSING = [t for t in etfs if t not in AVAILABLE]
HAVE_FX = (FX_DIR / "USDZAR.csv").exists()
USDZAR = load_fx() if HAVE_FX else None


FACT_SECTIONS = [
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
    ("Concentration", [
        ("_top10", "Top-10 weight %"), ("_n_holdings", "Holdings in snapshot"), ("_holdings_date", "Holdings as of"),
    ]),
    ("Source", [
        ("factsheet_date", "Factsheet date"), ("factsheet_url", "Factsheet"), ("notes", "Notes"),
    ]),
]


def _fact(t: str, key: str):
    e = etfs[t]
    if key in ("_all_in_ter", "ter_pct", "tic_pct", "underlying_ter_pct"):
        v = e.all_in_ter_pct if key == "_all_in_ter" else getattr(e, key)
        return None if v is None else f"{v:.2f}"
    if key == "_aum":
        return f"{e.aum_millions:,.0f} {e.aum_currency or ''}".strip() if e.aum_millions is not None else None
    if key == "_offshore":
        return "Yes" if e.uses_offshore_allowance else "No"
    if key == "_estate":
        return "YES" if e.us_estate_tax_exposure else "No"
    if key.startswith("_"):
        snap = latest_holdings(t)
        if snap is None:
            return None
        return {"_top10": f"{snap.top10_weight_pct:.1f}", "_n_holdings": len(snap.rows),
                "_holdings_date": snap.as_of}[key]
    v = getattr(e, key)
    if hasattr(v, "value"):
        v = v.value
    if key == "factsheet_url" and v:
        return ui.tags.a("link", href=v, target="_blank")
    return v


def fund_facts_table() -> ui.Tag:
    tickers = list(etfs)
    head = ui.tags.thead(ui.tags.tr(ui.tags.th(""), *[ui.tags.th(t) for t in tickers]))
    body = []
    for section, fields in FACT_SECTIONS:
        body.append(ui.tags.tr(ui.tags.th(section, colspan=len(tickers) + 1,
                                          style="background:#f5f5f5;padding-top:0.6em")))
        for key, label in fields:
            cells = []
            for t in tickers:
                v = _fact(t, key)
                if v is None:
                    v = ""
                elif not isinstance(v, ui.Tag):
                    v = str(v)
                cells.append(ui.tags.td(v))
            body.append(ui.tags.tr(ui.tags.td(label, style=f"color:{TEXT_2};white-space:nowrap"), *cells))
    return ui.tags.table(head, ui.tags.tbody(*body), class_="table table-sm", style="font-size:0.9em")


def _display_name(n: str) -> str:
    # iShares files are ALL CAPS; make them readable
    return n.title() if n.isupper() else n


def top10_card(t: str) -> ui.Tag:
    snap = latest_holdings(t)
    if snap is None:
        return ui.card(ui.card_header(t), ui.p("No holdings snapshot yet.", style=f"color:{TEXT_2}"))
    rows = [
        ui.tags.tr(ui.tags.td(str(i), style=f"color:{TEXT_2}"), ui.tags.td(_display_name(h["holding_name"])),
                   ui.tags.td(f"{h['weight_pct']:.2f}%", style="text-align:right"))
        for i, h in enumerate(snap.top10, start=1)
    ]
    rows.append(ui.tags.tr(ui.tags.td(""), ui.tags.td(ui.strong("Top 10 total")),
                           ui.tags.td(ui.strong(f"{snap.top10_weight_pct:.1f}%"), style="text-align:right")))
    return ui.card(
        ui.card_header(ui.strong(t), ui.span(f"  as of {snap.as_of}", style=f"color:{TEXT_2};font-size:0.85em")),
        ui.tags.table(ui.tags.tbody(*rows), class_="table table-sm", style="font-size:0.9em;margin:0"),
    )


def _layout(fig: go.Figure, title: str, yfmt: str = ",.0f", ytitle: str = "") -> go.Figure:
    fig.update_layout(
        title=dict(text=title, x=0, xanchor="left", y=0.98, yanchor="top", font=dict(size=15)),
        template="plotly_white",
        hovermode="x unified",
        legend=dict(orientation="h", yanchor="bottom", y=1.01, x=0, font=dict(color=TEXT_2)),
        margin=dict(l=10, r=10, t=80, b=10),
        height=380,
        font=dict(color="#191919"),
    )
    fig.update_xaxes(showgrid=False, linecolor=GRID, tickfont=dict(color=TEXT_2))
    fig.update_yaxes(gridcolor=GRID, zeroline=False, tickformat=yfmt, title=ytitle, tickfont=dict(color=TEXT_2))
    return fig


def _add_events(fig: go.Figure, tickers: list[str], start: pd.Timestamp, end: pd.Timestamp) -> None:
    for ev in events:
        ts = pd.Timestamp(ev.when)
        if ev.ticker in tickers and start <= ts <= end:
            fig.add_vline(x=ts, line=dict(color=TEXT_2, width=1, dash="dot"))
            fig.add_annotation(x=ts, y=1, yref="paper", text=f"{ev.ticker}: underlying switch",
                               hovertext=ev.description, showarrow=False, xanchor="right", yanchor="bottom",
                               font=dict(size=11, color=TEXT_2))


def _pct(x, dp=1):
    return "" if pd.isna(x) else f"{x * 100:.{dp}f}%"


# ------------------------------------------------------------------ UI

sidebar = ui.sidebar(
    ui.input_checkbox_group("tickers", "ETFs", choices=AVAILABLE, selected=AVAILABLE),
    ui.input_radio_buttons("ccy", "Currency", choices=["ZAR", "USD"], selected="ZAR" if HAVE_FX else "USD", inline=True),
    ui.input_date_range("dates", "Period", start=date(2000, 1, 1), end=date.today(), format="yyyy-mm-dd"),
    ui.input_numeric("rf", "Risk-free rate for Sharpe (% p.a.)", value=0.0, step=0.5),
    ui.p(
        "The chart starts when every selected ETF has data. Drop a fund to see longer history.",
        style=f"color:{TEXT_2};font-size:0.85em",
    ),
    width=280,
)

app_ui = ui.page_navbar(
    ui.nav_panel(
        "Backtest",
        ui.layout_sidebar(
            sidebar,
            ui.output_ui("notes"),
            output_widget("growth_chart"),
            ui.output_data_frame("metrics_table"),
            ui.layout_columns(output_widget("drawdown_chart"), output_widget("rolling_chart"), col_widths=[6, 6]),
        ),
    ),
    ui.nav_panel(
        "Fund facts",
        ui.h5("Top 10 holdings", style="margin-top:0.5em"),
        ui.output_ui("top10"),
        ui.h5("Fund facts", style="margin-top:1.5em"),
        ui.p("From issuer factsheets. Blank cells have not been verified yet.", style=f"color:{TEXT_2}"),
        ui.output_ui("facts"),
        ui.output_ui("issues"),
    ),
    title="ETF Comparator",
)


# ------------------------------------------------------------------ server


def server(input, output, session):
    @reactive.calc
    def panel() -> pd.DataFrame:
        tickers = list(input.tickers())
        req(tickers)
        if input.ccy() == "ZAR" and USDZAR is None:
            raise ValueError("No USD/ZAR data yet. Run scripts/fetch_prices.py and push, or switch to USD.")
        start, end = input.dates()
        funds = [load_series(t) for t in tickers]
        return build_panel(funds, currency=input.ccy(), usdzar=USDZAR, start=start, end=end)

    @render.ui
    def notes():
        if report.errors:
            return ui.div(
                ui.strong(f"etfs.csv has {len(report.errors)} error(s); rows with errors are left out. "
                          "Run python scripts/validate_metadata.py for details."),
                ui.tags.ul(*[ui.tags.li(e) for e in report.errors[:10]]),
                class_="alert alert-danger",
            )
        msgs = []
        if MISSING:
            msgs.append(f"No price history yet for {', '.join(MISSING)}: run scripts/fetch_prices.py.")
        if not HAVE_FX:
            msgs.append("ZAR view needs USD/ZAR: run scripts/fetch_prices.py.")
        try:
            p = panel()
        except ValueError as exc:
            return ui.div(*[ui.p(m) for m in msgs + [str(exc)]], class_="alert alert-warning")
        sources = ", ".join(f"{t}: {load_series(t).source}" for t in p.columns)
        msgs.append(
            f"Period {p.index[0].date()} to {p.index[-1].date()} in {input.ccy()}. Sources: {sources}. "
            "NAV = issuer net asset value; Price = exchange price, so it includes any premium or discount to NAV."
        )
        return ui.div(*[ui.p(m, style="margin:0.2em 0") for m in msgs], style=f"color:{TEXT_2};font-size:0.9em")

    @render_widget
    def growth_chart():
        p = panel()
        g = growth(p)
        sym = "R" if input.ccy() == "ZAR" else "$"
        fig = go.Figure()
        for t in g.columns:
            fig.add_scatter(x=g.index, y=g[t], name=t, mode="lines", line=dict(color=COLOURS[t], width=2),
                            hovertemplate=f"{t}: {sym}%{{y:,.0f}}<extra></extra>")
        _add_events(fig, list(g.columns), g.index[0], g.index[-1])
        return _layout(fig, f"Growth of {sym}10,000 ({input.ccy()}, total return)")

    @render.data_frame
    def metrics_table():
        p = panel()
        m = metrics(p, rf_annual=(input.rf() or 0) / 100)
        out = pd.DataFrame(
            {
                "ETF": m.index,
                "Total return": m["total_return"].map(lambda x: _pct(x, 0)),
                "CAGR": m["cagr"].map(_pct),
                "Volatility": m["volatility"].map(_pct),
                "Sharpe": m["sharpe"].map(lambda x: "" if pd.isna(x) else f"{x:.2f}"),
                "Max drawdown": m["max_drawdown"].map(_pct),
                "Peak → trough": [f"{a} → {b}" for a, b in zip(m["drawdown_peak"], m["drawdown_trough"])],
                "Recovered": m["recovered_on"].map(lambda d: d or "not yet"),
                "Longest below high": m["longest_underwater_days"].map(lambda d: f"{d / 30.44:.0f} months"),
            }
        )
        return render.DataGrid(out, width="100%")

    @render_widget
    def drawdown_chart():
        p = panel()
        dd = p / p.cummax() - 1
        fig = go.Figure()
        for t in dd.columns:
            fig.add_scatter(x=dd.index, y=dd[t], name=t, mode="lines", line=dict(color=COLOURS[t], width=2),
                            hovertemplate=f"{t}: %{{y:.1%}}<extra></extra>")
        return _layout(fig, "Drawdown from previous high", yfmt=".0%")

    @render_widget
    def rolling_chart():
        r = rolling_cagr(panel(), years=3).dropna(how="all")
        fig = go.Figure()
        if r.empty:
            fig.add_annotation(text="Needs more than 3 years of common history", showarrow=False,
                               x=0.5, y=0.5, xref="paper", yref="paper", font=dict(color=TEXT_2))
        for t in r.columns:
            fig.add_scatter(x=r.index, y=r[t], name=t, mode="lines", line=dict(color=COLOURS[t], width=2),
                            hovertemplate=f"{t}: %{{y:.1%}}<extra></extra>")
        return _layout(fig, "Rolling 3-year return (annualised)", yfmt=".0%")

    @render.ui
    def top10():
        return ui.layout_columns(*[top10_card(t) for t in etfs], col_widths=[3] * len(etfs) if len(etfs) <= 4 else 4)

    @render.ui
    def facts():
        return fund_facts_table()

    @render.ui
    def issues():
        if not report.errors and not report.warnings:
            return ui.p("Metadata: no issues.")
        items = [ui.tags.li(f"ERROR: {e}") for e in report.errors]
        items += [ui.tags.li(w) for w in report.warnings]
        return ui.tags.details(
            ui.tags.summary(f"Data issues: {len(report.errors)} errors, {len(report.warnings)} warnings"),
            ui.tags.ul(*items),
        )


app = App(app_ui, server)
