"""Бот не сдаётся, если Telegram недоступен на старте (авария 07.12.2026).

Сервер перезагрузился во время сбоя DNS, start_bot один раз записал «Bot
failed to start» и больше не пробовал — бот двое суток не отвечал.
"""
import pytest

import api.bot as botmod


class _Me:
    username = "test_bot"
    id = 1


class _FakeBot:
    def __init__(self, fail_times: int):
        self.fail_times = fail_times
        self.get_me_calls = 0

    async def set_chat_menu_button(self, **kw):
        if self.get_me_calls < self.fail_times:
            raise RuntimeError("Cannot connect to host api.telegram.org")

    async def set_my_commands(self, *a, **kw):
        if self.get_me_calls < self.fail_times:
            raise RuntimeError("Cannot connect to host api.telegram.org")

    async def get_me(self):
        self.get_me_calls += 1
        if self.get_me_calls <= self.fail_times:
            raise RuntimeError("Cannot connect to host api.telegram.org")
        return _Me()


@pytest.mark.asyncio
async def test_start_bot_retries_until_telegram_is_reachable(monkeypatch):
    fake = _FakeBot(fail_times=3)
    polled, sleeps = [], []

    async def fake_polling(b):
        polled.append(b)

    async def fake_sleep(sec):
        sleeps.append(sec)

    monkeypatch.setattr(botmod, "get_bot", lambda: fake)
    monkeypatch.setattr(botmod.dp, "start_polling", fake_polling)
    monkeypatch.setattr(botmod.asyncio, "sleep", fake_sleep)

    await botmod.start_bot()

    assert polled == [fake]                 # в итоге запустился
    assert sleeps == [5, 10, 20]            # три паузы, каждая вдвое длиннее


@pytest.mark.asyncio
async def test_start_bot_gives_up_without_token(monkeypatch):
    def no_token():
        raise ValueError("TELEGRAM_BOT_TOKEN is not set")

    async def never(*a, **kw):
        raise AssertionError("без токена опрашивать нечего")

    monkeypatch.setattr(botmod, "get_bot", no_token)
    monkeypatch.setattr(botmod.dp, "start_polling", never)
    await botmod.start_bot()                # просто выходит, без вечного цикла
