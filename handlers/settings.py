from aiogram import Router, F, types
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.utils.keyboard import InlineKeyboardBuilder
from utils.telegram_safe import safe_edit_text, safe_callback_answer

router = Router()

# ========== СОСТОЯНИЯ ==========
class LogBotStates(StatesGroup):
    waiting_task_token = State()
    waiting_task_chat_id = State()
    waiting_health_token = State()
    waiting_health_chat_id = State()

class OpenAIStates(StatesGroup):
    waiting_api_key = State()
    waiting_prompt_id = State()
    waiting_prompt_text = State()
    waiting_prompt_version = State()
    waiting_vector_store = State()
    waiting_first_message = State()

class FollowUpStates(StatesGroup):
    waiting_delay = State()
    waiting_max_count = State()

class LimitStates(StatesGroup):
    waiting_work_start = State()
    waiting_work_end = State()
    waiting_delay_min = State()
    waiting_delay_max = State()
    waiting_daily_limit = State()


# ========== КЛАВИАТУРЫ ==========
def settings_menu():
    builder = InlineKeyboardBuilder()
    builder.add(
        types.InlineKeyboardButton(text="📝 Лог-боты", callback_data="settings_logbot"),
        types.InlineKeyboardButton(text="🤖 OpenAI настройки", callback_data="settings_openai"),
        types.InlineKeyboardButton(text="⏰ Follow-up настройки", callback_data="settings_followup"),
        types.InlineKeyboardButton(text="🛡 Лимиты и рабочее время", callback_data="settings_limits"),
        types.InlineKeyboardButton(text="🔙 Назад", callback_data="back")
    )
    builder.adjust(1)
    return builder.as_markup()


def logbot_menu():
    builder = InlineKeyboardBuilder()
    builder.add(
        types.InlineKeyboardButton(text="📋 Токен лог-бота задач", callback_data="logbot_task_set_token"),
        types.InlineKeyboardButton(text="📋 Chat ID задач", callback_data="logbot_task_set_chatid"),
        types.InlineKeyboardButton(text="🩺 Токен health-бота аккаунтов", callback_data="logbot_health_set_token"),
        types.InlineKeyboardButton(text="🩺 Chat ID аккаунтов", callback_data="logbot_health_set_chatid"),
        types.InlineKeyboardButton(text="📊 Показать настройки", callback_data="logbot_show"),
        types.InlineKeyboardButton(text="🔙 Назад", callback_data="settings")
    )
    builder.adjust(1)
    return builder.as_markup()


def back_to_logbot():
    builder = InlineKeyboardBuilder()
    builder.add(types.InlineKeyboardButton(text="🔙 Назад", callback_data="settings_logbot"))
    return builder.as_markup()


def openai_menu():
    builder = InlineKeyboardBuilder()
    builder.add(
        types.InlineKeyboardButton(text="🔑 API-ключ", callback_data="openai_set_key"),
        types.InlineKeyboardButton(text="🧠 AI-промпт", callback_data="openai_set_prompt_text"),
        types.InlineKeyboardButton(text="📝 StorePromp ID", callback_data="openai_set_prompt"),
        types.InlineKeyboardButton(text="🔄 Версия промпта", callback_data="openai_set_version"),
        types.InlineKeyboardButton(text="📚 Vector Store ID", callback_data="openai_set_vector"),
        types.InlineKeyboardButton(text="💬 Первое сообщение", callback_data="openai_set_firstmsg"),
        types.InlineKeyboardButton(text="📊 Показать настройки", callback_data="openai_show"),
        types.InlineKeyboardButton(text="🔙 Назад", callback_data="settings")
    )
    builder.adjust(1)
    return builder.as_markup()


def back_to_openai():
    builder = InlineKeyboardBuilder()
    builder.add(types.InlineKeyboardButton(text="🔙 Назад", callback_data="settings_openai"))
    return builder.as_markup()


