# ETF Comparator

Compare ETFs from a South African investor's point of view: fund facts (domicile, structure, fees, distributing or accumulating), concentration (top-10 holdings, overlap) and total-return backtests in ZAR.

Built with Shiny for Python and deployed to Posit Connect Cloud from GitHub.

## Layout

```
app.py                     Shiny app (entry point for Posit Connect Cloud)
etf_comparator/            Python package: metadata loading/validation (prices, backtest to follow)
data/metadata/etfs.csv     One row per ETF, maintained by hand from factsheets
data/metadata/SCHEMA.md    Column definitions and rules
data/holdings/<TICKER>/    Holdings snapshots, one CSV per as-of date (YYYY-MM-DD.csv)
scripts/                   Command-line tools (validate_metadata.py)
tests/                     pytest
.github/workflows/         CI: runs tests + validator on every push
```

## Setup (macOS)

```bash
cd ~/Claude/Projects/Investment_instruments_information/"ETF Comparator"
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
```

## Everyday metadata workflow

1. Download the latest factsheet for the ETF.
2. Update its row in `data/metadata/etfs.csv` (Excel/Numbers is fine, but save as CSV UTF-8). Set `factsheet_date` and `factsheet_url`.
3. If the factsheet or issuer site lists holdings, save them as `data/holdings/<TICKER>/<as-of-date>.csv` with columns `holding_name,holding_ticker,weight_pct,sector,country`.
4. Run `python scripts/validate_metadata.py --summary` and fix any errors.
5. Commit and push. GitHub runs the same checks, and Posit Connect Cloud redeploys.

Leave fields blank rather than guessing. The validator lists what's missing and what's gone stale (more than 100 days old).

## Run the app locally

```bash
shiny run --reload app.py
```
