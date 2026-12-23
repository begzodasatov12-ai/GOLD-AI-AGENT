"""Order Block + Engulfing research strategy.

Signals are evaluated only on completed candles. This is a prototype using OHLCV,
not true order-book/order-flow data.
"""
from __future__ import annotations

from statistics import mean


def _ema(values, period):
    if len(values) < period:
        return None
    alpha = 2 / (period + 1)
    result = float(values[0])
    for value in values[1:]:
        result = alpha * float(value) + (1 - alpha) * result
    return result


def _atr(candles, period=14):
    if len(candles) < period + 1:
        return None
    trs = []
    for i in range(1, len(candles)):
        c, p = candles[i], candles[i - 1]
        trs.append(max(c["high"] - c["low"], abs(c["high"] - p["close"]), abs(c["low"] - p["close"])))
    return mean(trs[-period:])


def _trend(candles):
    closes = [c["close"] for c in candles]
    fast, slow = _ema(closes[-80:], 20), _ema(closes[-120:], 50)
    if fast is None or slow is None:
        return "NEUTRAL"
    if fast > slow and closes[-1] > fast:
        return "BUY"
    if fast < slow and closes[-1] < fast:
        return "SELL"
    return "NEUTRAL"


def _find_order_block(candles, side, atr):
    """Find the newest opposite candle followed by displacement and structure break."""
    n = len(candles)
    # Keep the search local; an old zone is not considered fresh.
    start = max(5, n - 36)
    for i in range(n - 3, start - 1, -1):
        ob = candles[i]
        follow = candles[i + 1:min(i + 5, n)]
        if not follow:
            continue
        if side == "BUY":
            if ob["close"] >= ob["open"]:
                continue
            displaced = any(
                c["close"] > ob["high"] and
                abs(c["close"] - c["open"]) >= atr * 0.55 and
                c["close"] > max(x["high"] for x in candles[max(0, i - 5):i])
                for c in follow
            )
        else:
            if ob["close"] <= ob["open"]:
                continue
            displaced = any(
                c["close"] < ob["low"] and
                abs(c["close"] - c["open"]) >= atr * 0.55 and
                c["close"] < min(x["low"] for x in candles[max(0, i - 5):i])
                for c in follow
            )
        if displaced:
            return {"low": float(ob["low"]), "high": float(ob["high"]),
                    "time": int(ob["time"]), "index": i}
    return None


def evaluate(m15, m5, m1):
    """Return a confirmed OB retest + engulfing setup, or a diagnostic reason."""
    if len(m15) < 55 or len(m5) < 10 or len(m1) < 35:
        return {"side": None, "reason": "Kamida M15=55, M5=10, M1=35 sham kerak."}

    trend = _trend(m15)
    if trend == "NEUTRAL":
        return {"side": None, "reason": "M15 trend tasdiqlanmadi."}

    recent = m1[-36:]
    atr = _atr(recent, 14)
    if not atr or atr <= 0:
        return {"side": None, "reason": "M1 ATR hisoblash uchun ma'lumot yetarli emas."}

    ob = _find_order_block(recent, trend, atr)
    if not ob:
        return {"side": None, "reason": "M1 da displacement bilan tasdiqlangan Order Block topilmadi."}

    # The zone must have formed before the current engulfing candle.
    last, prev = recent[-1], recent[-2]
    if ob["index"] >= len(recent) - 2:
        return {"side": None, "reason": "Order Block hali retest uchun yetarlicha eski emas."}

    overlaps_zone = last["low"] <= ob["high"] and last["high"] >= ob["low"]
    if trend == "BUY":
        engulfing = (
            last["close"] > last["open"] and prev["close"] < prev["open"] and
            last["open"] <= prev["close"] and last["close"] >= prev["open"]
        )
        # Price must revisit the bullish OB and close back above its upper edge.
        confirmed = overlaps_zone and engulfing and last["close"] > ob["high"]
        stop = ob["low"] - atr * 0.10
        risk = last["close"] - stop
        target = last["close"] + 3 * risk
    else:
        engulfing = (
            last["close"] < last["open"] and prev["close"] > prev["open"] and
            last["open"] >= prev["close"] and last["close"] <= prev["open"]
        )
        # Price must revisit the bearish OB and close back below its lower edge.
        confirmed = overlaps_zone and engulfing and last["close"] < ob["low"]
        stop = ob["high"] + atr * 0.10
        risk = stop - last["close"]
        target = last["close"] - 3 * risk

    checks = {
        "M15 trend": True,
        "Order Block displacement": True,
        "OB retest": bool(overlaps_zone),
        "Engulfing": bool(engulfing),
        "Close confirms direction": bool(
            last["close"] > ob["high"] if trend == "BUY" else last["close"] < ob["low"]
        ),
    }
    if not confirmed:
        failed = ", ".join(name for name, ok in checks.items() if not ok)
        return {"side": None, "checks": checks,
                "reason": "OB + engulfing tasdiqlanmadi: " + (failed or "qo'shimcha tasdiq yo'q")}

    if risk <= 0 or risk > atr * 4:
        return {"side": None, "checks": checks,
                "reason": "Order Block asosidagi SL masofasi yaroqsiz yoki juda katta."}

    return {
        "side": trend, "entry": float(last["close"]), "stop": float(stop),
        "target": float(target), "risk": float(risk), "rr": 3.0,
        "score": sum(checks.values()), "checks": checks,
        "zone_time": ob["time"], "zone_low": ob["low"], "zone_high": ob["high"],
        "time": int(last["time"]),
        "reason": "M15 trend + M1 Order Block retest + yopilgan engulfing candle.",
    }
