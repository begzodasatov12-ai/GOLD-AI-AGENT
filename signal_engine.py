"""Conservative market-data gate.

This module intentionally does not issue BUY/SELL signals. A strategy must be
specified, backtested, and paper-tested before actionable alerts are enabled.
"""


def analyze(m15_candles, m5_candles, m1_candles):
    """Return data readiness only; never invent an entry or trade direction."""
    feeds = {
        "M15": m15_candles,
        "M5": m5_candles,
        "M1": m1_candles,
    }
    minimums = {"M15": 55, "M5": 55, "M1": 30}
    missing = [
        f"{name}: {len(candles)} ta sham (kamida {minimums[name]} ta kerak)"
        for name, candles in feeds.items()
        if len(candles) < minimums[name]
    ]
    if missing:
        return {
            "status": "NO_TRADE",
            "reason": "Tahlil uchun shamlar yetarli emas: " + "; ".join(missing),
            "signals_enabled": False,
        }

    latest = {
        name: {
            "close": candles[-1]["close"],
            "time": candles[-1]["time"],
            "count": len(candles),
        }
        for name, candles in feeds.items()
    }
    return {
        "status": "DATA_READY",
        "reason": "Uch timeframe ma'lumoti mavjud. Strategiya hali backtest va paper-testdan o'tmagan.",
        "signals_enabled": False,
        "latest": latest,
    }
