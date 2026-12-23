import logging
import os

from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

from market_data import MarketDataError, get_spot

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
logger = logging.getLogger("gold-ai-agent")


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(
        "GOLD AI AGENT\n"
        "Telegram aloqa tayyor. XAUS spot narx manbasi ulandi.\n"
        "BUY/SELL signallari hozircha o'chiq: candle va strategiya tekshiruvi davom etmoqda.\n\n"
        "/status — agent holati\n"
        "/price — XAUUSD indikativ spot narxi"
    )


async def status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    try:
        quote = get_spot()
        price_line = f"XAUS spot: ${quote['price']:.2f} / troy oz (fresh)"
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
        quote = get_spot()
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


def main() -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN yo'q. Hosting Environment Variables bo'limiga kiriting.")
    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("status", status))
    app.add_handler(CommandHandler("price", price))
    logger.info("GOLD AI Telegram bot starting")
    app.run_polling()


if __name__ == "__main__":
    main()
