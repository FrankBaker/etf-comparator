"""ETF Comparator: Shiny for Python app.

Run locally:  shiny run --reload app.py
"""

from __future__ import annotations

from datetime import date
from functools import lru_cache

import pandas as pd
import plotly.graph_objects as go
from shiny import App, reactive, render, req, ui
from shinywidgets import output_widget, render_widget

from etf_comparator.backtest import (
    MISSING_DIVIDENDS,
    RISK_FREE_SERIES,
    FX_DIR,
    NAV_DIR,
    PRICES_DIR,
    build_panel,
    cash_return,
    growth,
    load_events,
    load_fx,
    load_rates,
    load_series,
    metrics,
    rolling_cagr,
)
from etf_comparator.facts import FACT_SECTIONS, display_name, fact_value
from etf_comparator.overlap import is_full, overlap_matrix
from etf_comparator.metadata import latest_holdings, validate_all

etfs, report = validate_all()
events = load_events()

# Validated categorical palette. With more funds than hues, a colour per fund can't stay distinct,
# so colours go to the *selected* funds in etfs.csv order: the first three (blue, orange, aqua) are
# the trio that stays distinct for colour-blind viewers too; from the fourth on, lines also get a
# dash pattern so near-identical hues (orange/yellow, aqua/green) remain separable.
PALETTE = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
DASHES = ["solid", "solid", "solid", "dash", "dot", "dashdot", "longdash", "longdashdot"]


def line_styles(tickers) -> dict[str, tuple[str, str]]:
    """{ticker: (colour, plotly dash)} for the funds on the chart, in etfs.csv order."""
    ordered = [t for t in etfs if t in set(tickers)]
    return {t: (PALETTE[i % len(PALETTE)], DASHES[i % len(DASHES)] if i < len(DASHES) else "dash")
            for i, t in enumerate(ordered)}
TEXT_2 = "#666666"
GRID = "#e6e6e6"


@lru_cache(maxsize=None)
def series(t: str, basis: str = "total"):
    """Each fund's series is read from disk once per app process, then reused by every session and click."""
    return load_series(t, distributing=etfs[t].distribution_policy.value == "distributing", basis=basis)


@lru_cache(maxsize=256)
def cached_panel(tickers: tuple[str, ...], ccy: str, start: date, end: date, basis: str) -> pd.DataFrame:
    return build_panel([series(t, basis) for t in tickers], currency=ccy, usdzar=USDZAR, start=start, end=end)


@lru_cache(maxsize=256)
def cached_metrics(tickers: tuple[str, ...], ccy: str, start: date, end: date, basis: str, rf: float) -> pd.DataFrame:
    return metrics(cached_panel(tickers, ccy, start, end, basis), rf_annual=rf / 100)


BASIS_LABEL = {"total": "total return, dividends reinvested", "price": "price only, dividends excluded"}


def has_series(t: str) -> bool:
    return (NAV_DIR / f"{t}.csv").exists() or (PRICES_DIR / f"{t}.csv").exists()


ALL_TICKERS = list(etfs)
HAVE_FX = (FX_DIR / "USDZAR.csv").exists()
USDZAR = load_fx() if HAVE_FX else None
RATES = {ccy: load_rates(ccy) for ccy in RISK_FREE_SERIES}
HAVE_RATES = all(r is not None for r in RATES.values())
SNAPS = {t: latest_holdings(t) for t in ALL_TICKERS}
OVERLAP = overlap_matrix(SNAPS)  # all pairs, computed once per app process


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
            fig.add_annotation(x=ts, y=1, yref="paper", text=f"{ev.ticker}: fund change",
                               hovertext=ev.description, showarrow=False, xanchor="right", yanchor="bottom",
                               font=dict(size=11, color=TEXT_2))


def _pct(x, dp=1):
    return "" if pd.isna(x) else f"{x * 100:.{dp}f}%"


def fund_facts_table(tickers: list[str]) -> ui.Tag:
    head = ui.tags.thead(ui.tags.tr(ui.tags.th(""), *[ui.tags.th(t) for t in tickers]))
    body = []
    for section, fields in FACT_SECTIONS:
        body.append(ui.tags.tr(ui.tags.th(section, colspan=len(tickers) + 1,
                                          style="background:#f5f5f5;padding-top:0.6em")))
        for key, label in fields:
            cells = []
            for t in tickers:
                v = fact_value(etfs[t], SNAPS[t], key)
                if key == "factsheet_url" and v:
                    v = ui.tags.a("link", href=v, target="_blank")
                cells.append(ui.tags.td(v or ""))
            body.append(ui.tags.tr(ui.tags.td(label, style=f"color:{TEXT_2};white-space:nowrap"), *cells))
    return ui.tags.table(head, ui.tags.tbody(*body), class_="table table-sm", style="font-size:0.9em")


