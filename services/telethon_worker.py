import asyncio
import os
from contextlib import suppress
from typing import Optional, Dict, Callable, Awaitable
from urllib.parse import urlparse

from telethon import TelegramClient, events


class TelethonWorker:
    def __init__(self, phone: str, api_id: int, api_hash: str, proxy: Optional[str] = None,
                 session_file: Optional[str] = None,
                 error_callback: Optional[Callable[[str, Exception, bool], Awaitable[None]]] = None):
        self.phone = phone
        self.api_id = api_id
        self.api_hash = api_hash
        self.error_callback = error_callback
        self.session_path = session_file if session_file and os.path.exists(session_file) else f"sessions/{phone}.session"
        self.client = TelegramClient(self.session_path, api_id, api_hash)
        if proxy:
            self.client.set_proxy(self._parse_proxy(proxy))
        self.is_running = False
        self.message_handler = None
        self.last_send_error = None
        self._op_lock = asyncio.Lock()

    def _parse_proxy(self, proxy_str: str) -> Dict:
        parsed = urlparse(proxy_str)
        proxy_type = 'socks5' if 'socks5' in parsed.scheme else 'http'
        return {
            'proxy_type': proxy_type,
            'addr': parsed.hostname,
            'port': parsed.port,
            'username': parsed.username,
            'password': parsed.password,
        }

    async def _report_error(self, error: Exception, critical: bool = False):
        if self.error_callback:
            try:
                await self.error_callback(self.phone, error, critical)
            except Exception as callback_error:
                print(f"❌ error_callback failed for {self.phone}: {callback_error}")

    async def start(self, message_handler: Optional[Callable] = None, code_callback: Optional[Callable] = None):
        async with self._op_lock:
            try:
                if code_callback:
                    await self.client.start(phone=self.phone, code_callback=code_callback)
                else:
                    await self.client.start(phone=self.phone)

                self.is_running = True
                me = await self.client.get_me()
                print(f"✅ Аккаунт {self.phone} запущен как @{me.username or me.first_name}")

                if message_handler:
                    self.message_handler = message_handler

                    @self.client.on(events.NewMessage(incoming=True))
                    async def handler(event):
                        try:
                            print(f"📥 EVENT {self.phone}: {event.raw_text[:50] if event.raw_text else 'нет текста'}")
                            if event.is_private:
                                await self.message_handler(self.phone, event)
                        except Exception as e:
                            print(f"❌ HANDLER CRASH: {e}")
                            import traceback
                            traceback.print_exc()
                            await self._report_error(e, critical=True)

                return True, 'ОК'
            except Exception as e:
                print(f"❌ Ошибка запуска {self.phone}: {e}")
                self.last_send_error = f'{type(e).__name__}: {e}'
                return False, str(e)

    async def stop(self):
        async with self._op_lock:
            try:
                if self.client.is_connected():
                    await self.client.disconnect()
                self.is_running = False
                # Важно: закрываем sqlite-session Telethon, иначе при быстром старт/стоп часто бывает database is locked.
                with suppress(Exception):
                    self.client.session.close()
                print(f"🛑 Аккаунт {self.phone} остановлен")
            except Exception as e:
                self.is_running = False
                with suppress(Exception):
                    self.client.session.close()
                raise e

    async def send_message(self, user_id, text):
        async with self._op_lock:
            try:
                await self.client.send_message(user_id, text)
                self.last_send_error = None
                return True
            except Exception as e:
                self.last_send_error = f'{type(e).__name__}: {e}'
                print(f"❌ Ошибка отправки {self.phone} -> {user_id}: {e}")
                await self._report_error(e, critical=True)
                return False

    async def get_dialogs(self, limit=50):
        async with self._op_lock:
            try:
                dialogs = await self.client.get_dialogs(limit=limit)
                return dialogs
            except Exception as e:
                print(f"❌ Ошибка чтения диалогов {self.phone}: {e}")
                await self._report_error(e, critical=True)
                return []
