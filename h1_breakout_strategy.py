"""H1 05:00 Tashkent body-breakout strategy.

Completed OHLC candles only. One signal per Tashkent day. Research alerts only.
"""
from datetime import datetime
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Tashkent")
PIP_SIZE = 0.10
TP_PIPS = 50.0
SL_PIPS = 50.0
MIN_BODY_PIPS = 10.0
MIN_BODY_PCT = 50.0

def _local(ts):
    return datetime.fromtimestamp(int(ts), TZ)

def analyze_h1(candles, one_per_day=True, day_close=False):
    if len(candles) < 8:
        return {"ok": False, "reason": "H1 uchun yetarli yopilgan sham yo'q."}
    ref_by_day = {}
    signals = []
    done_days = set()
    trade = None
    wins = losses = timeouts = 0
    latest_signal = None
    for i, c in enumerate(candles):
        dt = _local(c["time"])
        day = dt.date().isoformat()
        if dt.hour == 5 and dt.minute == 0:
            ref_by_day[day] = {
                "top": max(float(c["open"]), float(c["close"])),
                "bot": min(float(c["open"]), float(c["close"])),
                "body": abs(float(c["close"])-float(c["open"])),
            }
            if day in done_days:
                done_days.remove(day)
            continue
        if trade is not None and trade["day"] != day and day_close:
            timeouts += 1
            trade = None
        # Resolve the open trade before evaluating a new signal. SL has priority if both hit.
        if trade is not None and int(c["time"]) > trade["time"]:
            hit_sl = float(c["low"]) <= trade["sl"] if trade["side"] == "BUY" else float(c["high"]) >= trade["sl"]
            hit_tp = float(c["high"]) >= trade["tp"] if trade["side"] == "BUY" else float(c["low"]) <= trade["tp"]
            if hit_sl:
                losses += 1
                trade = None
            elif hit_tp:
                wins += 1
                trade = None
        ref = ref_by_day.get(day)
        if ref is None or (one_per_day and day in done_days):
            continue
        body = abs(float(c["close"])-float(c["open"]))
        rng = float(c["high"])-float(c["low"])
        if body < MIN_BODY_PIPS*PIP_SIZE or rng <= 0 or body/rng*100 < MIN_BODY_PCT:
            continue
        side = "BUY" if float(c["close"]) > ref["top"] else ("SELL" if float(c["close"]) < ref["bot"] else None)
        if not side:
            continue
        if one_per_day:
            done_days.add(day)
        if trade is not None:
            continue
        entry = float(c["close"])
        tp = entry + TP_PIPS*PIP_SIZE if side == "BUY" else entry - TP_PIPS*PIP_SIZE
        sl = ref["bot"] if side == "BUY" else ref["top"]
        trade = {"side":side,"entry":entry,"tp":tp,"sl":sl,"time":int(c["time"]),"day":day}
        signal = {**trade, "ref_high":ref["top"], "ref_low":ref["bot"]}
        signals.append(signal)
        latest_signal = signal
    total = wins+losses
    return {
        "ok": True, "latest_signal": latest_signal, "open_trade": trade,
        "wins":wins, "losses":losses, "timeouts":timeouts,
        "win_rate":(wins/total*100 if total else None),
        "total_signals":len(signals)+timeouts,
        "pip_size":PIP_SIZE,"tp_pips":TP_PIPS,
        "note":"SL sham tanasi chegarasida; agar bir shamda TP va SL ikkalasi tegsa, konservativ hisobda SL birinchi."
    }
