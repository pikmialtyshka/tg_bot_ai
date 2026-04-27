from aiogram import Router, F, types
from aiogram.filters import Command, CommandStart
from keyboards.main import main_menu
from utils.telegram_safe import safe_callback_answer, safe_edit_text, safe_send_message

router = Router()

MAIN_MENU_TEXT = '👋 Главное меню\nВыберите действие:'


async def safe_answer_callback(callback: types.CallbackQuery, text: str | None = None, show_alert: bool = False):
    return await safe_callback_answer(callback, text=text, show_alert=show_alert)


async def safe_edit_or_send(callback: types.CallbackQuery, text: str, reply_markup=None):
    return await safe_edit_text(callback.message, text, reply_markup=reply_markup)


@router.message(CommandStart())
@router.message(Command('start'))
async def cmd_start(message: types.Message):
    print('🔥 /start получен')
    await safe_send_message(message, MAIN_MENU_TEXT, reply_markup=main_menu())


@router.message(F.text == '/start')
async def cmd_start_text(message: types.Message):
    print('🔥 /start текстом получен')
    await safe_send_message(message, MAIN_MENU_TEXT, reply_markup=main_menu())


@router.callback_query(F.data == 'back')
async def back_to_main(callback: types.CallbackQuery):
    await safe_edit_or_send(callback, MAIN_MENU_TEXT, reply_markup=main_menu())
    await safe_answer_callback(callback)


@router.callback_query(F.data == 'new_task')
async def new_task(callback: types.CallbackQuery):
    await safe_edit_or_send(
        callback,
        '🚀 Задачи\n\nСоздание, остановка и очистка списка задач.',
        reply_markup=types.InlineKeyboardMarkup(inline_keyboard=[
            [types.InlineKeyboardButton(text='🚀 Новая AI-задача', callback_data='task_create')],
            [types.InlineKeyboardButton(text='📋 Мои задачи', callback_data='task_list')],
            [types.InlineKeyboardButton(text='⏹ Остановить активные', callback_data='task_stop_all')],
            [types.InlineKeyboardButton(text='🧹 Очистить завершённые', callback_data='task_clear_finished')],
            [types.InlineKeyboardButton(text='🗑 Сбросить список задач', callback_data='task_clear_all')],
            [types.InlineKeyboardButton(text='🔙 Назад', callback_data='back')],
        ])
    )
    await safe_answer_callback(callback)


@router.message(Command('test'))
async def cmd_test(message: types.Message):
    import __main__
    if not hasattr(__main__, 'account_manager'):
        await safe_send_message(message, '❌ Менеджер аккаунтов не найден')
        return
    account_manager = __main__.account_manager
    active = account_manager.get_active_accounts()
    if not active:
        await safe_send_message(message, '❌ Нет запущенных аккаунтов')
        return
    phone = active[0]
    worker = account_manager.workers[phone]
    try:
        await worker.send_message('me', '🧪 Тестовое сообщение от бота!')
        await safe_send_message(message, f'✅ Тест отправлен с {phone} в Избранное')
    except Exception as e:
        await safe_send_message(message, f'❌ Ошибка отправки: {e}')