def top10_card(t: str) -> ui.Tag:
    snap = SNAPS[t]
    if snap is None:
        return ui.card(ui.card_header(t), ui.p("No holdings snapshot yet.", style=f"color:{TEXT_2}"))
    rows = [
        ui.tags.tr(ui.tags.td(str(i), style=f"color:{TEXT_2}"), ui.tags.td(display_name(h["holding_name"])),
                   ui.tags.td(f"{h['weight_pct']:.2f}%", style="text-align:right"))
        for i, h in enumerate(snap.top10, start=1)
    ]
    rows.append(ui.tags.tr(ui.tags.td(""), ui.tags.td(ui.strong("Top 10 total")),
                           ui.tags.td(ui.strong(f"{snap.top10_weight_pct:.1f}%"), style="text-align:right")))
    return ui.card(
        ui.card_header(ui.strong(t), ui.span(f"  as of {snap.as_of}", style=f"color:{TEXT_2};font-size:0.85em")),
        ui.tags.table(ui.tags.tbody(*rows), class_="table table-sm", style="font-size:0.9em;margin:0"),
    )


def _overlap_cell(a: str, b: str) -> ui.Tag:
    if a == b:
        return ui.tags.td("—", style=f"color:{TEXT_2};text-align:center")
    o = OVERLAP.get((a, b))
    if o is None:
        return ui.tags.td("n/a", style=f"color:{TEXT_2};text-align:center", title="No holdings snapshot")
    if o.lower_bound:
        return ui.tags.td(f"≥{o.pct:.0f}%", style=f"color:{TEXT_2};font-style:italic;text-align:center",
                          title="At least this much: one fund has only its top 10 on file")
    alpha = min(o.pct / 100, 1) * 0.85 + 0.05
    ink = "#ffffff" if o.pct >= 55 else "#191919"
    return ui.tags.td(f"{o.pct:.0f}%", style=f"background:rgba(37,125,224,{alpha:.2f});color:{ink};text-align:center",
                      title=f"{a} and {b} share {o.pct:.1f}% of their portfolios")


def overlap_grid(tickers: list[str]) -> ui.Tag:
    head = ui.tags.tr(ui.tags.th(""), *[ui.tags.th(t, style="text-align:center") for t in tickers])
    rows = [ui.tags.tr(ui.tags.th(a), *[_overlap_cell(a, b) for b in tickers]) for a in tickers]
    return ui.tags.table(ui.tags.thead(head), ui.tags.tbody(*rows), class_="table table-sm",
                         style="font-size:0.9em;width:auto;min-width:50%")


def overlap_detail(a: str, b: str, n: int = 15) -> ui.Tag:
    o = OVERLAP.get((a, b))
    if a == b:
        return ui.p("Pick two different funds.", style=f"color:{TEXT_2}")
    if o is None:
        return ui.p("One of these funds has no holdings snapshot yet.", style=f"color:{TEXT_2}")
    if not o.shared:
        return ui.p(f"No companies in common{' among the holdings on file' if o.lower_bound else ''}.",
                    style=f"color:{TEXT_2}")
    rows = [ui.tags.tr(ui.tags.td(display_name(name)), ui.tags.td(f"{wa:.2f}%", style="text-align:right"),
                       ui.tags.td(f"{wb:.2f}%", style="text-align:right"),
                       ui.tags.td(f"{min(wa, wb):.2f}%", style="text-align:right"))
            for name, wa, wb in o.shared[:n]]
    more = len(o.shared) - n
    caption = (f"{len(o.shared)} companies in common; overlap {'at least ' if o.lower_bound else ''}{o.pct:.1f}%."
               + (f" Showing the largest {n}." if more > 0 else ""))
    return ui.div(
        ui.p(caption, style=f"color:{TEXT_2};margin-bottom:0.3em"),
        ui.tags.table(
            ui.tags.thead(ui.tags.tr(ui.tags.th("Company"), ui.tags.th(a, style="text-align:right"),
                                     ui.tags.th(b, style="text-align:right"),
                                     ui.tags.th("Overlap", style="text-align:right"))),
            ui.tags.tbody(*rows), class_="table table-sm", style="font-size:0.9em;width:auto;min-width:50%"),
    )


