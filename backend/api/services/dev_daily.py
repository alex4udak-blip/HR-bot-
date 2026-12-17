"""Ежедневный план разработчика, сводка владельцу и пятничный разговор (17.12.2026).

Владелец: «я сам лично мало знаю, что они делают на проектах — задачи они ставят
сами себе», «нужно каждый день и в пятницу разговор с каждым». Чтобы восемь
человек не съедали весь день, касание разбито так:

- **10:00 МСК, будни** — бот пишет каждому разработчику в личку «что сделаешь
  сегодня» (с целью недели, если она есть). Ответ — простым сообщением боту.
- **11:00 МСК, будни** — подписчику (владелец включает сам: кнопка на странице
  «Разработчики» или /devdigest) приходит ОДНО сообщение: наверху те, у кого
  что-то не так (не ответил, вчера без отчёта, обещал — следов нет), ниже —
  по строке на остальных.
- **Пятница** — на странице «Разработчики», вкладка «Неделя»: по человеку
  цель недели, пять дней «обещал → следы», замечания и вопросы к разговору;
  итог цели и цель на следующую неделю пишутся там же.

Разработчик — роль «Разработчик» хотя бы в одном проекте (как на странице).
«Следы» дня — вечерний отчёт, закрытые задачи и коммиты (если подключён GitHub).
"""
from __future__ import annotations

import html
import logging
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Awaitable, Callable, Optional

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.database import (
    DataMigrationMark, DevDayPlan, DevWeekGoal, EveningReport, OrgMember, Organization,
    Project, ProjectMember, ProjectRole, ProjectTask, TaskStatus, User,
)

logger = logging.getLogger("hr-analyzer.dev_daily")

MSK = timezone(timedelta(hours=3))
ASK_HOURS = (10, 11)        # спрашиваем с 10:00; перезапуск в 10-м или 11-м часу не теряет вопрос
DIGEST_HOURS = (11, 12)     # сводка — с 11:00 (час на ответы)
SUBSCRIBERS_KEY = "dev_digest_subscribers"   # organizations.settings: [user_id]
PLAN_MAX = 2000
WEEKDAY_SHORT = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
WEEKDAY_FULL = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
MONTHS_GEN = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа",
              "сентября", "октября", "ноября", "декабря"]
RESULTS = {"done", "partial", "missed"}


# ── Даты ────────────────────────────────────────────────────────────────────

def msk_now(now: Optional[datetime] = None) -> datetime:
    """Сейчас по Москве. ``now`` — наивное UTC (для тестов)."""
    if now is None:
        return datetime.now(MSK)
    return now.replace(tzinfo=timezone.utc).astimezone(MSK)


def is_workday(d: date) -> bool:
    return d.weekday() < 5


def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def prev_workday(d: date) -> date:
    p = d - timedelta(days=1)
    while not is_workday(p):
        p -= timedelta(days=1)
    return p


def day_bounds_utc(d: date) -> tuple[datetime, datetime]:
    """Московские сутки в наивном UTC — так хранятся даты в базе."""
    start = datetime(d.year, d.month, d.day) - timedelta(hours=3)
    return start, start + timedelta(days=1)


def human_day(d: date) -> str:
    return f"{WEEKDAY_FULL[d.weekday()]}, {d.day} {MONTHS_GEN[d.month - 1]}"


def _short(text: Optional[str], limit: int = 160) -> str:
    t = " ".join((text or "").split())
    return t if len(t) <= limit else t[: limit - 1].rstrip() + "…"


def _e(text: Optional[str]) -> str:
    return html.escape(text or "", quote=False)


# ── Кто разработчик ─────────────────────────────────────────────────────────

async def developers_of_org(db: AsyncSession, org_id: int) -> dict[int, User]:
    """Активные люди с ролью «Разработчик» хотя бы в одном проекте организации."""
    rows = (await db.execute(
        select(ProjectMember.user_id, ProjectMember.role)
        .join(Project, Project.id == ProjectMember.project_id)
        .where(Project.org_id == org_id)
    )).all()
    ids = {r.user_id for r in rows if getattr(r.role, "value", r.role) == ProjectRole.developer.value}
    if not ids:
        return {}
    users = (await db.execute(
        select(User).where(User.id.in_(ids), User.is_active.isnot(False))
    )).scalars().all()
    return {u.id: u for u in users}


