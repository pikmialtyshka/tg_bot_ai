from aiogram import Router, F, types
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.utils.keyboard import InlineKeyboardBuilder
import aiofiles
import os
import json

router = Router()
account_manager = None
task_runner = None

async def safe_edit_message(message, text, reply_markup=None):
    try:
        await message.edit_text(text, reply_markup=reply_markup)
    except TelegramBadRequest as e:
        msg = str(e).lower()
        if 'message is not modified' in msg:
            return
        raise

async def safe_answer(callback: types.CallbackQuery, *args, **kwargs):
    try:
        await callback.answer(*args, **kwargs)
    except TelegramBadRequest as e:
        msg = str(e).lower()
        if 'query is too old' in msg or 'query id is invalid' in msg or 'response timeout expired' in msg:
            return
        raise

class TaskStates(StatesGroup):
    waiting_accounts = State()
    waiting_recipients = State()
    waiting_confirm = State()


def tasks_menu():
    builder = InlineKeyboardBuilder()
    builder.row(types.InlineKeyboardButton(text='🚀 Новая AI-задача', callback_data='task_create'))
    builder.row(types.InlineKeyboardButton(text='📋 Мои задачи', callback_data='task_list'))
    builder.row(
        types.InlineKeyboardButton(text='⏸ Пауза очереди', callback_data='task_queue_pause'),
        types.InlineKeyboardButton(text='▶️ Продолжить очередь', callback_data='task_queue_resume'),
    )
    builder.row(types.InlineKeyboardButton(text='📊 Очередь задач', callback_data='task_queue_status'))
    builder.row(
        types.InlineKeyboardButton(text='⏹ Остановить активные', callback_data='task_stop_all'),
        types.InlineKeyboardButton(text='🧹 Очистить завершённые', callback_data='task_clear_finished'),
    )
    builder.row(types.InlineKeyboardButton(text='🗑 Сбросить список задач', callback_data='task_clear_all'))
    builder.row(types.InlineKeyboardButton(text='🔙 Назад', callback_data='back'))
    return builder.as_markup()


def back_to_tasks():
    builder = InlineKeyboardBuilder()
    builder.add(types.InlineKeyboardButton(text='🔙 Назад', callback_data='new_task'))
    return builder.as_markup()


def accounts_keyboard(active_accounts, selected=None):
    selected = selected or []
    builder = InlineKeyboardBuilder()
    for p in active_accounts:
        mark = '✅ ' if p in selected else ''
        builder.add(types.InlineKeyboardButton(text=f'{mark}📱 {p}', callback_data=f'task_acc_{p}'))
    builder.add(types.InlineKeyboardButton(text='✅ Выбрать все', callback_data='task_acc_all'))
    builder.add(types.InlineKeyboardButton(text='▶️ Продолжить', callback_data='task_acc_done'))
    builder.add(types.InlineKeyboardButton(text='🔙 Назад', callback_data='new_task'))
    builder.adjust(1)
    return builder.as_markup()


def build_tasks_list_markup(tasks):
    builder = InlineKeyboardBuilder()
    for task in tasks[:20]:
        status_icon = {'running': '🟢', 'pending': '🟡', 'stopped': '⏹', 'failed': '🔴', 'completed': '✅'}.get(task.status, '⚪')
        builder.add(types.InlineKeyboardButton(text=f'{status_icon} Задача #{task.id}', callback_data=f'task_view_{task.id}'))
    builder.row(
        types.InlineKeyboardButton(text='⏹ Остановить активные', callback_data='task_stop_all'),
        types.InlineKeyboardButton(text='🧹 Очистить завершённые', callback_data='task_clear_finished'),
    )
    builder.row(types.InlineKeyboardButton(text='🗑 Сбросить список задач', callback_data='task_clear_all'))
    builder.row(types.InlineKeyboardButton(text='🔙 Назад', callback_data='new_task'))
    builder.adjust(1)
    return builder.as_markup()


def build_task_details_markup(task):
    builder = InlineKeyboardBuilder()
    if task.status in {'running', 'pending'}:
        builder.row(types.InlineKeyboardButton(text='⏹ Остановить задачу', callback_data=f'task_stop_{task.id}'))
    builder.row(types.InlineKeyboardButton(text='🗑 Удалить задачу', callback_data=f'task_delete_{task.id}'))
    builder.row(types.InlineKeyboardButton(text='📋 К списку задач', callback_data='task_list'))
    builder.row(types.InlineKeyboardButton(text='🔙 Назад', callback_data='new_task'))
    return builder.as_markup()


