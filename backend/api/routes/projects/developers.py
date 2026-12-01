"""«Разработчики» — активность разработчиков по проектам (01.12.2026).

``GET /api/projects/developers?days=30`` — правила подсчёта в
``services/developer_activity.py``, деплои — ``services/saturn_deploys.py``.

Видят руководители (решение владельца 01.12.2026): владелец организации и
суперадмин — всех, лид отдела — людей своих отделов (то же правило, что у
«Команды», ``analytics.get_resource_allocation``). Остальным — 403: здесь
видно, кто сколько пишет в чатах и сколько закрывает.
"""
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Optional

from fastapi import Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...models.database import Chat, EveningReport, Message
from ...services import developer_activity as act
from ...services.saturn_deploys import deploys_by_project, saturn_connected
from .common import (
    DepartmentMember, DeptRole, Project, ProjectMember, ProjectRole, ProjectTask,
    TaskStatus, User, get_current_user, get_db, get_user_org, has_full_access,
)

# День считаем по Москве: «вечерний отчёт», дайджест бота и рабочий день
# команды — московские. Сообщение в 01:30 по Москве — это уже следующий день.
DAY_SHIFT = timedelta(hours=3)
CLOSED = {TaskStatus.done.value, TaskStatus.cancelled.value}


def _sv(v) -> str:
    return v.value if hasattr(v, "value") else str(v)


def _day(at: datetime) -> date:
    return (at + DAY_SHIFT).date()


async def _visible_user_ids(current_user: User, org, db: AsyncSession) -> Optional[set[int]]:
    """None — все; множество — только эти люди (лид); пусто → 403."""
    if await has_full_access(current_user, org, db):
        return None
    dept_ids = (await db.execute(
        select(DepartmentMember.department_id).where(
            DepartmentMember.user_id == current_user.id,
            DepartmentMember.role.in_([DeptRole.lead, DeptRole.sub_admin]),
        )
    )).scalars().all()
    if not dept_ids:
        raise HTTPException(status_code=403, detail="Раздел «Разработчики» — для руководителей")
    ids = set((await db.execute(
        select(DepartmentMember.user_id).where(DepartmentMember.department_id.in_(dept_ids))
    )).scalars().all())
    ids.add(current_user.id)
    return ids