async def orgs_with_developers(db: AsyncSession) -> list[int]:
    rows = (await db.execute(
        select(Project.org_id).join(ProjectMember, ProjectMember.project_id == Project.id)
        .where(ProjectMember.role == ProjectRole.developer).distinct()
    )).scalars().all()
    return sorted(set(rows))


def first_name(user: User) -> str:
    return (user.name or "").split()[0] if (user.name or "").strip() else "привет"


# ── Утренний вопрос ─────────────────────────────────────────────────────────

async def week_goal_of(db: AsyncSession, user_id: int, ws: date) -> Optional[DevWeekGoal]:
    return (await db.execute(
        select(DevWeekGoal).where(DevWeekGoal.user_id == user_id, DevWeekGoal.week_start == ws)
    )).scalar_one_or_none()


def ask_text(user: User, goal: Optional[str]) -> str:
    lines = [f"☀️ Доброе утро, {_e(first_name(user))}! Что сделаешь сегодня?",
             "Напиши 1–3 пункта ответом сюда — что к вечеру будет готово."]
    if goal:
        lines.append(f"\n🎯 Цель недели: {_e(_short(goal, 300))}")
    return "\n".join(lines)


def ask_error_kind(exc: Exception) -> str:
    """Почему не дошло: человек не нажимал Start у бота / прочее."""
    name = type(exc).__name__
    text = str(exc).lower()
    if "Forbidden" in name or "chat not found" in text or "blocked" in text:
        return "blocked"
    return "failed"


async def claim_ask(db: AsyncSession, org_id: int, user_id: int, day: date) -> Optional[DevDayPlan]:
    """Застолбить вопрос за человеком и днём: None — уже спрашивали (перезапуск, вторая копия)."""
    plan = DevDayPlan(org_id=org_id, user_id=user_id, plan_date=day)
    db.add(plan)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        return None
    return plan


SendFn = Callable[[int, str], Awaitable[int]]   # (telegram_id, html) → message_id


async def ask_org(db: AsyncSession, org_id: int, day: date, send: SendFn) -> dict:
    """Спросить план у всех разработчиков организации, кого сегодня ещё не спрашивали."""
    stats = {"asked": 0, "no_telegram": 0, "blocked": 0, "failed": 0}
    devs = await developers_of_org(db, org_id)
    ws = week_start(day)
    for uid, user in devs.items():
        plan = await claim_ask(db, org_id, uid, day)
        if plan is None:
            continue
        if not user.telegram_id:
            plan.ask_error = "no_telegram"
            stats["no_telegram"] += 1
            await db.commit()
            continue
        goal = await week_goal_of(db, uid, ws)
        try:
            msg_id = await send(user.telegram_id, ask_text(user, goal.goal if goal else None))
            plan.asked_at = datetime.utcnow()
            plan.ask_message_id = msg_id
            stats["asked"] += 1
        except Exception as e:   # noqa: BLE001 — один недоставленный вопрос не мешает остальным
            plan.ask_error = ask_error_kind(e)
            stats[plan.ask_error] += 1
            logger.info(f"DEV_PLAN_ASK не доставлен user={uid}: {type(e).__name__}: {e}")
        await db.commit()
    if any(stats.values()):
        logger.info(f"DEV_PLAN_ASK org={org_id} {day}: {stats}")
    return stats


# ── Ответ разработчика ──────────────────────────────────────────────────────

async def _is_admin(db: AsyncSession, user: User) -> bool:
    if getattr(user.role, "value", user.role) == "superadmin":
        return True
    role = (await db.execute(
        select(OrgMember.role).where(OrgMember.user_id == user.id)
    )).scalars().first()
    return getattr(role, "value", role) in ("owner", "admin")


