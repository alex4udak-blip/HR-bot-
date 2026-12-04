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
- деплои — из Saturn (``services/saturn_deploys.py``). Показываем не число (85%
  деплоев Saturn запускает сам на пуш — это число пушей из GitHub), а ИТОГ по
  проекту: код выкачен, ждёт выкатки или сборка сломана (``ship_state``).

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


def rhythm(active: set[date], start: date, today: date, code_known: bool = True) -> dict:
    """Ритм: в сколько рабочих дней было дело и самая длинная пауза (в рабочих днях).

    Код человека не виден (GitHub не подключён или не привязан) — пустой день
    значит «не писал в чат и не закрывал задач», а не «не работал»: разработчик,
    который весь день коммитит, выглядел прогульщиком (владелец, 04.12.2026: «я
    знаю, что он работает, а показывает, что нет»). Поэтому без кода ритм
    замечанием не бывает — только «хорошо», когда и без кода видно дело.
    """
    days = _counted_workdays(start, today, active)
    hit = sum(1 for d in days if d in active)
    gap = longest = 0
    for d in days:
        gap = 0 if d in active else gap + 1
        longest = max(longest, gap)
    if not days:
        return {"workdays": 0, "active": 0, "longest_gap": 0, "status": "none", "code_known": code_known}
    miss_share = 1 - hit / len(days)
    status = max(_status(miss_share, 0.2, 0.5), _status(longest, 2, 4), key=_RANK.get)
    if not code_known and status != "good":
        status = "none"
    return {"workdays": len(days), "active": hit, "longest_gap": longest, "status": status,
            "code_known": code_known}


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


OK_DEPLOY = {"finished", "success"}
FAILED_DEPLOY = {"failed", "error"}
RUNNING_DEPLOY = {"in_progress", "queued"}
WAIT_GRACE = timedelta(minutes=30)      # пуш только что — деплой ещё не успел начаться
BROKEN_LEFT_HOURS = 24                  # сломал и починил за сутки — рабочий момент


def _sha_eq(a: Optional[str], b: Optional[str]) -> bool:
    if not a or not b:
        return False
    n = min(len(a), len(b), 12)
    return n >= 7 and a[:n].lower() == b[:n].lower()


def ship_state(deploys: list[dict], commits: Optional[list[dict]], now: datetime) -> dict:
    """Итог ОДНОГО приложения: выкачен ли код основной ветки.

    deploys — деплои приложения от новых к старым (``at``, ``status``, ``commit``,
    ``message``, ``trigger``); commits — коммиты основной ветки его репозитория от
    новых к старым (``at``, ``sha``) или None, если GitHub их не видит.

    state: broken — последний деплой упал (``since`` — первое падение подряд);
    waiting — в ветке есть коммиты новее выкаченного (``since`` — самый старый из
    них; ловит и «автодеплой не сработал»); running — деплой идёт; ok; none.
    """
    real = [d for d in deploys if d.get("status") in OK_DEPLOY | FAILED_DEPLOY | RUNNING_DEPLOY]
    if not real:
        return {"state": "none"}
    last = real[0]
    last_ok = next((d for d in real if d["status"] in OK_DEPLOY), None)
    base = {"last_at": last["at"], "last_ok_at": last_ok["at"] if last_ok else None,
            "trigger": last.get("trigger"), "message": last.get("message")}
    if last["status"] in FAILED_DEPLOY:
        first_fail = last
        for d in real:
            if d["status"] in OK_DEPLOY:
                break
            if d["status"] in FAILED_DEPLOY:
                first_fail = d
        return {**base, "state": "broken", "since": first_fail["at"]}
    if last["status"] in RUNNING_DEPLOY:
        return {**base, "state": "running", "since": last["at"]}
    wait = waiting_state(real, commits, now)
    if wait:
        return {**base, **wait}
    return {**base, "state": "ok"}


