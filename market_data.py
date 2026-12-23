"""XAUS market-data client with completed-candle validation.

XAUS prices are indicative reference data, not broker execution quotes.
Volume is provider-reported and is not assumed to be centralized order flow.
"""
from __future__ import annotations

import json
import math
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE_URL = "https://xaus.com/api/v1"
TIMEOUT_SECONDS = 12
MAX_SPOT_AGE_SECONDS = 180
TIMEFRAMES = {
    "1m": {"range": "1d", "interval": "1m", "seconds": 60},
    "5m": {"range": "5d", "interval": "5m", "seconds": 300},
    "15m": {"range": "5d", "interval": "15m", "seconds": 900},
}


class MarketDataError(RuntimeError):
    """Raised when XAUS data is missing, invalid, or too old."""


def _get_json(path: str, params: dict | None = None) -> dict:
    query = f"?{urlencode(params)}" if params else ""
    request = Request(
        f"{BASE_URL}/{path}{query}",
        headers={"User-Agent": "GOLD-AI-AGENT/1.1", "Accept": "application/json"},
    )
    try:
        with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            payload = response.read()
        data = json.loads(payload.decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise MarketDataError(f"XAUS API so'rovi muvaffaqiyatsiz: {exc}") from exc
    if not isinstance(data, dict):
        raise MarketDataError("XAUS API kutilmagan JSON format qaytardi.")
    if data.get("error"):
        raise MarketDataError(str(data["error"]))
    return data


def get_spot() -> dict:
    """Return a validated, recent indicative XAU/USD spot quote."""
    data = _get_json("spot", {"compact": "1"})
    price = data.get("spot_usd_oz")
    state = data.get("data_state") or {}
    age = state.get("age_seconds")
    status = state.get("status")
    if not isinstance(price, (int, float)) or not math.isfinite(float(price)) or not 500 <= float(price) <= 50000:
        raise MarketDataError("XAUS spot narxi mavjud emas yoki diapazondan tashqarida.")
    if status != "fresh" or data.get("stale") is True:
        raise MarketDataError(f"XAUS narxi fresh emas (status={status}).")
    if isinstance(age, (int, float)) and age > MAX_SPOT_AGE_SECONDS:
        raise MarketDataError(f"XAUS narxi eskirgan: {int(age)} soniya.")
    return {
        "symbol": "XAUUSD",
        "price": float(price),
        "currency": "USD",
        "unit": "troy ounce",
        "source": data.get("price_source") or data.get("source") or "xaus.com",
        "price_as_of": data.get("price_as_of"),
        "updated_at": data.get("updated_at"),
        "age_seconds": age,
        "status": status,
    }


def get_candles(timeframe: str = "5m", limit: int = 200) -> list[dict]:
    """Return only aligned, completed candles and reject stale candle feeds."""
    if timeframe not in TIMEFRAMES:
        raise MarketDataError("Timeframe faqat 1m, 5m yoki 15m bo'lishi mumkin.")

    settings = TIMEFRAMES[timeframe]
    interval_seconds = settings["seconds"]
    data = _get_json(
        "chart",
        {"symbol": "xau", "range": settings["range"], "interval": settings["interval"]},
    )
    state = data.get("data_state") or {}
    if state.get("status") != "fresh":
        raise MarketDataError(
            f"XAUS {timeframe} candle ma'lumoti fresh emas "
            f"(status={state.get('status')})."
        )

    points = data.get("points")
    if not isinstance(points, list) or not points:
        raise MarketDataError(f"XAUS {timeframe} candle ma'lumoti bo'sh.")

    now = int(time.time())
    completed = []
    previous_time = None

    # Validate the complete sequence before taking the requested tail.
    for point in points:
        try:
            timestamp = int(point["t"])
            candle = {
                "time": timestamp,
                "open": float(point["o"]),
                "high": float(point["h"]),
                "low": float(point["l"]),
                "close": float(point["c"]),
                "volume": float(point.get("v") or 0),
            }
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise MarketDataError(f"XAUS {timeframe} candle OHLC maydonlari noto'g'ri.") from exc

        values = (candle["open"], candle["high"], candle["low"], candle["close"], candle["volume"])
        if not all(math.isfinite(value) for value in values):
            raise MarketDataError(f"XAUS {timeframe} candle ichida cheksiz yoki noto'g'ri qiymat bor.")
        if candle["volume"] < 0 or not (
            candle["low"] <= candle["open"] <= candle["high"]
            and candle["low"] <= candle["close"] <= candle["high"]
        ):
            raise MarketDataError(f"XAUS {timeframe} candle OHLC tekshiruvidan o'tmadi.")
        if previous_time is not None and timestamp <= previous_time:
            raise MarketDataError(f"XAUS {timeframe} candle vaqtlari tartiblanmagan yoki takrorlangan.")
        previous_time = timestamp

        # XAUS may return a live/partial quote with an irregular timestamp.
        # Only interval-aligned bars whose full interval has elapsed are accepted.
        if timestamp % interval_seconds != 0:
            continue
        if timestamp + interval_seconds > now:
            continue
        completed.append(candle)

    if not completed:
        raise MarketDataError(f"XAUS {timeframe}: yopilgan shamlar topilmadi.")

    latest = completed[-1]
    age_seconds = max(0, now - (latest["time"] + interval_seconds))
    max_age = interval_seconds * 3 + 60
    if age_seconds > max_age:
        raise MarketDataError(
            f"XAUS {timeframe} candle eskirgan: oxirgi yopilgan sham "
            f"{age_seconds // 60} daqiqa oldin tugagan."
        )

    safe_limit = max(1, min(int(limit), 500))
    return completed[-safe_limit:]