async def match_plan_message(db: AsyncSession, telegram_id: int, reply_to: Optional[int],
                             day: date) -> Optional[tuple[int, str]]:
    """Это сообщение в личке — план на сегодня? → (id плана, режим) или None.

    Режимы: ``first`` — первый ответ на утренний вопрос; ``replace`` — ответ на
    вопрос или на подтверждение бота (правка плана); ``append`` — ещё одно
    сообщение того же дня от разработчика (дописываем). Владельцу/админу, который
    сам разработчик, «дописываем» только ответом — иначе свободный вопрос в личке
    (AI-сводка по команде) уходил бы в план.
    """
    user = (await db.execute(select(User).where(User.telegram_id == telegram_id))).scalars().first()
    if user is None:
        return None
    plan = (await db.execute(
        select(DevDayPlan).where(DevDayPlan.user_id == user.id, DevDayPlan.plan_date == day,
                                 DevDayPlan.ask_message_id.isnot(None))
    )).scalar_one_or_none()
    if plan is None:
        return None
    if reply_to is not None:
        if reply_to in (plan.ask_message_id, plan.reply_message_id):
            return plan.id, ("first" if plan.text is None else "replace")
        return None   # ответ на какое-то другое сообщение бота (чат заявки и т.п.)
    if plan.text is None:
        return plan.id, "first"
    if await _is_admin(db, user):
        return None
    return plan.id, "append"


async def save_plan(db: AsyncSession, plan_id: int, text: str, mode: str) -> DevDayPlan:
    plan = (await db.execute(select(DevDayPlan).where(DevDayPlan.id == plan_id))).scalar_one()
    text = (text or "").strip()
    if mode == "append" and plan.text:
        plan.text = f"{plan.text}\n{text}"[:PLAN_MAX]
    else:
        plan.text = text[:PLAN_MAX]
    plan.answered_at = datetime.utcnow()
    await db.commit()
    logger.info(f"DEV_PLAN {mode}: user={plan.user_id} {plan.plan_date} ({len(plan.text)} симв.)")
    return plan


def confirm_text(mode: str) -> str:
    if mode == "append":
        return "➕ Дописал к плану на сегодня."
    if mode == "replace":
        return "✏️ Поправил план на сегодня."
    return ("✅ Записал план на сегодня. Вечером — отчёт в рабочий чат.\n"
            "Поправить план — ответь на это сообщение.")


# ── Следы дня: отчёт, задачи, код ───────────────────────────────────────────

async def day_traces(db: AsyncSession, org: Organization, users: dict[int, User],
                     days: list[date]) -> tuple[dict, bool]:
    """{uid: {day: {"report": bool, "tasks": int, "commits": int|None}}}, код_виден."""
    out: dict[int, dict[date, dict]] = defaultdict(dict)
    if not users or not days:
        return out, False
    first, last = min(days), max(days)
    lo, _ = day_bounds_utc(first)
    _, hi = day_bounds_utc(last)
    for uid in users:
        for d in days:
            out[uid][d] = {"report": False, "tasks": 0, "commits": None}

    reports = (await db.execute(
        select(EveningReport.user_id, EveningReport.report_date)
        .where(EveningReport.org_id == org.id, EveningReport.user_id.in_(list(users)),
               EveningReport.report_date >= first, EveningReport.report_date <= last)
    )).all()
    for r in reports:
        if r.report_date in out[r.user_id]:
            out[r.user_id][r.report_date]["report"] = True

    done = (await db.execute(
        select(ProjectTask.assignee_id, ProjectTask.completed_at)
        .join(Project, Project.id == ProjectTask.project_id)
        .where(Project.org_id == org.id, ProjectTask.assignee_id.in_(list(users)),
               ProjectTask.status == TaskStatus.done,
               ProjectTask.completed_at >= lo, ProjectTask.completed_at < hi)
    )).all()
    for t in done:
        d = (t.completed_at + timedelta(hours=3)).date()
        if d in out[t.assignee_id]:
            out[t.assignee_id][d]["tasks"] += 1

    # Коммиты — тем же разбором, что страница «Разработчики» (привязки, почты, кэш 10 мин).
    code_known = False
    try:
        from ..routes.projects.developers import _github_block
        git = await _github_block(db, org, users, {}, lo, datetime.utcnow(), True)
    except Exception as e:   # noqa: BLE001 — без кода сводка всё равно нужна
        logger.warning(f"DEV_DIGEST github: {e}")
        git = {"connected": False}
    if git.get("connected"):
        code_known = True
        known = git.get("known_users") or set()
        for uid in users:
            if uid not in known:
                continue
            for d in days:
                out[uid][d]["commits"] = 0
            for at in git["commit_times"].get(uid, []):
                d = (at + timedelta(hours=3)).date()
                if d in out[uid]:
                    out[uid][d]["commits"] += 1
    return out, code_known


