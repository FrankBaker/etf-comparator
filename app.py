"""ETF Comparator: Shiny for Python app.

First version: shows the metadata table, so the deployment pipeline can be
proved end to end before the backtest and holdings views are built.

Run locally:  shiny run --reload app.py
"""

import pandas as pd
from shiny import App, render, ui

from etf_comparator.metadata import latest_holdings, validate_all

etfs, report = validate_all()


def metadata_frame() -> pd.DataFrame:
    rows = []
    for t, e in etfs.items():
        snap = latest_holdings(t)
        rows.append(
            {
                "Ticker": t,
                "Name": e.name,
                "Issuer": e.issuer,
                "Exchange": e.exchange.value,
                "Domicile": e.domicile,
                "Structure": e.structure.value,
                "Dist/Acc": e.distribution_policy.value,
                "All-in TER %": e.all_in_ter_pct,
                "TIC %": e.tic_pct,
                "Top-10 %": snap.top10_weight_pct if snap else None,
                "US estate tax": "YES" if e.us_estate_tax_exposure else "",
                "Offshore allowance": "yes" if e.uses_offshore_allowance else "",
                "Factsheet date": e.factsheet_date,
            }
        )
    return pd.DataFrame(rows)


app_ui = ui.page_fluid(
    ui.h2("ETF Comparator"),
    ui.p("Fund facts from issuer factsheets. Blank cells have not been verified yet."),
    ui.output_data_frame("meta"),
    ui.output_ui("issues"),
)


def server(input, output, session):
    @render.data_frame
    def meta():
        return render.DataGrid(metadata_frame(), width="100%")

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