# ------------------------------------------------------------------ UI

sidebar = ui.sidebar(
    ui.input_checkbox_group("tickers", "ETFs", choices=ALL_TICKERS, selected=[]),
    ui.div(
        ui.input_action_button("select_all", "All", class_="btn-sm btn-outline-secondary"),
        ui.input_action_button("select_none", "None", class_="btn-sm btn-outline-secondary"),
        style="display:flex;gap:0.4em;margin-top:-0.5em",
    ),
    ui.hr(),
    ui.p(ui.strong("Backtest settings"), style="margin-bottom:0.3em"),
    ui.input_radio_buttons("basis", "Returns",
                           choices={"total": "Total return (dividends reinvested)", "price": "Price only (excl. dividends)"},
                           selected="total"),
    ui.input_radio_buttons("ccy", "Currency", choices=["ZAR", "USD"], selected="ZAR" if HAVE_FX else "USD", inline=True),
    ui.input_date_range("dates", "Period", start=date(2000, 1, 1), end=date.today(), format="yyyy-mm-dd"),
    ui.input_radio_buttons("rf_mode", "Risk-free rate for Sharpe",
                           choices={"hist": "Historical T-bill rates", "fixed": "Fixed rate"},
                           selected="hist" if HAVE_RATES else "fixed"),
    ui.panel_conditional("input.rf_mode === 'fixed'",
                         ui.input_numeric("rf", "Fixed rate (% p.a.)", value=0.0, step=0.5)),
    ui.p(
        "The backtest starts when every selected ETF has data. Drop a fund to see longer history.",
        style=f"color:{TEXT_2};font-size:0.85em",
    ),
    width=280,
)


def _toolbar(button_id: str, label: str) -> ui.Tag:
    return ui.div(ui.download_button(button_id, label, class_="btn-outline-secondary btn-sm"),
                  style="display:flex;justify-content:flex-end;margin-bottom:0.5em")


app_ui = ui.page_navbar(
    ui.nav_panel(
        "Backtest",
        _toolbar("backtest_pdf", "Download PDF"),
        ui.output_ui("notes"),
        output_widget("growth_chart"),
        ui.output_data_frame("metrics_table"),
        ui.layout_columns(output_widget("drawdown_chart"), output_widget("rolling_chart"), col_widths=[6, 6]),
    ),
    ui.nav_panel(
        "Fund facts",
        _toolbar("facts_pdf", "Download PDF"),
        ui.h5("Top 10 holdings"),
        ui.output_ui("top10"),
        ui.h5("Holdings overlap", style="margin-top:1.5em"),
        ui.p("Share of each pair's portfolios held in common (sum of the smaller weight of each shared company). "
             "Figures in grey italics are minimums: one of the pair has only its top 10 on file.",
             style=f"color:{TEXT_2};font-size:0.9em"),
        ui.output_ui("overlap_table"),
        ui.layout_columns(ui.output_ui("pair_a_ui"), ui.output_ui("pair_b_ui"), col_widths=[3, 3]),
        ui.output_ui("overlap_pair"),
        ui.h5("Fund facts", style="margin-top:1.5em"),
        ui.p("From issuer factsheets. Blank cells have not been verified yet.", style=f"color:{TEXT_2}"),
        ui.output_ui("facts"),
        ui.output_ui("issues"),
    ),
    title="ETF Comparator",
    sidebar=sidebar,
)


# ------------------------------------------------------------------ server