def has_trace(t: dict) -> bool:
    return bool(t.get("report") or t.get("tasks") or t.get("commits"))


def trace_line(t: dict) -> str:
    parts = ["отчёт ✓" if t.get("report") else "без отчёта"]
    if t.get("tasks"):
        n = t["tasks"]
        parts.append(f"{n} {_plural(n, 'задача', 'задачи', 'задач')}")
    if t.get("commits"):
        n = t["commits"]
        parts.append(f"{n} {_plural(n, 'коммит', 'коммита', 'коммитов')}")
    elif t.get("commits") == 0:
        parts.append("кода нет")
    return " · ".join(parts)


def _plural(n: int, one: str, few: str, many: str) -> str:
    n10, n100 = n % 10, n % 100
    if n10 == 1 and n100 != 11:
        return one
    if 2 <= n10 <= 4 and not 12 <= n100 <= 14:
        return few
    return many


# ── Сводка владельцу в 11:00 ────────────────────────────────────────────────

def ask_problem(plan: Optional[DevDayPlan]) -> Optional[str]:
    if plan is None:
        return None
    if plan.ask_error == "no_telegram":
        return "Telegram не привязан — бот не может спросить план"
    if plan.ask_error == "blocked":
        return "не нажимал Start у бота — утренний вопрос не доходит"
    if plan.ask_error:
        return "утренний вопрос не доставлен"
    if not plan.text:
        return "не ответил, что делает сегодня"
    return None


async def build_digest(db: AsyncSession, org: Organization, today: date) -> Optional[str]:
    """Текст сводки (HTML) или None, если разработчиков нет."""
    devs = await developers_of_org(db, org.id)
    if not devs:
        return None
    yday = prev_workday(today)
    plans = (await db.execute(
        select(DevDayPlan).where(DevDayPlan.user_id.in_(list(devs)),
                                 DevDayPlan.plan_date.in_([today, yday]))
    )).scalars().all()
    plan_of = {(p.user_id, p.plan_date): p for p in plans}
    goals = {g.user_id: g for g in (await db.execute(
        select(DevWeekGoal).where(DevWeekGoal.user_id.in_(list(devs)),
                                  DevWeekGoal.week_start == week_start(today))
    )).scalars().all()}
    traces, code_known = await day_traces(db, org, devs, [yday])

    flagged, fine = [], []
    for uid, user in sorted(devs.items(), key=lambda kv: (kv[1].name or "").lower()):
        tp, yp = plan_of.get((uid, today)), plan_of.get((uid, yday))
        t = traces[uid][yday]
        flags = []
        problem = ask_problem(tp)
        if problem:
            flags.append(problem)
        if yp and yp.text and not has_trace(t):
            flags.append("вчера обещал — следов нет: ни отчёта, ни закрытых задач" + (", ни кода" if code_known else ""))
        elif not t["report"]:
            flags.append("вчера без вечернего отчёта")
        row = {"user": user, "today": tp, "yday": yp, "trace": t, "goal": goals.get(uid), "flags": flags}
        (flagged if flags else fine).append(row)

    word = "вчера" if (today - yday).days == 1 else f"в {WEEKDAY_SHORT[yday.weekday()]}"
    out = [f"☀️ <b>Разработчики · {human_day(today)}</b>"]
    if flagged:
        out.append(f"\n⚠️ <b>Требуют внимания · {len(flagged)}</b>")
        for r in flagged:
            out.append(f"\n<b>{_e(r['user'].name)}</b>")
            out += [f"• {_e(f.replace('вчера', word, 1))}" for f in r["flags"]]
            out += _plan_lines(r, word)
    if fine:
        out.append(f"\n✅ <b>В порядке · {len(fine)}</b>")
        for r in fine:
            out.append(f"\n<b>{_e(r['user'].name)}</b>")
            out += _plan_lines(r, word)
    if not code_known:
        out.append("\n<i>Код не виден: у бэкенда нет GITHUB_TOKEN — «следы» без коммитов.</i>")
    return "\n".join(out)