async def get_developers(
    days: int = Query(30, ge=7, le=180),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    org = await get_user_org(current_user, db)
    if not org:
        raise HTTPException(status_code=400, detail="User not in an organization")
    visible = await _visible_user_ids(current_user, org, db)

    now = datetime.utcnow()
    today = _day(now)
    start = today - timedelta(days=days - 1)
    start_dt = datetime.combine(start, datetime.min.time()) - DAY_SHIFT
    week_from = act.week_start(today)

    # --- Кто разработчик: роль developer хотя бы в одном проекте организации.
    member_q = (
        select(ProjectMember.user_id, ProjectMember.project_id, ProjectMember.role)
        .join(Project, Project.id == ProjectMember.project_id)
        .where(Project.org_id == org.id)
    )
    memberships = (await db.execute(member_q)).all()
    dev_ids = {m.user_id for m in memberships if _sv(m.role) == ProjectRole.developer.value}
    if visible is not None:
        dev_ids &= visible
    if not dev_ids:
        return {"period": {"days": days, "from": start, "to": today}, "saturn": {"connected": saturn_connected()}, "developers": []}

    users = {u.id: u for u in (await db.execute(select(User).where(User.id.in_(dev_ids)))).scalars().all()}
    role_of: dict[tuple[int, int], str] = {
        (m.user_id, m.project_id): _sv(m.role) for m in memberships if m.user_id in dev_ids
    }

    # --- Задачи: все, где разработчик исполнитель, в проектах организации.
    tasks = (await db.execute(
        select(ProjectTask.assignee_id, ProjectTask.project_id, ProjectTask.status,
               ProjectTask.due_date, ProjectTask.completed_at, ProjectTask.updated_at)
        .join(Project, Project.id == ProjectTask.project_id)
        .where(Project.org_id == org.id, ProjectTask.assignee_id.in_(dev_ids))
    )).all()

    project_ids = {pid for (uid, pid) in role_of} | {t.project_id for t in tasks}
    projects = {p.id: p for p in (await db.execute(
        select(Project).where(Project.id.in_(project_ids))
    )).scalars().all()} if project_ids else {}

    activity: dict[int, act.Activity] = defaultdict(act.Activity)
    # per (user, project)
    pstat: dict[tuple[int, int], dict] = defaultdict(lambda: {
        "tasks_done": 0, "tasks_open": 0, "tasks_overdue": 0, "tasks_total": 0,
        "messages": 0, "last_activity_at": None,
    })

    def bump_last(key, at):
        cur = pstat[key]["last_activity_at"]
        if at and (cur is None or at > cur):
            pstat[key]["last_activity_at"] = at

    for t in tasks:
        key = (t.assignee_id, t.project_id)
        s = pstat[key]
        s["tasks_total"] += 1
        status = _sv(t.status)
        if status not in CLOSED:
            s["tasks_open"] += 1
            if t.due_date and t.due_date < now:
                s["tasks_overdue"] += 1
        if status == TaskStatus.done.value and t.completed_at:
            bump_last(key, t.completed_at)
            activity[t.assignee_id].touch(t.completed_at)
            if t.completed_at >= start_dt:
                s["tasks_done"] += 1
                day = activity[t.assignee_id].day(_day(t.completed_at))
                day.tasks_done += 1
                if t.due_date and _day(t.completed_at) <= _day(t.due_date):
                    day.on_time += 1

    # --- Сообщения в Telegram: по привязанному аккаунту или по нику.
    by_tg: dict[int, int] = {}
    by_nick: dict[str, int] = {}
    for u in users.values():
        if u.telegram_id:
            by_tg[u.telegram_id] = u.id
        for nick in [u.telegram_username, *(u.additional_telegram_usernames or [])]:
            if nick:
                by_nick[nick.lstrip("@").lower()] = u.id
    msg_filter = []
    if by_tg:
        msg_filter.append(Message.telegram_user_id.in_(list(by_tg)))
    if by_nick:
        msg_filter.append(func.lower(Message.username).in_(list(by_nick)))
    chat_names: dict[int, str] = {}
    chat_msgs: dict[int, dict[int, int]] = defaultdict(lambda: defaultdict(int))
    if msg_filter:
        rows = (await db.execute(
            select(Message.telegram_user_id, Message.username, Message.timestamp,
                   Chat.id.label("chat_id"), Chat.project_id,
                   func.coalesce(Chat.custom_name, Chat.title).label("chat_name"))
            .join(Chat, Chat.id == Message.chat_id)
            .where(Chat.org_id == org.id, Chat.deleted_at.is_(None),
                   Message.timestamp >= start_dt, or_(*msg_filter))
        )).all()
        for r in rows:
            uid = by_tg.get(r.telegram_user_id) or by_nick.get((r.username or "").lower())
            if uid is None:
                continue
            activity[uid].touch(r.timestamp)
            activity[uid].day(_day(r.timestamp)).messages += 1
            chat_names[r.chat_id] = r.chat_name
            chat_msgs[uid][r.chat_id] += 1
            if r.project_id:
                key = (uid, r.project_id)
                pstat[key]["messages"] += 1
                bump_last(key, r.timestamp)
                project_ids.add(r.project_id)
        # Когда писал последний раз — и раньше периода (иначе «давно не писал» не видно).
        last_rows = (await db.execute(
            select(Message.telegram_user_id, func.lower(Message.username).label("nick"),
                   func.max(Message.timestamp).label("last"))
            .join(Chat, Chat.id == Message.chat_id)
            .where(Chat.org_id == org.id, Chat.deleted_at.is_(None), or_(*msg_filter))
            .group_by(Message.telegram_user_id, func.lower(Message.username))
        )).all()
        last_msg: dict[int, datetime] = {}
        for r in last_rows:
            uid = by_tg.get(r.telegram_user_id) or by_nick.get(r.nick or "")
            if uid and r.last and (uid not in last_msg or r.last > last_msg[uid]):
                last_msg[uid] = r.last
    else:
        last_msg = {}

    # Проекты, где человек только писал в чат, тоже нужны в выдаче.
    missing = project_ids - set(projects)
    if missing:
        for p in (await db.execute(select(Project).where(Project.id.in_(missing), Project.org_id == org.id))).scalars().all():
            projects[p.id] = p

    # --- Вечерние отчёты.
    reports = (await db.execute(
        select(EveningReport.user_id, EveningReport.report_date, EveningReport.created_at)
        .where(EveningReport.org_id == org.id, EveningReport.user_id.in_(dev_ids),
               EveningReport.report_date >= start)
    )).all()
    report_days: dict[int, set[date]] = defaultdict(set)
    for r in reports:
        if r.report_date in report_days[r.user_id]:
            continue
        report_days[r.user_id].add(r.report_date)
        activity[r.user_id].day(r.report_date).reports += 1
        activity[r.user_id].touch(r.created_at)

    # --- Деплои проектов (Saturn).
    deploys = await deploys_by_project(db, sorted(projects))

    def deploy_info(pid: int):
        if deploys is None or pid not in deploys:
            return None
        items = deploys[pid]
        in_period = [d for d in items if d["at"] and d["at"] >= start_dt]
        last = items[0] if items else None
        return {
            "count": len(in_period),
            "failed": sum(1 for d in in_period if d["status"] not in ("finished", "success")),
            "last_at": last["at"] if last else None,
            "last_status": last["status"] if last else None,
            "last_message": last["message"] if last else None,
        }

    expected_reports = act.workdays_between(start, today)
    result = []
    for uid in sorted(dev_ids, key=lambda i: (users[i].name or "").lower() if i in users else ""):
        u = users.get(uid)
        if u is None:
            continue
        a = activity[uid]
        if uid in last_msg:
            a.touch(last_msg[uid])
        active_days = {d for d, t in a.days.items() if t.active}
        cur, best = act.streaks(active_days, today)
        daily = []
        d = start
        while d <= today:
            t = a.days.get(d) or act.DayTotals()
            daily.append({"date": d, "tasks_done": t.tasks_done, "messages": t.messages,
                          "reports": t.reports, "xp": t.xp})
            d += timedelta(days=1)
        user_projects = []
        for pid in sorted({p for (x, p) in list(pstat) + list(role_of) if x == uid}):
            p = projects.get(pid)
            if p is None:
                continue
            s = pstat[(uid, pid)]
            user_projects.append({
                "project_id": pid, "name": p.name, "color": p.color, "status": _sv(p.status),
                "prefix": p.prefix, "role": role_of.get((uid, pid)),
                **s, "deploys": deploy_info(pid),
            })
        user_projects.sort(key=lambda x: (x["role"] != ProjectRole.developer.value,
                                          -(x["tasks_done"] + x["messages"]), x["name"].lower()))
        totals = {
            "tasks_done": sum(x.tasks_done for d0, x in a.days.items() if d0 >= start),
            "tasks_open": sum(x["tasks_open"] for x in user_projects),
            "tasks_overdue": sum(x["tasks_overdue"] for x in user_projects),
            "messages": sum(x.messages for d0, x in a.days.items() if d0 >= start),
            "project_messages": sum(x["messages"] for x in user_projects),
            "reports": len(report_days[uid]),
            "reports_expected": expected_reports,
            "active_days": len({d0 for d0 in active_days if d0 >= start}),
        }
        top_chats = sorted(chat_msgs[uid].items(), key=lambda kv: -kv[1])[:5]
        result.append({
            "user_id": uid,
            "name": u.name,
            "telegram_username": u.telegram_username,
            "telegram_linked": bool(u.telegram_id),
            "last_activity_at": a.last_at,
            "last_message_at": last_msg.get(uid),
            "active": act.is_active(a.last_at, now),
            "streak": {"current": cur, "best": best},
            "xp": {"period": a.xp_between(start, today), "week": a.xp_between(week_from, today)},
            "totals": totals,
            "daily": daily,
            "projects": user_projects,
            "chats": [{"chat_id": cid, "name": chat_names.get(cid), "messages": n} for cid, n in top_chats],
        })
    return {
        "period": {"days": days, "from": start, "to": today, "week_from": week_from},
        "saturn": {"connected": deploys is not None},
        "rules": {"xp_task": act.XP_TASK, "xp_on_time": act.XP_ON_TIME, "xp_report": act.XP_REPORT,
                  "xp_message": act.XP_MESSAGE, "xp_messages_day_cap": act.XP_MESSAGES_DAY_CAP,
                  "active_window_days": act.ACTIVE_WINDOW_DAYS},
        "developers": result,
    }
