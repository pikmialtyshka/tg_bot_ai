from datetime import datetime
from pathlib import Path
import zipfile

from aiogram import Router, F, types
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.exceptions import TelegramBadRequest

from database.models import SessionLocal
from database.crud import (
    get_contacts_page_filtered,
    get_contact_by_id,
    get_dialog_messages_page,
    get_all_dialog_messages,
    get_contact_stats,
    get_all_contacts_filtered,
    set_contact_manual_mode,
)
from services.excel_crm import ExcelCRMService

router = Router()
PER_PAGE = 15
DIALOGS_PER_PAGE = 12
EXPORTS_DIR = Path('exports')

STATUS_ICONS = {
    'согласился': '🟢',
    'отказался': '🔴',
    'не ответил': '🟡',
    'новый': '⚪',
}

STATUS_FILTERS = {
    'agreed': 'согласился',
    'declined': 'отказался',
    'noresponse': 'не ответил',
    'new': 'новый',
}

class ContactStates(StatesGroup):
    waiting_search = State()
    waiting_manual_reply = State()


def _safe_name(contact):
    full_name = ' '.join(part for part in [contact.first_name, contact.last_name] if part).strip()
    return full_name or '-'


def _safe_username(contact):
    return f'@{contact.username}' if contact.username else str(contact.user_id)

async def _safe_edit(message, text, reply_markup=None):
    try:
        await message.edit_text(text, reply_markup=reply_markup)
    except TelegramBadRequest as e:
        if 'message is not modified' in str(e).lower():
            return
        raise

async def _safe_answer(callback, *args, **kwargs):
    try:
        await callback.answer(*args, **kwargs)
    except TelegramBadRequest:
        pass


def _contacts_buttons(builder: InlineKeyboardBuilder):
    builder.row(
        types.InlineKeyboardButton(text='🔎 Поиск', callback_data='contacts_search'),
        types.InlineKeyboardButton(text='🎚 Фильтры', callback_data='contacts_filters'),
    )
    builder.row(types.InlineKeyboardButton(text='📊 Статистика', callback_data='contacts_stats'))
    builder.row(
        types.InlineKeyboardButton(text='📤 Excel CRM', callback_data='contacts_export_excel'),
        types.InlineKeyboardButton(text='🗂 Все диалоги ZIP', callback_data='contacts_export_all_dialogs'),
    )
    builder.row(types.InlineKeyboardButton(text='🔙 Назад', callback_data='back'))


async def _render_contacts(callback: types.CallbackQuery, page: int = 1, status: str = None, query: str = None):
    db = SessionLocal()
    try:
        contacts, total_pages = get_contacts_page_filtered(db, page=page, per_page=PER_PAGE, status=status, query=query)
    finally:
        db.close()

    builder = InlineKeyboardBuilder()
    title_bits = []
    if status:
        title_bits.append(f'статус: {status}')
    if query:
        title_bits.append(f'поиск: {query}')
    suffix = f" ({', '.join(title_bits)})" if title_bits else ''

    if not contacts:
        _contacts_buttons(builder)
        await _safe_edit(callback.message, f'📒 Контакты пока пусты{suffix}.', reply_markup=builder.as_markup())
        await _safe_answer(callback)
        return

    text = f"📒 Контакты CRM{suffix} ({page}/{total_pages})\n\n"
    for contact in contacts:
        icon = STATUS_ICONS.get(contact.status, '⚪')
        label = getattr(contact, 'ai_label', None) or contact.status
        score = getattr(contact, 'lead_score', 0) or 0
        manual = ' | ручной' if getattr(contact, 'manual_mode', False) else ''
        text += f"{icon} {_safe_username(contact)} — {_safe_name(contact)} — {contact.status} | {label} {score}/10{manual}\n"
        builder.row(types.InlineKeyboardButton(text=f'{icon} {_safe_username(contact)}', callback_data=f'contact_view_{contact.id}'))

    nav = []
    base = f'contacts_filter_page_{status or "all"}_{query or "none"}_'
    if page > 1:
        nav.append(types.InlineKeyboardButton(text='⬅️', callback_data=f'{base}{page-1}'))
    nav.append(types.InlineKeyboardButton(text=f'{page}/{total_pages}', callback_data='ignore'))
    if page < total_pages:
        nav.append(types.InlineKeyboardButton(text='➡️', callback_data=f'{base}{page+1}'))
    if nav:
        builder.row(*nav)
    _contacts_buttons(builder)
    await _safe_edit(callback.message, text[:4000], reply_markup=builder.as_markup())
    await _safe_answer(callback)