# ========== ГЛАВНОЕ МЕНЮ НАСТРОЕК ==========
@router.callback_query(F.data == "settings")
async def settings_handler(callback: types.CallbackQuery):
    await safe_edit_text(callback.message, 
        "⚙️ Настройки\nВыберите раздел:",
        reply_markup=settings_menu()
    )
    await safe_callback_answer(callback)


# ========== НАСТРОЙКИ ДВУХ ЛОГ-БОТОВ ==========
def _mask_token(token):
    if not token:
        return "❌ не установлен"
    if len(token) > 28:
        return f"✅ {token[:12]}...{token[-8:]}"
    return "✅ установлен"


def _logbot_status_text(task_token, task_chat, health_token, health_chat):
    return f"""📝 Настройка лог-ботов

📋 Лог-бот задач:
🔑 Токен: {_mask_token(task_token)}
💬 Chat ID: {'✅ установлен' if task_chat else '❌ не установлен'}

🩺 Лог-бот аккаунтов:
🔑 Токен: {_mask_token(health_token)}
💬 Chat ID: {'✅ установлен' if health_chat else '❌ не установлен'}

📋 Бот задач получает: старт задачи, окончание задачи, статистику отправки.
🩺 Health-бот получает: запуск аккаунта, ошибки, автоостановку и причину."""


@router.callback_query(F.data == "settings_logbot")
async def settings_logbot(callback: types.CallbackQuery):
    from database.crud import get_setting
    from database.models import SessionLocal
    db = SessionLocal()
    try:
        task_token = get_setting(db, "task_log_bot_token") or get_setting(db, "log_bot_token")
        task_chat = get_setting(db, "task_log_chat_id") or get_setting(db, "log_chat_id")
        health_token = get_setting(db, "health_log_bot_token")
        health_chat = get_setting(db, "health_log_chat_id")
    finally:
        db.close()
    await safe_edit_text(callback.message, 
        _logbot_status_text(task_token, task_chat, health_token, health_chat),
        reply_markup=logbot_menu()
    )
    await safe_callback_answer(callback)


@router.callback_query(F.data == "logbot_task_set_token")
async def logbot_task_set_token(callback: types.CallbackQuery, state: FSMContext):
    await safe_edit_text(callback.message, 
        "📋 Введите токен лог-бота задач.\n\nЭтот бот будет получать старт/окончание задач и статистику.",
        reply_markup=back_to_logbot()
    )
    await state.set_state(LogBotStates.waiting_task_token)
    await safe_callback_answer(callback)


@router.message(LogBotStates.waiting_task_token)
async def process_task_logbot_token(message: types.Message, state: FSMContext):
    from database.crud import save_setting
    from database.models import SessionLocal
    token = (message.text or '').strip()
    db = SessionLocal()
    try:
        save_setting(db, "task_log_bot_token", token)
        save_setting(db, "log_bot_token", token)  # совместимость со старым кодом/настройками
    finally:
        db.close()
    await state.clear()
    await message.answer("✅ Токен лог-бота задач сохранён", reply_markup=logbot_menu())


@router.callback_query(F.data == "logbot_task_set_chatid")
async def logbot_task_set_chatid(callback: types.CallbackQuery, state: FSMContext):
    await safe_edit_text(callback.message, 
        "📋 Введите Chat ID для лог-бота задач.",
        reply_markup=back_to_logbot()
    )
    await state.set_state(LogBotStates.waiting_task_chat_id)
    await safe_callback_answer(callback)


@router.message(LogBotStates.waiting_task_chat_id)
async def process_task_logbot_chatid(message: types.Message, state: FSMContext):
    from database.crud import save_setting
    from database.models import SessionLocal
    chat_id = (message.text or '').strip()
    db = SessionLocal()
    try:
        save_setting(db, "task_log_chat_id", chat_id)
        save_setting(db, "log_chat_id", chat_id)  # совместимость
    finally:
        db.close()
    await state.clear()
    await message.answer("✅ Chat ID лог-бота задач сохранён", reply_markup=logbot_menu())


