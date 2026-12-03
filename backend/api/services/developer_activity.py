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
    commits: int = 0

    @property
    def active(self) -> bool:
        return bool(self.tasks_done or self.messages or self.reports or self.commits)

    @property
    def worked(self) -> bool:
        """«Дело» для сверки с отчётом: код или закрытая задача (чат — не дело)."""
        return bool(self.tasks_done or self.commits)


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


# ── «Дисциплина» (03.12.2026) ──────────────────────────────────────────────
# Владелец: «нам не надо много технических данных, больше про дисциплину и
# организованность». Число коммитов и строк НЕ показатель (с ИИ-помощником
# бывает 60+ коммитов в день) — считаем только КОГДА и КАК человек работает.
# Каждый признак отдаёт status: good / warn / bad, или none — данных нет
# (лучше «не посчитать», чем зелёный ноль).

NIGHT_FROM, NIGHT_TO = 23, 6          # ночь по Москве
TASK_CODE_LOOKBACK = timedelta(days=7)  # код к задаче ищем за неделю до закрытия
MIN_COMMITS_FOR_HOURS = 5


def _status(value: float, good_max: float, warn_max: float) -> str:
    """Чем меньше значение, тем лучше: ≤ good_max — good, ≤ warn_max — warn, иначе bad."""
    if value <= good_max:
        return "good"
    if value <= warn_max:
        return "warn"
    return "bad"


def _counted_workdays(start: date, today: date, active: set[date]) -> list[date]:
    """Рабочие дни периода. Сегодня считается, только если дело уже было: день не кончился."""
    out = []
    d = start
    while d <= today:
        if not is_weekend(d) and (d < today or d in active):
            out.append(d)
        d += timedelta(days=1)
    return out


def rhythm(active: set[date], start: date, today: date) -> dict:
    """Ритм: в сколько рабочих дней было дело и самая длинная пауза (в рабочих днях)."""
    days = _counted_workdays(start, today, active)
    hit = sum(1 for d in days if d in active)
    gap = longest = 0
    for d in days:
        gap = 0 if d in active else gap + 1
        longest = max(longest, gap)
    if not days:
        return {"workdays": 0, "active": 0, "longest_gap": 0, "status": "none"}
    miss_share = 1 - hit / len(days)
    status = max(_status(miss_share, 0.2, 0.5), _status(longest, 2, 4), key=_RANK.get)
    return {"workdays": len(days), "active": hit, "longest_gap": longest, "status": status}


_RANK = {"none": 0, "good": 1, "warn": 2, "bad": 3}


def reports_vs_work(report_days: set[date], work_days: set[date], start: date, today: date,
                    code_known: bool) -> dict:
    """Отчёт против дела.

    - работал (код/задача) в рабочий день, а отчёта нет — сегодня не считаем,
      отчёт пишут вечером;
    - отчёт есть, а дела нет — только если код человека нам виден (иначе
      «без дела» значило бы «без закрытой задачи», а это нечестно).
    """
    work_no_report = sorted(
        d for d in work_days
        if start <= d < today and not is_weekend(d) and d not in report_days
    )
    report_no_work = sorted(d for d in report_days if start <= d <= today and d not in work_days) if code_known else None
    if not report_days and not work_days:
        return {"work_without_report": [], "report_without_work": report_no_work, "reports": 0,
                "code_known": code_known, "status": "none"}
    misses = len(work_no_report) + len(report_no_work or [])
    return {
        "work_without_report": [d.isoformat() for d in work_no_report],
        "report_without_work": [d.isoformat() for d in report_no_work] if report_no_work is not None else None,
        "reports": len([d for d in report_days if start <= d <= today]),
        "code_known": code_known,
        "status": _status(misses, 1, 3),
    }


def tasks_vs_code(tasks: list[dict], commits_by_project: dict[int, list[datetime]],
                  linked_projects: set[int]) -> dict:
    """Задача ↔ код без правила «номер задачи в коммите» (владелец, 03.12.2026: правило
    пока не вводим): задача закрыта, а у человека нет ни одного коммита в репозиториях
    ЕЁ проекта за неделю до закрытия (и день после — коммит мог лечь чуть позже).

    tasks: [{id, title, project_id, project_name, key, completed_at}]. Проверяются только
    задачи проектов, у которых известен репозиторий (``linked_projects``).
    """
    checked = [t for t in tasks if t["project_id"] in linked_projects]
    if not checked:
        return {"checked": 0, "without_code": 0, "examples": [], "status": "none"}
    without = []
    for t in checked:
        done = t["completed_at"]
        lo, hi = done - TASK_CODE_LOOKBACK, done + timedelta(days=1)
        if not any(lo <= c <= hi for c in commits_by_project.get(t["project_id"], [])):
            without.append(t)
    without.sort(key=lambda t: t["completed_at"], reverse=True)
    share = len(without) / len(checked)
    return {
        "checked": len(checked),
        "without_code": len(without),
        "examples": [{**t, "completed_at": t["completed_at"]} for t in without[:5]],
        "status": _status(share, 0.1, 0.3),
    }


def work_hours(commit_times_msk: list[datetime]) -> dict:
    """Ночь (23:00–06:00 по Москве) и выходные — по коммитам. Сигнал перегруза или
    плохого планирования, а не наказание. Меньше 5 коммитов — не считаем."""
    n = len(commit_times_msk)
    night = sum(1 for t in commit_times_msk if t.hour >= NIGHT_FROM or t.hour < NIGHT_TO)
    weekend = sum(1 for t in commit_times_msk if t.weekday() >= 5)
    if n < MIN_COMMITS_FOR_HOURS:
        return {"commits": n, "night": night, "weekend": weekend, "status": "none"}
    worst = max(night, weekend) / n
    return {"commits": n, "night": night, "weekend": weekend, "status": _status(worst, 0.1, 0.25)}


def deploy_lag(pending: dict[int, list[datetime]], names: dict[int, str], now: datetime) -> dict:
    """Выкатка: код человека лежит в основной ветке, а успешного деплоя после него нет.

    pending: {project_id: [время коммитов человека ПОСЛЕ последнего успешного деплоя]}
    — только проекты, где известен и репозиторий, и деплои Saturn.
    """
    if not pending:
        return {"projects": [], "worst_days": 0, "status": "none"}
    rows = []
    for pid, times in pending.items():
        if times:
            rows.append({"project_id": pid, "name": names.get(pid, ""), "commits": len(times),
                         "waiting_days": (now - min(times)).days})
    rows.sort(key=lambda r: -r["waiting_days"])
    worst = rows[0]["waiting_days"] if rows else 0
    return {"projects": rows, "worst_days": worst, "status": _status(worst, 2, 7)}
