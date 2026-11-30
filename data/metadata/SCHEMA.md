# ETF metadata schema

Two kinds of hand-maintained data live under `data/`:

1. **`metadata/etfs.csv`**: one row per ETF, with facts taken from the issuer factsheet.
2. **`holdings/<TICKER>/<YYYY-MM-DD>.csv`**: holdings snapshots. The file name is the as-of date.

Run `python scripts/validate_metadata.py` after every edit. Errors fail the run, and warnings flag missing or stale data.

## etfs.csv columns

| Column | Required | Values / format | Notes |
|---|---|---|---|
| `ticker` | yes | e.g. `STX40` | Unique key. Holdings folder uses the same name. |
| `yahoo_symbol` | yes | e.g. `STX40.JO`, `CSPX.L` | Used by the price fetcher. |
| `name` | yes | text | Full fund name. |
| `issuer` | yes | text | Satrix, 10X, Sygnia, CoreShares, iShares, Vanguard… |
| `isin` | | 12 chars | |
| `exchange` | yes | `JSE`, `LSE`, `NYSE`, `NASDAQ`, `XETRA`, `OTHER` | Anything not JSE uses your offshore allowance. |
| `trading_currency` | yes | ISO code (`ZAR`, `USD`, `GBP`, `GBX`, `EUR`) | Currency the price is quoted in. Use `GBX` for LSE GBP lines (Yahoo quotes them in pence); JSE prices on Yahoo are in cents, but keep `ZAR` and let the price loader handle it. |
| `base_currency` | | ISO code | Fund's reporting currency. |
| `domicile` | yes | ISO-2 (`ZA`, `IE`, `LU`, `US`) | `US` triggers the US estate-tax flag. |
| `structure` | yes | `jse_local`, `jse_feeder`, `offshore_ucits`, `us_listed`, `other` | |
| `underlying_fund` | if feeder | text | Fund the feeder invests into. |
| `index_name` | | text | |
| `asset_class` | | `equity`, `bond`, `property`, `multi_asset`, `commodity`, `money_market` | Drives tax character of distributions. |
| `replication` | | `physical_full`, `physical_sampled`, `synthetic` | |
| `distribution_policy` | yes | `distributing`, `accumulating` | |
| `distribution_frequency` | | `monthly`, `quarterly`, `semi_annual`, `annual`, `none` | |
| `ter_pct` | | number, % (e.g. `0.10`) | Headline TER. |
| `tic_pct` | | number, % | Total Investment Cost. SA factsheets only; not expected for offshore funds. |
| `underlying_ter_pct` | | number, % | Feeders only. Added to TER only when `ter_includes_underlying` is `N`. |
| `ter_includes_underlying` | feeders | `Y`, `N` | SA MDD TERs include underlying fund costs, so this is normally `Y`. |
| `aum_millions` | | number | |
| `aum_currency` | | ISO code | |
| `inception_date` | | `YYYY-MM-DD` | |
| `tfsa_eligible` | | `Y`, `N`, blank | |
| `securities_lending` | | `Y`, `N`, blank | |
| `factsheet_url` | | URL | Where the numbers came from. |
| `factsheet_date` | | `YYYY-MM-DD` | As-of date of the factsheet used. Flagged stale after 100 days. |
| `notes` | | text | |

Leave a value blank rather than guessing. The validator reports blanks as "incomplete".

## Holdings snapshot format

`data/holdings/STX40/2026-10-31.csv`

| Column | Required | Notes |
|---|---|---|
| `holding_name` | yes | |
| `holding_ticker` | | |
| `weight_pct` | yes | e.g. `12.4` |
| `sector` | | |
| `country` | | ISO-2 preferred |

A snapshot can hold only the top 10 or the full list. Overlap analysis needs full lists, so prefer them when the issuer publishes one.

## Derived in code (do not store)

- `all_in_ter_pct` = TER, plus underlying TER for feeders whose TER excludes it (blank if that is unknown)
- `us_estate_tax_exposure` = domicile is `US`
- `uses_offshore_allowance` = exchange is not `JSE`
- `top10_weight_pct` = from the latest holdings snapshot
