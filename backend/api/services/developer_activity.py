"""Активность разработчиков — вкладка «Разработчики» в разделе «Проекты» (01.12.2026).

Владелец: «видеть всех активных разработчиков, какие проекты у них, как они
активны на этих проектах, как часто пишут в чат». Разработчик — участник
проекта с ролью ``developer`` (``ProjectMember.role``): другой пометки у
человека в базе нет, и менеджеры/ревьюеры сюда намеренно не попадают.

Откуда активность (всё уже лежит в базе, ничего нового бот не собирает):
- задачи проекта (``ProjectTask``): закрытые за период — по ``completed_at``,
  открытые и просроченные — на сейчас;
- сообщения в Telegram (``Message``): бот сохраняет каждое сообщение группы,
  где он есть. Человек узнаётся по привязанному Telegram (``User.telegram_id``)
  или по нику (``telegram_username`` + ``additional_telegram_usernames``).
  Сообщение «по проекту» — в чате, привязанном к проекту командой
  ``/chatproject`` (``Chat.project_id``);
- вечерние отчёты (``EveningReport``) — по одному на день;
- деплои — уровень ПРОЕКТА, из Saturn (``services/saturn_deploys.py``): кто
  именно выкатил, Saturn не знает (выкатывает общий токен API).

Игровой части (очки, серии, лига) НЕТ — владелец 01.12.2026, посмотрев первый
вариант: «лига не нужна, убрать игровой стиль, больше официальный рабочий».
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Optional

# Две недели тишины — уже «не активен».
ACTIVE_WINDOW_DAYS = 14


def is_weekend(d: date) -> bool:
    return d.weekday() >= 5


def workdays_between(start: date, end: date) -> int:
    n = 0
    d = start
    while d <= end:
        if not is_weekend(d):
            n += 1
        d += timedelta(days=1)
    return n


@dataclass
class DayTotals:
    tasks_done: int = 0
    messages: int = 0
    reports: int = 0

    @property
    def active(self) -> bool:
        return bool(self.tasks_done or self.messages or self.reports)


@dataclass
class Activity:
    """Накопитель по одному человеку: дни → итоги."""
    days: dict[date, DayTotals] = field(default_factory=dict)
    last_at: Optional[datetime] = None

    def day(self, d: date) -> DayTotals:
        return self.days.setdefault(d, DayTotals())

    def touch(self, at: Optional[datetime]) -> None:
        if at and (self.last_at is None or at > self.last_at):
            self.last_at = at


def is_active(last_at: Optional[datetime], now: datetime) -> bool:
    return last_at is not None and (now - last_at) <= timedelta(days=ACTIVE_WINDOW_DAYS)
