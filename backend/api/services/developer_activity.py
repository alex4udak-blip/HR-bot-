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

Игровая часть (стиль Duolingo, выбор владельца «вид + игра»):
- **серия** — дни подряд с любой активностью; выходной без активности серию
  не рвёт (и не добавляет), сегодняшний день ещё не прожит — пустой «сегодня»
  серию тоже не рвёт;
- **очки (XP)** — ``XP_TASK`` за закрытую задачу (+``XP_ON_TIME``, если до
  срока), ``XP_REPORT`` за вечерний отчёт, ``XP_MESSAGE`` за сообщение, но не
  больше ``XP_MESSAGES_DAY_CAP`` в день — болтовня не обгоняет работу;
- **лига недели** — очки с понедельника по сегодня.
Формулы — здесь и только здесь; страница показывает их же словами.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Iterable, Optional

XP_TASK = 10
XP_ON_TIME = 5
XP_REPORT = 15
XP_MESSAGE = 1
XP_MESSAGES_DAY_CAP = 20

# Неделя тишины — уже «не активен» (пустой «сегодня» не считается).
ACTIVE_WINDOW_DAYS = 14


def is_weekend(d: date) -> bool:
    return d.weekday() >= 5


def streaks(active: Iterable[date], today: date) -> tuple[int, int]:
    """(текущая серия, лучшая серия). Выходной без активности — пропуск, не обрыв."""
    days = set(active)
    if not days:
        return 0, 0
    # Текущая: сегодня ещё не закончилось — пустой «сегодня» не рвёт серию.
    current = 0
    d = today
    if d not in days:
        d -= timedelta(days=1)
    while True:
        if d in days:
            current += 1
        elif not is_weekend(d):
            break
        d -= timedelta(days=1)
        if d < min(days):
            break
    # Лучшая — тем же правилом по всему окну.
    best = run = 0
    d = min(days)
    last = max(days)
    while d <= last:
        if d in days:
            run += 1
            best = max(best, run)
        elif not is_weekend(d):
            run = 0
        d += timedelta(days=1)
    return current, max(best, current)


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
    on_time: int = 0
    messages: int = 0
    reports: int = 0

    @property
    def active(self) -> bool:
        return bool(self.tasks_done or self.messages or self.reports)

    @property
    def xp(self) -> int:
        return (
            self.tasks_done * XP_TASK
            + self.on_time * XP_ON_TIME
            + min(self.messages * XP_MESSAGE, XP_MESSAGES_DAY_CAP)
            + (XP_REPORT if self.reports else 0)
        )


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

    def xp_between(self, start: date, end: date) -> int:
        return sum(t.xp for d, t in self.days.items() if start <= d <= end)


def week_start(today: date) -> date:
    return today - timedelta(days=today.weekday())


def is_active(last_at: Optional[datetime], now: datetime) -> bool:
    return last_at is not None and (now - last_at) <= timedelta(days=ACTIVE_WINDOW_DAYS)
