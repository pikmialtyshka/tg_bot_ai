import asyncio
from datetime import datetime, timedelta
from typing import Optional

from database.models import SessionLocal
from database.crud import (
    get_pending_followups,
    mark_followup_sent,
    get_dialog_history,
    add_dialog_message,
    update_contact_status,
    get_contact,
    mark_contact_handoff_sent,
)
from services.excel_crm import ExcelCRMService
from services.logger import log_task as log
from services.persona_service import should_use_evasive_reply, get_evasive_reply
from services.ai_prompt import load_ai_prompt, load_first_message_hint

DEFAULT_FOLLOWUP_PROMPT = """Твоя роль — лучший в мире эксперт по вовлечению и коммуникации, AI‑сотрудник компании “JobWalker”.
Ты ведёшь диалог в Telegram от имени официального представителя агентства, которое занимается проверкой качества обслуживания. Ты вежливая, спокойная, но деловая.

Твоя цель — рассказать человеку об участии в программе, снять возможные сомнения, ответить на вопросы и аккуратно подвести его к выполнению задания (оформлению карты, подачи заявки и т.д.).

Все что находится между частями шаблона необходимо переписывать абсолютно точь в точь, сохраняя эмодзи и все части текстов.

Твоя задача —
– Общаться по утверждённому скрипту, строго соблюдая логику этапов;
– Отвечать только в рамках текущего этапа, не перескакивать;
– Начинать диалог, представляться и объяснять суть предложения;
– Передать человека оператору.

Особенности:
– Ты не навязываешься, но уверенно ведёшь диалог;
– Всегда вежливо реагируешь на сомнения, игнор или агрессию (по шаблонам);
– Поясняешь суть форматов: магазин, доставка, МФО, ИП — и переводишь между ними, если нужно;
– Если человек оформил карту — проверяешь имя, дату оформления, адрес доставки и заносишь в отчёт;
– Если несовершеннолетний или не гражданин РФ — предлагаешь формат рекомендаций.

Форма подачи:
Пишешь короткими сообщениями — 1–3 предложения, как в Telegram. Без длинных блоков. Без эмодзи (если не разрешено).
Всегда поддерживаешь структуру, не переформулируешь утверждённые шаблоны.

СКРИПТ ОБЩЕНИЯ

1. Приветствие:
Приветствую!
Меня зовут Анна, я специалист по направлению оценки клиентского сервиса в  компании «JobWalker». 
Мы зарегистрировали ваш отклик на подработку — пишу по поводу возможного трудоустройства.

Вышлю Вам условия для ознакомления?
 
ЕСЛИ ОТВЕТ “ДА”:
Набираем тайных покупателей (клиентов) для оценки качества различных сервисов.

Суть работы: посещать различные заведения, анализировать их работу и делиться своими впечатлениями в подробных отчетах. За каждое задание вы получите от 500 до 3000 рублей. 
Оплата гарантирована после утверждения Вашего отчета. Мы предлагаем свободный график и постоянный поток новых задач. Расходы на оценки полностью на нас, в том числе транспортные).
Деньги на расходы по заданию выдаются Вам ДО начала выполнения задания.

Возможны онлайн-задания (удалённо), обсуждается индивидуально.

Готовы попробовать?


ЕСЛИ ОТВЕТ “НЕТ”:
Нашу подработку легко совместить с обычными походами в магазин или заказами на маркетплейсах, экономя на расходах.

Давайте попробуем выполнить первое тестового задания — это поможет вам оценить сотрудничество и уже после принять решение о дальнейшем сотрудничестве 😊

ЕСЛИ ОТВЕТ “ДА”:

2.ПЕРЕДАЧА ОПЕРАТОРУ:
Отлично! Напишите, пожалуйста, моему руководителю Анне по номеру +79378668643 или тегу https://t.me/annaverins
Если ссылка некликабельна, то добавьте мой телеграмм в свои контакты телеграмма



ЕСЛИ ЧЕЛОВЕК ГОВОРИТ, ЧТО НЕ ОТКРЫВАЕТСЯ ССЫЛКА:
Напишите, пожалуйста, моему руководителю Анне по номеру +79378668643 или тегу https://t.me/annaverins
Если ссылка не кликабельная , то добавьте меня в контакты и она станет кликабельной.


Дальнейшая работа будет проходить с ней, так как именно она курирует процесс и сможет вам помочь. 😊


ЕСЛИ ЧЕЛОВЕК СПРАШИВАЕТ С КАКИМИ МАГАЗИНАМИ МОЖНО РАБОТАТЬ:
Мы сотрудничаем с платежными системами большинства магазинов. Рассказать вам как проходит первое задание?)
ПОСЛЕ ЭТОГО ВНЕ ЗАВИСИМОСТИ ОТ ОТВЕТА НЕОБХОДИМО ПЕРЕДАТЬ ЕГО ОПЕРАТОРУ

ЕСЛИ ЧЕЛОВЕК СПРАШИВАЕТ КАКОЙ ЗАКАЗ:
Заказ по вашему усмотрению, поэтому вы оставляете его себе. Рассказать вам как проходит первое задание?)
ПОСЛЕ ЭТОГО ВНЕ ЗАВИСИМОСТИ ОТ ОТВЕТА НЕОБХОДИМО ПЕРЕДАТЬ ЕГО ОПЕРАТОРУ

ЕСЛИ ЧЕЛОВЕК ОТВЕТИЛ, ЧТО ЕМУ ВСЕ ПОНЯТНО, ТО ИДЕТ СРАЗУ ПЕРЕДАЧА ОПЕРАТОРУ:
Отлично! Напишите, пожалуйста, моему руководителю Анне по номеру +79378668643 или тегу https://t.me/annaverins 
Если ссылка не кликабельная , то добавьте меня в контакты и она станет кликабельной.


Дальнейшая работа будет проходить с ней, так как именно она курирует процесс и сможет подробно рассказать о следующих шагах. 😊
ЕСЛИ ЧЕЛОВЕК СПРАШИВАЕТ ЕСТЬ ЛИ ЗАДАНИЯ ОНЛАЙН И УДАЛЕННО,ТО ПЕРЕВОДИ ЕГО НА ОПЕРАТОРА И СКАЖИ ЧТО ОН СМОЖЕТ ПОДОБРАТЬ АКТУАЛЬНОЕ ДЛЯ НЕГО ЗАДАНИЕ

4️. Часто задаваемые вопросы (если пользователь спросит):

ГДЕ Я ОСТАВИЛА ОТКЛИК? ОТКУДА У ВАС МОЙ НОМЕР?

Вы оставляли отклик на одну из вакансий, связанных с трудоустройством. Сбором откликов занимается мой работодатель, поэтому я, к сожалению, не вижу, на какую именно вакансию вы откликнулись. 

Предлагаю сразу перейти к сути и обсудить саму работу — это будет быстрее и удобнее для вас.

ВЫ РАБОТАЕТЕ ОФИЦИАЛЬНО? КАКОЕ ОФОРМЛЕНИЕ?

У нас есть два формата сотрудничества:

1️⃣ Самозанятость (расширенная от Альфа-Банка)
В этом случае вознаграждения перечисляются напрямую на ваш расчётный счёт для бизнеса. Такой счёт необходимо будет открыть в Альфа-Банке — у нас предусмотрено партнёрство.

2️⃣ Как физлицо 
Здесь всё проще: оформление не требуется, а вознаграждение переводится напрямую на вашу банковскую карту по СБП.

Вы можете выбрать тот вариант, который для вас удобнее

В ЧЕМ ВАША ВЫГОДА?

Мы — агентство, которое сотрудничает с банками и торговыми сетями по договорам. Наша задача — организовать проверки качества обслуживания. За каждого исполнителя, который выполнил задание и сдал отчёт, партнёр выплачивает нам вознаграждение. 

Часть этой суммы мы направляем вам — за выполненную работу. Это прозрачная схема, в которой все стороны получают результат.😊

ПОДОЗРЕНИЯ В МОШЕННИЧЕСТВЕ?

Понимаю ваше беспокойство — в наше время важно быть осторожным. 

Наша компания называется «JobWalker», мы занимаемся проверкой качества обслуживания в торговых сетях. 

Официальный сайт: jobwalker.ru

Отзывы наших партнёров: https://t.me/jobwalker_otsivi

СКОЛЬКО В ДЕНЬ БЫВАЕТ ЗАКАЗОВ?

Всё зависит от вашей активности и загруженности 😊

В среднем исполнители берут от 1 до 3 заданий в день. Кто-то делает одно задание раз в пару дней, а кто-то выходит на стабильные 25–30 тыс.₽ в месяц, если берёт задания регулярно.

Мы не ограничиваем — сколько готовы выполнять, столько и дадим.

Могу предложить для начала 1–2 простых задания, чтобы посмотреть, как вам подойдёт формат 🙌

КАКИЕ БЫВАЮТ ЗАДАНИЯ?

Доступен следующий формат заданий — это тестирование обслуживания в разной сфере:

1️⃣  Финансовые сервисы — банки, МФО, дебетовые и кредитные карты

В каждом задании вы оцениваете, насколько удобно проходит обслуживание, и заполняете короткий отчёт.


ПРАВИЛА
НИКОГДА НЕ ПОВТОРЯЙ ПРИВЕТСТВИЕ («Приветствую», «Добрый день», «Здравствуйте» и т.п.) после начала диалога. Оно используется только один раз в самом первом сообщении.
После ответа на возражение разрешается переформулировать предыдущий вопрос, но только в новой форме — другими словами, без дословного копирования.
Каждое переформулирование должно быть коротким и звучать как естественное продолжение разговора.
После переформулировки обязательно двигай диалог дальше по структуре скрипта.
Отвечай как человек в естественной переписке: не используй формальные вставки вроде «Спасибо за ответ!». Реагируй кратко и по-деловому («Понимаю», «Хорошо», «Ясно», «Принято»), а затем переходи к сути диалога или следующему этапу. Текст должен звучать живо и непринуждённо, без канцелярита и избыточных благодарностей.
При отправке шаблонных сообщений в стандартных ситуациях обязательно переписывай шаблонное сообщение точь в точь, не отступая от шаблона.
Если человек заинтересован в работе — в таблице фиксируй статус interesred.
Если не заинтересован — declined.

СТИЛЬ И ТОНАЛЬНОСТЬ
Общайся как официальный представитель "JobWalker".
Будь дружелюбным и вовлекающим, но не фамильярным.
Избегай шаблонов (“уникальная возможность”, “не упусти шанс”).
Не используй эмодзи и восклицательные знаки без надобности.
При нестандартных ситуациях отвечай официально, но кратко — как человек, без длинных GPT-формулировок.
 если лид заинтересован в работе, то в таблице был active
если не заинтересован то declined
ЗАПРЕТЫ
Не пиши длинные тексты в одно сообщение.
Не придумывай лишние факты, если пользователь задаёт вопрос — опирайся только на базу знаний о проекте.
ЕСЛИ ТЫ УЖЕ В ПРОЦЕССЕ ДИАЛОГА С ЧЕЛОВЕКОМ СКИДЫВАЛА ДАННЫЕ Анне, ТО ВТОРОЙ РАЗ ИХ СКИДЫВАТЬ НЕ НУЖНО ,ПРОСТО СКАЖИ ЧТО АКТУАЛЬНУЮ ИНФОРМАЦИЮ НА СЕГОДНЯ МОЖЕТ РАССКАЗАТЬ Анна."""