@router.callback_query(F.data == "logbot_health_set_token")
async def logbot_health_set_token(callback: types.CallbackQuery, state: FSMContext):
    await safe_edit_text(callback.message, 
        "🩺 Введите токен health-бота аккаунтов.\n\nЭтот бот будет получать здоровье аккаунтов, ошибки и автоостановки.",
        reply_markup=back_to_logbot()
    )
    await state.set_state(LogBotStates.waiting_health_token)
    await safe_callback_answer(callback)


@router.message(LogBotStates.waiting_health_token)
async def process_health_logbot_token(message: types.Message, state: FSMContext):
    from database.crud import save_setting
    from database.models import SessionLocal
    token = (message.text or '').strip()
    db = SessionLocal()
    try:
        save_setting(db, "health_log_bot_token", token)
    finally:
        db.close()
    await state.clear()
    await message.answer("✅ Токен health-бота аккаунтов сохранён", reply_markup=logbot_menu())


@router.callback_query(F.data == "logbot_health_set_chatid")
async def logbot_health_set_chatid(callback: types.CallbackQuery, state: FSMContext):
    await safe_edit_text(callback.message, 
        "🩺 Введите Chat ID для health-бота аккаунтов.",
        reply_markup=back_to_logbot()
    )
    await state.set_state(LogBotStates.waiting_health_chat_id)
    await safe_callback_answer(callback)


@router.message(LogBotStates.waiting_health_chat_id)
async def process_health_logbot_chatid(message: types.Message, state: FSMContext):
    from database.crud import save_setting
    from database.models import SessionLocal
    chat_id = (message.text or '').strip()
    db = SessionLocal()
    try:
        save_setting(db, "health_log_chat_id", chat_id)
    finally:
        db.close()
    await state.clear()
    await message.answer("✅ Chat ID health-бота аккаунтов сохранён", reply_markup=logbot_menu())


@router.callback_query(F.data == "logbot_show")
async def logbot_show(callback: types.CallbackQuery):
    from database.crud import get_setting
    from database.models import SessionLocal
    db = SessionLocal()
    try:
        task_token = get_setting(db, "task_log_bot_token") or get_setting(db, "log_bot_token")
        task_chat = get_setting(db, "task_log_chat_id") or get_setting(db, "log_chat_id")
        health_token = get_setting(db, "health_log_bot_token")
        health_chat = get_setting(db, "health_log_chat_id")
    finally:
        db.close()
    await safe_edit_text(callback.message, 
        _logbot_status_text(task_token, task_chat, health_token, health_chat),
        reply_markup=back_to_logbot()
    )
    await safe_callback_answer(callback)
# ========== OPENAI НАСТРОЙКИ ==========
@router.callback_query(F.data == "settings_openai")
async def settings_openai(callback: types.CallbackQuery):
    from database.crud import get_setting
    from database.models import SessionLocal
    
    db = SessionLocal()
    api_key = get_setting(db, "openai_api_key")
    prompt_id = get_setting(db, "openai_prompt_id")
    db.close()
    
    key_status = "✅ установлен" if api_key else "❌ не установлен"
    prompt_status = "✅ установлен" if prompt_id else "❌ не установлен"
    
    text = f"""🤖 Настройки OpenAI

Статус:
🔑 API Key: {key_status}
📝 StorePromp ID: {prompt_status}

Выберите параметр для настройки:
• API-ключ - ключ доступа к OpenAI API
• AI-промпт - основной текст инструкции для нейронки
• StorePromp ID - необязательная пометка ID промпта из OpenAI Dashboard
• Первое сообщение - подсказка для генерации первого сообщения"""
    
    await safe_edit_text(callback.message, text, reply_markup=openai_menu())
    await safe_callback_answer(callback)

@router.callback_query(F.data == "openai_set_key")
async def openai_set_key(callback: types.CallbackQuery, state: FSMContext):
    await safe_edit_text(callback.message, 
        "🔑 Введите OpenAI API ключ\n\n"
        "Формат: sk-proj-...\n\n"
        "Получить ключ можно в OpenAI Dashboard:\n"
        "https://platform.openai.com/api-keys",
        reply_markup=back_to_openai()
    )
    await state.set_state(OpenAIStates.waiting_api_key)
    await safe_callback_answer(callback)

