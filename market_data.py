"""XAUS market-data client with Twelve Data 1m fallback and completed-candle validation.

XAUS prices are indicative reference data, not broker execution quotes.
Twelve Data access depends on the user's plan and XAU instrument entitlement.
"""
from __future__ import annotations

import json
import math
import os
import time
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE_URL = "https://xaus.com/api/v1"
TWELVE_DATA_URL = "https://api.twelvedata.com/time_series"
TIMEOUT_SECONDS = 12
MAX_SPOT_AGE_SECONDS = 180
TIMEFRAMES = {
    "1m": {"range": "1d", "interval": "1m", "seconds": 60},
    "5m": {"range": "5d", "interval": "5m", "seconds": 300},
    "15m": {"range": "5d", "interval": "15m", "seconds": 900},
    "30m": {"range": "5d", "interval": "30m", "seconds": 1800},
    "1h": {"range": "5d", "interval": "1h", "seconds": 3600},
    "4h": {"range": "5d", "interval": "4h", "seconds": 14400},
}


class MarketDataError(RuntimeError):
    """Raised when market data is missing, invalid, or too old."""


def _request_json(url: str, params: dict | None = None, headers: dict | None = None) -> dict:
    query = f"?{urlencode(params)}" if params else ""
    request = Request(
        f"{url}{query}",
        headers={"User-Agent": "GOLD-AI-AGENT/1.2", "Accept": "application/json", **(headers or {})},
    )
    try:
        with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            payload = response.read()
        data = json.loads(payload.decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise MarketDataError(f"API so'rovi muvaffaqiyatsiz: {exc}") from exc
    if not isinstance(data, dict):
        raise MarketDataError("API kutilmagan JSON format qaytardi.")
    if data.get("status") == "error" or data.get("code") or data.get("error"):
        # Do not include request URL: it may contain the private API key.
        message = str(data.get("message") or data.get("error") or "noma'lum API xatosi")
        raise MarketDataError(f"API xatosi: {message}")
    return data


def _get_xaus_json(path: str, params: dict | None = None) -> dict:
    return _request_json(f"{BASE_URL}/{path}", params)


def _get_twelve_data_spot() -> dict:
    """Fallback latest XAU/USD price; availability depends on Twelve Data plan."""
    api_key = os.getenv("TWELVE_DATA_API_KEY", "").strip()
    if not api_key:
        raise MarketDataError("TWELVE_DATA_API_KEY sozlanmagan.")
    data = _request_json(
        "https://api.twelvedata.com/price",
        {"symbol": "XAU/USD", "apikey": api_key},
    )
    try:
        price = float(data.get("price"))
    except (TypeError, ValueError):
        raise MarketDataError(
            str(data.get("message") or "Twelve Data XAU/USD spot narxini qaytarmadi.")
        )
    if not math.isfinite(price) or not 500 <= price <= 50000:
        raise MarketDataError("Twelve Data spot narxi noto'g'ri yoki diapazondan tashqarida.")
    retrieved_at = datetime.now(timezone.utc).isoformat()
    return {
        "symbol": "XAUUSD",
        "price": price,
        "currency": "USD",
        "unit": "troy ounce",
        "source": "Twelve Data (fallback)",
        "price_as_of": retrieved_at,
        "updated_at": retrieved_at,
        "age_seconds": 0,
        "status": "fallback",
    }


def get_spot() -> dict:
    """Return a validated XAU/USD spot quote, falling back if XAUS is unavailable."""
    try:
        data = _get_xaus_json("spot", {"compact": "1"})
    except MarketDataError as primary_error:
        try:
            return _get_twelve_data_spot()
        except MarketDataError as fallback_error:
            raise MarketDataError(
                f"XAUS ishlamadi ({primary_error}); Twelve Data zaxira manbasi ham ishlamadi ({fallback_error})."
            ) from fallback_error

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


def _validate_candles(candles: list[dict], timeframe: str, limit: int, source: str) -> list[dict]:
    seconds = TIMEFRAMES[timeframe]["seconds"]
    now = int(time.time())
    completed = []
    previous_time = None
    for candle in candles:
        timestamp = int(candle["time"])
        values = (candle["open"], candle["high"], candle["low"], candle["close"], candle["volume"])
        if not all(math.isfinite(float(value)) for value in values):
            raise MarketDataError(f"{source} {timeframe} candle ichida noto'g'ri qiymat bor.")
        if candle["volume"] < 0 or not (
            candle["low"] <= candle["open"] <= candle["high"]
            and candle["low"] <= candle["close"] <= candle["high"]
        ):
            raise MarketDataError(f"{source} {timeframe} candle OHLC tekshiruvidan o'tmadi.")
        if previous_time is not None and timestamp <= previous_time:
            raise MarketDataError(f"{source} {timeframe} candle vaqtlari tartiblanmagan yoki takrorlangan.")
        previous_time = timestamp
        if timestamp % seconds != 0 or timestamp + seconds > now:
            continue
        completed.append(candle)

    if not completed:
        raise MarketDataError(f"{source} {timeframe}: yopilgan shamlar topilmadi.")
    latest = completed[-1]
    age_seconds = max(0, now - (latest["time"] + seconds))
    max_age = seconds * 3 + 60
    if age_seconds > max_age:
        raise MarketDataError(
            f"{source} {timeframe} candle eskirgan: oxirgi yopilgan sham "
            f"{age_seconds // 60} daqiqa oldin tugagan."
        )
    safe_limit = max(1, min(int(limit), 500))
    return completed[-safe_limit:]


def _get_twelve_data_candles(timeframe: str, limit: int = 200) -> list[dict]:
    """Fallback OHLC candles from Twelve Data; symbol access depends on plan."""
    api_key = os.getenv("TWELVE_DATA_API_KEY", "").strip()
    if not api_key:
        raise MarketDataError("TWELVE_DATA_API_KEY FadeHost Environment Variables ichida topilmadi.")
    interval_map = {
        "1m": "1min",
        "5m": "5min",
        "15m": "15min",
        "30m": "30min",
        "1h": "1h",
        "4h": "4h",
    }
    data = _request_json(
        TWELVE_DATA_URL,
        {
            "symbol": "XAU/USD",
            "interval": interval_map[timeframe],
            "outputsize": max(50, min(int(limit), 500)),
            "timezone": "UTC",
            "apikey": api_key,
        },
    )
    values = data.get("values")
    if not isinstance(values, list) or not values:
        raise MarketDataError(
            str(data.get("message") or
                f"Twelve Data {timeframe} XAU/USD shamlarini qaytarmadi. Tarifda XAU/USD instrumenti mavjudligini tekshiring.")
        )
    candles = []
    for item in reversed(values):
        try:
            dt = datetime.strptime(item["datetime"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
            candles.append({
                "time": int(dt.timestamp()),
                "open": float(item["open"]),
                "high": float(item["high"]),
                "low": float(item["low"]),
                "close": float(item["close"]),
                "volume": float(item.get("volume") or 0),
            })
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise MarketDataError("Twelve Data candle formati kutilganidek emas.") from exc
    return _validate_candles(candles, timeframe, limit, "Twelve Data")

def get_candles(timeframe: str = "5m", limit: int = 200) -> list[dict]:
    """Use XAUS first and automatically fall back to Twelve Data for candles."""
    if timeframe not in TIMEFRAMES:
        raise MarketDataError("Timeframe 1m, 5m, 15m, 30m, 1h yoki 4h bo'lishi mumkin.")

    if timeframe == "1m" and os.getenv("TWELVE_DATA_API_KEY", "").strip():
        return _get_twelve_data_candles(timeframe, limit)

    settings = TIMEFRAMES[timeframe]
    try:
        data = _get_xaus_json(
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

        candles = []
        previous_time = None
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
            if previous_time is not None and timestamp <= previous_time:
                raise MarketDataError(f"XAUS {timeframe} candle vaqtlari tartiblanmagan yoki takrorlangan.")
            previous_time = timestamp
            candles.append(candle)

        return _validate_candles(candles, timeframe, limit, "XAUS")
    except MarketDataError as primary_error:
        try:
            return _get_twelve_data_candles(timeframe, limit)
        except MarketDataError as fallback_error:
            raise MarketDataError(
                f"XAUS {timeframe} ishlamadi ({primary_error}); "
                f"Twelve Data zaxira manbasi ham ishlamadi ({fallback_error})."
            ) from fallback_error