def server(input, output, session):
    @reactive.effect
    @reactive.event(input.select_all)
    def _select_all():
        ui.update_checkbox_group("tickers", selected=ALL_TICKERS)

    @reactive.effect
    @reactive.event(input.select_none)
    def _select_none():
        ui.update_checkbox_group("tickers", selected=[])

    @reactive.calc
    def selected() -> list[str]:
        return [t for t in input.tickers() if t in etfs]

    @reactive.calc
    def backtest_tickers() -> list[str]:
        return [t for t in selected() if has_series(t)]

    @reactive.calc
    def panel() -> pd.DataFrame:
        tickers = backtest_tickers()
        req(tickers)
        if input.ccy() == "ZAR" and USDZAR is None:
            raise ValueError("No USD/ZAR data yet. Run scripts/fetch_prices.py and push, or switch to USD.")
        start, end = input.dates()
        return cached_panel(tuple(tickers), input.ccy(), start, end, input.basis())

    @reactive.calc
    def risk_free() -> tuple[float, str]:
        """(annual risk-free rate in %, description) for the backtest period and currency."""
        p = panel()
        ccy = input.ccy()
        rates = RATES.get(ccy)
        if input.rf_mode() == "hist" and rates is not None:
            cr = cash_return(rates, p.index[0], p.index[-1])
            label = (f"{RISK_FREE_SERIES[ccy][1]}, which returned {cr.cagr * 100:.2f}% a year over this period")
            if cr.carried_forward_days > 31:
                label += f" (latest rate {cr.last_rate_date}, carried forward)"
            return round(cr.cagr * 100, 4), label
        rf = float(input.rf() or 0)
        note = "" if input.rf_mode() == "fixed" else " (historical rates not fetched yet: run scripts/fetch_prices.py)"
        return rf, f"a fixed {rf:.2f}% a year{note}"

    @reactive.calc
    def metrics_df() -> pd.DataFrame:
        tickers = backtest_tickers()
        req(tickers)
        start, end = input.dates()
        panel()  # surfaces the same errors as the charts
        return cached_metrics(tuple(tickers), input.ccy(), start, end, input.basis(), risk_free()[0])

    # ---- Backtest tab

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
        no_data = [t for t in selected() if not has_series(t)]
        if no_data:
            msgs.append(f"No price history for {', '.join(no_data)}: run scripts/fetch_prices.py.")
        if not HAVE_FX:
            msgs.append("ZAR view needs USD/ZAR: run scripts/fetch_prices.py.")
        if not selected():
            return ui.div("Tick the ETFs you want to compare in the sidebar (or click All).",
                          class_="alert alert-info", style="padding:0.6em 0.9em")
        if not backtest_tickers():
            return ui.div(*[ui.p(m) for m in msgs + ["Select at least one ETF with price history."]],
                          class_="alert alert-warning")
        try:
            p = panel()
        except ValueError as exc:
            return ui.div(*[ui.p(m) for m in msgs + [str(exc)]], class_="alert alert-warning")
        srcs = {t: series(t, input.basis()).source for t in p.columns}
        sources = ", ".join(f"{t}: {v}" for t, v in srcs.items())
        missing = [t for t, v in srcs.items() if v == MISSING_DIVIDENDS]
        warn = None
        if missing:
            warn = ui.div(
                ui.strong(f"{', '.join(missing)}: dividends missing. "),
                "Yahoo has no dividend data for these funds, so their returns are understated by roughly their "
                "dividend yield each year. Add data/distributions/<TICKER>.csv to fix.",
                class_="alert alert-warning", style="padding:0.5em 0.8em;margin-bottom:0.5em",
            )
        if input.basis() == "price":
            acc = [t for t in p.columns if etfs[t].distribution_policy.value == "accumulating"]
            msgs.append("Price only: distributing funds show capital growth alone."
                        + (f" {', '.join(acc)} {'reinvests' if len(acc) == 1 else 'reinvest'} dividends inside the fund, "
                           f"so {'it is' if len(acc) == 1 else 'they are'} unchanged." if acc else ""))
        msgs.append(f"Sharpe's risk-free return: {risk_free()[1]}.")
        msgs.append(
            f"Period {p.index[0].date()} to {p.index[-1].date()} in {input.ccy()}, "
            f"{BASIS_LABEL[input.basis()]}. Sources: {sources}. "
            "NAV = issuer net asset value; Price = exchange price, so it includes any premium or discount to NAV."
        )
        info = ui.div(*[ui.p(m, style="margin:0.2em 0") for m in msgs], style=f"color:{TEXT_2};font-size:0.9em")
        return ui.TagList(warn, info) if warn else info

    @render_widget
    def growth_chart():
        g = growth(panel())
        st = line_styles(g.columns)
        sym = "R" if input.ccy() == "ZAR" else "$"
        fig = go.Figure()
        for t in g.columns:
            fig.add_scatter(x=g.index, y=g[t], name=t, mode="lines",
                            line=dict(color=st[t][0], dash=st[t][1], width=2),
                            hovertemplate=f"{t}: {sym}%{{y:,.0f}}<extra></extra>")
        _add_events(fig, list(g.columns), g.index[0], g.index[-1])
        return _layout(fig, f"Growth of {sym}10,000 ({input.ccy()}, {BASIS_LABEL[input.basis()]})")

    @render.data_frame
    def metrics_table():
        m = metrics_df()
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
        st = line_styles(dd.columns)
        fig = go.Figure()
        for t in dd.columns:
            fig.add_scatter(x=dd.index, y=dd[t], name=t, mode="lines",
                            line=dict(color=st[t][0], dash=st[t][1], width=2),
                            hovertemplate=f"{t}: %{{y:.1%}}<extra></extra>")
        return _layout(fig, "Drawdown from previous high", yfmt=".0%")

    @render_widget
    def rolling_chart():
        r = rolling_cagr(panel(), years=3).dropna(how="all")
        st = line_styles(r.columns)
        fig = go.Figure()
        if r.empty:
            fig.add_annotation(text="Needs more than 3 years of common history", showarrow=False,
                               x=0.5, y=0.5, xref="paper", yref="paper", font=dict(color=TEXT_2))
        for t in r.columns:
            fig.add_scatter(x=r.index, y=r[t], name=t, mode="lines",
                            line=dict(color=st[t][0], dash=st[t][1], width=2),
                            hovertemplate=f"{t}: %{{y:.1%}}<extra></extra>")
        return _layout(fig, "Rolling 3-year return (annualised)", yfmt=".0%")

    @render.download(filename=lambda: f"etf-backtest-{'-'.join(backtest_tickers())}-{date.today()}.pdf")
    def backtest_pdf():
        from etf_comparator.report import backtest_pdf as make_backtest_pdf  # loaded on first download only

        p = panel()
        yield make_backtest_pdf(
            panel=p,
            m=metrics_df(),
            currency=input.ccy(),
            rf_pct=risk_free()[0],
            rf_label=risk_free()[1] if input.rf_mode() == "hist" and RATES.get(input.ccy()) is not None else None,
            sources={t: series(t, input.basis()).source for t in p.columns},
            basis_label=BASIS_LABEL[input.basis()],
            colours={t: c for t, (c, _) in line_styles(p.columns).items()},
            dashes={t: d for t, (_, d) in line_styles(p.columns).items()},
            events=events,
        )

    # ---- Fund facts tab

    @render.ui
    def top10():
        tickers = selected()
        if not tickers:
            return ui.div("Tick the ETFs you want to see in the sidebar (or click All).",
                          class_="alert alert-info", style="padding:0.6em 0.9em")
        return ui.layout_columns(*[top10_card(t) for t in tickers], col_widths=[3] * len(tickers))

    @render.ui
    def overlap_table():
        tickers = selected()
        if len(tickers) < 2:
            return ui.p("Select at least two ETFs to compare their holdings.", style=f"color:{TEXT_2}")
        partial = [t for t in tickers if SNAPS[t] is not None and not is_full(SNAPS[t])]
        note = (ui.p(f"Top 10 only on file: {', '.join(partial)}. Their overlaps are understated.",
                     style=f"color:{TEXT_2};font-size:0.85em") if partial else None)
        return ui.TagList(overlap_grid(tickers), note)

    @render.ui
    def pair_a_ui():
        tickers = selected()
        if len(tickers) < 2:
            return None
        return ui.input_select("pair_a", "Compare", choices=tickers, selected=tickers[0])

    @render.ui
    def pair_b_ui():
        tickers = selected()
        if len(tickers) < 2:
            return None
        return ui.input_select("pair_b", "with", choices=tickers, selected=tickers[1])

    @render.ui
    def overlap_pair():
        tickers = selected()
        if len(tickers) < 2:
            return None
        a, b = input.pair_a(), input.pair_b()
        req(a in tickers and b in tickers)
        return overlap_detail(a, b)

    @render.ui
    def facts():
        tickers = selected()
        return fund_facts_table(tickers) if tickers else ui.p("")

    @render.download(filename=lambda: f"etf-fund-facts-{'-'.join(selected())}-{date.today()}.pdf")
    def facts_pdf():
        from etf_comparator.report import facts_pdf as make_facts_pdf  # loaded on first download only

        tickers = selected()
        req(tickers)
        yield make_facts_pdf(tickers, etfs, SNAPS, OVERLAP)

    @render.ui
    def issues():
        if not report.errors and not report.warnings:
            return ui.p("Metadata: no issues.", style=f"color:{TEXT_2}")
        items = [ui.tags.li(f"ERROR: {e}") for e in report.errors]
        items += [ui.tags.li(w) for w in report.warnings]
        return ui.tags.details(
            ui.tags.summary(f"Data issues: {len(report.errors)} errors, {len(report.warnings)} warnings"),
            ui.tags.ul(*items),
        )


app = App(app_ui, server)