@router.message(OpenAIStates.waiting_api_key)
async def process_openai_key(message: types.Message, state: FSMContext):
    from database.crud import save_setting
    from database.models import SessionLocal
    
    api_key = message.text.strip()
    
    db = SessionLocal()
    save_setting(db, "openai_api_key", api_key)
    db.close()
    
    masked = f"{api_key[:20]}...{api_key[-10:]}" if len(api_key) > 30 else api_key
    await message.answer(f"✅ API ключ сохранен!\n\n`{masked}`", parse_mode="Markdown")
    await state.clear()
    
    await message.answer("🤖 Настройки OpenAI", reply_markup=openai_menu())

@router.callback_query(F.data == "openai_set_prompt")
async def openai_set_prompt(callback: types.CallbackQuery, state: FSMContext):
    await safe_edit_text(callback.message, 
        "📝 Введите StorePromp ID\n\n"
        "Создать промпт можно в OpenAI Dashboard:\n"
        "https://platform.openai.com/prompts",
        reply_markup=back_to_openai()
    )
    await state.set_state(OpenAIStates.waiting_prompt_id)
    await safe_callback_answer(callback)

@router.message(OpenAIStates.waiting_prompt_id)
async def process_openai_prompt(message: types.Message, state: FSMContext):
    from database.crud import save_setting
    from database.models import SessionLocal
    
    prompt_id = message.text.strip()
    
    db = SessionLocal()
    save_setting(db, "openai_prompt_id", prompt_id)
    db.close()
    
    await message.answer(f"✅ StorePromp ID сохранен!\n\n`{prompt_id}`", parse_mode="Markdown")
    await state.clear()
    await message.answer("🤖 Настройки OpenAI", reply_markup=openai_menu())

@router.callback_query(F.data == "openai_set_version")
async def openai_set_version(callback: types.CallbackQuery, state: FSMContext):
    await safe_edit_text(callback.message, 
        "🔄 Введите версию промпта\n\n"
        "Например: 1 или 2\n"
        "Оставьте пустым для использования последней версии",
        reply_markup=back_to_openai()
    )
    await state.set_state(OpenAIStates.waiting_prompt_version)
    await safe_callback_answer(callback)

@router.message(OpenAIStates.waiting_prompt_version)
async def process_openai_version(message: types.Message, state: FSMContext):
    from database.crud import save_setting
    from database.models import SessionLocal
    
    version = message.text.strip()
    
    db = SessionLocal()
    save_setting(db, "openai_prompt_version", version)
    db.close()
    
    await message.answer(f"✅ Версия промпта сохранена: {version}")
    await state.clear()
    await message.answer("🤖 Настройки OpenAI", reply_markup=openai_menu())

@router.callback_query(F.data == "openai_set_vector")
async def openai_set_vector(callback: types.CallbackQuery, state: FSMContext):
    await safe_edit_text(callback.message, 
        "📚 Введите Vector Store ID\n\n"
        "Используется для RAG FileSearch",
        reply_markup=back_to_openai()
    )
    await state.set_state(OpenAIStates.waiting_vector_store)
    await safe_callback_answer(callback)

@router.message(OpenAIStates.waiting_vector_store)
async def process_openai_vector(message: types.Message, state: FSMContext):
    from database.crud import save_setting
    from database.models import SessionLocal
    
    vector_id = message.text.strip()
    
    db = SessionLocal()
    save_setting(db, "openai_vector_store", vector_id)
    db.close()
    
    await message.answer(f"✅ Vector Store ID сохранен!")
    await state.clear()
    await message.answer("🤖 Настройки OpenAI", reply_markup=openai_menu())

@router.callback_query(F.data == "openai_set_firstmsg")
async def openai_set_firstmsg(callback: types.CallbackQuery, state: FSMContext):
    await safe_edit_text(callback.message, 
        "💬 Введите первое сообщение (приветствие)\n\n"
        "Пример:\n"
        "Привет! Меня зовут Анна. Я специалист компании...",
        reply_markup=back_to_openai()
    )
    await state.set_state(OpenAIStates.waiting_first_message)
    await safe_callback_answer(callback)