@router.callback_query(F.data == 'contacts')
async def contacts_list(callback: types.CallbackQuery, page: int = 1):
    await _render_contacts(callback, page=page)


@router.callback_query(F.data.startswith('contacts_page_'))
async def contacts_page(callback: types.CallbackQuery):
    page = int(callback.data.split('_')[-1])
    await _render_contacts(callback, page=page)


@router.callback_query(F.data == 'contacts_filters')
async def contacts_filters(callback: types.CallbackQuery):
    builder = InlineKeyboardBuilder()
    builder.row(types.InlineKeyboardButton(text='Все', callback_data='contacts'))
    builder.row(types.InlineKeyboardButton(text='🟢 Согласившиеся', callback_data='contacts_filter_agreed'))
    builder.row(types.InlineKeyboardButton(text='🔴 Отказавшиеся', callback_data='contacts_filter_declined'))
    builder.row(types.InlineKeyboardButton(text='🟡 Не ответили', callback_data='contacts_filter_noresponse'))
    builder.row(types.InlineKeyboardButton(text='⚪ Новые', callback_data='contacts_filter_new'))
    builder.row(types.InlineKeyboardButton(text='🔙 К контактам', callback_data='contacts'))
    await _safe_edit(callback.message, '🎚 Фильтры CRM', reply_markup=builder.as_markup())
    await _safe_answer(callback)


@router.callback_query(F.data.startswith('contacts_filter_') & ~F.data.startswith('contacts_filter_page_'))
async def contacts_filter(callback: types.CallbackQuery):
    key = callback.data.replace('contacts_filter_', '')
    await _render_contacts(callback, page=1, status=STATUS_FILTERS.get(key))


@router.callback_query(F.data.startswith('contacts_filter_page_'))
async def contacts_filter_page(callback: types.CallbackQuery):
    payload = callback.data.replace('contacts_filter_page_', '')
    status_key, query, page_s = payload.rsplit('_', 2)
    status = None if status_key == 'all' else status_key
    query = None if query == 'none' else query
    await _render_contacts(callback, page=int(page_s), status=status, query=query)


@router.callback_query(F.data == 'contacts_search')
async def contacts_search(callback: types.CallbackQuery, state: FSMContext):
    builder = InlineKeyboardBuilder()
    builder.row(types.InlineKeyboardButton(text='🔙 К контактам', callback_data='contacts'))
    await _safe_edit(callback.message, '🔎 Введите username, имя или user_id для поиска:', reply_markup=builder.as_markup())
    await state.set_state(ContactStates.waiting_search)
    await _safe_answer(callback)


@router.message(ContactStates.waiting_search)
async def contacts_search_text(message: types.Message, state: FSMContext):
    query = (message.text or '').strip()
    await state.clear()
    # показываем результат отдельным сообщением, чтобы не зависеть от старого callback
    db = SessionLocal()
    try:
        contacts, total_pages = get_contacts_page_filtered(db, page=1, per_page=PER_PAGE, query=query)
    finally:
        db.close()
    builder = InlineKeyboardBuilder()
    if contacts:
        text = f'🔎 Результаты поиска: {query}\n\n'
        for contact in contacts:
            icon = STATUS_ICONS.get(contact.status, '⚪')
            text += f'{icon} {_safe_username(contact)} — {_safe_name(contact)} — {contact.status}\n'
            builder.row(types.InlineKeyboardButton(text=f'{icon} {_safe_username(contact)}', callback_data=f'contact_view_{contact.id}'))
    else:
        text = f'🔎 По запросу "{query}" ничего не найдено.'
    builder.row(types.InlineKeyboardButton(text='🔙 К контактам', callback_data='contacts'))
    await message.answer(text[:4000], reply_markup=builder.as_markup())


