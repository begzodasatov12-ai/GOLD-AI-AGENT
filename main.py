import logging
import os

from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
logger = logging.getLogger("gold-ai-agent")

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(
        "GOLD AI AGENT\nTelegram aloqa tayyor.\n"
        "Live XAUUSD signallari hozircha o‘chiq: narx manbasi hali ulanmagan.\n\n"
        "/status — agent holati"
    )

async def status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    provider = os.getenv("MARKET_DATA_PROVIDER") or "tanlanmagan"
    await update.effective_message.reply_text(
        "GOLD AI holati: SETUP\n"
        f"Market-data provider: {provider}\n"
        "Signal engine: DISABLED (data validation kutilmoqda)"
    )

def main() -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN yo‘q. .env faylini yarating; .env.example namunasidan foydalaning.")
    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("status", status))
    logger.info("GOLD AI Telegram bot starting")
    app.run_polling()

if __name__ == "__main__":
    main()
