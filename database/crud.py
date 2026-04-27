from datetime import datetime
from typing import List, Optional
import json

from sqlalchemy.orm import Session
from sqlalchemy import func

from .models import Account, Setting, Dialog, Script, Task, SessionLocal, Contact, DialogMessage

STATUS_NEW = 'новый'
STATUS_AGREED = 'согласился'
STATUS_DECLINED = 'отказался'
STATUS_NO_RESPONSE = 'не ответил'
VALID_CONTACT_STATUSES = {STATUS_NEW, STATUS_AGREED, STATUS_DECLINED, STATUS_NO_RESPONSE}


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# Accounts

def create_account(db: Session, phone: str, proxy: str = None) -> Account:
    account = Account(phone=phone, proxy=proxy)
    db.add(account)
    db.commit()
    db.refresh(account)
    return account


def get_accounts(db: Session) -> List[Account]:
    return db.query(Account).order_by(Account.created_at.desc(), Account.id.desc()).all()


def get_account(db: Session, phone: str) -> Optional[Account]:
    return db.query(Account).filter(Account.phone == phone).first()


def update_account_status(db: Session, phone: str, is_active: bool):
    account = get_account(db, phone)
    if account:
        account.is_active = is_active
        db.commit()


def mark_account_ok(db: Session, phone: str):
    account = get_account(db, phone)
    if account:
        account.is_active = True
        account.health_status = 'active'
        account.stop_reason = None
        account.stopped_at = None
        account.last_error_at = None
        account.consecutive_errors = 0
        db.commit()
        db.refresh(account)
    return account


def mark_account_issue(db: Session, phone: str, reason: str, *, auto_stop: bool = False):
    account = get_account(db, phone)
    if account:
        now = datetime.utcnow()
        account.last_error_at = now
        account.stop_reason = reason
        account.consecutive_errors = (account.consecutive_errors or 0) + 1
        if auto_stop:
            account.is_active = False
            account.health_status = 'stopped'
            account.stopped_at = now
        else:
            account.health_status = 'error'
        db.commit()
        db.refresh(account)
    return account


def reset_account_errors(db: Session, phone: str):
    account = get_account(db, phone)
    if account:
        account.consecutive_errors = 0
        if account.is_active:
            account.health_status = 'active'
        db.commit()
        db.refresh(account)
    return account


def update_account(db: Session, phone: str, **kwargs):
    account = get_account(db, phone)
    if not account:
        return None
    for key, value in kwargs.items():
        if hasattr(account, key):
            setattr(account, key, value)
    db.commit()
    db.refresh(account)
    return account


def update_all_accounts_proxy(db: Session, proxy: str) -> int:
    accounts = db.query(Account).all()
    for account in accounts:
        account.proxy = proxy
    db.commit()
    return len(accounts)


def delete_account(db: Session, phone: str):
    account = get_account(db, phone)
    if account:
        db.delete(account)
        db.commit()


# Settings

def save_setting(db: Session, key: str, value: str):
    setting = db.query(Setting).filter(Setting.key == key).first()
    if setting:
        setting.value = value
    else:
        setting = Setting(key=key, value=value)
        db.add(setting)
    db.commit()


def get_setting(db: Session, key: str) -> Optional[str]:
    setting = db.query(Setting).filter(Setting.key == key).first()
    return setting.value if setting else None


# Dialog header

def create_dialog(db: Session, account_phone: str, user_id: str, username: str = None):
    dialog = Dialog(account_phone=account_phone, user_id=user_id, username=username)
    db.add(dialog)
    db.commit()
    return dialog


def get_dialog_by_user(db: Session, account_phone: str, user_id: str) -> Optional[Dialog]:
    return db.query(Dialog).filter(Dialog.account_phone == account_phone, Dialog.user_id == user_id).first()


def update_dialog_status(db: Session, account_phone: str, user_id: str, status: str):
    dialog = get_dialog_by_user(db, account_phone, user_id)
    if dialog:
        dialog.status = normalize_status(status)
        db.commit()


# Contacts / CRM

