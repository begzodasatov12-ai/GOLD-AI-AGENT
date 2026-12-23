"""Historical simulation over the currently downloaded completed candles."""
from strategy_engine import evaluate


def run_backtest(m15, m5, m1, starting_balance=1000.0, risk_pct=0.5):
    balance = float(starting_balance)
    risk_fraction = float(risk_pct) / 100.0
    trades = []
    last_zone_time = None
    i = 80
    while i < len(m1) - 1:
        now = m1[i]["time"]
        h15 = [c for c in m15 if c["time"] + 900 <= now]
        h5 = [c for c in m5 if c["time"] + 300 <= now]
        if len(h15) < 55 or len(h5) < 30:
            i += 1
            continue
        signal = evaluate(h15, h5, m1[:i + 1])
        if not signal.get("side") or signal.get("time") != now:
            i += 1
            continue
        zone_time = signal.get("zone_time", signal["time"])
        if zone_time == last_zone_time:
            i += 1
            continue
        last_zone_time = zone_time
        risk_cash = balance * risk_fraction
        outcome, exit_price, exit_time = "OPEN", None, None
        j = i + 1
        while j < len(m1):
            bar = m1[j]
            if signal["side"] == "BUY":
                hit_sl = bar["low"] <= signal["stop"]
                hit_tp = bar["high"] >= signal["target"]
            else:
                hit_sl = bar["high"] >= signal["stop"]
                hit_tp = bar["low"] <= signal["target"]
            # If both levels are touched in one OHLC candle, assume the adverse
            # stop was hit first. This avoids optimistic intrabar assumptions.
            if hit_sl:
                outcome, exit_price, exit_time = "SL", signal["stop"], bar["time"]
                balance -= risk_cash
                break
            if hit_tp:
                outcome, exit_price, exit_time = "TP", signal["target"], bar["time"]
                balance += risk_cash * 3
                break
            j += 1
        if outcome == "OPEN":
            i += 1
            continue
        trades.append({
            "side": signal["side"], "entry": signal["entry"], "stop": signal["stop"],
            "target": signal["target"], "outcome": outcome, "exit": exit_price,
            "time": signal["time"], "exit_time": exit_time, "score": signal["score"],
            "pnl": risk_cash * 3 if outcome == "TP" else -risk_cash,
            "balance": balance,
        })
        i = j + 1
    wins = sum(t["outcome"] == "TP" for t in trades)
    losses = sum(t["outcome"] == "SL" for t in trades)
    closed = wins + losses
    return {
        "starting_balance": starting_balance, "ending_balance": balance,
        "net_pnl": balance - starting_balance, "trades": trades,
        "wins": wins, "losses": losses, "closed": closed,
        "win_rate": (wins / closed * 100) if closed else 0.0,
        "risk_pct": risk_pct,
        "note": "Faqat mavjud candle tarixida; spread, komissiya va slippage kiritilmagan. Bir shamda SL/TP ikkalasi tegsa SL deb olinadi.",
    }
