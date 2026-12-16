# Data

Prices and the physical series come from two places. Only the physical series is stored in this repository.

Requested window, inclusive Athens days: **16 December 2025 through 16 December 2026**. The price file that HEnEx's daily URL actually returned starts later. See [Gaps](#gaps).

## Prices: HEnEx day-ahead results

Provider: Hellenic Energy Exchange (HEnEx), [enexgroup.gr](https://www.enexgroup.gr). Market: Greek Day-Ahead Market (EL-DAM), bidding zone Mainland Greece. Series: market clearing price (MCP), EUR/MWh.

One workbook per delivery day:

```
https://www.enexgroup.gr/documents/20126/200106/YYYYMMDD_EL-DAM_Results_EN_v01.xlsx
```

That URL is the one HEnEx prints on the results documentation for automated download. `YYYYMMDD` is the delivery date inside the file. If a later version exists (`v02`, `v03`, …) the downloader keeps the highest version it can fetch. The script tries the day before the window as well, because of the clock difference below, then drops anything outside the Athens window.

`python run.py` writes `data/raw/price_15min.csv` when that file is missing. `python run.py --refresh` downloads it again. The file is listed in `.gitignore` and is not part of the git history of the public repository.

Columns in the workbook that the parser uses:

| Column | Role |
| --- | --- |
| `DELIVERY_MTU` | Start of the 15-minute period, naive central-European time (`Europe/Berlin`) |
| `DELIVERY_DURATION` | Minutes. The parser requires 15 |
| `SORT` | Position in the day, 1–96, or 92 / 100 on the clock-change days |
| `MCP` | Market clearing price, EUR/MWh. Repeated on every asset row of the period. The copies must agree |
| `BIDDING_ZONE_DESCR` | Must say Greece |

`DELIVERY_MTU` is not Athens time. On ordinary days it is one hour behind `Europe/Athens`. The script reads the stamps in central-European time, in `SORT` order, and converts them to Athens. That is what lines the price up with the hourly load. On 29 March 2026 the central-European clock skips 02:00; on 25 October 2026 it repeats 02:00. After the conversion those are the Athens transitions (skip 03:00 in spring, repeat 03:00 in autumn).

Saved price columns:

| Column | Unit |
| --- | --- |
| `timestamp` | ISO 8601, start of the period, `Europe/Athens` offset included |
| `day_ahead_price_eur_mwh` | EUR/MWh |

This run, built 16 December 2026: **33,596** quarter-hours, **no nulls**, from `2026-01-01T01:00:00+02:00` through `2026-12-16T23:45:00+02:00`.

Cloudflare answers HTTP 403 to some networks, including the network used to develop this project. The daily files were still read from the public URLs above, parsed, and checked. From a network that can open the workbook URL, `python run.py` does the download itself. A 403 stops the run with the URL rather than writing a partial file.

### What HEnEx's terms say

The site terms are at [enexgroup.gr/terms-of-use](https://www.enexgroup.gr/terms-of-use). The day-ahead publications page says use of that content is under those terms. Section II, "General terms and conditions of data use", says that all data on the website, including prices, results, graphs and tables, are the exclusive property of EnEx Group or the credited third party. It then says:

> You may download, store and use data of this website for use in connection with trading on the EnEx Group Markets and for analysis or research of your firm or company, provided you keep intact all trademark, copyright and other proprietary notices, as above. You may not republish, retransmit, redistribute or make the data of this website available to any other party or make the same available on any website, on-line service or bulletin board of your own or of any other party or make the same available in hard copy or on any other media, or use data of this website in any other way, without our express prior written consent, which is to be explicitly provided by EnEx Group. You can contact EnEx Group at: info@enexgroup.gr.

So the series may be downloaded for this analysis, and it may not be put in a public repository. That is why `price_15min.csv` is gitignored. The same prohibition covers making the data available as graphs or tables. The charts in `outputs/figures/` and the aggregates in `outputs/metrics.json` and this write-up are analytical results computed from the series. They are not a copy of HEnEx's workbooks. Republishing them can still sit outside the terms. Consent, if you need it, is `info@enexgroup.gr`.

`data/processed/hourly.csv` and `outputs/predictions_test.csv` contain the price at every hour. They are gitignored as well. They are rebuilt by `python run.py`.

## Load, wind and solar: Energy-Charts

Downloaded 16 December 2026, 17:42 UTC, from the [Fraunhofer ISE Energy-Charts API](https://api.energy-charts.info). No account and no API key.

The download script refuses a response whose `country` is not `gr` or whose timezone is not `Europe/Athens`.

| File | What it is | Rows | Resolution | Available until (local) |
| --- | --- | ---: | --- | --- |
| `data/raw/public_power_hourly.csv` | Realized load, onshore wind, solar, and the API's residual | 8,778 | hourly | 16 Dec 2026 17:00 |
| `data/raw/forecast_load_hourly.csv` | Day-ahead load forecast | 8,784 | hourly | 16 Dec 2026 23:00 |
| `data/raw/forecast_solar_hourly.csv` | Day-ahead solar forecast | 8,784 | hourly | 16 Dec 2026 23:00 |
| `data/raw/forecast_wind_hourly.csv` | Day-ahead onshore-wind forecast | 8,784 | hourly | 16 Dec 2026 23:00 |
| `data/raw/metadata.json` | URL, licence, timezone and row count for each fundamental request, plus a description of the price file | | | |

`public_power` for Greece in this response has onshore wind and no offshore series. Wind in the project is that onshore series.

Realized generation stops at 17:00 local on 16 December 2026 because the file was fetched at 17:42 UTC (19:42 in Athens), and the hourly actuals had not caught up. Prices for that delivery day were already complete.

Energy-Charts' general terms say that data are CC BY 4.0 with attribution to Energy-Charts.info, unless an endpoint says otherwise. These four responses returned:

> CC BY 4.0 (creativecommons.org/licenses/by/4.0), attribution: energy-charts.info

Attribute Fraunhofer Institute for Solar Energy Systems ISE, Energy-Charts, https://www.energy-charts.info.

The Energy-Charts **price** endpoint is not used. An earlier download of that endpoint carried a private-and-internal-use licence, which is why the price source was changed. `data/raw/PRICE_LICENSE.txt` and the Energy-Charts price file are not part of this project.

On the quarter-hours that exist in both this HEnEx extract and that earlier Energy-Charts GR file, the Athens-shifted MCP matches exactly (maximum absolute difference 0.00 EUR/MWh, 33,500 periods). HEnEx also has a price for every quarter-hour on 21–22 November 2026, which the Energy-Charts file left mostly empty. The source of the numbers in the README is HEnEx.

### Forecast columns

`timestamp` plus one of `load_forecast_mw`, `solar_forecast_mw`, `wind_onshore_forecast_mw`, all in MW. Each file is the `forecast_type=day-ahead` response for that production type.

### `public_power_hourly.csv`

| Column | Unit |
| --- | --- |
| `timestamp` | start of the hour |
| `load_mw` | MW |
| `wind_onshore_mw` | MW |
| `solar_mw` | MW |
| `residual_load_mw` | MW, as published by Energy-Charts |

### `hourly.csv` (local only)

Built by `python run.py`. Not committed, because the price column is the HEnEx series.

| Column | Meaning |
| --- | --- |
| `timestamp_utc` | hour start, UTC |
| `timestamp_local` | same instant, Europe/Athens |
| `date_local` | local delivery date |
| `hour_local` | 0–23 |
| `weekday` | Monday = 0 … Sunday = 6 |
| `price_eur_mwh` | mean of the quarter-hours in that hour |
| `n_quarter_hours` | how many priced quarter-hours went into the mean |
| `load_mw`, `wind_mw`, `solar_mw` | realized |
| `residual_mw` | `load_mw − wind_mw − solar_mw` |
| `residual_api_mw` | Energy-Charts' residual, kept as a check |
| `load_fc_mw`, `wind_fc_mw`, `solar_fc_mw` | day-ahead forecasts |
| `residual_fc_mw` | forecast load − forecast wind − forecast solar |
| `price_lag_24`, `price_lag_168` | price at the same UTC instant one day and one week earlier. Missing if that hour is missing |

## Gaps

Priced hours per local day are 24, except:

| Local date | Priced hours | Why |
| --- | ---: | --- |
| 16–31 Dec 2025 | 0 | The daily results URL returned 404 for each of these delivery dates on 16 Dec 2026. The yearly archive is listed on the DAM & IDM archive page, but it has no stable direct file URL the script can call |
| 1 Jan 2026 | 23 | Athens 00:00–00:45 is the last hour of the 31 Dec 2025 central-European file, which was not available. Hours 01:00–23:00 are priced |
| 29 Mar 2026 | 23 | clocks spring forward |
| 25 Oct 2026 | 25 | clocks fall back |

No priced quarter-hour in the saved file is null. Every priced hour is an average of four quarter-hours.

Lags are matched on the UTC timestamp. The 168-hour lag is first defined on 8 January 2026, which is why the fit sample starts that day. The held-out test set is the last 42 delivery days, 5 November–16 December 2026, **1,008 hours**, all of them priced.

29 March also has 22 hours of realized generation rather than 23. That hour is unused by the model. It is visible only in the residual-load scatter, which drops hours with a missing component.

## Re-download

```bash
python run.py --refresh
```

The start and end dates are fixed in `grprices/config.py`, so a later refresh asks for the same window rather than a growing one. Energy-Charts allows only a few anonymous requests per minute; the fundamental downloader waits on HTTP 429. The HEnEx downloader sleeps briefly between days and stops on a Cloudflare 403.