def normalize_status(status: Optional[str]) -> str:
    value = (status or STATUS_NEW).strip().lower()
    mapping = {
        'interested': STATUS_AGREED,
        'interesred': STATUS_AGREED,
        'accepted': STATUS_AGREED,
        'active': STATUS_AGREED,
        'agree': STATUS_AGREED,
        'agreed': STATUS_AGREED,
        'согласен': STATUS_AGREED,
        'согласилась': STATUS_AGREED,
        'согласился': STATUS_AGREED,
        'decline': STATUS_DECLINED,
        'declined': STATUS_DECLINED,
        'refused': STATUS_DECLINED,
        'отказ': STATUS_DECLINED,
        'отказался': STATUS_DECLINED,
        'отказалась': STATUS_DECLINED,
        'нет': STATUS_DECLINED,
        'neutral': STATUS_NEW,
        'new': STATUS_NEW,
        'новый': STATUS_NEW,
        'new_status': STATUS_NEW,
        'no_response': STATUS_NO_RESPONSE,
        'не ответил': STATUS_NO_RESPONSE,
        'не ответила': STATUS_NO_RESPONSE,
    }
    return mapping.get(value, value if value in VALID_CONTACT_STATUSES else STATUS_NEW)




def normalize_username(username: Optional[str]) -> Optional[str]:
    """Приводит username к одному виду, чтобы @user и @@User не создавали дубли."""
    if username is None:
        return None
    value = str(username).strip()
    if not value:
        return None
    # Поддержка ссылок вида https://t.me/name и t.me/name
    for prefix in ('https://t.me/', 'http://t.me/', 't.me/'):
        if value.lower().startswith(prefix):
            value = value[len(prefix):]
            break
    value = value.strip().split('?')[0].split('/')[0]
    value = value.lstrip('@').strip()
    if not value:
        return None
    return value.lower()


def _normalize_user_id(user_id: str | int | None, username: str | None = None) -> tuple[Optional[str], Optional[str]]:
    uid = None if user_id is None else str(user_id).strip()
    uname = normalize_username(username)
    if uid:
        # Если вместо id прилетел @username, переносим это в username.
        if uid.startswith('@') or uid.lower().startswith('t.me/') or uid.lower().startswith('https://t.me/'):
            uname = normalize_username(uid) or uname
            uid = None
    return uid, uname


def _display_for_contact(contact: Contact) -> str:
    return f"@{contact.username}" if contact.username else (contact.user_id or '')


def _find_contact_by_identity(db: Session, user_id: str | int | None = None, username: str | None = None) -> Optional[Contact]:
    uid, uname = _normalize_user_id(user_id, username)
    if uid:
        contact = db.query(Contact).filter(Contact.user_id == uid).order_by(Contact.id.asc()).first()
        if contact:
            return contact
    if uname:
        contact = (
            db.query(Contact)
            .filter(func.lower(Contact.username) == uname)
            .order_by(Contact.id.asc())
            .first()
        )
        if contact:
            return contact
    return None


def _status_priority(status: Optional[str]) -> int:
    normalized = normalize_status(status)
    return {
        STATUS_AGREED: 4,
        STATUS_DECLINED: 4,
        STATUS_NO_RESPONSE: 2,
        STATUS_NEW: 1,
    }.get(normalized, 0)


def _merge_contact_into(db: Session, winner: Contact, loser: Contact):
    """Переносит данные дубля в основной контакт и удаляет дубль."""
    if winner.id == loser.id:
        return

    old_user_id = loser.user_id
    new_user_id = winner.user_id or loser.user_id

    # Переносим полезные поля.
    for field in ('username', 'first_name', 'last_name', 'phone', 'source_task_id', 'persona_name', 'persona_role', 'persona_company'):
        if not getattr(winner, field, None) and getattr(loser, field, None):
            setattr(winner, field, getattr(loser, field))

    if _status_priority(loser.status) >= _status_priority(winner.status):
        winner.status = normalize_status(loser.status)

    for field in ('last_user_message_at', 'last_bot_message_at', 'last_follow_up_at', 'handoff_sent_at', 'updated_at'):
        a = getattr(winner, field, None)
        b = getattr(loser, field, None)
        if b and (not a or b > a):
            setattr(winner, field, b)

    winner.follow_up_count = max(winner.follow_up_count or 0, loser.follow_up_count or 0)
    winner.user_id = new_user_id
    winner.username = normalize_username(winner.username)
    winner.display_contact = _display_for_contact(winner)

    # Перепривязываем сообщения дубля к основному user_id. account_phone оставляем, чтобы было видно, с какого аккаунта шла переписка.
    if old_user_id and new_user_id and old_user_id != new_user_id:
        db.query(DialogMessage).filter(DialogMessage.user_id == old_user_id).update({DialogMessage.user_id: new_user_id}, synchronize_session=False)
        db.query(Dialog).filter(Dialog.user_id == old_user_id).update({Dialog.user_id: new_user_id}, synchronize_session=False)

    db.delete(loser)