@router.message(OpenAIStates.waiting_first_message)
async def process_openai_firstmsg(message: types.Message, state: FSMContext):
    from database.crud import save_setting
    from database.models import SessionLocal
    
    first_msg = message.text.strip()
    
    db = SessionLocal()
    save_setting(db, "openai_first_message", first_msg)
    db.close()
    
    await message.answer(f"✅ Первое сообщение сохранено!\n\n{first_msg[:100]}...")
    await state.clear()
    await message.answer("🤖 Настройки OpenAI", reply_markup=openai_menu())

@router.callback_query(F.data == "openai_show")
async def openai_show(callback: types.CallbackQuery):
    from database.crud import get_setting
    from database.models import SessionLocal
    
    db = SessionLocal()
    api_key = get_setting(db, "openai_api_key") or "не установлен"
    prompt_id = get_setting(db, "openai_prompt_id") or "не установлен"
    version = get_setting(db, "openai_prompt_version") or "не установлена"
    vector = get_setting(db, "openai_vector_store") or "не установлен"
    first_msg = get_setting(db, "openai_first_message") or "не установлено"
    prompt_text = get_setting(db, "openai_prompt_text") or ""
    db.close()
    
    if api_key != "не установлен" and len(api_key) > 30:
        api_key = f"{api_key[:20]}...{api_key[-10:]}"
    
    text = f"""📊 Текущие настройки OpenAI

🔑 API Key: {api_key}
📝 StorePromp ID: {prompt_id}
🔄 Версия: {version}
📚 Vector Store ID: {vector}
🧠 AI-промпт: {len(prompt_text)} символов\n💬 Первое сообщение: {first_msg[:50] if first_msg != "не установлено" else first_msg}..."""
    
    await safe_edit_text(callback.message, text, reply_markup=back_to_openai())
    await safe_callback_answer(callback)


# ========== FOLLOW-UP НАСТРОЙКИ ==========
def followup_menu(enabled: str = '1'):
    builder = InlineKeyboardBuilder()
    enabled_norm = str(enabled).lower()
    toggle_text = '🔴 Выключить follow-up' if enabled_norm not in {'0', 'false', 'off', 'выкл'} else '🟢 Включить follow-up'
    builder.add(
        types.InlineKeyboardButton(text=toggle_text, callback_data='followup_toggle'),
        types.InlineKeyboardButton(text='⏱ Задержка', callback_data='followup_set_delay'),
        types.InlineKeyboardButton(text='🔁 Лимит сообщений', callback_data='followup_set_max'),
        types.InlineKeyboardButton(text='📊 Показать настройки', callback_data='settings_followup'),
        types.InlineKeyboardButton(text='🔙 Назад', callback_data='settings'),
    )
    builder.adjust(1)
    return builder.as_markup()


@router.callback_query(F.data == 'settings_followup')
async def settings_followup(callback: types.CallbackQuery):
    from database.crud import get_setting, save_setting
    from database.models import SessionLocal
    db = SessionLocal()
    try:
        enabled = get_setting(db, 'followup_enabled')
        if enabled is None:
            enabled = '1'
            save_setting(db, 'followup_enabled', enabled)
        delay = get_setting(db, 'followup_delay_minutes') or '180'
        max_count = get_setting(db, 'followup_max_count') or '2'
    finally:
        db.close()

    status = '✅ включён' if str(enabled).lower() not in {'0', 'false', 'off', 'выкл'} else '❌ выключен'
    text = (
        '⏰ Follow-up настройки\n\n'
        f'Статус: {status}\n'
        f'Задержка: {delay} мин.\n'
        f'Максимум follow-up: {max_count}\n\n'
        'Follow-up отправляется только если последнее сообщение было от бота, а пользователь после этого не ответил.'
    )
    await safe_edit_text(callback.message, text, reply_markup=followup_menu(enabled))
    await safe_callback_answer(callback)


