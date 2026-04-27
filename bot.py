import asyncio
import logging
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError
from aiogram.fsm.storage.memory import MemoryStorage

from config import BOT_TOKEN, BOT_PROXY
from database.models import init_db, SessionLocal
from database.crud import get_contacts
from handlers import admin, accounts, tasks, settings, contacts
from services.account_manager import AccountManager
from services.task_runner import TaskRunner
from services.excel_crm import ExcelCRMService
from services.followup_service import FollowUpService

logging.basicConfig(level=logging.INFO)

if not BOT_TOKEN:
    raise RuntimeError('BOT_TOKEN не найден в окружении или config.py')

bot_session = AiohttpSession(proxy=BOT_PROXY) if BOT_PROXY else None
bot = Bot(
    token=BOT_TOKEN,
    session=bot_session,
    default=DefaultBotProperties(parse_mode=ParseMode.HTML),
)
storage = MemoryStorage()
dp = Dispatcher(storage=storage)

init_db()
excel_crm = ExcelCRMService()
excel_crm.ensure_workbook()
_db = SessionLocal()
try:
    excel_crm.sync_all_contacts(get_contacts(_db))
finally:
    _db.close()

account_manager = AccountManager()
task_runner = TaskRunner(account_manager)
followup_service = FollowUpService(account_manager)

import handlers.accounts
import handlers.tasks
handlers.accounts.account_manager = account_manager
handlers.tasks.account_manager = account_manager
handlers.tasks.task_runner = task_runner


dp.include_router(admin.router)
dp.include_router(accounts.router)
dp.include_router(tasks.router)
dp.include_router(contacts.router)
dp.include_router(settings.router)


@dp.errors()
async def global_error_handler(event):
    exc = event.exception
    if isinstance(exc, TelegramNetworkError):
        print(f'⚠️ Временная ошибка сети Telegram Bot API: {exc}')
        return True
    if isinstance(exc, TelegramBadRequest):
        msg = str(exc).lower()
        if (
            'message is not modified' in msg
            or 'query is too old' in msg
            or 'query id is invalid' in msg
            or 'response timeout expired' in msg
        ):
            print(f'⚠️ Безопасно проигнорирована ошибка Telegram: {exc}')
            return True
    print(f'❌ Необработанная ошибка: {exc}')
    return False


async def main():
    print('🚀 Бот запускается...')
    if BOT_PROXY:
        print('🌐 Для управляющего бота включён BOT_PROXY')

    try:
        started = await account_manager.start_all_from_db()
        print(f'✅ Автозапуск {len(started)} аккаунтов')
    except Exception as e:
        print(f'⚠️ Ошибка автозапуска аккаунтов: {e}')

    try:
        await followup_service.start()
    except Exception as e:
        print(f'⚠️ Ошибка запуска follow-up сервиса: {e}')

    try:
        await dp.start_polling(bot)
    except KeyboardInterrupt:
        print('👋 Бот остановлен')
    finally:
        try:
            await followup_service.stop()
        except Exception:
            pass
        try:
            await account_manager.stop_all()
        except Exception:
            pass
        try:
            await bot.session.close()
        except Exception:
            pass


if __name__ == '__main__':
    asyncio.run(main())
