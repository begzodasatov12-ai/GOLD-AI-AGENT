"""Python port of the user's Tashkent 19:30 M30 breakout indicator."""
from datetime import datetime
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Tashkent")


def analyze_m30(candles, tp_pips=100.0, pip_value=0.10, max_check=1, max_hold=40):
    if len(candles) < 10:
        return {"ok": False, "reason": "M30 uchun yopilgan shamlar yetarli emas."}
    zone = None
    trade = None
    stats = {"buy_wins": 0, "buy_losses": 0, "sell_wins": 0, "sell_losses": 0,
             "total_pips": 0.0, "closed": 0}
    signals = []
    tp_distance = float(tp_pips) * float(pip_value)

    def close_trade(outcome, pips):
        stats["closed"] += 1
        stats["total_pips"] += pips
        key = "buy" if trade["side"] == "BUY" else "sell"
        stats[key + ("_wins" if outcome == "WIN" else "_losses")] += 1

    for i, candle in enumerate(candles):
        local = datetime.fromtimestamp(int(candle["time"]), TZ)
        is_zone = local.hour == 19 and local.minute == 30
        if trade is not None and i > trade["bar"]:
            side = trade["side"]
            hit_sl = candle["low"] <= trade["sl"] if side == "BUY" else candle["high"] >= trade["sl"]
            hit_tp = candle["high"] >= trade["tp"] if side == "BUY" else candle["low"] <= trade["tp"]
            timeout = i - trade["bar"] >= max_hold
            if hit_sl or hit_tp or timeout or is_zone:
                if hit_sl:
                    pips, outcome = -abs(trade["entry"] - trade["sl"]) / pip_value, "LOSS"
                elif hit_tp:
                    pips, outcome = float(tp_pips), "WIN"
                else:
                    pips = (float(candle["close"]) - trade["entry"]) / pip_value * (1 if side == "BUY" else -1)
                    outcome = "WIN" if pips > 0 else "LOSS"
                close_trade(outcome, pips)
                trade = None
        if is_zone:
            zone = {"high": float(candle["high"]), "low": float(candle["low"]),
                    "bar": i, "time": int(candle["time"]), "done": False}
            continue
        if zone is None or zone["done"]:
            continue
        age = i - zone["bar"]
        if 1 <= age <= max_check:
            close = float(candle["close"])
            side = "BUY" if close > zone["high"] else ("SELL" if close < zone["low"] else None)
            zone["done"] = True
            if side and trade is None:
                entry = close
                sl = zone["low"] if side == "BUY" else zone["high"]
                tp = entry + tp_distance if side == "BUY" else entry - tp_distance
                trade = {"side": side, "entry": entry, "sl": sl, "tp": tp, "bar": i,
                         "time": int(candle["time"]), "zone_high": zone["high"], "zone_low": zone["low"]}
                signals.append(dict(trade))
        elif age >= max_check:
            zone["done"] = True

    wins = stats["buy_wins"] + stats["sell_wins"]
    losses = stats["buy_losses"] + stats["sell_losses"]
    total = wins + losses
    stats.update({"wins": wins, "losses": losses,
                  "win_rate": wins * 100.0 / total if total else None,
                  "open_trade": trade, "latest_signal": signals[-1] if signals else None,
                  "signal_age_bars": len(candles) - 1 - signals[-1]["bar"] if signals else None,
                  "tp_pips": float(tp_pips), "pip_value": float(pip_value),
                  "tp_distance": tp_distance, "ok": True})
    return stats
