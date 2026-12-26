import asyncio
import hashlib
import hmac
import json
from urllib.parse import parse_qsl
import logging
import os
import sqlite3
import secrets
from datetime import datetime, timezone

from dotenv import load_dotenv
from telegram import Update, ReplyKeyboardMarkup, KeyboardButton, WebAppInfo, MenuButtonWebApp
from aiohttp import web
from telegram.ext import Application, CommandHandler, MessageHandler, ContextTypes, filters

from market_data import MarketDataError, get_candles, get_spot
from signal_engine import analyze
from strategy_engine import evaluate
from ai_brain import review_setup, test_connection, chat_with_gemini, analyze_live_market, compile_user_strategy, GeminiError
from backtest_engine import run_backtest
from paper_engine import reset as paper_reset, status as paper_status, step as paper_step
from m30_zone_strategy import analyze_m30
from masterkey_strategy import analyze_master
from h1_breakout_strategy import analyze_h1

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
logger = logging.getLogger("gold-ai-agent")

WEBAPP_URL = os.getenv("WEBAPP_URL", "").strip()

MAIN_KEYBOARD = ReplyKeyboardMarkup(
    [
        [KeyboardButton("📊 Holat"), KeyboardButton("💰 Narx")],
        [KeyboardButton("🧪 Backtest")],
        [KeyboardButton("▶️ Paper step"), KeyboardButton("📈 Paper hisob")],
        [KeyboardButton("🧠 AI tekshiruv"), KeyboardButton("💬 Trade AI bilan suhbat")],
        [KeyboardButton("📡 Bozor tahlili")],
        [KeyboardButton("📚 Strategiyalar")],
    ],
    resize_keyboard=True,
    is_persistent=True,
)