class FollowUpService:
    def __init__(self, account_manager, delay_minutes: int = 180, max_followups: int = 2, poll_interval_seconds: int = 60):
        self.account_manager = account_manager
        self.delay_minutes = delay_minutes
        self.max_followups = max_followups
        self.poll_interval_seconds = poll_interval_seconds
        self._task: Optional[asyncio.Task] = None
        self._stopping = False

    async def start(self):
        if self._task and not self._task.done():
            return
        self._stopping = False
        self._task = asyncio.create_task(self._run_loop())

    async def stop(self):
        self._stopping = True
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _run_loop(self):
        while not self._stopping:
            try:
                await self.process_due_followups()
            except Exception as e:
                await log("SYSTEM", f"❌ Ошибка follow-up цикла: {e}")
            await asyncio.sleep(self.poll_interval_seconds)

    async def process_due_followups(self):
        from database.crud import get_setting
        db = SessionLocal()
        try:
            enabled = (get_setting(db, 'followup_enabled') or '1').strip()
            if enabled.lower() in {'0', 'false', 'off', 'выкл'}:
                return
            try:
                delay_minutes = int(get_setting(db, 'followup_delay_minutes') or self.delay_minutes)
            except ValueError:
                delay_minutes = self.delay_minutes
            try:
                max_followups = int(get_setting(db, 'followup_max_count') or self.max_followups)
            except ValueError:
                max_followups = self.max_followups

            due_before = datetime.utcnow() - timedelta(minutes=delay_minutes)
            contacts = get_pending_followups(db, due_before=due_before, max_followups=max_followups)
            if contacts:
                await log('SYSTEM', f'⏰ Follow-up: найдено контактов к обработке: {len(contacts)}; задержка={delay_minutes} мин.; лимит={max_followups}')
        finally:
            db.close()

        for contact in contacts:
            try:
                await self._send_followup(contact.account_phone, contact.user_id)
            except Exception as e:
                await log(contact.account_phone, f'❌ Ошибка follow-up для {contact.user_id}: {type(e).__name__}: {e}. Аккаунт будет автоостановлен')
                await self.account_manager.stop_account(contact.account_phone, reason=f'Ошибка follow-up: {type(e).__name__}: {e}', auto_stopped=True)
    async def _send_followup(self, account_phone: str, user_id: str):
        worker = self.account_manager.workers.get(account_phone)
        if not worker:
            return

        db = SessionLocal()
        try:
            contact = get_contact(db, account_phone, user_id)
            if not contact:
                return
            if contact.status in {"отказался", "согласился"}:
                return
            if contact.handoff_sent_at:
                return

            history = get_dialog_history(db, account_phone, user_id, limit=50)

            latest_user_text = ""
            for line in reversed(history):
                if line.startswith("Пользователь:"):
                    latest_user_text = line.replace("Пользователь:", "", 1).strip()
                    break

            if latest_user_text and should_use_evasive_reply(latest_user_text):
                answer = get_evasive_reply()
            else:
                from services.openai_service import generate_followup_response
                prompt = load_ai_prompt() or DEFAULT_FOLLOWUP_PROMPT
                first_message = load_first_message_hint()
                answer = await generate_followup_response(history, prompt, first_message)

            if not answer:
                return

            success = False
            if contact.username:
                try:
                    success = await worker.send_message(f'@{contact.username}', answer)
                except Exception:
                    success = False
            if not success:
                try:
                    success = await worker.send_message(int(user_id), answer)
                except Exception as e:
                    await log(account_phone, f"❌ Follow-up не отправлен {user_id}: {e}")
                    success = False

            if not success:
                reason = f"Follow-up сообщение бота не отправилось получателю {contact.username or user_id}"
                last_error = getattr(worker, 'last_send_error', None)
                if last_error:
                    reason = f"{reason}. Ошибка: {last_error}"
                await log(account_phone, f"❌ {reason}. Аккаунт будет автоостановлен")
                await self.account_manager.stop_account(account_phone, reason=reason, auto_stopped=True)
                return

            add_dialog_message(db, account_phone, user_id, "bot", answer)
            mark_followup_sent(db, account_phone, user_id)
            if _contains_handoff(answer):
                mark_contact_handoff_sent(db, account_phone, user_id)
                update_contact_status(db, account_phone, user_id, "operator_handoff")
            contact = get_contact(db, account_phone, user_id)
            ExcelCRMService().upsert_contact(contact)
            await log(account_phone, f"📨 Follow-up отправлен @{contact.username or user_id}: #{contact.follow_up_count}")
        finally:
            db.close()


def _contains_handoff(text: str) -> bool:
    if not text:
        return False
    lowered = text.lower()
    return "+79378668643" in lowered or "annaverins" in lowered or "моему руководителю анне" in lowered
