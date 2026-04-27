from datetime import datetime
from aiogram import Bot
from config import (
    TASK_LOG_BOT_TOKEN,
    TASK_LOG_CHAT_ID,
    HEALTH_LOG_BOT_TOKEN,
    HEALTH_LOG_CHAT_ID,
    LOG_BOT_TOKEN,
    LOG_CHAT_ID,
)

_bots = {}
_bot_tokens = {}
_last_errors = {}


def _get_db_setting(key: str):
    try:
        from database.models import SessionLocal
        from database.crud import get_setting
        db = SessionLocal()
        try:
            return get_setting(db, key)
        finally:
            db.close()
    except Exception:
        return None


def _is_placeholder(value) -> bool:
    if value is None:
        return True
    text = str(value).strip()
    return not text or text.startswith('PASTE_') or text.lower() in {'none', 'null', 'не установлен'}


def _current_log_config(channel: str):
    """channel: task | health"""
    if channel == 'health':
        token = _get_db_setting('health_log_bot_token') or HEALTH_LOG_BOT_TOKEN
        chat_id = _get_db_setting('health_log_chat_id') or HEALTH_LOG_CHAT_ID
    else:
        token = _get_db_setting('task_log_bot_token') or TASK_LOG_BOT_TOKEN or _get_db_setting('log_bot_token') or LOG_BOT_TOKEN
        chat_id = _get_db_setting('task_log_chat_id') or TASK_LOG_CHAT_ID or _get_db_setting('log_chat_id') or LOG_CHAT_ID
    return token, chat_id


def _get_bot(channel: str):
    token, _ = _current_log_config(channel)
    if _is_placeholder(token):
        return None
    if _bots.get(channel) is None or _bot_tokens.get(channel) != token:
        try:
            _bots[channel] = Bot(token=token)
            _bot_tokens[channel] = token
        except Exception as e:
            print(f'📝 {channel.upper()} LOG BOT INIT ERROR: {e}')
            _bots[channel] = None
            _bot_tokens[channel] = None
    return _bots.get(channel)


async def _send(channel: str, account: str, text: str):
    now = datetime.now().strftime('%d.%m.%Y %H:%M:%S')
    prefix = '🩺 HEALTH' if channel == 'health' else '📋 TASK'
    message = f'{prefix}\n👤 Аккаунт: {account}\n\nℹ️ [{now}] {text}\n'

    bot = _get_bot(channel)
    _, chat_id = _current_log_config(channel)

    if not bot or _is_placeholder(chat_id):
        print(f'📝 {channel.upper()} LOG: [{account}] {text}')
        return

    try:
        if isinstance(chat_id, str) and chat_id.lstrip('-').isdigit():
            chat_id = int(chat_id)
        await bot.send_message(chat_id, message)
        _last_errors[channel] = None
        return
    except Exception as e:
        error_text = str(e)
        if _last_errors.get(channel) != error_text:
            print(f'📝 {channel.upper()} LOG SEND ERROR: {e}')
            _last_errors[channel] = error_text

    print(f'📝 {channel.upper()} LOG: [{account}] {text}')


async def log_task(account, text):
    await _send('task', str(account), text)


async def log_health(account, health_status: str, reason: str = ''):
    icon = '✅' if health_status in {'active', 'ok', 'started'} else '🚫' if health_status in {'stopped', 'auto_stopped'} else '⚠️'
    text = f'{icon} Health: {health_status}'
    if reason:
        text += f'\nПричина: {reason}'
    await _send('health', str(account), text)


async def log_health_text(account, text: str):
    await _send('health', str(account), text)


# Backward compatibility: старый log() теперь считается логом задач.
async def log(account, text):
    await log_task(account, text)
