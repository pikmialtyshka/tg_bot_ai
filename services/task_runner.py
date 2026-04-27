import asyncio
import json
import random
from datetime import datetime, date, time

from database.crud import (
    get_task,
    update_task_status,
    update_task_stats,
    get_or_create_contact,
    add_dialog_message,
    get_int_setting,
    get_setting,
)
from database.models import SessionLocal
from services.logger import log_task as log
from services.persona_service import choose_persona
from services.excel_crm import ExcelCRMService
from services.ai_prompt import load_ai_prompt, load_first_message_hint
from services.openai_service import generate_initial_message


class TaskRunner:
    """Очередь задач: одновременно выполняется только одна AI-задача."""

    def __init__(self, account_manager):
        self.account_manager = account_manager
        self.running_tasks = {}
        self.queue = []
        self.queue_task = None
        self.paused = False
        self.daily_counts = {}
        self.daily_counts_date = date.today()

    def _reset_daily_counts_if_needed(self):
        today = date.today()
        if self.daily_counts_date != today:
            self.daily_counts_date = today
            self.daily_counts = {}

    def _settings(self):
        db = SessionLocal()
        try:
            return {
                'delay_min': max(0, get_int_setting(db, 'limit_delay_min', 8)),
                'delay_max': max(1, get_int_setting(db, 'limit_delay_max', 25)),
                'daily_limit': max(1, get_int_setting(db, 'limit_daily_per_account', 80)),
                'work_start': get_setting(db, 'work_hours_start') or '10:00',
                'work_end': get_setting(db, 'work_hours_end') or '20:00',
            }
        finally:
            db.close()

    def _parse_hhmm(self, value: str, default: time) -> time:
        try:
            h, m = [int(x) for x in str(value).split(':', 1)]
            return time(hour=h, minute=m)
        except Exception:
            return default

    def _inside_work_hours(self, settings) -> bool:
        now = datetime.now().time()
        start = self._parse_hhmm(settings.get('work_start'), time(10, 0))
        end = self._parse_hhmm(settings.get('work_end'), time(20, 0))
        if start <= end:
            return start <= now <= end
        return now >= start or now <= end

    async def _wait_until_allowed(self, settings):
        while not self._inside_work_hours(settings):
            await log('SYSTEM', f"⏳ Сейчас вне рабочего окна {settings['work_start']}-{settings['work_end']}. Задача ждёт.")
            await asyncio.sleep(60)

    def _choose_account(self, accounts, daily_limit):
        self._reset_daily_counts_if_needed()
        running = set(self.account_manager.get_active_accounts()) if self.account_manager else set()
        candidates = []
        for phone in accounts:
            if phone not in running:
                continue
            used = self.daily_counts.get(phone, 0)
            if used < daily_limit:
                candidates.append((used, phone))
        if not candidates:
            return None
        candidates.sort(key=lambda x: x[0])
        return candidates[0][1]

    async def run_task(self, task_id: int):
        print(f"🔍 TaskRunner: Начинаю AI-задачу {task_id}")
        db = SessionLocal()
        task = get_task(db, task_id)
        print(f"🔍 TaskRunner: task={task}, status={task.status if task else 'None'}")

        if not task or task.status not in {'pending', 'queued', 'running'}:
            print(f"🔍 TaskRunner: Задача {task_id} не готова к запуску, выход")
            db.close()
            return

        update_task_status(db, task_id, "running")
        task_accounts_raw = task.accounts
        task_recipients_raw = task.recipients
        db.close()

        try:
            accounts = json.loads(task_accounts_raw or '[]')
            recipients = json.loads(task_recipients_raw or '[]')
        except Exception as e:
            await log("SYSTEM", f"❌ Ошибка JSON в задаче #{task_id}: {e}")
            db = SessionLocal()
            update_task_status(db, task_id, "failed")
            db.close()
            return

        if not accounts or not recipients:
            await log("SYSTEM", f"❌ AI-задача #{task_id}: нет аккаунтов или получателей")
            db = SessionLocal()
            update_task_status(db, task_id, "failed")
            db.close()
            return

        base_prompt = load_ai_prompt()
        first_message_hint = load_first_message_hint()
        settings = self._settings()
        delay_min = min(settings['delay_min'], settings['delay_max'])
        delay_max = max(settings['delay_min'], settings['delay_max'])
        daily_limit = settings['daily_limit']

        await log("SYSTEM", f"🚀 Запуск AI-задачи #{task_id}")
        await log("SYSTEM", f"📱 Аккаунтов: {len(accounts)}, Получателей: {len(recipients)}, задержка {delay_min}-{delay_max} сек, лимит {daily_limit}/акк/день")

        sent = 0
        errors = 0

        try:
            for recipient in recipients:
                while self.paused:
                    await asyncio.sleep(2)

                await self._wait_until_allowed(settings)

                account_phone = self._choose_account(accounts, daily_limit)
                if not account_phone:
                    await log('SYSTEM', f'⏳ Все аккаунты недоступны или достигли дневного лимита {daily_limit}. Жду 60 сек.')
                    await asyncio.sleep(60)
                    account_phone = self._choose_account(accounts, daily_limit)
                    if not account_phone:
                        errors += 1
                        await log('SYSTEM', f'❌ Нет доступного аккаунта для {recipient}')
                        continue

                if account_phone not in self.account_manager.workers:
                    await log("SYSTEM", f"❌ Аккаунт {account_phone} не запущен")
                    errors += 1
                    continue

                worker = self.account_manager.workers[account_phone]
                persona = choose_persona()
                first_message = await generate_initial_message(
                    base_prompt,
                    persona=persona,
                    first_message_hint=first_message_hint,
                    recipient=recipient,
                )

                try:
                    if recipient == "me":
                        success = await worker.send_message('me', first_message)
                        recipient_user_id = "me"
                        recipient_username = "me"
                    else:
                        success = await worker.send_message(recipient, first_message)
                        recipient_user_id = recipient
                        recipient_username = recipient.lstrip('@') if str(recipient).startswith('@') else None

                    if success:
                        sent += 1
                        self._reset_daily_counts_if_needed()
                        self.daily_counts[account_phone] = self.daily_counts.get(account_phone, 0) + 1
                        await log(account_phone, f"📤 AI-первое сообщение отправлено для {recipient}")

                        db = SessionLocal()
                        try:
                            contact = get_or_create_contact(
                                db,
                                account_phone=account_phone,
                                user_id=str(recipient_user_id),
                                username=recipient_username,
                                source_task_id=task_id,
                                persona_name=persona.get("name"),
                                persona_role=persona.get("role"),
                                persona_company=persona.get("company"),
                            )
                            ExcelCRMService().upsert_contact(contact)
                            add_dialog_message(
                                db,
                                account_phone=account_phone,
                                user_id=str(recipient_user_id),
                                role="bot",
                                text=first_message,
                            )
                        finally:
                            db.close()
                    else:
                        errors += 1
                        reason = f"Исходящее AI-первое сообщение не отправилось получателю {recipient}"
                        last_error = getattr(worker, 'last_send_error', None)
                        if last_error:
                            reason = f"{reason}. Ошибка: {last_error}"
                        await log(account_phone, f"❌ Ошибка отправки для {recipient}. Аккаунт будет автоостановлен")
                        await self.account_manager.stop_account(account_phone, reason=reason, auto_stopped=True)

                    await asyncio.sleep(random.randint(delay_min, delay_max))

                except Exception as e:
                    errors += 1
                    await log(account_phone, f"❌ Ошибка: {e}. Аккаунт будет автоостановлен")
                    await self.account_manager.stop_account(
                        account_phone,
                        reason=f"Исключение при отправке исходящего AI-сообщения получателю {recipient}: {type(e).__name__}: {e}",
                        auto_stopped=True,
                    )

        except asyncio.CancelledError:
            db = SessionLocal()
            update_task_stats(db, task_id, sent, errors)
            update_task_status(db, task_id, "stopped")
            db.close()
            await log("SYSTEM", f"⏹ AI-задача #{task_id} остановлена. Отправлено: {sent}, Ошибок: {errors}")
            raise

        db = SessionLocal()
        update_task_stats(db, task_id, sent, errors)

        # ВАЖНО:
        # Раньше здесь задача автоматически переводилась в "completed".
        # Из-за этого бот переставал отвечать лиду после первого сообщения.
        # Теперь задача остаётся active/running до ручного завершения через кнопку.
        update_task_status(db, task_id, "running")

        db.close()
        await log(
            "SYSTEM",
            f"✅ Первичная рассылка AI-задачи #{task_id} закончена. "
            f"Задача остаётся активной до ручного завершения. "
            f"Отправлено: {sent}, Ошибок: {errors}"
        )

    async def _pump_queue(self):
        while self.queue:
            while self.paused:
                await asyncio.sleep(2)
            task_id = self.queue.pop(0)
            db = SessionLocal()
            try:
                task = get_task(db, task_id)
                if not task or task.status in {'stopped', 'completed', 'failed'}:
                    continue
                update_task_status(db, task_id, 'queued')
            finally:
                db.close()

            t = asyncio.create_task(self.run_task(task_id))
            self.running_tasks[task_id] = t
            try:
                await t
            except asyncio.CancelledError:
                pass
            finally:
                self.running_tasks.pop(task_id, None)

        self.queue_task = None

    async def start_task(self, task_id: int):
        if task_id in self.running_tasks or task_id in self.queue:
            return False

        self.queue.append(task_id)

        db = SessionLocal()
        try:
            task = get_task(db, task_id)
            if task and task.status == 'pending':
                update_task_status(db, task_id, 'queued')
        finally:
            db.close()

        if not self.queue_task or self.queue_task.done():
            self.queue_task = asyncio.create_task(self._pump_queue())

        return True

    async def stop_task(self, task_id: int):
        if task_id in self.queue:
            self.queue.remove(task_id)
            db = SessionLocal()
            update_task_status(db, task_id, 'stopped')
            db.close()
            return True

        running_task = self.running_tasks.get(task_id)
        if not running_task:
            db = SessionLocal()
            try:
                task = get_task(db, task_id)
                if task and task.status == "running":
                    update_task_status(db, task_id, "stopped")
                    return True
            finally:
                db.close()
            return False

        running_task.cancel()
        try:
            await running_task
        except asyncio.CancelledError:
            pass
        finally:
            self.running_tasks.pop(task_id, None)

        return True

    async def pause_queue(self):
        self.paused = True
        return True

    async def resume_queue(self):
        self.paused = False
        if self.queue and (not self.queue_task or self.queue_task.done()):
            self.queue_task = asyncio.create_task(self._pump_queue())
        return True

    def queue_status(self):
        return {
            'paused': self.paused,
            'queued': list(self.queue),
            'running': list(self.running_tasks.keys()),
        }
