"""Download Greek day-ahead prices, load and renewable generation.

Prices are the HEnEx day-ahead market clearing price. Load, wind, solar and
their day-ahead forecasts stay on Fraunhofer ISE Energy-Charts (CC BY 4.0).
Neither source needs an account. Saved files let a later run stay offline.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

import pandas as pd

from grprices.config import (
    API_BASE,
    COUNTRY,
    DATA_RAW,
    END_DAY,
    START_DAY,
    TIMEZONE,
    USER_AGENT,
)
from grprices.henex import PRICE_CSV, download_prices

POWER_CSV = DATA_RAW / "public_power_hourly.csv"
FORECAST_SPECS = (
    ("load", DATA_RAW / "forecast_load_hourly.csv", "load_forecast_mw"),
    ("solar", DATA_RAW / "forecast_solar_hourly.csv", "solar_forecast_mw"),
    ("wind_onshore", DATA_RAW / "forecast_wind_hourly.csv", "wind_onshore_forecast_mw"),
)
METADATA_PATH = DATA_RAW / "metadata.json"


def download(refresh: bool = False) -> dict:
    DATA_RAW.mkdir(parents=True, exist_ok=True)
    fundamentals = _ensure_fundamentals(refresh=refresh)
    prices = download_prices(refresh=refresh)
    meta = {
        "retrieved_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "start_day": START_DAY,
        "end_day": END_DAY,
        "prices": prices,
        "fundamentals": fundamentals,
    }
    METADATA_PATH.write_text(json.dumps(meta, indent=2) + "\n")
    return meta


def _ensure_fundamentals(refresh: bool) -> dict:
    paths = [POWER_CSV, *[path for _, path, _ in FORECAST_SPECS]]
    saved = all(path.exists() and path.stat().st_size > 0 for path in paths)
    if saved and not refresh and METADATA_PATH.exists():
        print("Using saved Energy-Charts load, wind and solar files in data/raw.")
        fundamentals = _saved_fundamentals()
        _assert_greek(fundamentals)
        return fundamentals

    print(f"Downloading Greek load and forecasts from {API_BASE} for {START_DAY} to {END_DAY}.")
    requests_meta: list[dict] = []
    power_url = f"{API_BASE}/v2/public_power?country={COUNTRY}&start={START_DAY}&end={END_DAY}"
    power = _get_json(power_url)
    _check_payload(power, endpoint="public_power")
    power_frame = _series_frame(
        power,
        {
            "load": "load_mw",
            "wind_onshore": "wind_onshore_mw",
            "solar": "solar_mw",
            "residual_load": "residual_load_mw",
        },
    )
    _require_year(power_frame, "public_power")
    power_frame.to_csv(POWER_CSV, index=False)
    requests_meta.append(_request_meta("public_power", power_url, power, len(power_frame)))

    for production_type, path, column in FORECAST_SPECS:
        url = (
            f"{API_BASE}/v2/public_power_forecast?country={COUNTRY}"
            f"&production_type={production_type}&forecast_type=day-ahead"
            f"&start={START_DAY}&end={END_DAY}"
        )
        payload = _get_json(url)
        _check_payload(payload, endpoint="public_power_forecast")
        forecast_type = (payload.get("attributes") or {}).get("forecast_type")
        if forecast_type not in (None, "day-ahead"):
            raise RuntimeError(f"Expected a day-ahead forecast, got {forecast_type!r}")
        frame = _series_frame(payload, {production_type: column})
        _require_year(frame, production_type)
        frame.to_csv(path, index=False)
        requests_meta.append(_request_meta(f"forecast_{production_type}", url, payload, len(frame)))

    fundamentals = {
        "provider": "Fraunhofer Institute for Solar Energy Systems ISE, Energy-Charts",
        "provider_url": "https://www.energy-charts.info",
        "api": API_BASE,
        "retrieved_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "requests": requests_meta,
    }
    _assert_greek(fundamentals)
    return fundamentals


def _saved_fundamentals() -> dict:
    meta = json.loads(METADATA_PATH.read_text())
    if "fundamentals" in meta:
        return meta["fundamentals"]
    requests = [item for item in meta.get("requests", []) if item.get("name") != "price"]
    return {
        "provider": meta.get("provider"),
        "provider_url": meta.get("provider_url"),
        "api": meta.get("api"),
        "retrieved_at_utc": meta.get("retrieved_at_utc"),
        "requests": requests,
    }


def _get_json(url: str) -> dict:
    delay = 2.0
    last_error: Exception | None = None
    for attempt in range(6):
        request = urllib.request.Request(
            url,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                body = response.read()
            time.sleep(0.4)
            payload = json.loads(body)
            if not isinstance(payload, dict) or "data" not in payload:
                raise RuntimeError(f"Unexpected response from {url}")
            return payload
        except urllib.error.HTTPError as error:
            if error.code == 429 and attempt < 5:
                wait = float(error.headers.get("Retry-After", delay))
                print(f"Rate limited. Waiting {wait:.0f}s.")
                time.sleep(wait + 1)
                delay = min(delay * 2, 90)
                continue
            detail = error.read().decode("utf-8", errors="replace")[:400]
            raise RuntimeError(f"HTTP {error.code} from {url}: {detail}") from error
        except urllib.error.URLError as error:
            last_error = error
            print(f"Network error ({error}). Retrying in {delay:.0f}s.")
            time.sleep(delay)
            delay = min(delay * 2, 30)
    raise RuntimeError(f"Could not reach {url}: {last_error}")


def _series_ids(payload: dict) -> set[str]:
    return {item.get("id") for item in payload.get("series") or []}


def _check_payload(payload: dict, endpoint: str, bidding_zone: str | None = None) -> None:
    if payload.get("country") != COUNTRY:
        raise RuntimeError(
            f"{endpoint} did not return Greece: country={payload.get('country')!r}. "
            "Refusing to continue with the wrong market."
        )
    if payload.get("timezone") != TIMEZONE:
        raise RuntimeError(
            f"{endpoint} timezone is {payload.get('timezone')!r}, expected {TIMEZONE}."
        )
    if bidding_zone is not None and payload.get("bidding_zone") != bidding_zone:
        raise RuntimeError(
            f"{endpoint} bidding zone is {payload.get('bidding_zone')!r}, expected {bidding_zone}."
        )
    if payload.get("endpoint") not in (None, endpoint):
        raise RuntimeError(f"Expected endpoint {endpoint}, got {payload.get('endpoint')!r}")
    if not payload.get("data"):
        raise RuntimeError(f"{endpoint} returned no rows")


def _series_frame(payload: dict, columns: dict[str, str]) -> pd.DataFrame:
    missing = [series_id for series_id in columns if series_id not in _series_ids(payload)]
    if missing:
        raise RuntimeError(
            f"Response is missing {missing}. Series present: {sorted(_series_ids(payload))}"
        )
    rows = []
    for record in payload["data"]:
        values = record.get("values") or {}
        row = {"timestamp": record.get("timestamp")}
        for series_id, column in columns.items():
            row[column] = values.get(series_id)
        rows.append(row)
    frame = pd.DataFrame(rows)
    if frame["timestamp"].duplicated().any():
        raise RuntimeError("API response contains duplicate timestamps")
    return frame


def _require_year(frame: pd.DataFrame, name: str) -> None:
    if len(frame) < 1000:
        raise RuntimeError(f"{name} returned only {len(frame)} rows; expected about a year")


def _request_meta(name: str, url: str, payload: dict, n_rows: int) -> dict:
    return {
        "name": name,
        "url": url,
        "endpoint": payload.get("endpoint"),
        "country": payload.get("country"),
        "bidding_zone": payload.get("bidding_zone"),
        "timezone": payload.get("timezone"),
        "resolution": payload.get("resolution"),
        "interval_minutes": payload.get("interval_minutes"),
        "unit": payload.get("unit"),
        "license": payload.get("license"),
        "available_from": payload.get("available_from"),
        "available_until": payload.get("available_until"),
        "generated_at": payload.get("generated_at"),
        "n_rows": n_rows,
        "series": payload.get("series"),
        "attributes": payload.get("attributes") or {},
    }


def _assert_greek(fundamentals: dict) -> None:
    requests = fundamentals.get("requests") or []
    if not requests:
        raise RuntimeError("metadata.json has no fundamental requests recorded")
    for item in requests:
        if item.get("country") != COUNTRY:
            raise RuntimeError(f"Saved file {item.get('name')} is not Greek data")
        if item.get("timezone") != TIMEZONE:
            raise RuntimeError(f"Saved file {item.get('name')} is not in {TIMEZONE}")
        if item.get("name") == "price":
            raise RuntimeError("Energy-Charts prices are no longer part of this project")
