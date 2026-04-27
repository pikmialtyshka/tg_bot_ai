import asyncio
from datetime import datetime
from typing import Dict, List, Optional

from config import API_ID, API_HASH
from database.models import SessionLocal, Account, Task
from database.crud import (
    get_account,
    update_account_status,
    mark_account_ok,
    mark_account_started,
    mark_account_issue,
    reset_account_errors,
)
from services.excel_crm import ExcelCRMService
from services.logger import log_task as log, log_health, log_health_text
from services.persona_service import should_use_evasive_reply, get_evasive_reply
from .telethon_worker import TelethonWorker
from utils.buffer import Buffer


CRITICAL_ERROR_MARKERS = [
    'AUTHKEYUNREGISTERED',
    'SESSIONREVOKED',
    'USERDEACTIVATED',
    'USERDEACTIVATEDBAN',
    'PHONENUMBERBANNED',
    'USERISBLOCKED',
    'AUTH_KEY_UNREGISTERED',
    'SESSION_REVOKED',
]
NONCRITICAL_NETWORK_MARKERS = [
    'TIMEOUT',
    'TIMED OUT',
    'CONNECTION',
    'NETWORK',
    'SEMAPHORE',
    'TEMPORARILY UNAVAILABLE',
]
AUTO_STOP_ERROR_THRESHOLD = 1