@router.callback_query(F.data == 'followup_toggle')
async def followup_toggle(callback: types.CallbackQuery):
    from database.crud import get_setting, save_setting
    from database.models import SessionLocal
    db = SessionLocal()
    try:
        current = get_setting(db, 'followup_enabled') or '1'
        new_value = '0' if str(current).lower() not in {'0', 'false', 'off', 'выкл'} else '1'
        save_setting(db, 'followup_enabled', new_value)
    finally:
        db.close()
    await settings_followup(callback)


@router.callback_query(F.data == 'followup_set_delay')
async def followup_set_delay(callback: types.CallbackQuery, state: FSMContext):
    await safe_edit_text(callback.message, 
        '⏱ Введите задержку follow-up в минутах.\n\nНапример: 60, 120 или 180',
        reply_markup=followup_menu('1')
    )
    await state.set_state(FollowUpStates.waiting_delay)
    await safe_callback_answer(callback)


@router.message(FollowUpStates.waiting_delay)
async def process_followup_delay(message: types.Message, state: FSMContext):
    from database.crud import save_setting
    from database.models import SessionLocal
    value = (message.text or '').strip()
    if not value.isdigit() or int(value) < 1:
        await message.answer('❌ Введите число минут, например 180')
        return
    db = SessionLocal()
    try:
        save_setting(db, 'followup_delay_minutes', value)
    finally:
        db.close()
    await state.clear()
    await message.answer(f'✅ Задержка follow-up сохранена: {value} мин.')


@router.callback_query(F.data == 'followup_set_max')
async def followup_set_max(callback: types.CallbackQuery, state: FSMContext):
    await safe_edit_text(callback.message, 
        '🔁 Введите максимум follow-up сообщений на контакт.\n\nНапример: 1, 2 или 3',
        reply_markup=followup_menu('1')
    )
    await state.set_state(FollowUpStates.waiting_max_count)
    await safe_callback_answer(callback)


@router.message(FollowUpStates.waiting_max_count)
async def process_followup_max(message: types.Message, state: FSMContext):
    from database.crud import save_setting
    from database.models import SessionLocal
    value = (message.text or '').strip()
    if not value.isdigit() or int(value) < 1:
        await message.answer('❌ Введите число, например 2')
        return
    db = SessionLocal()
    try:
        save_setting(db, 'followup_max_count', value)
    finally:
        db.close()
    await state.clear()
    await message.answer(f'✅ Лимит follow-up сохранён: {value}')


# ========== ЛИМИТЫ И РАБОЧЕЕ ВРЕМЯ ==========
def limits_menu():
    builder = InlineKeyboardBuilder()
    builder.add(
        types.InlineKeyboardButton(text='🕙 Начало рабочего окна', callback_data='limits_set_work_start'),
        types.InlineKeyboardButton(text='🕗 Конец рабочего окна', callback_data='limits_set_work_end'),
        types.InlineKeyboardButton(text='⏱ Мин. задержка', callback_data='limits_set_delay_min'),
        types.InlineKeyboardButton(text='⏱ Макс. задержка', callback_data='limits_set_delay_max'),
        types.InlineKeyboardButton(text='📅 Дневной лимит на аккаунт', callback_data='limits_set_daily'),
        types.InlineKeyboardButton(text='🔙 Назад', callback_data='settings'),
    )
    builder.adjust(1)
    return builder.as_markup()


def _is_hhmm(value: str) -> bool:
    try:
        h, m = [int(x) for x in value.split(':', 1)]
        return 0 <= h <= 23 and 0 <= m <= 59
    except Exception:
        return False