@router.callback_query(F.data == 'contacts_stats')
async def contacts_stats(callback: types.CallbackQuery):
    db = SessionLocal()
    try:
        stats = get_contact_stats(db)
    finally:
        db.close()
    total = stats['total']; agreed = stats['agreed']; declined = stats['declined']; no_response = stats['no_response']
    def pct(value: int) -> float:
        return round((value / total) * 100, 2) if total else 0.0
    text = ('📊 Статистика CRM\n\n'
            f'Всего контактов: {total}\n\n'
            f'🟢 Согласился: {agreed} ({pct(agreed):.2f}%)\n'
            f'🔴 Отказался: {declined} ({pct(declined):.2f}%)\n'
            f'🟡 Не ответил: {no_response} ({pct(no_response):.2f}%)')
    builder = InlineKeyboardBuilder()
    builder.row(types.InlineKeyboardButton(text='📤 Скачать Excel CRM', callback_data='contacts_export_excel'))
    builder.row(types.InlineKeyboardButton(text='🔙 К контактам', callback_data='contacts'))
    await _safe_edit(callback.message, text, reply_markup=builder.as_markup())
    await _safe_answer(callback)


@router.callback_query(F.data == 'contacts_export_excel')
async def contacts_export_excel(callback: types.CallbackQuery):
    service = ExcelCRMService(); service.ensure_workbook()
    document = types.FSInputFile(service.FILE_PATH)
    await callback.message.answer_document(document=document, caption='📊 CRM-таблица')
    await _safe_answer(callback, 'Excel отправлен')


@router.callback_query(F.data == 'contacts_export_all_dialogs')
async def contacts_export_all_dialogs(callback: types.CallbackQuery):
    EXPORTS_DIR.mkdir(exist_ok=True)
    zip_path = EXPORTS_DIR / f'all_dialogs_{datetime.now().strftime("%Y%m%d_%H%M%S")}.zip'
    db = SessionLocal()
    try:
        contacts = get_all_contacts_filtered(db)
        with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
            for contact in contacts:
                messages = get_all_dialog_messages(db, contact.account_phone, contact.user_id)
                safe_username = (contact.username or str(contact.user_id)).replace('@', '').replace('/', '_')
                lines = [
                    'Выгрузка диалога',
                    f'Аккаунт: {contact.account_phone}',
                    f'Username: {_safe_username(contact)}',
                    f'Имя: {_safe_name(contact)}',
                    f'Статус: {contact.status}',
                    f'AI-метка: {getattr(contact, "ai_label", "")}',
                    f'Score: {getattr(contact, "lead_score", 0)}',
                    '', 'Диалог:', ''
                ]
                for item in messages:
                    who = 'Пользователь' if item.role == 'user' else 'Бот' if item.role == 'bot' else 'Система'
                    ts = item.created_at.strftime('%d.%m.%Y %H:%M:%S') if isinstance(item.created_at, datetime) else str(item.created_at)
                    lines.append(f'[{ts}] {who}: {item.text}')
                zf.writestr(f'{contact.id}_{safe_username}.txt', '\n'.join(lines))
    finally:
        db.close()
    await callback.message.answer_document(types.FSInputFile(zip_path), caption='🗂 Все диалоги ZIP')
    await _safe_answer(callback, 'ZIP отправлен')


@router.callback_query(F.data.startswith('contact_view_'))
async def contact_view(callback: types.CallbackQuery):
    contact_id = int(callback.data.replace('contact_view_', '', 1))
    db = SessionLocal()
    try:
        contact = get_contact_by_id(db, contact_id)
        messages, total_pages = get_dialog_messages_page(db, contact.account_phone, contact.user_id, page=1, per_page=DIALOGS_PER_PAGE) if contact else ([], 1)
    finally:
        db.close()
    if not contact:
        await _safe_answer(callback, 'Контакт не найден', show_alert=True)
        return
    await _render_contact(callback, contact, messages, 1, total_pages)


