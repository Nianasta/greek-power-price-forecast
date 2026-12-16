# Greek day-ahead electricity prices

A small, reproducible look at the Greek day-ahead market: how residual load lines up with the clearing price, and how much of the next day a simple model can call before the auction.

**Author:** Nikos Anastasopoulos

From 1 January 2026 01:00 through 16 December 2026 the hourly price averages **132.56 EUR/MWh**. It is about **30.8 EUR/MWh** in the lowest decile of residual load and about **215.9 EUR/MWh** in the highest. On a held-out window, 5 November–16 December 2026 (1,008 hours), a small gradient-boosting model reduces mean absolute error from **55.30** to **46.13 EUR/MWh** against a previous-day baseline. The same model sits **17.58 EUR/MWh** too low on average. That winter was much more expensive than the year the model was fit on (test mean 243.24 EUR/MWh, fit-sample mean 117.80).

The numbers below come from `python run.py`. Full precision is in [`outputs/metrics.json`](outputs/metrics.json).

## Why residual load matters

Day-ahead prices are set by the cost of the last megawatt needed to meet demand. Wind and solar have already been bid in at very low (often negative) prices, so the plant that sets the price is whatever is left to cover

**residual load = load − onshore wind − solar.**

When that remainder is large, the marginal unit is expensive. When wind and solar cover most of the load, the price falls, and it can print zero or below. Greece has no offshore wind in this feed, so wind here is onshore public generation.

The auction for delivery day D closes at 12:00 CET on day D-1. A useful forecast can use only what is known at that gate. Realized load and generation on day D are a way to *understand* the price after the fact. They are not a feature a bidder would have had.

## Data

**Prices** are the Hellenic Energy Exchange (HEnEx) day-ahead market clearing price (MCP) for Mainland Greece, from the public daily EL-DAM results workbooks. The documented URL is

`https://www.enexgroup.gr/documents/20126/200106/YYYYMMDD_EL-DAM_Results_EN_v01.xlsx`

`YYYYMMDD` is the delivery date in the file. HEnEx stamps `DELIVERY_MTU` in central-European time, one hour behind Athens. The pipeline converts each period to `Europe/Athens` before joining it to load, wind and solar. The MCP is repeated on every asset row of a period; the script keeps one price per period and checks that the copies agree.