async def _show_task(callback: types.CallbackQuery, task):
    accounts = json.loads(task.accounts or '[]')
    recipients = json.loads(task.recipients or '[]')
    created = task.created_at.strftime('%d.%m.%Y %H:%M') if task.created_at else '-'
    text = (
        f'📌 AI-задача #{task.id}\n\n'
        f'Статус: {task.status}\n'
        f'Аккаунтов: {len(accounts)}\n'
        f'Получателей: {len(recipients)}\n'
        f'Отправлено: {task.sent_count}\n'
        f'Ошибок: {task.error_count}\n'
        f'Создана: {created}'
    )
    await safe_edit_message(callback.message, text, reply_markup=build_task_details_markup(task))


@router.callback_query(F.data == 'new_task')
async def new_task_handler(callback: types.CallbackQuery):
    await safe_edit_message(callback.message, '🚀 AI-задачи\n\nПервое сообщение, ответы и follow-up генерирует нейронка по OpenAI-настройкам.', reply_markup=tasks_menu())
    await safe_answer(callback)


@router.callback_query(F.data == 'task_create')
async def task_create(callback: types.CallbackQuery, state: FSMContext):
    active_accounts = account_manager.get_active_accounts() if account_manager else []
    if not active_accounts:
        await safe_edit_message(callback.message, '❌ Нет запущенных аккаунтов. Сначала запустите аккаунты в разделе 👥 Аккаунты.', reply_markup=back_to_tasks())
        await safe_answer(callback)
        return
    await state.update_data(selected_accounts=[])
    await safe_edit_message(
        callback.message,
        f'📱 Выберите аккаунты для AI-задачи\n\nДоступно: {len(active_accounts)}\nВыбрано: 0',
        reply_markup=accounts_keyboard(active_accounts, []),
    )
    await state.set_state(TaskStates.waiting_accounts)
    await safe_answer(callback)


@router.callback_query(F.data == 'task_acc_all')
async def task_select_all_accounts(callback: types.CallbackQuery, state: FSMContext):
    active_accounts = account_manager.get_active_accounts() if account_manager else []
    await state.update_data(selected_accounts=active_accounts.copy())
    await safe_edit_message(
        callback.message,
        f'📱 Выберите аккаунты для AI-задачи\n\nДоступно: {len(active_accounts)}\nВыбрано: {len(active_accounts)}',
        reply_markup=accounts_keyboard(active_accounts, active_accounts),
    )
    await safe_answer(callback)


@router.callback_query(F.data.startswith('task_acc_') & ~F.data.in_({'task_acc_all', 'task_acc_done'}))
async def task_toggle_account(callback: types.CallbackQuery, state: FSMContext):
    phone = callback.data.replace('task_acc_', '')
    data = await state.get_data()
    selected = data.get('selected_accounts', [])
    if phone in selected:
        selected.remove(phone)
    else:
        selected.append(phone)
    await state.update_data(selected_accounts=selected)
    active_accounts = account_manager.get_active_accounts() if account_manager else []
    await safe_edit_message(
        callback.message,
        f'📱 Выберите аккаунты для AI-задачи\n\nДоступно: {len(active_accounts)}\nВыбрано: {len(selected)}',
        reply_markup=accounts_keyboard(active_accounts, selected),
    )
    await safe_answer(callback)


@router.callback_query(F.data == 'task_acc_done')
async def task_accounts_done(callback: types.CallbackQuery, state: FSMContext):
    data = await state.get_data()
    selected = data.get('selected_accounts', [])
    if not selected:
        await safe_answer(callback, 'Выберите хотя бы один аккаунт', show_alert=True)
        return
    await safe_edit_message(callback.message, '📎 Отправьте список получателей\n\nМожно текстом: один получатель в строке. Также можно загрузить .txt.', reply_markup=back_to_tasks())
    await state.set_state(TaskStates.waiting_recipients)
    await safe_answer(callback)


