from contextlib import suppress
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError


def _old_callback(exc: Exception) -> bool:
    msg = str(exc).lower()
    return 'query is too old' in msg or 'query id is invalid' in msg or 'response timeout expired' in msg


async def safe_callback_answer(callback, text=None, show_alert=False):
    try:
        if text is None:
            await callback.answer()
        else:
            await callback.answer(text, show_alert=show_alert)
        return True
    except TelegramBadRequest as e:
        if not _old_callback(e):
            print(f'⚠️ callback answer BadRequest: {e}')
        return False
    except TelegramNetworkError as e:
        print(f'⚠️ callback answer network error: {e}')
        return False
    except Exception as e:
        print(f'⚠️ callback answer error: {e}')
        return False


async def safe_edit_text(message, text, reply_markup=None, **kwargs):
    try:
        await message.edit_text(text, reply_markup=reply_markup, **kwargs)
        return True
    except TelegramBadRequest as e:
        msg = str(e).lower()
        if 'message is not modified' in msg:
            return False
        if 'message to edit not found' in msg or "message can't be edited" in msg:
            with suppress(Exception):
                await message.answer(text, reply_markup=reply_markup, **kwargs)
            return False
        print(f'⚠️ edit_text BadRequest: {e}')
        return False
    except TelegramNetworkError as e:
        print(f'⚠️ edit_text network error: {e}')
        return False
    except Exception as e:
        print(f'⚠️ edit_text error: {e}')
        return False


async def safe_send_message(message, text, reply_markup=None, **kwargs):
    try:
        await message.answer(text, reply_markup=reply_markup, **kwargs)
        return True
    except TelegramNetworkError as e:
        print(f'⚠️ send_message network error: {e}')
        return False
    except TelegramBadRequest as e:
        print(f'⚠️ send_message BadRequest: {e}')
        return False
    except Exception as e:
        print(f'⚠️ send_message error: {e}')
        return False