**Load, onshore wind, solar and the day-ahead forecasts of those three** are from [Fraunhofer ISE Energy-Charts](https://www.energy-charts.info), downloaded 16 December 2026 at 17:42 UTC. They are **CC BY 4.0**, attribution Energy-Charts.info. Those files are in `data/raw`. The price file is not.

| Series | Where it comes from | Resolution | What this run covers |
| --- | --- | --- | --- |
| Day-ahead MCP, EUR/MWh | HEnEx EL-DAM results | 15 minutes | 1 Jan 2026 01:00 – 16 Dec 2026 23:45 Athens |
| Load, onshore wind, solar | Energy-Charts `/v2/public_power?country=gr` | hourly | through 16 Dec 2026 17:00 |
| Day-ahead forecasts of those three | Energy-Charts `forecast_type=day-ahead` | hourly | through 16 Dec 2026 23:00 |

`python run.py` builds `data/raw/price_15min.csv` if it is missing, by downloading one workbook per day. `python run.py --refresh` downloads prices again. This copy has 33,596 quarter-hours and no nulls. Every priced hour is the mean of four quarter-hours. Energy-Charts' own residual matches `load − wind − solar` exactly (maximum absolute difference 0.0 MW).

HEnEx's daily URL returned 404 for 16–31 December 2025 on 16 December 2026, so those sixteen days are absent. 1 January 2026 has 23 priced hours: Athens 00:00–00:45 sits in the 31 December file. 29 March 2026 has 23 hours and 25 October 2026 has 25, which are the clock changes. There is no other hole. Details and the licence text are in [DATA.md](DATA.md).

## What the model is allowed to see

For an hour on delivery day D the features are:

- forecast residual load for that hour, in GW (`load − wind − solar`, from the day-ahead forecast)
- the day-ahead price 24 hours earlier and 168 hours earlier
- hour of day and weekday, as sine and cosine, so that 23:00 sits next to 00:00 and Sunday sits next to Monday

Both models use that same list (`FEATURE_COLUMNS` in `grprices/features.py`). Realized generation is used only in the exploratory charts.

The day-ahead forecast is the right *kind* of input: at noon on D-1 the afternoon of delivery day D-1 has not happened, so yesterday's realized residual is not fully known either. Energy-Charts does not return the forecast's publication time, so this study cannot prove that the stored curve was the one public at 12:00 CET. That is the main modelling assumption. HEnEx's own publication time on these files is early afternoon on D-1, after the auction, so the clearing price of day D is the target, not a feature.

## How to run

From the repository root, with Python 3.11 or newer:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python run.py
python -m unittest tests.test_features tests.test_henex
```

Load, wind, solar and the forecasts are already in `data/raw`, so a run only needs the network if `data/raw/price_15min.csv` is missing. That file, the hourly table and the hour-by-hour test predictions are gitignored. See [DATA.md](DATA.md). Cloudflare blocks some networks from `www.enexgroup.gr`; the script says so instead of writing a partial file.

The numbers in this README were produced with Python 3.12.3, pandas 3.1.2, numpy 2.5.5, matplotlib 3.11.2 and scikit-learn 1.10.0. A notebook that reloads the saved results is in [`notebooks/walkthrough.ipynb`](notebooks/walkthrough.ipynb). It needs the local files that `python run.py` writes.

## Results

The fit sample is 8 January–4 November 2026 (7,198 hours, 300 delivery days). The opening days exist so that the 168-hour lag is defined; the first modelled hour is 8 January. The test set is the last 42 delivery days: **5 November–16 December 2026, 1,008 hours**. Mean price in the fit sample is 117.80 EUR/MWh. Mean price in the test set is 243.24 EUR/MWh.

Mean error is forecast minus actual. A negative value means the forecast was too low. MAPE is not used: prices cross zero.

| Model | Test MAE | Test RMSE | Test mean error | Fit-sample MAE |
| --- | ---: | ---: | ---: | ---: |
| Previous day (price 24h earlier) | 55.30 | 79.82 | -0.44 | 26.53 |
| Previous week (price 168h earlier) | 75.03 | 98.87 | -3.84 | 33.15 |
| Linear regression | 50.96 | 67.92 | -19.43 | 23.26 |
| Gradient boosting | 46.13 | 64.23 | -17.58 | 15.86 |

For the two baselines, "fit-sample MAE" is the same rule scored on the earlier days. Nothing was estimated. Copying yesterday already goes from 26.53 to 55.30 EUR/MWh once the test window begins.

Gradient boosting cuts test MAE by 16.6% relative to the previous day (skill = 1 − 46.13/55.30) and is strictly closer on 57.7% of test hours, strictly worse on 42.3%. Linear regression cuts MAE by 7.9%. RMSE falls from 79.82 to 64.23 for boosting.

Hyperparameters were fixed before looking at the test weeks: squared error, learning rate 0.08, 250 iterations, at most 16 leaves, at least 25 observations per leaf, no early stopping, `random_state=42`. The linear model is ordinary least squares with an intercept, on the same columns.

| Linear coefficient | Value | Reading |
| --- | ---: | --- |
| Intercept | 5.05 | EUR/MWh |
| Forecast residual load | 7.20 | EUR/MWh per GW, holding the lags and the calendar fixed |
| Price 24h earlier | 0.550 | share of yesterday's price passed through |
| Price 168h earlier | 0.281 | share of last week's price passed through |
| sin(2π · hour / 24) | -1.55 | EUR/MWh |
| cos(2π · hour / 24) | -8.35 | EUR/MWh |
| sin(2π · weekday / 7) | 3.69 | EUR/MWh |
| cos(2π · weekday / 7) | 5.55 | EUR/MWh |

The lag weights sum to 0.83. A lasting step up in the price level is only partly carried into the next day, which is why both regressions are about unbiased on the fit sample and about 18–19 EUR/MWh low on this winter test.

## Charts

![Day-ahead price against residual load](outputs/figures/01_residual_load_vs_price.png)

Realized residual load and the day-ahead forecast of it, against the hourly price. Pearson correlation is 0.616 (realized, 8,391 hours) and 0.668 (forecast, 8,374 hours). On the 8,367 hours that have both, the correlations are 0.616 and 0.667. The auction clears on a forecast, so the forecast residual is the tighter companion of the price. The line is the median price in equal-count bins. The axes omit the outer 0.5% so a few spikes do not flatten the cloud; the correlations use every hour.

![Average price by hour of day](outputs/figures/02_daily_price_profile.png)

Weekdays peak at 20:00 (213 EUR/MWh) and trough at 12:00 (57 EUR/MWh), with a morning lift to 179 EUR/MWh at 07:00. Weekends have the same noon trough (34) and evening peak (173 at 20:00) and no morning spike. The weekday mean is 141 EUR/MWh and the weekend mean is 113.

![Average price across the week](outputs/figures/03_weekly_price_profile.png)

The same shape, Monday to Sunday: a midday collapse and an evening peak, lower on Saturday and Sunday.

![Zero and negative prices](outputs/figures/04_nonpositive_prices.png)

Of 33,596 priced quarter-hours, 2,058 are negative and 1,767 are exact zeros (11.4% together). They cluster from late morning to mid-afternoon — 39.4%, 38.2% and 37.9% of quarter-hours at 11:00, 12:00 and 13:00 — and in the sunny months. April has 399 negative quarter-hours, May 471 exact zeros, June 388 negative. 1–16 December 2026 has one exact zero and no negative price. The lowest printed price is -50.00 EUR/MWh, and 39 quarter-hours sit exactly there, so the file is censored at that level. The hourly mean is negative in 555 hours and exactly zero in 277 hours.

![Held-out error](outputs/figures/05_test_errors.png)

Test MAE and RMSE. Lower is better. Mean error is in the table above.

![Actual and forecast, 7–13 December 2026](outputs/figures/06_sample_week.png)

The last full Monday–Sunday in the test set. That week is harder than the test average: gradient boosting MAE 57.72, linear 61.09, previous day 67.99, previous week 84.86. Both models follow the daily shape and fall short of the spikes. The previous-day line gets those spikes a day late.

![Where the model helps](outputs/figures/07_where_the_model_helps.png)

Left: test MAE by hour. Boosting beats the previous day in 23 of 24 hours. The gains are largest at 09:00 (27.9 EUR/MWh of MAE), 16:00 (26.3) and 17:00 (19.2). It is slightly worse at 21:00 (52.7 vs 51.0). Overnight, copying yesterday is already within about 26–33 EUR/MWh, and the linear model is worse than that baseline in the early hours. Right: the same comparison by forecast-residual quintile. The gain is about 7 EUR/MWh in the lowest quintile, where the linear model is closer still (MAE 57.0 against boosting's 59.0). The top quintile (forecast residual 4.3–8.0 GW, mean price 359) remains hard: boosting MAE is 69.7.

## Findings

Residual load is a real price driver in this year, and it is visible before the auction. The lowest decile of realized residual load (median -0.51 GW) averages 30.8 EUR/MWh; the highest (median 5.90 GW) averages 215.9. The day-ahead forecast of residual load correlates more strongly with the price than the realized value does (0.668 against 0.616).

The daily shape is a solar shape. Prices collapse around noon, go to zero or below in the bright months, and recover to an evening peak near 20:00. Weekends are cheaper and miss the weekday morning ramp.

The forecasts on this feed track the realized series closely and are not level-neutral. Day-ahead load runs 160 MW high on average (correlation 0.983, n 8,777), onshore wind 66 MW high (0.946, n 8,753), and solar 461 MW high (0.967, n 8,753). Forecast residual load therefore sits 366 MW below realized residual load (correlation 0.936, n 8,752). These are differences between two Energy-Charts series, not a verified statement about the Greek TSO's forecast error.

A model that is allowed yesterday's price, last week's price and the forecast residual load beats both naive rules on this winter window. The margin over yesterday is 9.17 EUR/MWh of MAE. It wins 57.7% of hours, and it is systematically low. The in-sample boosting MAE of 15.86 would badly overstate that skill. Part of the jump to 46.13 is the regime: the previous-day rule itself more than doubles its error. Part of it is that a boosted model fit on a cheaper year does not fully reprice a 243 EUR/MWh winter.

The model earns its keep when the day breaks from yesterday. The three largest daily improvements are 11 December, 15 December and 9 November 2026. It gives the improvement back on 10 November, 1 December and 4 December, when yesterday was already closer.

## Limitations

- HEnEx's terms do not allow the price series to be republished. The price file is gitignored. Read [DATA.md](DATA.md) before sharing charts or tables derived from it. Written consent is `info@enexgroup.gr`.
- The day-ahead forecast has no publication timestamp, so the backtest assumes the stored Energy-Charts day-ahead curve was the one known at gate closure.
- 16–31 December 2025 are not in the HEnEx daily folder that this script can download, and 1 January 2026 is missing the midnight hour. The scored test set itself is complete: 1,008 hours.
- Realized generation on 16 December 2026 stops at 17:00 local, because that download was at 17:42 UTC. Prices and forecasts for that day are complete. The model does not use the realized series.
- The target is an hourly mean. Quarter-hour spikes, including prints at -50, are smoothed before the score.
- One held-out block, and it is the most expensive stretch of the year. A summer block would be a different test.
- Boosting's fit-sample error is much smaller than its test error. The hyperparameters were not retuned on the test weeks, and they were not retuned after seeing them.
- Cross-border flows, hydro storage, outages and fuel prices are left out. Several of those are settled together with the price, so they are not clean inputs either.
- Classical standard errors are not reported. The residuals are serially correlated, and a naive OLS standard error would overstate precision. The held-out weeks are the check.

## Next steps

- Score the 15-minute price itself, with lags of 96 and 672 quarter-hours, once there is a 15-minute fundamental forecast to match.
- Let the model adapt faster when the price level shifts. The lag weight of 0.55 is the mechanical reason for the winter bias of about -18 EUR/MWh.
- Treat the spikes separately. Hours above 400 EUR/MWh dominate RMSE, and neither model reaches the tops in the sample week of 7–13 December.
- Confirm the forecast vintage against ENTSO-E Transparency if a token is available, and check whether the solar level difference is a definition gap or a genuine day-ahead bias.
- Add hydro and the interconnections only with a publication lag that is honest about gate closure.
- Repeat the holdout on a summer block, and on a rolling origin, before trusting the 16.6% skill figure outside this winter.

## Layout

```
run.py                         entry point
grprices/                      download, hourly table, charts, models
tests/test_features.py         lags, the feature list, the chronological split
tests/test_henex.py            one MCP per period, Athens clock, including the DST days
notebooks/walkthrough.ipynb    reads the saved results after run.py
data/raw/                      Energy-Charts load, wind, solar, forecasts, metadata
data/raw/price_15min.csv       HEnEx prices, created on first run, not in git
data/processed/hourly.csv      one row per hour, created by run.py, not in git
outputs/figures/               the charts above
outputs/metrics.json           every number in this file
outputs/predictions_test.csv   hour-by-hour test forecasts, not in git
DATA.md                        source, terms, columns, gaps
```

## License

The code is MIT. See [LICENSE](LICENSE).

The data are not MIT. Load, wind, solar and the day-ahead forecasts are CC BY 4.0, © the respective rights holders, via Fraunhofer Institute for Solar Energy Systems ISE, Energy-Charts, https://www.energy-charts.info, attribution required. The Greek day-ahead prices are HEnEx market results. HEnEx allows download for a firm's own analysis and forbids redistribution without prior written consent. [DATA.md](DATA.md) quotes the terms.
