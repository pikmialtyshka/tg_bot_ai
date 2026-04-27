from pathlib import Path
from database.models import SessionLocal
from database.crud import get_setting

DEFAULT_AI_PROMPT = """Ты AI-сотрудник компании JobWalker и ведёшь переписку в Telegram.
Пиши коротко, естественно и по делу. Учитывай всю историю диалога.
Не повторяй приветствие после первого сообщения. Не пиши длинные блоки.
Если пользователь заинтересован — аккуратно веди к следующему шагу.
Если пользователь отказался — не дави и фиксируй отказ.
Если пользователь молчит — статус остаётся «не ответил».
"""


def load_ai_prompt() -> str:
    """Возвращает основной AI-промпт для первого сообщения, ответов и follow-up."""
    db = SessionLocal()
    try:
        value = get_setting(db, 'openai_prompt_text')
        if value and value.strip():
            return value.strip()
    finally:
        db.close()

    prompt_file = Path('prompt_anna.txt')
    if prompt_file.exists():
        text = prompt_file.read_text(encoding='utf-8', errors='ignore').strip()
        if text:
            return text
    return DEFAULT_AI_PROMPT


def load_first_message_hint() -> str:
    """Не шаблон для рассылки, а подсказка нейронке, как должно выглядеть первое касание."""
    db = SessionLocal()
    try:
        value = get_setting(db, 'openai_first_message')
        return (value or '').strip()
    finally:
        db.close()
