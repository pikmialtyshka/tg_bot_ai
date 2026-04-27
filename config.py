import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
OPENAI_KEY = os.getenv("OPENAI_API_KEY") or os.getenv("OPENAI_KEY")

# Старые переменные оставлены для совместимости.
LOG_BOT_TOKEN = os.getenv("LOG_BOT_TOKEN")
LOG_CHAT_ID = os.getenv("LOG_CHAT_ID")

# Новый раздельный логгер.
# TASK_* — старт/окончание задач и отправки.
# HEALTH_* — здоровье аккаунтов, ошибки и автоостановки.
TASK_LOG_BOT_TOKEN = os.getenv("TASK_LOG_BOT_TOKEN") or LOG_BOT_TOKEN
TASK_LOG_CHAT_ID = os.getenv("TASK_LOG_CHAT_ID") or LOG_CHAT_ID
HEALTH_LOG_BOT_TOKEN = os.getenv("HEALTH_LOG_BOT_TOKEN") or os.getenv("ACCOUNT_LOG_BOT_TOKEN")
HEALTH_LOG_CHAT_ID = os.getenv("HEALTH_LOG_CHAT_ID") or os.getenv("ACCOUNT_LOG_CHAT_ID")

try:
    API_ID = int(os.getenv("API_ID") or "0")
except ValueError:
    API_ID = 0
API_HASH = os.getenv("API_HASH") or ""

# Опционально: прокси для управляющего aiogram-бота.
# Пример: BOT_PROXY=socks5://user:pass@ip:port
BOT_PROXY = os.getenv("BOT_PROXY") or os.getenv("AIOGRAM_PROXY") or os.getenv("TELEGRAM_BOT_PROXY")