@router.message(TaskStates.waiting_recipients)
async def task_recipients(message: types.Message, state: FSMContext):
    recipients = []
    if message.document:
        file = await message.bot.get_file(message.document.file_id)
        temp_file = f'temp_recipients_{message.from_user.id}.txt'
        await message.bot.download_file(file.file_path, temp_file)
        async with aiofiles.open(temp_file, 'r', encoding='utf-8') as f:
            recipients = [r.strip() for r in (await f.read()).split('\n') if r.strip()]
        os.remove(temp_file)
    else:
        recipients = [r.strip() for r in (message.text or '').strip().split('\n') if r.strip()]
    if not recipients:
        await message.answer('❌ Список получателей пуст', reply_markup=back_to_tasks())
        return
    await state.update_data(recipients=recipients)
    data = await state.get_data()
    await message.answer(
        f'✅ Проверьте AI-задачу:\n\nАккаунтов: {len(data.get("selected_accounts", []))}\nПолучателей: {len(recipients)}\n\nНейронка сама сгенерирует первое сообщение по OpenAI-настройкам.\n\nПодтвердить создание?',
        reply_markup=types.InlineKeyboardMarkup(inline_keyboard=[
            [types.InlineKeyboardButton(text='✅ Создать задачу', callback_data='task_confirm')],
            [types.InlineKeyboardButton(text='🔙 Назад', callback_data='new_task')],
        ])
    )
    await state.set_state(TaskStates.waiting_confirm)


@router.callback_query(F.data == 'task_confirm')
async def task_confirm(callback: types.CallbackQuery, state: FSMContext):
    from database.crud import create_task
    from database.models import SessionLocal
    data = await state.get_data()
    db = SessionLocal()
    try:
        task = create_task(db, data['selected_accounts'], data['recipients'])
    finally:
        db.close()
    started = await task_runner.start_task(task.id) if task_runner else False
    await state.clear()
    if started:
        await safe_edit_message(callback.message, f'✅ AI-задача #{task.id} создана и поставлена в очередь.', reply_markup=tasks_menu())
    else:
        await safe_edit_message(callback.message, f'⚠️ AI-задача #{task.id} создана, но не запустилась автоматически.', reply_markup=tasks_menu())
    await safe_answer(callback)



@router.callback_query(F.data == 'task_queue_pause')
async def task_queue_pause(callback: types.CallbackQuery):
    if task_runner:
        await task_runner.pause_queue()
    await safe_edit_message(callback.message, '⏸ Очередь задач поставлена на паузу. Текущая отправка завершит текущий шаг и остановится перед следующими получателями.', reply_markup=tasks_menu())
    await safe_answer(callback)


@router.callback_query(F.data == 'task_queue_resume')
async def task_queue_resume(callback: types.CallbackQuery):
    if task_runner:
        await task_runner.resume_queue()
    await safe_edit_message(callback.message, '▶️ Очередь задач продолжена.', reply_markup=tasks_menu())
    await safe_answer(callback)


@router.callback_query(F.data == 'task_queue_status')
async def task_queue_status(callback: types.CallbackQuery):
    from database.crud import get_task_queue_summary
    from database.models import SessionLocal
    runtime = task_runner.queue_status() if task_runner else {'paused': False, 'queued': [], 'running': []}
    db = SessionLocal()
    try:
        summary = get_task_queue_summary(db)
    finally:
        db.close()
    text = (
        '📊 Очередь задач\n\n'
        f"Режим: {'⏸ пауза' if runtime.get('paused') else '▶️ работает'}\n"
        f"Сейчас выполняются: {len(runtime.get('running', []))}\n"
        f"В очереди сейчас: {len(runtime.get('queued', []))}\n\n"
        f"running: {summary['running']}\n"
        f"queued: {summary['queued']}\n"
        f"pending: {summary['pending']}\n"
        f"stopped: {summary['stopped']}\n"
        f"completed: {summary['completed']}\n"
        f"failed: {summary['failed']}"
    )
    await safe_edit_message(callback.message, text, reply_markup=tasks_menu())
    await safe_answer(callback)


@router.callback_query(F.data == 'task_list')
async def task_list(callback: types.CallbackQuery):
    from database.crud import get_tasks
    from database.models import SessionLocal
    db = SessionLocal()
    try:
        tasks = get_tasks(db)
    finally:
        db.close()
    if not tasks:
        await safe_edit_message(callback.message, '📋 Список задач пуст.', reply_markup=tasks_menu())
    else:
        lines = ['📋 Мои AI-задачи\n']
        for task in tasks[:20]:
            lines.append(f'#{task.id} — {task.status} | отправлено: {task.sent_count} | ошибок: {task.error_count}')
        await safe_edit_message(callback.message, '\n'.join(lines), reply_markup=build_tasks_list_markup(tasks))
    await safe_answer(callback)


