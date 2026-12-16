"""Greek day-ahead prices from the Hellenic Energy Exchange.

HEnEx publishes one workbook per delivery day. The market clearing price (MCP)
is repeated on every asset row of a 15-minute period. ``DELIVERY_MTU`` uses the
central-European clock of the coupled auction, which is one hour behind
``Europe/Athens``. Prices are stored on the Athens timestamp so they line up
with the load, wind and solar files.

The exchange's terms allow a firm to download the files for its own analysis.
They do not allow the files to be republished. ``data/raw/price_15min.csv`` is
therefore produced on first run and is not part of the repository.
"""

from __future__ import annotations

import io
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pandas as pd

from grprices.config import DATA_RAW, END_DAY, START_DAY, TIMEZONE

RESULTS_URL = (
    "https://www.enexgroup.gr/documents/20126/200106/"
    "{day}_EL-DAM_Results_EN_v{version}.xlsx"
)
MARKET_TIMEZONE = "Europe/Berlin"
VERSIONS = ("01", "02", "03", "04", "05")
PRICE_CSV = DATA_RAW / "price_15min.csv"

_ATHENS = ZoneInfo(TIMEZONE)
_BERLIN = ZoneInfo(MARKET_TIMEZONE)
_BROWSER_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def download_prices(refresh: bool = False) -> dict:
    """Save the Athens-timestamped MCP series. Return a description, not the prices."""
    DATA_RAW.mkdir(parents=True, exist_ok=True)
    if PRICE_CSV.exists() and PRICE_CSV.stat().st_size > 0 and not refresh:
        print(f"Using saved HEnEx prices in {PRICE_CSV.name}.")
        return describe_price_file(PRICE_CSV)

    print(
        "Downloading HEnEx day-ahead results "
        f"for delivery days {START_DAY} to {END_DAY}."
    )
    frames: list[pd.DataFrame] = []
    missing: list[str] = []
    used_urls: list[str] = []
    day = _parse_day(START_DAY)
    last = _parse_day(END_DAY)
    # The published clock is CET. The Athens midnight that opens START_DAY sits
    # at 23:00 CET on the previous delivery-file date, so fetch one day early
    # and drop anything outside the Athens window afterwards.
    day -= timedelta(days=1)
    seen = 0
    while day <= last:
        payload, url = _download_day(day)
        seen += 1
        if payload is None:
            missing.append(day.isoformat())
        else:
            frames.append(parse_results_workbook(payload))
            used_urls.append(url)
        if seen % 30 == 0:
            print(f"  {day.isoformat()}  files {len(frames)}  missing {len(missing)}")
        day += timedelta(days=1)
        time.sleep(0.2)

    if not frames:
        raise RuntimeError(
            "HEnEx returned no day-ahead result files for "
            f"{START_DAY} to {END_DAY}. The documented URL is {RESULTS_URL}."
        )
    combined = pd.concat(frames, ignore_index=True)
    combined = _clip_to_window(combined)
    if combined["timestamp"].duplicated().any():
        raise RuntimeError("HEnEx prices contain duplicate Athens timestamps")
    combined.to_csv(PRICE_CSV, index=False)
    print(f"Saved {len(combined)} quarter-hours to {PRICE_CSV.name}.")
    if missing:
        print(
            f"No workbook for {len(missing)} delivery-file date(s), "
            f"first {missing[0]}, last {missing[-1]}."
        )
    description = describe_price_file(PRICE_CSV)
    description["missing_delivery_files"] = missing
    description["n_files"] = len(used_urls)
    description["example_url"] = used_urls[0] if used_urls else None
    return description


