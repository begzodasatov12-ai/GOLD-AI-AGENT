import asyncio
import logging
import os
from datetime import datetime, timezone

from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

from market_data import MarketDataError, get_candles, get_spot
from signal_engine import analyze

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
logger = logging.getLogger("gold-ai-agent")


def _utc(timestamp: int) -> str:
    return datetime.fromtimestamp(timestamp, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(
        "GOLD AI AGENT\n"
        "XAUS indikativ spot va candle manbasi ulandi.\n"
        "BUY/SELL hozircha o'chiq: strategiya backtest/paper-testdan o'tmagan.\n\n"
        "/status — agent holati\n"
        "/price — XAUUSD indikativ spot narxi\n"
        "/candles — M1/M5/M15 candle ma'lumotini tekshirish"
    )


async def status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    try:
        quote = await asyncio.to_thread(get_spot)
        price_line = f"XAUS spot: ${quote['price']:.2f} / troy oz ({quote['status']})"
    except MarketDataError as exc:
        price_line = f"XAUS spot: unavailable ({exc})"
    await update.effective_message.reply_text(
        "GOLD AI holati: DATA CHECK\n"
        "Market-data provider: XAUS (API key kerak emas)\n"
        f"{price_line}\n"
        "Signal engine: DISABLED (strategiya/backtest tasdiqlanmagan)"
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
        "Eslatma: bu broker ijro narxi emas. Hozircha BUY/SELL tavsiyasi emas."
    )


async def candles(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = await update.effective_message.reply_text("M1, M5 va M15 ma'lumotlari tekshirilmoqda...")
    timeframes = ("1m", "5m", "15m")
    results = await asyncio.gather(
        *(asyncio.to_thread(get_candles, tf, 200) for tf in timeframes),
        return_exceptions=True,
    )

    lines = ["GOLD AI — CANDLE DIAGNOSTIKA"]
    feed_data = {}
    for timeframe, result in zip(timeframes, results):
        label = timeframe.upper()
        if isinstance(result, Exception):
            lines.append(f"{label}: XATO — {result}")
            continue
        feed_data[label] = result
        latest = result[-1]
        age = max(0, int(datetime.now(timezone.utc).timestamp()) - (latest["time"] + {"1M": 60, "5M": 300, "15M": 900}[label]))
        lines.append(
            f"{label}: OK | {len(result)} ta yopilgan sham\n"
            f"Oxirgisi: {_utc(latest['time'])} | Close: {latest['close']:.2f} | yoshi: {age // 60} daq."
        )

    if len(feed_data) == 3:
        overview = analyze(feed_data["15M"], feed_data["5M"], feed_data["1M"])
        lines.append(f"Data gate: {overview['status']}")
        lines.append(overview["reason"])
    else:
        lines.append("Data gate: NO_TRADE — barcha timeframe ma'lumoti tayyor emas.")

    lines.append("\nBUY/SELL signallari o'chiq. Bu tekshiruv savdo tavsiyasi emas.")
    await message.edit_text("\n".join(lines))


def main() -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN yo'q. Hosting Environment Variables bo'limiga kiriting.")
    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("status", status))
    app.add_handler(CommandHandler("price", price))
    app.add_handler(CommandHandler("candles", candles))
    logger.info("GOLD AI Telegram bot starting")
    app.run_polling()


if __name__ == "__main__":
    main()