@router.callback_query(F.data.startswith('task_view_'))
async def task_view(callback: types.CallbackQuery):
    from database.crud import get_task
    from database.models import SessionLocal
    task_id = int(callback.data.split('_')[-1])
    db = SessionLocal()
    try:
        task = get_task(db, task_id)
    finally:
        db.close()
    if not task:
        await safe_answer(callback, 'Задача не найдена', show_alert=True)
        return
    await _show_task(callback, task)
    await safe_answer(callback)


@router.callback_query(F.data.startswith('task_stop_') & ~F.data.in_({'task_stop_all'}))
async def task_stop(callback: types.CallbackQuery):
    from database.crud import get_task, update_task_status
    from database.models import SessionLocal
    task_id = int(callback.data.split('_')[-1])
    stopped = await task_runner.stop_task(task_id) if task_runner else False
    if not stopped:
        db = SessionLocal()
        try:
            update_task_status(db, task_id, 'stopped')
        finally:
            db.close()
    db = SessionLocal()
    try:
        task = get_task(db, task_id)
    finally:
        db.close()
    if task:
        await _show_task(callback, task)
    await safe_answer(callback, 'Задача остановлена')


@router.callback_query(F.data == 'task_stop_all')
async def task_stop_all(callback: types.CallbackQuery):
    from database.crud import get_tasks, update_task_status
    from database.models import SessionLocal
    stopped_count = 0
    db = SessionLocal()
    try:
        tasks = [t for t in get_tasks(db) if t.status in {'running', 'pending'}]
        for task in tasks:
            stopped = await task_runner.stop_task(task.id) if task_runner else False
            if not stopped:
                update_task_status(db, task.id, 'stopped')
            stopped_count += 1
    finally:
        db.close()
    await safe_edit_message(callback.message, f'⏹ Остановлено активных задач: {stopped_count}', reply_markup=tasks_menu())
    await safe_answer(callback)


@router.callback_query(F.data == 'task_clear_finished')
async def task_clear_finished(callback: types.CallbackQuery):
    from database.crud import delete_finished_tasks
    from database.models import SessionLocal
    db = SessionLocal()
    try:
        count = delete_finished_tasks(db)
    finally:
        db.close()
    await safe_edit_message(callback.message, f'🧹 Завершённые задачи очищены: {count}', reply_markup=tasks_menu())
    await safe_answer(callback)


@router.callback_query(F.data == 'task_clear_all')
async def task_clear_all(callback: types.CallbackQuery):
    builder = InlineKeyboardBuilder()
    builder.row(types.InlineKeyboardButton(text='Да, сбросить всё', callback_data='task_clear_all_confirm'))
    builder.row(types.InlineKeyboardButton(text='🔙 Назад', callback_data='new_task'))
    await safe_edit_message(callback.message, '⚠️ Сбросить весь список задач? Активные задачи будут остановлены.', reply_markup=builder.as_markup())
    await safe_answer(callback)


@router.callback_query(F.data == 'task_clear_all_confirm')
async def task_clear_all_confirm(callback: types.CallbackQuery):
    from database.crud import get_tasks, clear_tasks
    from database.models import SessionLocal
    db = SessionLocal()
    try:
        tasks = get_tasks(db)
        for task in tasks:
            await task_runner.stop_task(task.id) if task_runner else None
        count = clear_tasks(db)
    finally:
        db.close()
    await safe_edit_message(callback.message, f'🗑 Список задач сброшен. Удалено: {count}', reply_markup=tasks_menu())
    await safe_answer(callback)


@router.callback_query(F.data.startswith('task_delete_'))
async def task_delete(callback: types.CallbackQuery):
    from database.crud import delete_task
    from database.models import SessionLocal
    task_id = int(callback.data.split('_')[-1])
    await task_runner.stop_task(task_id) if task_runner else None
    db = SessionLocal()
    try:
        ok = delete_task(db, task_id)
    finally:
        db.close()
    await safe_edit_message(callback.message, '🗑 Задача удалена.' if ok else '❌ Задача не найдена.', reply_markup=tasks_menu())
    await safe_answer(callback)