def describe_price_file(path) -> dict:
    frame = pd.read_csv(path)
    stamps = pd.to_datetime(frame["timestamp"], utc=True).dt.tz_convert(TIMEZONE)
    return {
        "provider": "Hellenic Energy Exchange (HEnEx)",
        "provider_url": "https://www.enexgroup.gr",
        "market": "Greek Day-Ahead Market (EL-DAM)",
        "series": "Market clearing price (MCP)",
        "bidding_zone": "Mainland Greece",
        "timezone": TIMEZONE,
        "published_clock": MARKET_TIMEZONE,
        "resolution": "15 min",
        "unit": "EUR/MWh",
        "url_template": RESULTS_URL,
        "terms_url": "https://www.enexgroup.gr/terms-of-use",
        "n_rows": int(len(frame)),
        "n_null": int(frame["day_ahead_price_eur_mwh"].isna().sum()),
        "available_from": stamps.min().isoformat(),
        "available_until": stamps.max().isoformat(),
    }


def parse_results_workbook(content: bytes) -> pd.DataFrame:
    """Return ``timestamp``, ``day_ahead_price_eur_mwh`` for one results workbook."""
    sheet = _results_sheet(content)
    renamed = {_normal(column): column for column in sheet.columns}
    missing = [name for name in ("DELIVERY_MTU", "SORT", "MCP") if name not in renamed]
    if missing:
        raise RuntimeError(f"HEnEx workbook is missing columns {missing}")
    records = pd.DataFrame(
        {
            "delivery_mtu": sheet[renamed["DELIVERY_MTU"]],
            "sort": sheet[renamed["SORT"]],
            "mcp": sheet[renamed["MCP"]],
        }
    )
    if "DELIVERY_DURATION" in renamed:
        duration = pd.to_numeric(sheet[renamed["DELIVERY_DURATION"]], errors="coerce")
        if duration.notna().any() and not (duration.dropna() == 15).all():
            raise RuntimeError("HEnEx workbook is not a 15-minute result file")
    if "BIDDING_ZONE_DESCR" in renamed:
        zone = sheet[renamed["BIDDING_ZONE_DESCR"]].astype(str).str.upper()
        if not zone.str.contains("GREECE").all():
            raise RuntimeError("HEnEx workbook is not the Greek bidding zone")
    return clearing_prices(records)


def clearing_prices(records: pd.DataFrame) -> pd.DataFrame:
    """Collapse repeated asset rows to one Athens timestamp per period.

    ``delivery_mtu`` is naive central-European time, in ``sort`` order.
    """
    work = records.dropna(subset=["delivery_mtu", "sort"]).copy()
    if work.empty:
        raise RuntimeError("HEnEx workbook has no delivery periods")
    work["sort"] = pd.to_numeric(work["sort"], errors="raise").astype(int)
    work["mcp"] = pd.to_numeric(work["mcp"], errors="coerce")
    work["delivery_mtu"] = pd.to_datetime(work["delivery_mtu"])

    rows: list[tuple[int, datetime, float]] = []
    for sort, part in work.groupby("sort", sort=True):
        mtus = part["delivery_mtu"].drop_duplicates()
        if len(mtus) != 1:
            raise RuntimeError(f"SORT {sort} has more than one delivery time")
        prices = part["mcp"].dropna()
        if prices.empty:
            price = float("nan")
        elif float(prices.max()) - float(prices.min()) > 1e-4:
            raise RuntimeError(
                f"Market clearing price disagrees across assets for SORT {sort}: "
                f"{float(prices.min())} and {float(prices.max())}"
            )
        else:
            price = float(prices.iloc[0])
        naive = pd.Timestamp(mtus.iloc[0]).to_pydatetime().replace(tzinfo=None)
        rows.append((int(sort), naive, price))

    sorts = [sort for sort, _, _ in rows]
    if sorts != list(range(1, len(sorts) + 1)):
        raise RuntimeError(f"SORT is not 1..{len(sorts)}")
    athens = _to_athens([naive for _, naive, _ in rows])
    return pd.DataFrame(
        {
            "timestamp": [stamp.isoformat() for stamp in athens],
            "day_ahead_price_eur_mwh": [price for _, _, price in rows],
        }
    )


