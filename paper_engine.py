"""SQLite-backed virtual paper trading; no broker orders are sent."""
import os
import sqlite3
from strategy_engine import evaluate

DB_PATH = os.getenv("PAPER_DB_PATH", "gold_ai_paper.sqlite3")


def _connect():
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS paper_state (
        id INTEGER PRIMARY KEY CHECK(id=1), balance REAL NOT NULL, initial_balance REAL NOT NULL
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS paper_trades (
        id INTEGER PRIMARY KEY AUTOINCREMENT, signal_time INTEGER UNIQUE,
        side TEXT NOT NULL, entry REAL NOT NULL, stop REAL NOT NULL, target REAL NOT NULL,
        risk_cash REAL NOT NULL, status TEXT NOT NULL, pnl REAL DEFAULT 0,
        opened_at INTEGER NOT NULL, closed_at INTEGER
    )""")
    db.execute("INSERT OR IGNORE INTO paper_state(id,balance,initial_balance) VALUES(1,1000,1000)")
    db.commit()
    return db


def reset(balance=1000.0):
    with _connect() as db:
        db.execute("DELETE FROM paper_trades")
        db.execute("UPDATE paper_state SET balance=?, initial_balance=? WHERE id=1",
                   (float(balance), float(balance)))
    return status()


def status():
    with _connect() as db:
        state = db.execute("SELECT * FROM paper_state WHERE id=1").fetchone()
        trades = db.execute("SELECT * FROM paper_trades ORDER BY id DESC").fetchall()
    closed = [t for t in trades if t["status"] in ("TP", "SL")]
    wins = sum(t["status"] == "TP" for t in closed)
    return {
        "balance": state["balance"], "initial": state["initial_balance"],
        "open": sum(t["status"] == "OPEN" for t in trades),
        "closed": len(closed), "wins": wins, "losses": len(closed) - wins,
        "win_rate": wins / len(closed) * 100 if closed else 0.0,
        "last": dict(trades[0]) if trades else None,
    }


def step(m15, m5, m1, risk_pct=0.5):
    if not m1:
        return {"event": "NO_DATA"}
    last = m1[-1]
    with _connect() as db:
        state = db.execute("SELECT * FROM paper_state WHERE id=1").fetchone()
        opened = db.execute("SELECT * FROM paper_trades WHERE status='OPEN' ORDER BY id").fetchall()
        events = []
        for trade in opened:
            # Ignore the candle that opened the position; evaluate only later bars.
            if last["time"] <= trade["opened_at"]:
                continue
            if trade["side"] == "BUY":
                hit_sl, hit_tp = last["low"] <= trade["stop"], last["high"] >= trade["target"]
            else:
                hit_sl, hit_tp = last["high"] >= trade["stop"], last["low"] <= trade["target"]
            if hit_sl or hit_tp:
                result = "SL" if hit_sl else "TP"
                pnl = -trade["risk_cash"] if hit_sl else trade["risk_cash"] * 3
                db.execute("UPDATE paper_trades SET status=?,pnl=?,closed_at=? WHERE id=?",
                           (result, pnl, last["time"], trade["id"]))
                db.execute("UPDATE paper_state SET balance=balance+? WHERE id=1", (pnl,))
                events.append({"event": result, "trade_id": trade["id"], "pnl": pnl})
        open_now = db.execute("SELECT COUNT(*) FROM paper_trades WHERE status='OPEN'").fetchone()[0]
        if not open_now:
            signal = evaluate(m15, m5, m1)
            zone_key = signal.get("zone_time", signal.get("time", last["time"]))
            exists = db.execute("SELECT 1 FROM paper_trades WHERE signal_time=?",
                                (zone_key,)).fetchone()
            if signal.get("side") and not exists:
                risk_cash = state["balance"] * float(risk_pct) / 100
                cur = db.execute("""INSERT OR IGNORE INTO paper_trades
                    (signal_time,side,entry,stop,target,risk_cash,status,opened_at)
                    VALUES(?,?,?,?,?,?,?,?)""",
                    (zone_key, signal["side"], signal["entry"], signal["stop"],
                     signal["target"], risk_cash, "OPEN", last["time"]))
                if cur.rowcount:
                    events.append({"event": "OPEN", "side": signal["side"],
                                   "entry": signal["entry"], "stop": signal["stop"],
                                   "target": signal["target"], "risk_cash": risk_cash,
                                   "score": signal["score"]})
            else:
                events.append({"event": "NO_SETUP", "reason": signal.get("reason", "Setup yo'q")})
        db.commit()
    return {"events": events or [{"event": "WAIT"}], **status()}