def _utc(timestamp: int) -> str:
    return datetime.fromtimestamp(timestamp, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _users_db() -> str:
    return os.getenv("USERS_DB_PATH", "gold_users.sqlite3")


def _init_users_db() -> None:
    with sqlite3.connect(_users_db()) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS webapp_demo_accounts (
                user_id INTEGER PRIMARY KEY,
                state_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS webapp_strategies (
                strategy_id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                spec_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS bot_users (
                user_id INTEGER PRIMARY KEY,
                chat_id INTEGER NOT NULL,
                username TEXT,
                first_name TEXT,
                last_name TEXT,
                first_seen TEXT NOT NULL,
                last_seen TEXT NOT NULL
            )
        """)
        db.commit()


def _record_user(update: Update) -> None:
    user = update.effective_user
    chat = update.effective_chat
    if not user or not chat:
        return
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with sqlite3.connect(_users_db()) as db:
        db.execute("""
            INSERT INTO bot_users
                (user_id, chat_id, username, first_name, last_name, first_seen, last_seen)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                chat_id=excluded.chat_id,
                username=excluded.username,
                first_name=excluded.first_name,
                last_name=excluded.last_name,
                last_seen=excluded.last_seen
        """, (user.id, chat.id, user.username, user.first_name, user.last_name, now, now))
        db.commit()


def _is_admin(update: Update) -> bool:
    configured = os.getenv("ADMIN_TELEGRAM_ID", "").strip()
    return bool(configured.isdigit() and update.effective_user
                and update.effective_user.id == int(configured))


async def my_id(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    await update.effective_message.reply_text(
        f"Telegram ID: {user.id if user else 'aniqlanmadi'}"
    )


async def users_list(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_admin(update):
        await update.effective_message.reply_text("⛔ Bu buyruq faqat bot administratoriga ruxsat etilgan.")
        return
    try:
        with sqlite3.connect(_users_db()) as db:
            rows = db.execute("""
                SELECT user_id, username, first_name, last_name, first_seen, last_seen
                FROM bot_users ORDER BY last_seen DESC
            """).fetchall()
    except sqlite3.Error as exc:
        logger.exception("Could not read registered bot users")
        await update.effective_message.reply_text(f"Foydalanuvchilar ro'yxatini o'qib bo'lmadi: {exc}")
        return

    if not rows:
        await update.effective_message.reply_text("Hozircha /start bosgan foydalanuvchilar ro'yxati bo'sh.")
        return

    await update.effective_message.reply_text(
        f"👥 GOLD AI — FOYDALANUVCHILAR\nJami: {len(rows)} ta\n"
        "Ro'yxat faqat bot bilan /start orqali tanishgan foydalanuvchilarni qamrab oladi."
    )
    for offset in range(0, len(rows), 25):
        lines = []
        for user_id, username, first_name, last_name, first_seen, last_seen in rows[offset:offset + 25]:
            display = " ".join(x for x in (first_name, last_name) if x) or "Ism ko'rsatilmagan"
            handle = f"@{username}" if username else "username yo'q"
            lines.append(
                f"{offset + len(lines) + 1}. {display} | {handle}\n"
                f"ID: {user_id}\nBirinchi kirish: {first_seen}\nOxirgi faollik: {last_seen}"
            )
        await update.effective_message.reply_text("\n\n".join(lines))


async def _load_feeds():
    tfs = ("1m", "5m", "15m")
    results = await asyncio.gather(
        *(asyncio.to_thread(get_candles, tf, 200) for tf in tfs),
        return_exceptions=True,
    )
    feeds, errors = {}, []
    for tf, result in zip(tfs, results):
        if isinstance(result, Exception):
            errors.append(f"{tf.upper()}: {result}")
        else:
            feeds[tf] = result
    if errors:
        raise MarketDataError("; ".join(errors))
    return feeds


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    # Register this Telegram chat for alerts and persist the user in the local SQLite registry.
    context.application.bot_data.setdefault('signal_chat_ids', set()).add(update.effective_chat.id)
    await asyncio.to_thread(_record_user, update)
    await update.effective_message.reply_text(
        "Assalomu alaykum! 👋\n"
        "GOLD AI AGENT ishga tayyor. Bugun kuningiz qanday o'tyapti?\n\n"
        "Bugun XAUUSD bozorini birga kuzatamiz. Nima qilamiz?\n"
        "📡 Bozor tahlili — Trade AI bilan mustaqil tahlil\n"
        "💰 Narx — hozirgi indikativ Gold narxi\n"
        "🕯 Shamlar — M1/M5/M15 ma'lumot holati\n"
        "🧪 Backtest — strategiyani tarixda sinash\n"
        "💬 Trade AI bilan suhbat — savollaringizga javob\n\n"
        "Eslatma: signallar tahliliy, real broker orderlari o'chiq.",
        reply_markup=MAIN_KEYBOARD
    )


async def strategies_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    keyboard = ReplyKeyboardMarkup(
        [[KeyboardButton("🕒 M30")], [KeyboardButton("🕐 H1")], [KeyboardButton("🧠 Masterkey")], [KeyboardButton("⬅️ Asosiy menyu")]],
        resize_keyboard=True, is_persistent=True,
    )
    await update.effective_message.reply_text(
        "📚 STRATEGIYALAR BO'LIMI\n\n"
        "🕒 M30 — Toshkent vaqti bilan 19:30 da ochiladigan M30 sham zonasi. "
        "Keyingi sham zona high/low chegarasidan tana (close) bilan chiqsa BUY/SELL signal.\n"
        "M30 — 19:30 breakout strategiyasi.\n"
        "H1 — Toshkent vaqti bilan 05:00 sham tanasi breakout strategiyasi.\n"
        "Masterkey — 4H/1H liquidity, OB, FU, imbalance va risk tahlili.\n"
        "Kerakli tugmani bosib alohida tahlilni oching.",
        reply_markup=keyboard,
    )


async def m30_strategy_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = await update.effective_message.reply_text("🕒 M30 shamlar olinmoqda, zona strategiyasi hisoblanmoqda...")
    try:
        candles = await asyncio.to_thread(get_candles, "30m", 240)
        result = await asyncio.to_thread(analyze_m30, candles)
    except Exception as exc:
        await msg.edit_text(f"M30 tahlil bajarilmadi: {exc}")
        return
    if not result.get("ok"):
        await msg.edit_text("🕒 M30 STRATEGIYA\n" + result.get("reason", "Ma'lumot yetarli emas."))
        return
    lines = [
        "🕒 TOSHKENT 19:30 — M30 STRATEGIYA",
        "Zona: Toshkent vaqti 19:30 dagi M30 sham high/low",
        "Breakout: keyingi M30 sham close zona tashqarisida",
        f"TP: {result['tp_pips']:.0f} pips | 1 pip = {result['pip_value']:.2f} | TP masofa = {result['tp_distance']:.2f}",
        "SL: BUY uchun zona LOW, SELL uchun zona HIGH",
        "Maksimal ushlab turish: 40 ta M30 sham",
        "",
    ]
    latest = result.get("latest_signal")
    if latest and result.get("signal_age_bars", 999) <= 1:
        lines.extend([
            f"YANGI SIGNAL: {latest['side']}",
            f"ENTRY: {latest['entry']:.2f}",
            f"STOP LOSS: {latest['sl']:.2f}",
            f"TAKE PROFIT: {latest['tp']:.2f}",
            f"Zona HIGH: {latest['zone_high']:.2f} | LOW: {latest['zone_low']:.2f}",
            f"Signal vaqti: {_utc(latest['time'])}",
        ])
    elif result.get("open_trade"):
        opened = result["open_trade"]
        lines.extend([
            f"OCHIQ PAPER SETUP: {opened['side']}",
            f"ENTRY: {opened['entry']:.2f}",
            f"STOP LOSS: {opened['sl']:.2f}",
            f"TAKE PROFIT: {opened['tp']:.2f}",
            f"Signal vaqti: {_utc(opened['time'])}",
        ])
    else:
        lines.extend(["SIGNAL: NO TRADE", "So'nggi yopilgan shamda yangi breakout yo'q."])
    lines.extend([
        "",
        "📊 TARIXIY HISOB (yuklangan M30 shamlar bo'yicha)",
        f"BUY: {result['buy_wins']} WIN / {result['buy_losses']} LOSS",
        f"SELL: {result['sell_wins']} WIN / {result['sell_losses']} LOSS",
        f"JAMI: {result['wins']} WIN / {result['losses']} LOSS",
        f"Winrate: {result['win_rate']:.1f}%" if result["win_rate"] is not None else "Winrate: —",
        f"Natija: {result['total_pips']:+.1f} pips",
        f"Yopilgan savdolar: {result['closed']}",
        "",
        "Bu strategiya alohida tahlil. Real broker orderlari yuborilmaydi. "
        "XAUUSD uchun 1 pip = 0.10 deb olingan; broker kotirovkasiga qarab tekshiring.",
    ])
    await msg.edit_text("\n".join(lines))
    await update.effective_message.reply_text("Asosiy menyu", reply_markup=MAIN_KEYBOARD)


async def h1_strategy_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = await update.effective_message.reply_text("🕐 H1 — 05:00 Toshkent sham breakout tahlili...")
    try:
        candles = await asyncio.to_thread(get_candles, "1h", 200)
        result = await asyncio.to_thread(analyze_h1, candles)
    except Exception as exc:
        await msg.edit_text(f"H1 tahlili bajarilmadi: {exc}")
        return
    if not result.get("ok"):
        await msg.edit_text("🕐 H1 STRATEGIYA\n" + result.get("reason", "Ma'lumot yetarli emas."))
        return
    latest = result.get("latest_signal")
    # Historical signal is not presented as a fresh alert.
    fresh = latest and int(latest["time"]) == int(candles[-1]["time"])
    lines = [
        "🕐 H1 — 05:00 SHAM BREAKOUT",
        "Vaqt zonasi: Asia/Tashkent",
        "Trigger: 05:00 sham tanasidan tashqarida H1 yopilishi",
        "Filtr: tana >= 10 pip va range'ning >= 50 foizi",
        "TP: 50 pip (1 pip = 0.10 USD)",
        "SL: 05:00 sham tanasining qarama-qarshi chegarasi",
        "Kuniga: maksimal 1 signal",
        "",
    ]
    if fresh:
        lines.extend([
            f"YANGI SIGNAL: {latest['side']}",
            f"ENTRY: {latest['entry']:.2f}",
            f"TP: {latest['tp']:.2f}",
            f"SL: {latest['sl']:.2f}",
            f"05:00 tana: {latest['ref_low']:.2f}–{latest['ref_high']:.2f}",
            f"Vaqt: {_utc(latest['time'])}",
        ])
    elif result.get("open_trade"):
        t = result["open_trade"]
        lines.extend([
            f"OCHIQ SETUP: {t['side']}",
            f"ENTRY: {t['entry']:.2f} | TP: {t['tp']:.2f} | SL: {t['sl']:.2f}",
            f"Signal vaqti: {_utc(t['time'])}",
        ])
    else:
        lines.append("SIGNAL: WAIT — so'nggi yopilgan H1 shamda yangi breakout yo'q.")
    total = result["wins"] + result["losses"]
    lines.extend([
        "",
        "📊 YUKLANGAN H1 TARIXI BO'YICHA",
        f"Signals: {result['total_signals']} | WIN: {result['wins']} | LOSS: {result['losses']} | Vaqt tugadi: {result['timeouts']}",
        f"Win Rate: {result['win_rate']:.1f}%" if result["win_rate"] is not None else "Win Rate: —",
        result["note"],
        "Bu tarixiy OHLC simulyatsiya; spread, slippage va broker ijrosi kiritilmagan. Real order yuborilmaydi.",
    ])
    await msg.edit_text("\n".join(lines))
    await update.effective_message.reply_text("Asosiy menyu", reply_markup=MAIN_KEYBOARD)


async def masterkey_strategy_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = await update.effective_message.reply_text(
        "🧠 MASTERKEY — 4H/1H/30M/15M/5M/1M shamlar olinmoqda..."
    )
    tfs = ("4h", "1h", "30m", "15m", "5m", "1m")
    results = await asyncio.gather(
        *(asyncio.to_thread(get_candles, tf, 200) for tf in tfs),
        asyncio.to_thread(get_spot),
        return_exceptions=True,
    )
    feeds = {}
    errors = []
    for tf, result in zip(tfs, results[:-1]):
        if isinstance(result, Exception):
            errors.append(f"{tf.upper()}: {result}")
        else:
            feeds[tf] = result
    spot = results[-1]
    if errors or isinstance(spot, Exception):
        details = errors + ([f"SPOT: {spot}"] if isinstance(spot, Exception) else [])
        await msg.edit_text("MASTERKEY tahlili uchun ma'lumot yetarli emas:\n" + "\n".join(details))
        return
    result = await asyncio.to_thread(analyze_master, feeds, spot)
    if not result.get("ok"):
        await msg.edit_text("🧠 MASTERKEY\n" + result.get("reason", "Ma'lumot yetarli emas."))
        return
    lines = [
        "🧠 THE MANIPULATION MASTERKEY — XAUUSD",
        f"Spot: {spot['price']:.2f} | manba: {spot.get('source')} | holat: {spot.get('status')}",
        f"Bias (4H/1H): {result['bias']}",
        f"Final Liquidity Target: {result['final']}",
        f"Liquidity: {result['sweep']} | {result['left']}",
        f"Active Zone (OB/Strong): {result['zone']}",
        f"FU Signal: {result['fu']} | ishonchlilik: {result['confidence']}",
        f"M1 tasdiq: {'BOR' if result['ltf_ok'] else 'YO‘Q'}",
        f"Imbalance Note: {result['imbalance']}",
        f"Decision: {result['decision']}",
    ]
    if result["decision"] in ("BUY", "SELL"):
        lines.append(
            f"Setup: Entry {result['entry']} | SL {result['sl']:.2f} | "
            f"TP1 (BE): {result['tp1']:.2f} | TP2/Swing: {result['tp2']:.2f}"
        )
    else:
        lines.append("Setup: Entry — | SL — | TP1 — | TP2 — (tasdiq kutilmoqda)")
    lines.extend([
        f"Risk / Invalidatsiya: {result['invalid']}",
        f"Izoh: {result['reason']}",
        "",
        "Eslatma: bu qoidaviy OHLCV evristik tahlil; haqiqiy institutsional order flow yoki order-book emas. "
        "Kafolat yo‘q, real broker orderlari yuborilmaydi.",
    ])
    await msg.edit_text("\n".join(lines))
    await update.effective_message.reply_text("Asosiy menyu", reply_markup=MAIN_KEYBOARD)


async def status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    try:
        quote = await asyncio.to_thread(get_spot)
        price_line = f"XAUS spot: ${quote['price']:.2f} / troy oz ({quote['status']})"
    except MarketDataError as exc:
        price_line = f"XAUS spot: unavailable ({exc})"
    await update.effective_message.reply_text(
        "GOLD AI holati: RESEARCH / PAPER ONLY\n"
        "Market-data: Twelve Data (1M) + XAUS (5M/15M)\n"
        f"{price_line}\n"
        "Trade AI tekshiruvi: " + ("ON" if os.getenv("GEMINI_API_KEY") else "OFF") + " | Real broker savdosi: OFF"
    )


async def price(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    try:
        quote = await asyncio.to_thread(get_spot)
    except MarketDataError as exc:
        await update.effective_message.reply_text(f"XAUUSD narxini olish imkoni bo'lmadi: {exc}")
        return
    await update.effective_message.reply_text(
        "XAUUSD — XAUS indikativ spot\n"
        f"Narx: ${quote['price']:.2f} / troy oz\n"
        f"Holat: {quote['status']} | yoshi: {quote['age_seconds']} s\n"
        f"Vaqt: {quote['price_as_of'] or 'noma’lum'}\n"
        f"Manba: {quote['source']}\n\n"
        "Bu broker ijro narxi emas."
    )


async def candles(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = await update.effective_message.reply_text("M1, M5 va M15 ma'lumotlari tekshirilmoqda...")
    timeframes = ("1m", "5m", "15m")
    results = await asyncio.gather(
        *(asyncio.to_thread(get_candles, tf, 200) for tf in timeframes),
        return_exceptions=True,
    )
    lines, feeds = ["GOLD AI — CANDLE DIAGNOSTIKA"], {}
    for tf, result in zip(timeframes, results):
        label = tf.upper()
        if isinstance(result, Exception):
            lines.append(f"{label}: XATO — {result}")
            continue
        feeds[label] = result
        latest = result[-1]
        seconds = {"1M": 60, "5M": 300, "15M": 900}[label]
        age = max(0, int(datetime.now(timezone.utc).timestamp()) - (latest["time"] + seconds))
        source = "Twelve Data" if label == "1M" else "XAUS"
        lines.append(f"{label} ({source}): OK | {len(result)} ta sham\nOxirgisi: {_utc(latest['time'])} | Close: {latest['close']:.2f} | yoshi: {age // 60} daq.")
    if len(feeds) == 3:
        overview = analyze(feeds["15M"], feeds["5M"], feeds["1M"])
        lines.extend([f"Data gate: {overview['status']}", overview["reason"]])
    else:
        lines.append("Data gate: NO_TRADE — barcha timeframe ma'lumoti tayyor emas.")
    lines.append("\nAvtomatik alert kuzatuvi faol; brokerga real order yuborilmaydi.")
    await message.edit_text("\n".join(lines))


async def backtest(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = await update.effective_message.reply_text("Backtest hisoblanmoqda...")
    try:
        f = await _load_feeds()
        result = await asyncio.to_thread(run_backtest, f["15m"], f["5m"], f["1m"], 1000.0, 0.5)
    except Exception as exc:
        await msg.edit_text(f"Backtest bajarilmadi: {exc}")
        return
    lines = [
        "GOLD AI — TARIXIY BACKTEST",
        f"Boshlang'ich balans: ${result['starting_balance']:.2f}",
        f"Yakuniy balans: ${result['ending_balance']:.2f}",
        f"Natija: ${result['net_pnl']:+.2f}",
        f"Yopilgan bitimlar: {result['closed']} | TP: {result['wins']} | SL: {result['losses']}",
        f"Win rate: {result['win_rate']:.1f}%",
        f"Risk: har bitimga {result['risk_pct']}%",
        f"Ma'lumot: M1 {len(f['1m'])}, M5 {len(f['5m'])}, M15 {len(f['15m'])} sham",
        result["note"],
        "\nBu tarixiy simulyatsiya; real natijani kafolatlamaydi. Real savdo o'chiq."
    ]
    for trade in result["trades"][-5:]:
        lines.append(f"{trade['side']} {trade['outcome']} | entry {trade['entry']:.2f} | PnL ${trade['pnl']:+.2f}")
    await msg.edit_text("\n".join(lines))


async def paper_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    balance = 1000.0
    if context.args:
        try:
            balance = float(context.args[0])
            if not 100 <= balance <= 1_000_000:
                raise ValueError
        except ValueError:
            await update.effective_message.reply_text("Foydalanish: /paper_start yoki /paper_start 1000 (100–1000000)")
            return
    result = await asyncio.to_thread(paper_reset, balance)
    await update.effective_message.reply_text(
        f"Virtual hisob yangilandi. Balans: ${result['balance']:.2f}\n"
        "Bu faqat paper-trading; real order yuborilmaydi."
    )


async def paper_step_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = await update.effective_message.reply_text("Paper-trading qadami bajarilmoqda...")
    try:
        f = await _load_feeds()
        result = await asyncio.to_thread(paper_step, f["15m"], f["5m"], f["1m"], 0.5)
    except Exception as exc:
        await msg.edit_text(f"Paper step bajarilmadi: {exc}")
        return
    lines = ["GOLD AI — PAPER TRADING"]
    for event in result["events"]:
        kind = event["event"]
        if kind == "OPEN":
            lines.append(f"VIRTUAL {event['side']} | Entry {event['entry']:.2f} | SL {event['stop']:.2f} | TP {event['target']:.2f} | risk ${event['risk_cash']:.2f}")
        elif kind in ("TP", "SL"):
            lines.append(f"Bitim yopildi: {kind} | PnL ${event['pnl']:+.2f}")
        else:
            reason = event.get("reason") or "Hozircha setup mavjud emas"
            lines.append(f"{kind}: {reason}")
    lines.append(f"Balans: ${result['balance']:.2f} | ochiq: {result['open']} | yopilgan: {result['closed']}")
    lines.append("Paper step faqat buyruq berilganda yangilanadi; real savdo yo'q.")
    await msg.edit_text("\n".join(lines))


async def paper_status_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    result = await asyncio.to_thread(paper_status)
    await update.effective_message.reply_text(
        "GOLD AI — PAPER HISOB\n"
        f"Boshlang'ich: ${result['initial']:.2f}\n"
        f"Joriy balans: ${result['balance']:.2f}\n"
        f"Yopilgan: {result['closed']} | TP: {result['wins']} | SL: {result['losses']}\n"
        f"Win rate: {result['win_rate']:.1f}% | Ochiq bitim: {result['open']}\n"
        "Faqat virtual natija; real orderlar yuborilmaydi."
    )




async def ai_test_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = await update.effective_message.reply_text("Trade AI bilan ulanish tekshirilmoqda...")
    try:
        model = await asyncio.to_thread(test_connection)
        await msg.edit_text(f"🧠 GEMINI AI: ULANDI\nModel: {model}\nAI mavjud strategiya setupini tasdiqlash yoki rad etish uchun tekshiradi.")
    except GeminiError as exc:
        await msg.edit_text(f"🧠 GEMINI AI: XATO\n{exc}\nFadeHost Environment Variables ichida GEMINI_API_KEY nomini tekshiring.")



async def gemini_chat_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data["gemini_chat_mode"] = True
    context.user_data["gemini_chat_history"] = []
    await update.effective_message.reply_text(
        "💬 Trade AI bilan suhbat boshlandi! Savolingizni yozing.\n"
        "Suhbatni tugatish uchun /stopchat yuboring.\n"
        "XAUUSD bo'yicha savol bersangiz, Trade AI mavjud jonli bozor ma'lumotlarini tekshiradi. "
        "Grafik kerakli bozor savollaridan keyin bot tomonidan alohida rasm sifatida yuborilishi mumkin."
    )


async def stop_chat_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data["gemini_chat_mode"] = False
    context.user_data.pop("gemini_chat_history", None)
    await update.effective_message.reply_text("Trade AI suhbati tugatildi.")


async def gemini_chat_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.user_data.get("gemini_chat_mode"):
        return
    user_text = (update.effective_message.text or "").strip()
    if not user_text:
        return
    msg = await update.effective_message.reply_text("🧠 Trade AI o'ylayapti...")
    history = context.user_data.setdefault("gemini_chat_history", [])
    market_context = None
    try:
        feeds = await _load_feeds()
        spot = await asyncio.to_thread(get_spot)
        market_context = {
            "symbol": "XAUUSD",
            "spot_price_usd_per_oz": round(float(spot["price"]), 2),
            "spot_source": spot.get("source", "unknown"),
            "spot_as_of": spot.get("price_as_of"),
            "spot_age_seconds": spot.get("age_seconds"),
            "spot_status": spot.get("status"),
            "candles": {
                tf.upper(): [
                    {"t": int(x["time"]), "o": round(float(x["open"]), 2),
                     "h": round(float(x["high"]), 2), "l": round(float(x["low"]), 2),
                     "c": round(float(x["close"]), 2)}
                    for x in feeds[tf][-20:]
                ] for tf in ("1m", "5m", "15m")
            },
        }
    except (MarketDataError, KeyError, TypeError, ValueError) as exc:
        logger.warning("Chat market context unavailable: %s", exc)
    try:
        answer = await asyncio.to_thread(chat_with_gemini, history, user_text, market_context)
    except GeminiError as exc:
        await msg.edit_text(f"Trade AI xatosi: {exc}")
        return
    history.extend([{"role": "user", "text": user_text}, {"role": "model", "text": answer}])
    context.user_data["gemini_chat_history"] = history[-12:]
    await msg.edit_text(answer[:3900])

    # Send an annotated chart only for market/trading questions, not casual chat.
    chart_terms = (
        "xau", "gold", "oltin", "narx", "price", "grafik", "chart", "trend",
        "buy", "sell", "long", "short", "entry", "stop", "sl", "tp",
        "take profit", "order block", "ob", "fvg", "liquidity", "likvid",
        "smc", "ict", "bozor", "market", "m1", "m5", "m15"
    )
    wants_chart = any(term in user_text.lower() for term in chart_terms)
    if wants_chart and market_context and feeds and spot:
        try:
            from chart_renderer import build_market_chart
            chart = await asyncio.to_thread(build_market_chart, feeds["5m"], answer, spot)
            await update.effective_message.reply_photo(
                photo=chart,
                caption="📊 XAUUSD — Trade AI suhbatidagi jonli bozor konteksti. "
                        "Grafikdagi darajalar AI javobidan ajratiladi; NO TRADE bo'lsa, "
                        "tasdiqlangan kirish signali yo'q."
            )
        except Exception as exc:
            logger.exception("Chat chart rendering failed")
            await update.effective_message.reply_text(
                f"Matnli javob tayyor, lekin grafik yaratilmadi: {type(exc).__name__}"
            )


async def live_market_analysis_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = await update.effective_message.reply_text(
        "📡 XAUUSD M1/M5/M15 ma'lumotlari olinmoqda, Trade AI tahlil qilmoqda..."
    )
    try:
        feeds = await _load_feeds()
        spot = await asyncio.to_thread(get_spot)
        analysis = await asyncio.to_thread(
            analyze_live_market, feeds["15m"], feeds["5m"], feeds["1m"], spot
        )
    except (MarketDataError, GeminiError) as exc:
        await msg.edit_text(f"Bozor tahlili bajarilmadi: {exc}")
        return
    except Exception as exc:
        logger.exception("Live market analysis failed")
        await msg.edit_text(f"Bozor tahlilida kutilmagan xato: {type(exc).__name__}")
        return
    await msg.edit_text("📡 TRADE AI — XAUUSD BOZOR TAHLILI\n\n" + analysis[:3900])
    try:
        from chart_renderer import build_market_chart
        chart = await asyncio.to_thread(build_market_chart, feeds["5m"], analysis, spot)
        await update.effective_message.reply_photo(
            photo=chart,
            caption="📊 XAUUSD — Trade AI grafik izohi\\n"
                    "Chiziqlar faqat tahlil matnidan ajratilgan narx darajalarini ko'rsatadi. "
                    "NO TRADE bo'lsa, trigger tasdiqlanmagan."
        )
    except Exception as exc:
        logger.exception("Market chart rendering failed")
        await update.effective_message.reply_text(
            f"Matnli tahlil tayyor, lekin grafik yaratilmadi: {type(exc).__name__}"
        )


async def auto_signal_loop(app: Application) -> None:
    """Check completed candles every minute and send each OB alert once per zone."""
    while True:
        try:
            chat_ids = app.bot_data.setdefault('signal_chat_ids', set())
            if chat_ids:
                # H1 05:00 body breakout: inspect completed H1 bars on every scan.
                try:
                    h1_candles = await asyncio.to_thread(get_candles, "1h", 200)
                    h1_result = await asyncio.to_thread(analyze_h1, h1_candles)
                    h1_signal = h1_result.get("latest_signal") if h1_result.get("ok") else None
                    if h1_signal and int(h1_signal["time"]) == int(h1_candles[-1]["time"]):
                        h1_key = f"H1:{h1_signal['day']}:{h1_signal['side']}"
                        if h1_key != app.bot_data.get("last_h1_signal_key"):
                            h1_message = (
                                f"GOLD AI — H1 YANGI {h1_signal['side']} SIGNAL\\n"
                                "Strategiya: 05:00 Tashkent sham breakout\\n"
                                f"ENTRY: {h1_signal['entry']:.2f}\\n"
                                f"STOP LOSS: {h1_signal['sl']:.2f}\\n"
                                f"TAKE PROFIT: {h1_signal['tp']:.2f} (50 pip)\\n"
                                f"05:00 sham tanasi: {h1_signal['ref_low']:.2f}–{h1_signal['ref_high']:.2f}\\n"
                                f"Signal vaqti: {_utc(h1_signal['time'])}\\n\\n"
                                "Tahliliy signal, real broker orderi yuborilmaydi."
                            )
                            for chat_id in tuple(chat_ids):
                                try:
                                    await app.bot.send_message(chat_id=chat_id, text=h1_message)
                                except Exception:
                                    logger.exception("H1 automatic alert failed for chat %s", chat_id)
                            app.bot_data["last_h1_signal_key"] = h1_key
                except Exception:
                    logger.exception("H1 automatic strategy scan failed")
                feeds = await _load_feeds()
                signal = await asyncio.to_thread(evaluate, feeds['15m'], feeds['5m'], feeds['1m'])
                if signal.get('side'):
                    key = f"{signal['side']}:{signal.get('zone_time')}"
                    if key != app.bot_data.get('last_auto_signal_key'):
                        try:
                            ai_verdict = await asyncio.to_thread(
                                review_setup, feeds['15m'], feeds['5m'], feeds['1m'], signal
                            )
                        except GeminiError as exc:
                            logger.warning("Gemini review unavailable; blocking alert: %s", exc)
                            ai_verdict = {"approved": False, "confidence": 0,
                                          "reason": "AI tekshiruvi bajarilmadi; signal bloklandi."}
                        if ai_verdict["approved"]:
                            message = (
                                f"GOLD AI — YANGI {signal['side']} SIGNAL\n"
                                f"XAUUSD | M1 yopilgan sham\n"
                                f"ENTRY: {signal['entry']:.2f}\n"
                                f"STOP LOSS: {signal['stop']:.2f}\n"
                                f"TAKE PROFIT: {signal['target']:.2f}\n"
                                f"Risk/Reward: 1:3\n"
                                f"Setup: Order Block + Engulfing\n"
                                f"Trade AI: TASDIQLADI ({ai_verdict['confidence']}%)\n"
                                f"AI izohi: {ai_verdict['reason']}\n"
                                f"Vaqt: {_utc(signal['time'])}\n\n"
                                "Faqat tahliliy signal. Brokerga order yuborilmaydi; kirishni o'zingiz tekshiring."
                            )
                            for chat_id in tuple(chat_ids):
                                try:
                                    await app.bot.send_message(chat_id=chat_id, text=message)
                                except Exception:
                                    logger.exception('Automatic signal delivery failed for chat %s', chat_id)
                            app.bot_data['last_auto_signal_key'] = key
                        else:
                            logger.info("Trade AI rejected candidate: %s (%s%%)",
                                        ai_verdict["reason"], ai_verdict["confidence"])
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception('Automatic signal scan failed')
        await asyncio.sleep(60)



async def webapp_index(request: web.Request) -> web.StreamResponse:
    return web.FileResponse(os.path.join(os.path.dirname(__file__), "webapp", "index.html"))


async def webapp_market(request: web.Request) -> web.Response:
    """Read-only XAUUSD snapshot for the GOLD AI Mini App."""
    # 300 completed bars support longer lookbacks such as SMA200 and volatility tools.
    timeframes = ("1m", "5m", "15m", "30m", "1h", "4h")
    tasks = [asyncio.to_thread(get_spot)] + [
        asyncio.to_thread(get_candles, tf, 300) for tf in timeframes
    ]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    quote, *series = results
    payload = {
        "symbol": "XAUUSD", "updated_at": datetime.now(timezone.utc).isoformat(),
        "price": None, "source": None, "status": "unavailable",
        "timeframes": {}, "errors": [],
    }
    if isinstance(quote, Exception):
        payload["errors"].append(f"Spot: {quote}")
    else:
        payload.update({
            "price": quote.get("price"), "source": quote.get("source"),
            "status": quote.get("status"), "price_as_of": quote.get("price_as_of"),
            "age_seconds": quote.get("age_seconds"),
        })
    for tf, result in zip(timeframes, series):
        if isinstance(result, Exception):
            payload["errors"].append(f"{tf.upper()}: {result}")
            payload["timeframes"][tf] = []
        else:
            payload["timeframes"][tf] = [
                {"time": int(c["time"]), "open": float(c["open"]), "high": float(c["high"]),
                 "low": float(c["low"]), "close": float(c["close"]), "volume": float(c.get("volume", 0) or 0)}
                for c in result[-300:]
            ]
    response = web.json_response(payload)
    response.headers["Cache-Control"] = "no-store"
    return response


async def webapp_strategy(request: web.Request) -> web.Response:
    """Run an existing GOLD AI research strategy using completed market candles."""
    name = request.query.get("name", "smc").lower()
    try:
        if name == "m30":
            candles = await asyncio.to_thread(get_candles, "30m", 240)
            result = analyze_m30(candles)
        elif name == "h1":
            candles = await asyncio.to_thread(get_candles, "1h", 200)
            result = analyze_h1(candles)
        elif name == "masterkey":
            tfs = ("4h", "1h", "30m", "15m", "5m", "1m")
            values = await asyncio.gather(*[
                asyncio.to_thread(get_candles, tf, 200) for tf in tfs
            ])
            quote = await asyncio.to_thread(get_spot)
            result = analyze_master(dict(zip(tfs, values)), quote)
        else:
            m15, m5, m1 = await asyncio.gather(*[
                asyncio.to_thread(get_candles, tf, 200) for tf in ("15m", "5m", "1m")
            ])
            result = evaluate(m15, m5, m1)
        return web.json_response({"strategy": name, "updated_at": datetime.now(timezone.utc).isoformat(),
                                  "result": result}, dumps=lambda obj: __import__("json").dumps(obj, default=str))
    except Exception as exc:
        logger.exception("Mini App strategy request failed: %s", name)
        return web.json_response({"error": str(exc), "strategy": name}, status=502)



async def _webapp_telegram_user_id(request: web.Request) -> int:
    """Authenticate Telegram Mini App initData before accessing a personal demo account."""
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    init_data = request.headers.get("X-Telegram-Init-Data", "")
    if not token or not init_data:
        raise web.HTTPUnauthorized(text="Telegram Mini App autentifikatsiyasi topilmadi.")
    fields = dict(parse_qsl(init_data, keep_blank_values=True))
    received_hash = fields.pop("hash", "")
    if not received_hash:
        raise web.HTTPUnauthorized(text="Telegram initData hash mavjud emas.")
    try:
        auth_date = int(fields.get("auth_date", "0"))
        user = json.loads(fields.get("user", "{}"))
        user_id = int(user["id"])
    except (ValueError, TypeError, KeyError, json.JSONDecodeError):
        raise web.HTTPUnauthorized(text="Telegram foydalanuvchi ma’lumoti noto‘g‘ri.")
    now = int(datetime.now(timezone.utc).timestamp())
    if auth_date <= 0 or now - auth_date > 86400 or auth_date > now + 60:
        raise web.HTTPUnauthorized(text="Telegram sessiyasi eskirgan. Mini App’ni qayta oching.")
    data_check_string = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
    secret_key = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    calculated = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calculated, received_hash):
        raise web.HTTPUnauthorized(text="Telegram initData imzosi tasdiqlanmadi.")
    return user_id


async def webapp_demo_state(request: web.Request) -> web.Response:
    """Load or save the authenticated user's demo-only account across devices."""
    try:
        user_id = await _webapp_telegram_user_id(request)
        if request.method == "GET":
            with sqlite3.connect(_users_db()) as db:
                row = db.execute(
                    "SELECT state_json, updated_at FROM webapp_demo_accounts WHERE user_id=?",
                    (user_id,),
                ).fetchone()
            if row:
                return web.json_response({"state": json.loads(row[0]), "updated_at": row[1], "saved": True})
            return web.json_response({"state": None, "saved": False})
        if request.content_length and request.content_length > 200_000:
            raise web.HTTPRequestEntityTooLarge(max_size=200_000, actual_size=request.content_length)
        state = await request.json()
        if not isinstance(state, dict):
            raise web.HTTPBadRequest(text="Demo hisob ma’lumoti noto‘g‘ri.")
        allowed = {"balance", "positions", "history", "pendingOrders", "alerts"}
        state = {key: state[key] for key in allowed if key in state}
        for key in ("positions", "history", "pendingOrders", "alerts"):
            if key in state and (not isinstance(state[key], list) or len(state[key]) > 2000):
                raise web.HTTPBadRequest(text=f"{key} ro‘yxati noto‘g‘ri yoki juda katta.")
        if "balance" in state and (
            not isinstance(state["balance"], (int, float)) or not 0 <= state["balance"] <= 100_000_000
        ):
            raise web.HTTPBadRequest(text="Demo balans qiymati noto‘g‘ri.")
        encoded = json.dumps(state, ensure_ascii=False, separators=(",", ":"))
        encoded_size = len(encoded.encode("utf-8"))
        if encoded_size > 180_000:
            raise web.HTTPRequestEntityTooLarge(max_size=180_000, actual_size=encoded_size)
        updated = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with sqlite3.connect(_users_db()) as db:
            db.execute(
                "INSERT INTO webapp_demo_accounts(user_id,state_json,updated_at) VALUES(?,?,?) "
                "ON CONFLICT(user_id) DO UPDATE SET state_json=excluded.state_json, updated_at=excluded.updated_at",
                (user_id, encoded, updated),
            )
            db.commit()
        return web.json_response({"saved": True, "updated_at": updated})
    except web.HTTPException as exc:
        return web.json_response({"error": exc.text}, status=exc.status)
    except Exception:
        logger.exception("Mini App demo account persistence failed")
        return web.json_response({"error": "Demo hisobni saqlashda server xatosi."}, status=500)


async def webapp_backtest(request: web.Request) -> web.Response:
    """Run the same conservative historical simulation exposed by the Telegram bot."""
    try:
        balance = float(request.query.get("balance", "1000"))
        risk_pct = float(request.query.get("risk", "0.5"))
        if not 100 <= balance <= 1_000_000:
            raise ValueError("Balans 100–1 000 000 oralig‘ida bo‘lishi kerak.")
        if not 0.1 <= risk_pct <= 5:
            raise ValueError("Risk 0.1–5% oralig‘ida bo‘lishi kerak.")
        feeds = await _load_feeds()
        result = await asyncio.to_thread(
            run_backtest, feeds["15m"], feeds["5m"], feeds["1m"], balance, risk_pct
        )
        return web.json_response({
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "candles": {"m1": len(feeds["1m"]), "m5": len(feeds["5m"]), "m15": len(feeds["15m"])},
            "result": result,
        }, dumps=lambda obj: __import__("json").dumps(obj, default=str))
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=400)
    except Exception as exc:
        logger.exception("Mini App historical backtest failed")
        return web.json_response({"error": str(exc)}, status=502)


async def webapp_ai_analysis(request: web.Request) -> web.Response:
    """Generate a live Trade AI analysis from the same market data used by the bot."""
    try:
        quote, m15, m5, m1 = await asyncio.gather(*[
            asyncio.to_thread(get_spot),
            asyncio.to_thread(get_candles, "15m", 100),
            asyncio.to_thread(get_candles, "5m", 120),
            asyncio.to_thread(get_candles, "1m", 120),
        ])
        answer = await asyncio.to_thread(analyze_live_market, m15, m5, m1, quote)
        return web.json_response({"analysis": answer, "updated_at": datetime.now(timezone.utc).isoformat()})
    except Exception as exc:
        logger.exception("Mini App Trade AI analysis failed")
        return web.json_response({"error": str(exc)}, status=502)




async def webapp_strategies(request: web.Request) -> web.Response:
    """List or compile a user's own saved strategy indicators."""
    try:
        user_id = await _webapp_telegram_user_id(request)
        if request.method == "GET":
            with sqlite3.connect(_users_db()) as db:
                rows = db.execute(
                    "SELECT strategy_id, spec_json, created_at FROM webapp_strategies WHERE user_id=? ORDER BY created_at DESC",
                    (user_id,),
                ).fetchall()
            return web.json_response({"strategies": [
                {"id": row[0], "spec": json.loads(row[1]), "created_at": row[2]} for row in rows
            ]})
        if request.content_length and request.content_length > 12_000:
            raise web.HTTPRequestEntityTooLarge(max_size=12_000, actual_size=request.content_length)
        payload = await request.json()
        description = str(payload.get("description", "")).strip()
        if len(description) < 20 or len(description) > 6000:
            raise web.HTTPBadRequest(text="Strategiya tavsifi 20–6000 belgi oralig'ida bo'lishi kerak.")
        spec = await asyncio.to_thread(compile_user_strategy, description)
        strategy_id = secrets.token_hex(6)
        created = datetime.now(timezone.utc).isoformat(timespec="seconds")
        encoded = json.dumps(spec, ensure_ascii=False, separators=(",", ":"))
        with sqlite3.connect(_users_db()) as db:
            db.execute(
                "INSERT INTO webapp_strategies(strategy_id,user_id,name,spec_json,created_at) VALUES(?,?,?,?,?)",
                (strategy_id, user_id, spec["name"], encoded, created),
            )
            db.commit()
        return web.json_response({"id": strategy_id, "spec": spec, "created_at": created, "saved": True})
    except web.HTTPException as exc:
        return web.json_response({"error": exc.text}, status=exc.status)
    except GeminiError as exc:
        return web.json_response({"error": str(exc)}, status=503)
    except Exception as exc:
        logger.exception("Mini App strategy compiler failed")
        return web.json_response({"error": str(exc)}, status=500)




async def webapp_strategy_analyze(request: web.Request) -> web.Response:
    """Analyze live XAUUSD strictly against one of the authenticated user's saved strategies."""
    try:
        user_id = await _webapp_telegram_user_id(request)
        payload = await request.json()
        strategy_id = str(payload.get("strategy_id", "")).strip()
        with sqlite3.connect(_users_db()) as db:
            row = db.execute(
                "SELECT spec_json FROM webapp_strategies WHERE strategy_id=? AND user_id=?",
                (strategy_id, user_id),
            ).fetchone()
        if not row:
            raise web.HTTPNotFound(text="Strategiya topilmadi.")
        spec = json.loads(row[0])
        quote, m15, m5, m1 = await asyncio.gather(
            asyncio.to_thread(get_spot),
            asyncio.to_thread(get_candles, "15m", 100),
            asyncio.to_thread(get_candles, "5m", 120),
            asyncio.to_thread(get_candles, "1m", 120),
        )
        market_context = {
            "symbol": "XAUUSD",
            "spot_price_usd_per_oz": round(float(quote["price"]), 2),
            "spot_source": quote.get("source", "unknown"),
            "spot_as_of": quote.get("price_as_of"),
            "strategy": spec,
            "candles": {"M15": m15[-50:], "M5": m5[-60:], "M1": m1[-60:]},
        }
        prompt = (
            "Ushbu foydalanuvchi strategiyasi bo'yicha XAUUSD bozorini hozir tahlil qil. "
            "Strategiya qoidalarini chetlab o'tma va boshqa strategiyalar bilan aralashtirma. "
            "Berilgan OHLC shamlar asosida BUY, SELL yoki NO TRADE xulosasini ber. "
            "Agar qoidalar bo'yicha signal tasdiqlanmasa NO TRADE de; narxlarni uydirma qilma. "
            "Aniq signal bo'lsa entry, invalidation/SL va ehtiyotkor TP ssenariysini ko'rsat. "
            "Ma'lumot yetishmasa sababini ayt. Bu tahlil, broker orderi emas. O'zbekcha javob ber."
        )
        answer = await asyncio.to_thread(chat_with_gemini, [], prompt, market_context)
        return web.json_response({"analysis": answer, "strategy": spec["name"],
                                  "updated_at": datetime.now(timezone.utc).isoformat()})
    except web.HTTPException as exc:
        return web.json_response({"error": exc.text}, status=exc.status)
    except GeminiError as exc:
        return web.json_response({"error": str(exc)}, status=503)
    except Exception as exc:
        logger.exception("Mini App strategy-specific analysis failed")
        return web.json_response({"error": str(exc)}, status=502)



async def webapp_ai_chat(request: web.Request) -> web.Response:
    """Dedicated conversational Trade AI endpoint with current XAUUSD context."""
    try:
        if request.content_length and request.content_length > 30_000:
            raise web.HTTPRequestEntityTooLarge(max_size=30_000, actual_size=request.content_length)
        payload = await request.json()
        message = str(payload.get("message", "")).strip()
        if not message or len(message) > 4000:
            raise web.HTTPBadRequest(text="Xabar bo‘sh yoki 4000 belgidan uzun.")
        history = payload.get("history", [])
        if not isinstance(history, list):
            history = []
        clean_history = []
        for item in history[-10:]:
            if not isinstance(item, dict):
                continue
            role = item.get("role")
            content = str(item.get("text", ""))[:4000]
            if role in ("user", "model") and content:
                clean_history.append({"role": role, "text": content})
        market_context = None
        try:
            quote, m15, m5, m1 = await asyncio.gather(
                asyncio.to_thread(get_spot),
                asyncio.to_thread(get_candles, "15m", 80),
                asyncio.to_thread(get_candles, "5m", 100),
                asyncio.to_thread(get_candles, "1m", 100),
            )
            market_context = {
                "symbol": "XAUUSD",
                "spot_price_usd_per_oz": round(float(quote["price"]), 2),
                "spot_source": quote.get("source", "unknown"),
                "spot_as_of": quote.get("price_as_of"),
                "spot_age_seconds": quote.get("age_seconds"),
                "candles": {
                    "M15": m15[-30:],
                    "M5": m5[-40:],
                    "M1": m1[-40:],
                },
            }
        except Exception as market_exc:
            logger.warning("Trade AI chat market context unavailable: %s", market_exc)
        answer = await asyncio.to_thread(chat_with_gemini, clean_history, message, market_context)
        return web.json_response({
            "answer": answer,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "market_context_attached": market_context is not None,
        })
    except web.HTTPException as exc:
        return web.json_response({"error": exc.text}, status=exc.status)
    except GeminiError as exc:
        return web.json_response({"error": str(exc)}, status=503)
    except Exception as exc:
        logger.exception("Mini App Trade AI chat failed")
        return web.json_response({"error": str(exc)}, status=502)


async def start_web_server(app: Application) -> None:
    web_app = web.Application()
    web_app.router.add_get("/", webapp_index)
    web_app.router.add_get("/api/market", webapp_market)
    web_app.router.add_get("/api/strategy", webapp_strategy)
    web_app.router.add_get("/api/backtest", webapp_backtest)
    web_app.router.add_get("/api/demo-state", webapp_demo_state)
    web_app.router.add_post("/api/demo-state", webapp_demo_state)
    web_app.router.add_get("/api/ai-analysis", webapp_ai_analysis)
    web_app.router.add_post("/api/ai-chat", webapp_ai_chat)
    web_app.router.add_get("/api/strategies", webapp_strategies)
    web_app.router.add_post("/api/strategies/compile", webapp_strategies)
    web_app.router.add_post("/api/strategies/analyze", webapp_strategy_analyze)
    web_app.router.add_static("/static/", os.path.join(os.path.dirname(__file__), "webapp"))
    runner = web.AppRunner(web_app)
    await runner.setup()
    port = int(os.getenv("PORT", "8080"))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    app.bot_data["webapp_runner"] = runner
    logger.info("GOLD AI Mini App listening on port %s", port)


async def post_init(app: Application) -> None:
    await start_web_server(app)
    if WEBAPP_URL:
        await app.bot.set_chat_menu_button(
            menu_button=MenuButtonWebApp(text="Open", web_app=WebAppInfo(url=WEBAPP_URL))
        )
        logger.info("Telegram Mini App menu button configured")
    app.create_task(auto_signal_loop(app), name='gold-auto-signal-loop')


async def menu_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Route persistent Telegram keyboard buttons to existing bot actions."""
    label = (update.effective_message.text or "").strip()
    actions = {
        "📊 Holat": status,
        "💰 Narx": price,
        "🕯 Shamlar": candles,
        "🧪 Backtest": backtest,
        "▶️ Paper step": paper_step_cmd,
        "📈 Paper hisob": paper_status_cmd,
        "🧠 AI tekshiruv": ai_test_cmd,
        "💬 Trade AI bilan suhbat": gemini_chat_cmd,
        "📡 Bozor tahlili": live_market_analysis_cmd,
        "📚 Strategiyalar": strategies_menu,
        "🕒 M30": m30_strategy_cmd,
        "🕐 H1": h1_strategy_cmd,
        "🧠 Masterkey": masterkey_strategy_cmd,
    }
    action = actions.get(label)
    if action:
        await action(update, context)
    elif label == "⬅️ Asosiy menyu":
        await update.effective_message.reply_text("Asosiy menyu", reply_markup=MAIN_KEYBOARD)
    elif context.user_data.get("gemini_chat_mode"):
        await gemini_chat_message(update, context)


def main() -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN yo'q. Hosting Environment Variables bo'limiga kiriting.")
    _init_users_db()
    app = Application.builder().token(token).post_init(post_init).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("myid", my_id))
    app.add_handler(CommandHandler("users", users_list))
    app.add_handler(CommandHandler("status", status))
    app.add_handler(CommandHandler("price", price))
    app.add_handler(CommandHandler("candles", candles))
    app.add_handler(CommandHandler("backtest", backtest))
    app.add_handler(CommandHandler("paper_start", paper_start))
    app.add_handler(CommandHandler("paper_step", paper_step_cmd))
    app.add_handler(CommandHandler("paper_status", paper_status_cmd))
    app.add_handler(CommandHandler("ai_test", ai_test_cmd))
    app.add_handler(CommandHandler("chat", gemini_chat_cmd))
    app.add_handler(CommandHandler("market_analysis", live_market_analysis_cmd))
    app.add_handler(CommandHandler("stopchat", stop_chat_cmd))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, menu_button))
    logger.info("GOLD AI Telegram bot starting")
    app.run_polling()


if __name__ == "__main__":
    main()