def merge_duplicate_contacts(db: Session) -> int:
    """Схлопывает старые дубли. Вызывается при старте и перед выводом CRM."""
    contacts = db.query(Contact).order_by(Contact.id.asc()).all()
    buckets: dict[str, Contact] = {}
    merged = 0

    for contact in contacts:
        uid, uname = _normalize_user_id(contact.user_id, contact.username)
        contact.user_id = uid or contact.user_id
        contact.username = uname
        contact.display_contact = _display_for_contact(contact)
        key = None
        if uid:
            key = f'uid:{uid}'
        elif uname:
            key = f'uname:{uname}'
        else:
            key = f'id:{contact.id}'

        if key in buckets:
            _merge_contact_into(db, buckets[key], contact)
            merged += 1
        else:
            buckets[key] = contact

    # Второй проход: если один и тот же username был у контакта с uid и без uid.
    contacts = db.query(Contact).order_by(Contact.id.asc()).all()
    by_username: dict[str, Contact] = {}
    for contact in contacts:
        uname = normalize_username(contact.username)
        if not uname:
            continue
        contact.username = uname
        if uname in by_username:
            winner = by_username[uname]
            # Предпочитаем контакт с настоящим user_id, если он есть.
            if contact.user_id and not winner.user_id:
                winner, contact = contact, winner
                by_username[uname] = winner
            _merge_contact_into(db, winner, contact)
            merged += 1
        else:
            by_username[uname] = contact

    db.commit()
    return merged

def get_or_create_contact(
    db: Session,
    account_phone: str,
    user_id: str,
    username: str = None,
    first_name: str = None,
    last_name: str = None,
    phone: str = None,
    source_task_id: int = None,
    persona_name: str = None,
    persona_role: str = None,
    persona_company: str = None,
) -> Contact:
    uid, uname = _normalize_user_id(user_id, username)
    contact = _find_contact_by_identity(db, uid, uname)

    if not contact:
        contact = Contact(
            account_phone=account_phone,
            user_id=uid,
            username=uname,
            first_name=first_name,
            last_name=last_name,
            phone=phone,
            display_contact=f'@{uname}' if uname else (uid or ''),
            source_task_id=source_task_id,
            persona_name=persona_name,
            persona_role=persona_role,
            persona_company=persona_company,
            status=STATUS_NEW,
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
        )
        db.add(contact)
        db.commit()
        db.refresh(contact)
        return contact

    changed = False
    updates = {
        'account_phone': account_phone,
        'user_id': uid,
        'username': uname,
        'first_name': first_name,
        'last_name': last_name,
        'phone': phone,
        'source_task_id': source_task_id,
        'persona_name': persona_name,
        'persona_role': persona_role,
        'persona_company': persona_company,
    }
    for field, value in updates.items():
        if value and getattr(contact, field) != value:
            setattr(contact, field, value)
            changed = True

    display_contact = _display_for_contact(contact)
    if display_contact != contact.display_contact:
        contact.display_contact = display_contact
        changed = True

    if changed:
        contact.updated_at = datetime.utcnow()
        db.commit()
        db.refresh(contact)
    return contact

def get_contact(db: Session, account_phone: str = None, user_id: str = None, username: str = None) -> Optional[Contact]:
    return _find_contact_by_identity(db, user_id, username)