class AccountManager:
    def __init__(self):
        self.workers: Dict[str, TelethonWorker] = {}
        self.buffers: Dict[str, Buffer] = {}
        self.pending_codes: Dict[str, asyncio.Future] = {}
        self.dialog_histories: Dict[str, Dict[str, List[str]]] = {}
        self.account_locks: Dict[str, asyncio.Lock] = {}

    def _get_lock(self, phone: str):
        if phone not in self.account_locks:
            self.account_locks[phone] = asyncio.Lock()
        return self.account_locks[phone]

    def _cache_history(self, phone: str, user_id: str, history: List[str]):
        self.dialog_histories.setdefault(phone, {})[user_id] = history.copy()

    def _classify_error(self, error: Exception, critical_hint: bool = False):
        text = f'{type(error).__name__}: {error}'
        upper = text.upper()
        if critical_hint or any(marker in upper for marker in CRITICAL_ERROR_MARKERS):
            return 'critical', text
        if any(marker in upper for marker in NONCRITICAL_NETWORK_MARKERS):
            return 'network', text
        return 'generic', text

    async def handle_worker_error(self, phone: str, error: Exception, critical_hint: bool = False):
        # Жёсткий режим: любая ошибка аккаунта = автостоп.
        severity, reason = self._classify_error(error, critical_hint)
        db = SessionLocal()
        account = get_account(db, phone)
        consecutive_errors = (account.consecutive_errors or 0) + 1 if account else 1
        reason = f'{reason} (severity={severity}, error #{consecutive_errors})'
        mark_account_issue(db, phone, reason, auto_stop=True)
        db.close()

        await self._finalize_auto_stop(phone, reason)

    async def _finalize_auto_stop(self, phone: str, reason: str):
        worker = self.workers.pop(phone, None)
        if worker:
            try:
                await worker.stop()
            except Exception as stop_error:
                print(f'❌ Ошибка при автоостановке {phone}: {stop_error}')
        self.buffers.pop(phone, None)
        self.dialog_histories.pop(phone, None)
        db = SessionLocal()
        update_account_status(db, phone, False)
        db.close()
        await log_health_text(phone, f'🚫 Автоостановка аккаунта\nПричина: {reason}')

    async def message_handler(self, acc_phone, event):
        try:
            if not event.sender_id:
                return

            sender = await event.get_sender()
            user_id = str(event.sender_id)
            username = sender.username or 'нет username'
            first_name = getattr(sender, 'first_name', None)
            last_name = getattr(sender, 'last_name', None)
            sender_phone = getattr(sender, 'phone', None)
            text = event.raw_text or ''

            print(f'📥 Сообщение для {acc_phone} от @{username}: {text[:50]}...')
            await log(acc_phone, f'📨 Сообщение от @{username} ({user_id}): {text[:50]}...')

            db = SessionLocal()
            from database.crud import add_dialog_message, get_dialog_history, get_or_create_contact

            active_task = db.query(Task).filter(
                Task.status == 'running',
                Task.accounts.contains(acc_phone)
            ).order_by(Task.created_at.desc()).first()

            source_task_id = active_task.id if active_task else None
            contact = get_or_create_contact(
                db,
                account_phone=acc_phone,
                user_id=user_id,
                username=username,
                first_name=first_name,
                last_name=last_name,
                phone=sender_phone,
                source_task_id=source_task_id,
            )
            ExcelCRMService().upsert_contact(contact)
            add_dialog_message(db, acc_phone, user_id, 'user', text)
            history = get_dialog_history(db, acc_phone, user_id, limit=40)
            reset_account_errors(db, acc_phone)
            db.close()

            self._cache_history(acc_phone, user_id, history)
            print(f'🧠 История диалога @{username}: {len(history)} сообщений')
            await log(acc_phone, f'🧠 В CRM сохранено сообщение. Всего записей: {len(history)}')

            await self.process_dialog(acc_phone, user_id, history, username)

        except Exception as e:
            print(f'❌ message_handler ERROR: {e}')
            import traceback
            traceback.print_exc()
            await self.handle_worker_error(acc_phone, e, critical_hint=True)

    async def add_account(self, phone: str, proxy: Optional[str] = None, session_file: Optional[str] = None):
        async with self._get_lock(phone):
            if phone in self.workers:
                return False, 'Уже запущен'

            worker = None
            try:
                worker = TelethonWorker(phone, API_ID, API_HASH, proxy, session_file, error_callback=self.handle_worker_error)
                self.buffers[phone] = Buffer(delay=30)

                code_future = asyncio.Future()
                self.pending_codes[phone] = code_future

                async def code_callback():
                    await log_health_text(phone, '📱 Требуется код подтверждения. Ожидаю ввода...')
                    code = await code_future
                    return code

                success, error = await worker.start(self.message_handler, code_callback)

                self.pending_codes.pop(phone, None)

                if success:
                    self.workers[phone] = worker
                    db = SessionLocal()
                    try:
                        mark_account_ok(db, phone)
                        mark_account_started(db, phone)
                    finally:
                        db.close()
                    await log_health(phone, 'active', 'Аккаунт запущен')
                    return True, 'ОК'

                if worker:
                    try:
                        await worker.stop()
                    except Exception:
                        pass
                await log_health(phone, 'error', f'Ошибка запуска: {error}')
                return False, error
            except Exception as e:
                self.pending_codes.pop(phone, None)
                if worker:
                    try:
                        await worker.stop()
                    except Exception:
                        pass
                await log_health(phone, 'error', f'Ошибка запуска: {e}')
                return False, str(e)


    async def _auto_stop_after_send_failure(self, phone: str, recipient, worker: Optional[TelethonWorker] = None):
        last_error = getattr(worker, 'last_send_error', None) if worker else None
        reason = f'Исходящее сообщение бота не отправилось получателю {recipient}'
        if last_error:
            reason = f'{reason}. Ошибка: {last_error}'
        await self.stop_account(phone, reason=reason, auto_stopped=True)

    async def _safe_send_via_worker(self, worker: TelethonWorker, recipient, text: str) -> bool:
        success = await worker.send_message(recipient, text)
        if success:
            db = SessionLocal()
            reset_account_errors(db, worker.phone)
            db.close()
        return success

    async def process_dialog(self, phone: str, user_id: str, messages: list, username: str):
        from services.openai_service import generate_response, analyze_dialog_status, analyze_dialog_quality
        from services.ai_prompt import load_ai_prompt, load_first_message_hint
        from database.crud import (
            get_dialog_by_user,
            create_dialog,
            update_dialog_status,
            add_dialog_message,
            update_contact_status,
            get_or_create_contact,
            get_contact,
            update_contact_ai_analysis,
        )

        print(f'🤖 process_dialog: phone={phone}, user_id={user_id}, username={username}, messages={len(messages)}')
        await log(phone, f'🤖 AI-генерация ответа для @{username} на {len(messages)} сообщений')

        db = SessionLocal()
        try:
            task = db.query(Task).filter(
                Task.status == 'running',
                Task.accounts.contains(phone)
            ).order_by(Task.created_at.desc()).first()

            if not task:
                print(f'❌ process_dialog: Нет активной задачи для {phone}')
                await log(phone, f'❌ Нет активной задачи для аккаунта {phone}')
                return

            task_id = task.id
            contact = get_or_create_contact(db, account_phone=phone, user_id=user_id, username=username, source_task_id=task_id)
            if getattr(contact, 'manual_mode', False):
                await log(phone, f'⏸ AI отключён для @{username}: включён ручной режим')
                return
            ExcelCRMService().upsert_contact(contact)
        finally:
            db.close()

        base_prompt = load_ai_prompt()
        first_message_hint = load_first_message_hint()

        latest_user_text = ''
        for line in reversed(messages):
            if line.startswith('Пользователь:'):
                latest_user_text = line.replace('Пользователь:', '', 1).strip()
                break

        if should_use_evasive_reply(latest_user_text):
            answer = get_evasive_reply()
            status = await analyze_dialog_status(messages)
            print('🤖 process_dialog: Использован evasive-ответ')
        else:
            answer, status = await generate_response(messages, base_prompt, first_message_hint)

        print(f'🤖 process_dialog: Ответ={answer[:50]}..., статус={status}')
        status = await analyze_dialog_status(messages + [f'Бот: {answer}'])
        ai_label, lead_score = await analyze_dialog_quality(messages + [f'Бот: {answer}'])
        await log(phone, f'✅ AI-ответ сгенерирован (статус: {status}, качество: {ai_label}, score={lead_score})')

        worker = self.workers.get(phone)
        if worker:
            success = False
            clean_username = (username or '').lstrip('@')
            if clean_username and clean_username != 'нет username':
                success = await self._safe_send_via_worker(worker, f'@{clean_username}', answer)
            if not success:
                try:
                    success = await self._safe_send_via_worker(worker, int(user_id), answer)
                except Exception:
                    success = False

            if success:
                db = SessionLocal()
                try:
                    add_dialog_message(db, phone, user_id, 'bot', answer)
                    history = self.dialog_histories.get(phone, {}).get(user_id, []).copy()
                    history.append(f'Бот: {answer}')
                    self._cache_history(phone, user_id, history)
                    update_contact_status(db, phone, user_id, status)
                    update_contact_ai_analysis(db, phone, user_id, ai_label=ai_label, lead_score=lead_score)
                    contact = get_contact(db, phone, user_id)
                    ExcelCRMService().upsert_contact(contact)
                finally:
                    db.close()
                history_len = len(self.dialog_histories.get(phone, {}).get(user_id, []))
                print(f'📤 Ответ отправлен @{username}')
                await log(phone, f'📤 AI-ответ отправлен @{username}. История обновлена: {history_len} записей')
            else:
                print(f'❌ Не удалось отправить ответ @{username}')
                await log(phone, f'❌ Ошибка отправки AI-ответа @{username}. Аккаунт будет автоостановлен')
                await self._auto_stop_after_send_failure(phone, f'@{username or user_id}', worker)

        db = SessionLocal()
        try:
            dialog = get_dialog_by_user(db, phone, user_id)
            if dialog:
                update_dialog_status(db, phone, user_id, status)
            else:
                create_dialog(db, phone, user_id, username)
                update_dialog_status(db, phone, user_id, status)
        finally:
            db.close()

    async def stop_account(self, phone: str, reason: Optional[str] = None, auto_stopped: bool = False):
        async with self._get_lock(phone):
            worker = self.workers.pop(phone, None)
            if worker:
                try:
                    await worker.stop()
                except Exception as stop_error:
                    print(f'❌ Ошибка остановки {phone}: {stop_error}')

            self.buffers.pop(phone, None)
            self.dialog_histories.pop(phone, None)

            db = SessionLocal()
            try:
                update_account_status(db, phone, False)
                if reason:
                    mark_account_issue(db, phone, reason, auto_stop=True)
            finally:
                db.close()

            if auto_stopped:
                await log_health_text(phone, f'🚫 Автоостановка аккаунта\nПричина: {reason or "без указания причины"}')
            else:
                await log_health(phone, 'stopped', 'Аккаунт остановлен вручную')
            return True, 'ОК'
    async def stop_all(self):
        for phone in list(self.workers.keys()):
            await self.stop_account(phone)

    async def start_all_from_db(self):
        db = SessionLocal()
        accounts = db.query(Account).filter(Account.is_active == False).all()
        db.close()

        started = []
        for acc in accounts:
            try:
                success, msg = await self.add_account(acc.phone, acc.proxy, acc.session_file)
                if success:
                    started.append(acc.phone)
                else:
                    await log_health(acc.phone, 'error', f'Автозапуск не удался: {msg}')
            except Exception as e:
                await self.handle_worker_error(acc.phone, e, critical_hint=True)
        return started

    def get_active_accounts(self):
        return list(self.workers.keys())

    def is_account_running(self, phone: str):
        return phone in self.workers

    def has_pending_code(self, phone: str) -> bool:
        return phone in self.pending_codes

    def submit_code(self, phone: str, code: str):
        if phone in self.pending_codes:
            self.pending_codes[phone].set_result(code)
            return True
        return False
