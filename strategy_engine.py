"""Confluence strategy: structure, liquidity, price action and candle-volume proxies.

This is a research prototype, not a claim of true order-book/order-flow data.
All signals use completed candles only.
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


def _fvg(candles, side):
    if len(candles) < 3:
        return False
    a, c = candles[-3], candles[-1]
    return c["low"] > a["high"] if side == "BUY" else c["high"] < a["low"]


def evaluate(m15, m5, m1):
    """Return a scored setup from the latest completed candles, or no setup."""
    if len(m15) < 55 or len(m5) < 30 or len(m1) < 30:
        return {"side": None, "reason": "Kamida M15=55, M5=30, M1=30 sham kerak."}

    trend = _trend(m15)
    if trend == "NEUTRAL":
        return {"side": None, "reason": "M15 trend tasdiqlanmadi."}

    # Liquidity sweep: recent M5 candle pierces a prior range and closes back inside.
    prior5 = m5[-21:-1]
    sweepbar = m5[-1]
    if len(prior5) < 10:
        return {"side": None, "reason": "M5 liquidity oynasi yetarli emas."}
    range_low = min(c["low"] for c in prior5)
    range_high = max(c["high"] for c in prior5)
    sweep_side = None
    if sweepbar["low"] < range_low and sweepbar["close"] > range_low:
        sweep_side = "BUY"
    elif sweepbar["high"] > range_high and sweepbar["close"] < range_high:
        sweep_side = "SELL"
    if sweep_side != trend:
        return {"side": None, "reason": "M5 liquidity sweep M15 trend bilan mos emas."}

    recent = m1[-20:]
    last = recent[-1]
    atr = _atr(recent, 14)
    if not atr or atr <= 0:
        return {"side": None, "reason": "M1 ATR hisoblash uchun ma'lumot yetarli emas."}
    body = abs(last["close"] - last["open"])
    bullish = last["close"] > last["open"]
    bearish = last["close"] < last["open"]
    displacement = body >= atr * 0.55
    structure = (
        last["close"] > max(c["high"] for c in recent[-7:-1])
        if trend == "BUY"
        else last["close"] < min(c["low"] for c in recent[-7:-1])
    )
    fvg = _fvg(recent, trend)
    vol_window = [c["volume"] for c in recent[-11:-1] if c["volume"] > 0]
    volume_ok = bool(vol_window and last["volume"] >= mean(vol_window) * 1.15)
    candle_ok = bullish if trend == "BUY" else bearish

    checks = {
        "M15 trend": True,
        "M5 liquidity sweep": True,
        "M1 structure break": bool(structure),
        "M1 displacement": bool(displacement),
        "Fair Value Gap": bool(fvg),
        "Volume proxy": bool(volume_ok),
        "Price action candle": bool(candle_ok),
    }
    score = sum(checks.values())
    # Three mandatory confirmations plus one extra confluence.
    if not (structure and displacement and candle_ok) or score < 4:
        return {"side": None, "score": score, "checks": checks,
                "reason": f"Konfluensiya yetarli emas ({score}/7)."}
    entry = float(last["close"])
    swing = min(c["low"] for c in recent[-6:]) if trend == "BUY" else max(c["high"] for c in recent[-6:])
    risk = entry - swing if trend == "BUY" else swing - entry
    if risk <= 0 or risk > atr * 2.5:
        return {"side": None, "score": score, "checks": checks,
                "reason": "Stop masofasi yaroqsiz yoki juda katta."}
    stop = swing
    target = entry + 3 * risk if trend == "BUY" else entry - 3 * risk
    return {
        "side": trend, "entry": entry, "stop": stop, "target": target,
        "risk": risk, "rr": 3.0, "score": score, "checks": checks,
        "reason": "M15 trend + M5 liquidity sweep + M1 structure/displacement konfluensiyasi.",
        "time": last["time"],
    }