def _to_athens(naive_times: list[datetime]) -> list[datetime]:
    """Map CET/CEST wall times, in auction order, to Europe/Athens."""
    converted: list[datetime] = []
    previous: datetime | None = None
    for naive in naive_times:
        candidates: list[tuple[datetime, datetime]] = []
        seen: set[datetime] = set()
        for fold in (0, 1):
            aware = naive.replace(tzinfo=_BERLIN, fold=fold)
            utc = aware.astimezone(timezone.utc)
            if utc not in seen:
                seen.add(utc)
                candidates.append((aware, utc))
        if previous is None:
            chosen, utc = candidates[0]
        else:
            later = [(aware, utc) for aware, utc in candidates if utc > previous]
            if not later:
                raise RuntimeError(f"Delivery time {naive} does not move forward")
            chosen, utc = min(later, key=lambda item: item[1])
            step = (utc - previous).total_seconds()
            if step != 900:
                raise RuntimeError(f"Delivery time {naive} steps {step:.0f}s, expected 900")
        previous = utc
        converted.append(chosen.astimezone(_ATHENS))
    return converted


def _results_sheet(content: bytes) -> pd.DataFrame:
    if not content.startswith(b"PK"):
        raise RuntimeError("HEnEx response is not an Excel workbook")
    for sheet in pd.ExcelFile(io.BytesIO(content), engine="openpyxl").sheet_names:
        for header in range(4):
            frame = pd.read_excel(io.BytesIO(content), sheet_name=sheet, header=header, engine="openpyxl")
            if "MCP" in {_normal(column) for column in frame.columns}:
                return frame
    raise RuntimeError("HEnEx workbook has no MCP column")


def _download_day(day: date) -> tuple[bytes | None, str]:
    found: bytes | None = None
    found_url = ""
    for version in VERSIONS:
        url = RESULTS_URL.format(day=day.strftime("%Y%m%d"), version=version)
        body = _get(url)
        if body is None:
            if found is not None or version != "01":
                break
            continue
        found = body
        found_url = url
    return found, found_url


def _get(url: str) -> bytes | None:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": _BROWSER_UA,
            "Accept": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,*/*",
            "Referer": "https://www.enexgroup.gr/markets-publications-el-day-ahead-market",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            body = response.read()
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        if error.code == 403:
            raise RuntimeError(
                "HEnEx returned HTTP 403. The daily files are published at "
                f"{url}, but Cloudflare blocks some networks. "
                "Retry `python run.py --refresh` from a network that can open "
                "www.enexgroup.gr, or see DATA.md."
            ) from error
        detail = error.read().decode("utf-8", errors="replace")[:200]
        raise RuntimeError(f"HTTP {error.code} from {url}: {detail}") from error
    except urllib.error.URLError as error:
        raise RuntimeError(f"Could not reach {url}: {error}") from error
    if not body.startswith(b"PK"):
        if b"cloudflare" in body[:1500].lower() or b"Attention Required" in body:
            raise RuntimeError(
                "HEnEx's CDN returned a Cloudflare block instead of the workbook. "
                f"The file URL is {url}. Retry from another network. See DATA.md."
            )
        raise RuntimeError(f"Response from {url} is not an Excel workbook")
    return body


def _clip_to_window(frame: pd.DataFrame) -> pd.DataFrame:
    stamps = pd.to_datetime(frame["timestamp"], utc=True).dt.tz_convert(TIMEZONE)
    start = pd.Timestamp(START_DAY, tz=TIMEZONE)
    end = pd.Timestamp(END_DAY, tz=TIMEZONE) + pd.Timedelta(days=1)
    kept = frame.loc[(stamps >= start) & (stamps < end)].copy()
    return kept.sort_values("timestamp").reset_index(drop=True)


def _normal(column) -> str:
    return str(column).strip().upper().replace(" ", "_")


def _parse_day(value: str) -> date:
    return datetime.strptime(value, "%Y-%m-%d").date()