@router.callback_query(F.data.startswith('contact_export_dialog_'))
async def contact_export_dialog(callback: types.CallbackQuery):
    contact_id = int(callback.data.replace('contact_export_dialog_', '', 1))
    db = SessionLocal()
    try:
        contact = get_contact_by_id(db, contact_id)
        messages = get_all_dialog_messages(db, contact.account_phone, contact.user_id) if contact else []
    finally:
        db.close()
    if not contact:
        await _safe_answer(callback, 'Контакт не найден', show_alert=True)
        return
    EXPORTS_DIR.mkdir(exist_ok=True)
    safe_username = (contact.username or str(contact.user_id)).replace('@', '').replace('/', '_')
    file_path = EXPORTS_DIR / f'dialog_{contact.account_phone}_{safe_username}.txt'
    lines = ['Выгрузка диалога', f'Аккаунт: {contact.account_phone}', f'Username: {_safe_username(contact)}', f'Имя: {_safe_name(contact)}', f'Статус: {contact.status}', f'AI-метка: {getattr(contact, "ai_label", "")}', f'Score: {getattr(contact, "lead_score", 0)}', '', 'Диалог:', '']
    for item in messages:
        who = 'Пользователь' if item.role == 'user' else 'Бот' if item.role == 'bot' else 'Система'
        ts = item.created_at.strftime('%d.%m.%Y %H:%M:%S') if isinstance(item.created_at, datetime) else str(item.created_at)
        lines.append(f'[{ts}] {who}: {item.text}')
    file_path.write_text('\n'.join(lines), encoding='utf-8')
    await callback.message.answer_document(document=types.FSInputFile(file_path), caption=f'📄 Диалог {_safe_username(contact)}')
    await _safe_answer(callback, 'Диалог выгружен')


@router.callback_query(F.data.startswith('contact_manual_on_'))
async def contact_manual_on(callback: types.CallbackQuery):
    contact_id = int(callback.data.replace('contact_manual_on_', '', 1))
    db = SessionLocal()
    try:
        set_contact_manual_mode(db, contact_id, True)
    finally:
        db.close()
    await _safe_answer(callback, 'AI по контакту остановлен')
    db = SessionLocal()
    try:
        contact = get_contact_by_id(db, contact_id)
        messages, total_pages = get_dialog_messages_page(db, contact.account_phone, contact.user_id, page=1, per_page=DIALOGS_PER_PAGE) if contact else ([], 1)
    finally:
        db.close()
    if contact:
        await _render_contact(callback, contact, messages, 1, total_pages)


@router.callback_query(F.data.startswith('contact_manual_off_'))
async def contact_manual_off(callback: types.CallbackQuery):
    contact_id = int(callback.data.replace('contact_manual_off_', '', 1))
    db = SessionLocal()
    try:
        set_contact_manual_mode(db, contact_id, False)
    finally:
        db.close()
    await _safe_answer(callback, 'AI по контакту включён')
    db = SessionLocal()
    try:
        contact = get_contact_by_id(db, contact_id)
        messages, total_pages = get_dialog_messages_page(db, contact.account_phone, contact.user_id, page=1, per_page=DIALOGS_PER_PAGE) if contact else ([], 1)
    finally:
        db.close()
    if contact:
        await _render_contact(callback, contact, messages, 1, total_pages)