def _plan_lines(r: dict, word: str) -> list[str]:
    lines = []
    if r["goal"] and r["goal"].goal:
        lines.append(f"🎯 {_e(_short(r['goal'].goal, 120))}")
    yp = r["yday"]
    if yp and yp.text:
        lines.append(f"{word}: «{_e(_short(yp.text))}» → {_e(trace_line(r['trace']))}")
    else:
        lines.append(f"{word}: плана не было → {_e(trace_line(r['trace']))}")
    tp = r["today"]
    lines.append(f"сегодня: {_e(_short(tp.text))}" if tp and tp.text else "сегодня: —")
    return lines


def digest_subscribers(org: Organization) -> list[int]:
    raw = (org.settings or {}).get(SUBSCRIBERS_KEY) if isinstance(org.settings, dict) else None
    return [int(x) for x in (raw or []) if str(x).isdigit()]


async def set_subscribed(db: AsyncSession, org_id: int, user_id: int, on: bool) -> bool:
    org = (await db.execute(
        select(Organization).where(Organization.id == org_id).with_for_update()
    )).scalar_one()
    subs = [u for u in digest_subscribers(org) if u != user_id]
    if on:
        subs.append(user_id)
    settings = dict(org.settings) if isinstance(org.settings, dict) else {}
    settings[SUBSCRIBERS_KEY] = subs
    org.settings = settings
    await db.commit()
    logger.info(f"DEV_DIGEST subscribe user={user_id} org={org_id} on={on}")
    return on


async def claim_digest(db: AsyncSession, user_id: int, day: date) -> bool:
    db.add(DataMigrationMark(key=f"DEV_DIGEST:{user_id}:{day.isoformat()}"))
    try:
        await db.commit()
        return True
    except IntegrityError:
        await db.rollback()
        return False


async def release_digest(db: AsyncSession, user_id: int, day: date) -> None:
    from sqlalchemy import delete
    await db.execute(delete(DataMigrationMark).where(
        DataMigrationMark.key == f"DEV_DIGEST:{user_id}:{day.isoformat()}"))
    await db.commit()


# ── Пятничный разговор: неделя человека ─────────────────────────────────────

def week_questions(goal: Optional[DevWeekGoal], days: list[dict], overdue: int) -> list[str]:
    """Вопросы к разговору — из того, что неделя показала сама."""
    qs = []
    if goal and goal.goal:
        qs.append(f"Цель недели «{_short(goal.goal, 100)}» — покажи результат: с экрана или ссылкой.")
    else:
        qs.append("Цели на эту неделю не было — договоритесь, что он покажет в следующую пятницу.")
    # Утро сегодняшнего дня уже прошло, а вечер — нет: отчёт и «следы» сегодня не спрашиваем.
    silent = [d for d in days if d["past"] and d["asked"] and not d["plan"] and d["ask_error"] is None]
    if silent:
        qs.append(f"Не ответил утром: {', '.join(WEEKDAY_SHORT[d['weekday']] for d in silent)} — почему?")
    closed = [d for d in days if d["past"] and not d["today"]]
    empty = [d for d in closed if d["plan"] and not has_trace(d)]
    for d in empty[:2]:
        qs.append(f"В {WEEKDAY_SHORT[d['weekday']]} обещал «{_short(d['plan'], 80)}» — следов нет. Что получилось?")
    no_report = [d for d in closed if not d["report"]]
    if no_report:
        qs.append(f"Без вечернего отчёта: {', '.join(WEEKDAY_SHORT[d['weekday']] for d in no_report)} — что мешало?")
    if overdue:
        qs.append(f"Просрочено задач: {overdue} — что с ними и какой новый срок?")
    qs.append("Что мешает работать быстрее — где нужна помощь?")
    return qs


