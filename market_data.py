"""XAUS market-data client.

XAUS provides indicative XAU/USD spot and chart candles without an API key.
Do not treat these reference prices as broker execution quotes.
"""
from __future__ import annotations

import json
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE_URL = "https://xaus.com/api/v1"
TIMEOUT_SECONDS = 12
MAX_SPOT_AGE_SECONDS = 180


class MarketDataError(RuntimeError):
    """Raised when XAUS data is missing, invalid, or too old."""


def _get_json(path: str, params: dict | None = None) -> dict:
    query = f"?{urlencode(params)}" if params else ""
    request = Request(
        f"{BASE_URL}/{path}{query}",
        headers={"User-Agent": "GOLD-AI-AGENT/1.0", "Accept": "application/json"},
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
    if not isinstance(price, (int, float)) or not 500 <= float(price) <= 50000:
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
    """Fetch XAUS chart candles. Supported short intervals: 1m, 5m, 15m."""
    settings = {
        "1m": {"range": "1d", "interval": "1m"},
        "5m": {"range": "5d", "interval": "5m"},
        "15m": {"range": "5d", "interval": "15m"},
    }
    if timeframe not in settings:
        raise MarketDataError("Timeframe faqat 1m, 5m yoki 15m bo'lishi mumkin.")
    data = _get_json("chart", {"symbol": "xau", **settings[timeframe]})
    state = data.get("data_state") or {}
    if state.get("status") != "fresh":
        raise MarketDataError(f"XAUS candle ma'lumoti fresh emas (status={state.get('status')}).")
    points = data.get("points")
    if not isinstance(points, list) or not points:
        raise MarketDataError("XAUS candle ma'lumoti bo'sh.")
    candles = []
    for point in points[-max(1, min(int(limit), 500)):]:
        try:
            candle = {
                "time": int(point["t"]),
                "open": float(point["o"]),
                "high": float(point["h"]),
                "low": float(point["l"]),
                "close": float(point["c"]),
                "volume": float(point.get("v") or 0),
            }
        except (KeyError, TypeError, ValueError) as exc:
            raise MarketDataError("XAUS candle ichida OHLC maydonlari noto'g'ri.") from exc
        if not (candle["low"] <= candle["open"] <= candle["high"]
                and candle["low"] <= candle["close"] <= candle["high"]):
            raise MarketDataError("XAUS candle OHLC tekshiruvidan o'tmadi.")
        candles.append(candle)
    return candles