@router.callback_query(F.data.startswith('contact_handoff_'))
async def contact_handoff(callback: types.CallbackQuery):
    contact_id = int(callback.data.replace('contact_handoff_', '', 1))
    db = SessionLocal()
    try:
        contact = get_contact_by_id(db, contact_id)
        if contact:
            contact.ai_label = 'передан оператору'
            contact.manual_mode = True
            contact.updated_at = datetime.utcnow()
            db.commit()
    finally:
        db.close()
    await _safe_answer(callback, 'Контакт отмечен как переданный оператору')
    if contact:
        messages, total_pages = [], 1
        db = SessionLocal()
        try:
            messages, total_pages = get_dialog_messages_page(db, contact.account_phone, contact.user_id, page=1, per_page=DIALOGS_PER_PAGE)
        finally:
            db.close()
        await _render_contact(callback, contact, messages, 1, total_pages)


@router.callback_query(F.data.startswith('contact_dialog_'))
async def contact_dialog_page(callback: types.CallbackQuery):
    payload = callback.data.replace('contact_dialog_', '', 1)
    contact_id_str, page_str = payload.split('|', 1)
    contact_id = int(contact_id_str); page = int(page_str)
    db = SessionLocal()
    try:
        contact = get_contact_by_id(db, contact_id)
        messages, total_pages = get_dialog_messages_page(db, contact.account_phone, contact.user_id, page=page, per_page=DIALOGS_PER_PAGE) if contact else ([], 1)
    finally:
        db.close()
    if not contact:
        await _safe_answer(callback, 'Контакт не найден', show_alert=True)
        return
    await _render_contact(callback, contact, messages, page, total_pages)


async def _render_contact(callback: types.CallbackQuery, contact, messages, page: int, total_pages: int):
    lines = []
    for item in reversed(messages):
        who = '👤' if item.role == 'user' else '🤖' if item.role == 'bot' else '⚙️'
        ts = item.created_at.strftime('%d.%m %H:%M') if isinstance(item.created_at, datetime) else str(item.created_at)
        lines.append(f'{ts} {who} {item.text}')
    history_block = '\n\n'.join(lines) if lines else 'Сообщений пока нет'
    updated = contact.updated_at.strftime('%d.%m.%Y %H:%M') if contact.updated_at else '-'
    ai_label = getattr(contact, 'ai_label', None) or '-'
    score = getattr(contact, 'lead_score', 0) or 0
    manual = 'включён' if getattr(contact, 'manual_mode', False) else 'выключен'
    text = (f'👤 Контакт\n\n'
            f'Username: {_safe_username(contact)}\n'
            f'Имя: {_safe_name(contact)}\n'
            f'Статус: {contact.status}\n'
            f'AI-метка: {ai_label}\n'
            f'Lead score: {score}/10\n'
            f'Ручной режим: {manual}\n'
            f'Аккаунт: {contact.account_phone}\n'
            f'Последняя активность: {updated}\n\n'
            f'💬 Диалог ({page}/{total_pages})\n\n{history_block}')
    builder = InlineKeyboardBuilder()
    nav = []
    if page > 1:
        nav.append(types.InlineKeyboardButton(text='⬅️', callback_data=f'contact_dialog_{contact.id}|{page-1}'))
    nav.append(types.InlineKeyboardButton(text=f'{page}/{total_pages}', callback_data='ignore'))
    if page < total_pages:
        nav.append(types.InlineKeyboardButton(text='➡️', callback_data=f'contact_dialog_{contact.id}|{page+1}'))
    if nav:
        builder.row(*nav)
    if getattr(contact, 'manual_mode', False):
        builder.row(types.InlineKeyboardButton(text='▶️ Включить AI', callback_data=f'contact_manual_off_{contact.id}'))
    else:
        builder.row(types.InlineKeyboardButton(text='⏸ Остановить AI по контакту', callback_data=f'contact_manual_on_{contact.id}'))
    builder.row(types.InlineKeyboardButton(text='👨‍💼 Передать оператору', callback_data=f'contact_handoff_{contact.id}'))
    builder.row(types.InlineKeyboardButton(text='📄 Выгрузить диалог', callback_data=f'contact_export_dialog_{contact.id}'))
    builder.row(types.InlineKeyboardButton(text='🔙 К контактам', callback_data='contacts'))
    await _safe_edit(callback.message, text[:4000], reply_markup=builder.as_markup())
    await _safe_answer(callback)