async def week_view(db: AsyncSession, org: Organization, user_ids: Optional[set[int]],
                    ws: date, today: date) -> dict:
    devs = await developers_of_org(db, org.id)
    if user_ids is not None:
        devs = {k: v for k, v in devs.items() if k in user_ids}
    days = [ws + timedelta(days=i) for i in range(5)]
    next_ws = ws + timedelta(days=7)
    if not devs:
        return {"week_start": ws, "next_week_start": next_ws, "code_known": False, "developers": []}
    ids = list(devs)
    plans = {(p.user_id, p.plan_date): p for p in (await db.execute(
        select(DevDayPlan).where(DevDayPlan.user_id.in_(ids), DevDayPlan.plan_date.in_(days))
    )).scalars().all()}
    goals = {(g.user_id, g.week_start): g for g in (await db.execute(
        select(DevWeekGoal).where(DevWeekGoal.user_id.in_(ids), DevWeekGoal.week_start.in_([ws, next_ws]))
    )).scalars().all()}
    past_days = [d for d in days if d <= today]
    traces, code_known = await day_traces(db, org, devs, past_days)
    _, now_hi = day_bounds_utc(today)
    overdue_rows = (await db.execute(
        select(ProjectTask.assignee_id, ProjectTask.due_date, ProjectTask.status)
        .join(Project, Project.id == ProjectTask.project_id)
        .where(Project.org_id == org.id, ProjectTask.assignee_id.in_(ids),
               ProjectTask.due_date.isnot(None),
               ProjectTask.status.notin_([TaskStatus.done, TaskStatus.cancelled]))
    )).all()
    overdue: dict[int, int] = defaultdict(int)
    for r in overdue_rows:
        if (r.due_date + timedelta(hours=3)).date() < today:
            overdue[r.assignee_id] += 1

    result = []
    for uid, user in sorted(devs.items(), key=lambda kv: (kv[1].name or "").lower()):
        rows = []
        for d in days:
            p = plans.get((uid, d))
            t = traces.get(uid, {}).get(d) or {"report": False, "tasks": 0, "commits": None}
            rows.append({
                "date": d, "weekday": d.weekday(), "workday": True, "past": d <= today,
                "today": d == today,
                "plan": p.text if p else None,
                "ask_error": p.ask_error if p else None,
                "asked": bool(p and (p.ask_message_id or p.ask_error)),
                **t,
            })
        goal, nxt = goals.get((uid, ws)), goals.get((uid, next_ws))
        result.append({
            "user_id": uid, "name": user.name, "telegram_linked": bool(user.telegram_id),
            "goal": _goal_dict(goal), "next_goal": _goal_dict(nxt),
            "days": rows, "overdue": overdue[uid],
            "questions": week_questions(goal, rows, overdue[uid]),
        })
    return {"week_start": ws, "next_week_start": next_ws, "code_known": code_known, "developers": result}


def _goal_dict(g: Optional[DevWeekGoal]) -> Optional[dict]:
    if g is None:
        return None
    return {"goal": g.goal, "result": g.result, "result_note": g.result_note,
            "updated_at": g.updated_at}


async def upsert_goal(db: AsyncSession, org_id: int, user_id: int, ws: date, set_by: int,
                      fields: dict) -> DevWeekGoal:
    """Записать цель/итог недели. ``fields`` — только переданные ключи (goal, result, result_note)."""
    g = (await db.execute(
        select(DevWeekGoal).where(DevWeekGoal.user_id == user_id, DevWeekGoal.week_start == ws)
        .with_for_update()
    )).scalar_one_or_none()
    if g is None:
        g = DevWeekGoal(org_id=org_id, user_id=user_id, week_start=ws)
        db.add(g)
    for k in ("goal", "result", "result_note"):
        if k in fields:
            v = fields[k]
            setattr(g, k, (v.strip() or None) if isinstance(v, str) else v)
    g.set_by = set_by
    await db.commit()
    await db.refresh(g)
    logger.info(f"DEV_WEEK_GOAL user={user_id} week={ws} by={set_by} keys={sorted(fields)}")
    return g