def waiting_state(deploys: list[dict], commits: Optional[list[dict]], now: datetime) -> Optional[dict]:
    """Есть ли в основной ветке коммиты новее выкаченного (None — нет или не с чем сверить).

    Считать по РЕПОЗИТОРИЮ, а не по приложению: из одного репозитория Saturn может
    собирать несколько приложений и пересобирает только те, чьи файлы менялись
    (Tg Spam, 03.12.2026: последний коммит выкатило одно приложение из пяти, и
    остальные четыре выглядели «ждущими» сутки). Поэтому deploys — деплои ВСЕХ
    приложений репозитория, выкачено — что выкатило любое из них.
    """
    if not commits:
        return None
    last_ok = max((d for d in deploys if d.get("status") in OK_DEPLOY and d.get("at")),
                  key=lambda d: d["at"], default=None)
    if last_ok is None:
        return None
    idx = next((i for i, c in enumerate(commits) if _sha_eq(c.get("sha"), last_ok.get("commit"))), None)
    newer = commits[:idx] if idx is not None else [c for c in commits if c["at"] > last_ok["at"]]
    if not newer:
        return None
    since = min(c["at"] for c in newer)
    if now - since <= WAIT_GRACE:
        return None
    return {"state": "waiting", "since": since, "commits": len(newer), "last_ok_at": last_ok["at"]}


_SHIP_RANK = {"none": 0, "ok": 1, "running": 2, "waiting": 3, "broken": 4}


def worst_ship(states: list[dict]) -> dict:
    """Итог проекта из итогов его приложений: худший, при равных — более давний."""
    if not states:
        return {"state": "none"}

    def key(s: dict):
        since = s.get("since")
        return (_SHIP_RANK[s["state"]], -since.timestamp() if since else 0)
    return max(states, key=key)


def broken_streaks(deploys: list[dict], now: datetime) -> list[dict]:
    """Эпизоды «сборка сломана» одного приложения: подряд упавшие деплои до успешного.

    deploys — от новых к старым. Эпизод: ``start`` (первое падение), ``end`` (успешный
    деплой после; None — сломано до сих пор), ``hours``, ``commit`` / ``trigger`` /
    ``saturn_user_id`` первого падения — по ним ищется, чей это коммит.
    """
    out: list[dict] = []
    fixed_at: Optional[datetime] = None
    first: Optional[dict] = None
    for d in deploys:          # от новых к старым
        st = d.get("status")
        if st in OK_DEPLOY:
            if first is not None:
                out.append(_streak(first, fixed_at, now))
                first = None
            fixed_at = d["at"]
        elif st in FAILED_DEPLOY:
            first = d
    if first is not None:
        out.append(_streak(first, fixed_at, now))
    return out


def _streak(first: dict, end: Optional[datetime], now: datetime) -> dict:
    hours = ((end or now) - first["at"]).total_seconds() / 3600 if first.get("at") else 0
    return {"start": first["at"], "end": end, "hours": round(hours, 1), "open": end is None,
            "commit": first.get("commit"), "trigger": first.get("trigger"),
            "saturn_user_id": first.get("saturn_user_id"), "message": first.get("message")}


def shipping(waiting: list[dict], incidents: list[dict], known: bool) -> dict:
    """«Выкатка» человека: его код ждёт деплоя и сборки, которые он сломал и оставил.

    waiting: [{project_id, name, waiting_days}] — проекты, где коммиты человека
    новее последнего успешного деплоя; incidents: [{project_id, name, hours, open}]
    — эпизоды сломанной сборки, начатые его коммитом. Сломал и починил за сутки —
    не замечание. known — у человека есть что проверять (код виден или есть деплои).
    """
    if not known:
        return {"projects": [], "worst_days": 0, "broken": [], "broken_now": False, "status": "none"}
    waiting = sorted((w for w in waiting if w["waiting_days"] > 0), key=lambda w: -w["waiting_days"])
    worst = waiting[0]["waiting_days"] if waiting else 0
    left = sorted((i for i in incidents if i["hours"] > BROKEN_LEFT_HOURS), key=lambda i: -i["hours"])
    broken_now = any(i["open"] for i in left)
    wait_status = _status(worst, 2, 7)
    if not left:
        broken_status = "good"
    elif len(left) == 1 and not (left[0]["open"] and left[0]["hours"] > 72):
        broken_status = "warn"
    else:
        broken_status = "bad"
    status = max((wait_status, broken_status), key=lambda s: _RANK[s])
    return {"projects": waiting, "worst_days": worst, "broken": left[:5], "broken_now": broken_now,
            "status": status}