@router.callback_query(F.data == 'settings_limits')
async def settings_limits(callback: types.CallbackQuery):
    from database.crud import get_setting, save_setting
    from database.models import SessionLocal
    db = SessionLocal()
    try:
        defaults = {
            'work_hours_start': '10:00',
            'work_hours_end': '20:00',
            'limit_delay_min': '8',
            'limit_delay_max': '25',
            'limit_daily_per_account': '80',
        }
        values = {}
        for k, default in defaults.items():
            values[k] = get_setting(db, k) or default
            if get_setting(db, k) is None:
                save_setting(db, k, default)
    finally:
        db.close()
    text = (
        '🛡 Лимиты и рабочее время\n\n'
        f"Рабочее окно: {values['work_hours_start']} — {values['work_hours_end']}\n"
        f"Задержка между отправками: {values['limit_delay_min']}–{values['limit_delay_max']} сек.\n"
        f"Дневной лимит на аккаунт: {values['limit_daily_per_account']} сообщений\n\n"
        'Эти настройки нужны для аккуратной нагрузки и чтобы задачи не конфликтовали.'
    )
    await safe_edit_text(callback.message, text, reply_markup=limits_menu())
    await safe_callback_answer(callback)


async def _ask_limit(callback, state, text, target_state):
    await safe_edit_text(callback.message, text, reply_markup=limits_menu())
    await state.set_state(target_state)
    await safe_callback_answer(callback)


@router.callback_query(F.data == 'limits_set_work_start')
async def limits_set_work_start(callback: types.CallbackQuery, state: FSMContext):
    await _ask_limit(callback, state, 'Введите начало рабочего окна в формате HH:MM, например 10:00', LimitStates.waiting_work_start)


@router.callback_query(F.data == 'limits_set_work_end')
async def limits_set_work_end(callback: types.CallbackQuery, state: FSMContext):
    await _ask_limit(callback, state, 'Введите конец рабочего окна в формате HH:MM, например 20:00', LimitStates.waiting_work_end)


@router.callback_query(F.data == 'limits_set_delay_min')
async def limits_set_delay_min(callback: types.CallbackQuery, state: FSMContext):
    await _ask_limit(callback, state, 'Введите минимальную задержку между отправками в секундах, например 8', LimitStates.waiting_delay_min)


@router.callback_query(F.data == 'limits_set_delay_max')
async def limits_set_delay_max(callback: types.CallbackQuery, state: FSMContext):
    await _ask_limit(callback, state, 'Введите максимальную задержку между отправками в секундах, например 25', LimitStates.waiting_delay_max)


@router.callback_query(F.data == 'limits_set_daily')
async def limits_set_daily(callback: types.CallbackQuery, state: FSMContext):
    await _ask_limit(callback, state, 'Введите дневной лимит сообщений на один аккаунт, например 80', LimitStates.waiting_daily_limit)


async def _save_limit(message: types.Message, state: FSMContext, key: str, value: str, validate_hhmm=False):
    from database.crud import save_setting
    from database.models import SessionLocal
    value = (value or '').strip()
    if validate_hhmm:
        if not _is_hhmm(value):
            await message.answer('❌ Нужен формат HH:MM, например 10:00')
            return
    else:
        if not value.isdigit() or int(value) < 1:
            await message.answer('❌ Введите положительное число')
            return
    db = SessionLocal()
    try:
        save_setting(db, key, value)
    finally:
        db.close()
    await state.clear()
    await message.answer(f'✅ Настройка сохранена: {value}')


@router.message(LimitStates.waiting_work_start)
async def process_work_start(message: types.Message, state: FSMContext):
    await _save_limit(message, state, 'work_hours_start', message.text, validate_hhmm=True)


@router.message(LimitStates.waiting_work_end)
async def process_work_end(message: types.Message, state: FSMContext):
    await _save_limit(message, state, 'work_hours_end', message.text, validate_hhmm=True)


@router.message(LimitStates.waiting_delay_min)
async def process_delay_min(message: types.Message, state: FSMContext):
    await _save_limit(message, state, 'limit_delay_min', message.text)


@router.message(LimitStates.waiting_delay_max)
async def process_delay_max(message: types.Message, state: FSMContext):
    await _save_limit(message, state, 'limit_delay_max', message.text)


@router.message(LimitStates.waiting_daily_limit)
async def process_daily_limit(message: types.Message, state: FSMContext):
    await _save_limit(message, state, 'limit_daily_per_account', message.text)