def get_contact_by_id(db: Session, contact_id: int) -> Optional[Contact]:
    return db.query(Contact).filter(Contact.id == contact_id).first()


def get_contacts(db: Session) -> List[Contact]:
    merge_duplicate_contacts(db)
    return db.query(Contact).order_by(Contact.updated_at.desc().nullslast(), Contact.id.desc()).all()


def get_contacts_page(db: Session, page: int = 1, per_page: int = 15) -> tuple[list[Contact], int]:
    merge_duplicate_contacts(db)
    query = db.query(Contact).order_by(Contact.updated_at.desc().nullslast(), Contact.id.desc())
    total = query.count()
    total_pages = max(1, (total + per_page - 1) // per_page)
    page = min(max(page, 1), total_pages)
    items = query.offset((page - 1) * per_page).limit(per_page).all()
    return items, total_pages

def get_contact_stats(db: Session) -> dict:
    merge_duplicate_contacts(db)
    contacts = db.query(Contact.status).all()
    total = len(contacts)
    stats = {
        'total': total,
        'agreed': 0,
        'declined': 0,
        'no_response': 0,
    }
    for (status,) in contacts:
        normalized = normalize_status(status)
        if normalized == STATUS_AGREED:
            stats['agreed'] += 1
        elif normalized == STATUS_DECLINED:
            stats['declined'] += 1
        elif normalized == STATUS_NO_RESPONSE:
            stats['no_response'] += 1
    return stats


def update_contact_status(db: Session, account_phone: str, user_id: str, status: str):
    contact = get_contact(db, account_phone, user_id)
    if contact:
        contact.status = normalize_status(status)
        contact.display_contact = _display_for_contact(contact)
        contact.updated_at = datetime.utcnow()
        db.commit()
        db.refresh(contact)


def add_dialog_message(db: Session, account_phone: str, user_id: str, role: str, text: str) -> DialogMessage:
    contact = get_or_create_contact(db, account_phone, user_id)
    canonical_user_id = contact.user_id or str(user_id)
    message = DialogMessage(account_phone=account_phone, user_id=canonical_user_id, role=role, text=text)
    db.add(message)
    now = datetime.utcnow()
    if role == 'user':
        contact.last_user_message_at = now
        if contact.status == STATUS_NO_RESPONSE:
            contact.status = STATUS_NEW
    elif role == 'bot':
        contact.last_bot_message_at = now
    contact.updated_at = now
    db.commit()
    db.refresh(message)
    return message


def get_dialog_history(db: Session, account_phone: str, user_id: str, limit: int = 30) -> List[str]:
    rows = (
        db.query(DialogMessage)
        .filter(DialogMessage.user_id == user_id)
        .order_by(DialogMessage.created_at.asc(), DialogMessage.id.asc())
        .limit(limit)
        .all()
    )
    history = []
    for row in rows:
        prefix = 'Пользователь' if row.role == 'user' else 'Бот' if row.role == 'bot' else 'Система'
        history.append(f'{prefix}: {row.text}')
    return history


def get_dialog_messages(db: Session, account_phone: str, user_id: str, limit: int = 50) -> List[DialogMessage]:
    return (
        db.query(DialogMessage)
        .filter(DialogMessage.user_id == user_id)
        .order_by(DialogMessage.created_at.desc(), DialogMessage.id.desc())
        .limit(limit)
        .all()
    )


def get_all_dialog_messages(db: Session, account_phone: str, user_id: str) -> List[DialogMessage]:
    return (
        db.query(DialogMessage)
        .filter(DialogMessage.user_id == user_id)
        .order_by(DialogMessage.created_at.asc(), DialogMessage.id.asc())
        .all()
    )


def get_dialog_messages_page(db: Session, account_phone: str, user_id: str, page: int = 1, per_page: int = 15) -> tuple[list[DialogMessage], int]:
    query = (
        db.query(DialogMessage)
        .filter(DialogMessage.user_id == user_id)
        .order_by(DialogMessage.created_at.desc(), DialogMessage.id.desc())
    )
    total = query.count()
    total_pages = max(1, (total + per_page - 1) // per_page)
    page = min(max(page, 1), total_pages)
    items = query.offset((page - 1) * per_page).limit(per_page).all()
    return items, total_pages


# Scripts

def save_script(db: Session, name: str, first_message: str, prompt: str) -> Script:
    script = Script(name=name, first_message=first_message, prompt=prompt)
    db.add(script)
    db.commit()
    db.refresh(script)
    return script


def get_scripts(db: Session) -> List[Script]:
    return db.query(Script).order_by(Script.created_at.desc(), Script.id.desc()).all()


def get_script(db: Session, script_id: int) -> Optional[Script]:
    return db.query(Script).filter(Script.id == script_id).first()


def delete_script(db: Session, script_id: int):
    script = get_script(db, script_id)
    if script:
        db.delete(script)
        db.commit()


# Tasks

def create_task(db: Session, accounts: list, recipients: list, script_id: int = None) -> Task:
    # script_id оставлен только для совместимости со старыми БД. Новые задачи полностью AI-driven.
    task = Task(script_id=script_id, accounts=json.dumps(accounts), recipients=json.dumps(recipients))
    db.add(task)
    db.commit()
    db.refresh(task)
    return task


def get_tasks(db: Session) -> List[Task]:
    return db.query(Task).order_by(Task.created_at.desc(), Task.id.desc()).all()


def get_task(db: Session, task_id: int) -> Optional[Task]:
    return db.query(Task).filter(Task.id == task_id).first()


def update_task_status(db: Session, task_id: int, status: str):
    task = get_task(db, task_id)
    if task:
        task.status = status
        if status == 'running' and not task.started_at:
            task.started_at = datetime.utcnow()
        elif status in {'completed', 'failed', 'stopped', 'cancelled'}:
            task.finished_at = datetime.utcnow()
        db.commit()
        db.refresh(task)


def update_task_stats(db: Session, task_id: int, sent: int = 0, errors: int = 0):
    task = get_task(db, task_id)
    if task:
        task.sent_count = (task.sent_count or 0) + sent
        task.error_count = (task.error_count or 0) + errors
        db.commit()


def delete_task(db: Session, task_id: int) -> bool:
    task = get_task(db, task_id)
    if not task:
        return False
    db.delete(task)
    db.commit()
    return True


def clear_tasks(db: Session) -> int:
    count = db.query(Task).count()
    db.query(Task).delete()
    db.commit()
    return count


def delete_finished_tasks(db: Session) -> int:
    query = db.query(Task).filter(Task.status.in_(['completed', 'failed', 'stopped', 'cancelled']))
    count = query.count()
    query.delete(synchronize_session=False)
    db.commit()
    return count


# Follow-ups

def get_pending_followups(db: Session, due_before: datetime, max_followups: int = 2) -> List[Contact]:
    return (
        db.query(Contact)
        .filter(Contact.last_bot_message_at.isnot(None))
        .filter(Contact.last_bot_message_at <= due_before)
        .filter((Contact.last_user_message_at.is_(None)) | (Contact.last_user_message_at < Contact.last_bot_message_at))
        .filter((Contact.follow_up_count.is_(None)) | (Contact.follow_up_count < max_followups))
        .filter(Contact.status.notin_([STATUS_AGREED, STATUS_DECLINED]))
        .order_by(Contact.last_bot_message_at.asc())
        .all()
    )


def mark_followup_sent(db: Session, account_phone: str, user_id: str):
    contact = get_contact(db, account_phone, user_id)
    if contact:
        now = datetime.utcnow()
        contact.follow_up_count = (contact.follow_up_count or 0) + 1
        contact.last_follow_up_at = now
        contact.last_bot_message_at = now
        if contact.status == STATUS_NEW:
            contact.status = STATUS_NO_RESPONSE
        contact.updated_at = now
        db.commit()
        db.refresh(contact)


def mark_contact_handoff_sent(db: Session, account_phone: str, user_id: str):
    contact = get_contact(db, account_phone, user_id)
    if contact:
        contact.handoff_sent_at = datetime.utcnow()
        contact.updated_at = datetime.utcnow()
        db.commit()
        db.refresh(contact)


# Product settings / dashboard / filters

def get_int_setting(db: Session, key: str, default: int) -> int:
    try:
        return int(get_setting(db, key) or default)
    except Exception:
        return default


def get_bool_setting(db: Session, key: str, default: bool = False) -> bool:
    value = (get_setting(db, key) or '').strip().lower()
    if not value:
        return default
    return value in {'1', 'true', 'yes', 'on', 'да', 'включено'}


def get_account_health_summary(db: Session):
    accounts = db.query(Account).all()
    total = len(accounts)
    active = sum(1 for a in accounts if a.is_active)
    stopped = sum(1 for a in accounts if not a.is_active)
    errors = sum(1 for a in accounts if (a.health_status or '').lower() in {'error', 'stopped'})
    return {'total': total, 'active': active, 'stopped': stopped, 'errors': errors, 'accounts': accounts}


def mark_account_started(db: Session, phone: str):
    account = get_account(db, phone)
    if account:
        now = datetime.utcnow()
        account.last_started_at = now
        account.last_seen_at = now
        account.is_active = True
        account.health_status = 'active'
        db.commit()
        db.refresh(account)
    return account


def mark_account_seen(db: Session, phone: str):
    account = get_account(db, phone)
    if account:
        account.last_seen_at = datetime.utcnow()
        db.commit()
    return account


def update_contact_ai_analysis(db: Session, account_phone: str, user_id: str, ai_label: str = None, lead_score: int = None, manual_mode: bool = None):
    contact = get_contact(db, account_phone, user_id)
    if not contact:
        contact = _find_contact_by_identity(db, user_id=user_id)
    if contact:
        if ai_label:
            contact.ai_label = ai_label
        if lead_score is not None:
            try:
                contact.lead_score = max(0, min(10, int(lead_score)))
            except Exception:
                pass
        if manual_mode is not None:
            contact.manual_mode = bool(manual_mode)
        contact.updated_at = datetime.utcnow()
        db.commit()
        db.refresh(contact)
    return contact


def set_contact_manual_mode(db: Session, contact_id: int, enabled: bool, note: str = None):
    contact = db.query(Contact).filter(Contact.id == contact_id).first()
    if contact:
        contact.manual_mode = bool(enabled)
        if note is not None:
            contact.operator_note = note
        contact.updated_at = datetime.utcnow()
        db.commit()
        db.refresh(contact)
    return contact


def get_contacts_page_filtered(db: Session, page: int = 1, per_page: int = 15, status: str = None, query: str = None, account_phone: str = None):
    merge_duplicate_contacts(db)
    q = db.query(Contact)
    if status:
        q = q.filter(Contact.status == normalize_status(status))
    if account_phone:
        q = q.filter(Contact.account_phone == account_phone)
    if query:
        needle = f"%{query.strip().lstrip('@').lower()}%"
        q = q.filter((func.lower(Contact.username).like(needle)) | (func.lower(Contact.first_name).like(needle)) | (func.lower(Contact.last_name).like(needle)) | (func.lower(Contact.user_id).like(needle)))
    total = q.count()
    total_pages = max(1, (total + per_page - 1) // per_page)
    page = max(1, min(page, total_pages))
    items = q.order_by(Contact.updated_at.desc(), Contact.id.desc()).offset((page - 1) * per_page).limit(per_page).all()
    return items, total_pages


def get_all_contacts_filtered(db: Session, status: str = None):
    merge_duplicate_contacts(db)
    q = db.query(Contact)
    if status:
        q = q.filter(Contact.status == normalize_status(status))
    return q.order_by(Contact.updated_at.desc(), Contact.id.desc()).all()


def get_task_queue_summary(db: Session):
    tasks = get_tasks(db)
    return {
        'running': sum(1 for t in tasks if t.status == 'running'),
        'pending': sum(1 for t in tasks if t.status == 'pending'),
        'queued': sum(1 for t in tasks if t.status == 'queued'),
        'paused': sum(1 for t in tasks if t.status == 'paused'),
        'stopped': sum(1 for t in tasks if t.status == 'stopped'),
        'completed': sum(1 for t in tasks if t.status == 'completed'),
        'failed': sum(1 for t in tasks if t.status == 'failed'),
    }
