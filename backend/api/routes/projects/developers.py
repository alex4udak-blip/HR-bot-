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

from ...models.database import Chat, EveningReport, Message, SaturnApplication, SaturnProject
from ...services import developer_activity as act
from ...services import github_activity as gh
from ...services.saturn_deploys import deploys_by_project, saturn_connected, saturn_members
from pydantic import BaseModel

from .common import (
    DepartmentMember, DeptRole, OrgMember, Organization, Project, ProjectMember, ProjectRole,
    ProjectTask, TaskStatus, User, get_current_user, get_db, get_user_org, has_full_access, logger,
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
        return {"period": {"days": days, "from": start, "to": today}, "saturn": {"connected": saturn_connected()},
                "github": {"connected": gh.github_connected(), "can_link": visible is None, "unmatched": []},
                "active_window_days": act.ACTIVE_WINDOW_DAYS, "developers": []}

    # Выключенный аккаунт (ушёл из компании) — не разработчик, хоть роль в проекте и осталась.
    users = {u.id: u for u in (await db.execute(
        select(User).where(User.id.in_(dev_ids), User.is_active.isnot(False))
    )).scalars().all()}
    dev_ids &= set(users)
    role_of: dict[tuple[int, int], str] = {
        (m.user_id, m.project_id): _sv(m.role) for m in memberships if m.user_id in dev_ids
    }

    # --- Задачи: все, где разработчик исполнитель, в проектах организации.
    tasks = (await db.execute(
        select(ProjectTask.id, ProjectTask.title, ProjectTask.task_number,
               ProjectTask.assignee_id, ProjectTask.project_id, ProjectTask.status,
               ProjectTask.due_date, ProjectTask.completed_at, ProjectTask.updated_at)
        .join(Project, Project.id == ProjectTask.project_id)
        .where(Project.org_id == org.id, ProjectTask.assignee_id.in_(dev_ids))
    )).all()

    project_ids = {pid for (uid, pid) in role_of} | {t.project_id for t in tasks}
    projects = {p.id: p for p in (await db.execute(
        select(Project).where(Project.id.in_(project_ids))
    )).scalars().all()} if project_ids else {}

    activity: dict[int, act.Activity] = defaultdict(act.Activity)
    on_time: dict[int, int] = defaultdict(int)
    done_tasks: dict[int, list[dict]] = defaultdict(list)   # для «задача ↔ код»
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
            # Срок «2 декабря» хранится полуночью: просрочена задача со СЛЕДУЮЩЕГО дня,
            # а не с 03:00 дня срока (так считает и «в срок» ниже).
            if t.due_date and _day(t.due_date) < today:
                s["tasks_overdue"] += 1
        if status == TaskStatus.done.value and t.completed_at:
            bump_last(key, t.completed_at)
            activity[t.assignee_id].touch(t.completed_at)
            if t.completed_at >= start_dt:
                done_tasks[t.assignee_id].append({
                    "id": t.id, "title": t.title, "project_id": t.project_id,
                    "number": t.task_number, "completed_at": t.completed_at,
                })
                s["tasks_done"] += 1
                activity[t.assignee_id].day(_day(t.completed_at)).tasks_done += 1
                if t.due_date and _day(t.completed_at) <= _day(t.due_date):
                    on_time[t.assignee_id] += 1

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

    # --- Деплои проектов (Saturn) — за весь период и чуть раньше (нужен выкаченный на старте).
    deploys = await deploys_by_project(db, sorted(projects), start_dt - act.TASK_CODE_LOOKBACK)

    # --- GitHub: коммиты (только КОГДА и КТО) — для «Дисциплины».
    full_access = visible is None
    git = await _github_block(db, org, users, projects, start_dt, now, full_access)
    commit_times: dict[int, list[datetime]] = git["commit_times"]          # uid → [utc]
    commits_by_up: dict[tuple[int, int], list[datetime]] = git["by_user_project"]
    for uid, times in commit_times.items():
        for at in times:
            activity[uid].touch(at)
            if at >= start_dt:
                activity[uid].day(_day(at)).commits += 1

    ship = _ship_by_project(deploys, git, now)
    members = await saturn_members() if deploys else None
    incidents = _broken_by_user(deploys, git, users, members, projects, start_dt, now)

    def deploy_info(pid: int):
        if deploys is None or pid not in deploys:
            return None
        if deploys[pid] is None:   # Saturn не ответил по этому проекту — не «всё хорошо»
            return {"unavailable": True, "state": "none"}
        st = ship.get(pid) or {"state": "none"}
        by = None
        if st.get("trigger") in ("manual", "api") and members:
            last = next((d for d in deploys[pid] if d.get("at") == st.get("last_at")), None)
            m = members.get(last.get("saturn_user_id")) if last else None
            by = (m or {}).get("name")
        return {
            "state": st["state"], "since": st.get("since"), "last_at": st.get("last_at"),
            "last_ok_at": st.get("last_ok_at"), "trigger": st.get("trigger"), "by": by,
            "message": st.get("message"), "commits": st.get("commits", 0),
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
        daily = []
        d = start
        while d <= today:
            t = a.days.get(d) or act.DayTotals()
            daily.append({"date": d, "tasks_done": t.tasks_done, "messages": t.messages,
                          "reports": t.reports, "commits": t.commits})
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
            "tasks_on_time": on_time[uid],
            "tasks_open": sum(x["tasks_open"] for x in user_projects),
            "tasks_overdue": sum(x["tasks_overdue"] for x in user_projects),
            "messages": sum(x.messages for d0, x in a.days.items() if d0 >= start),
            "project_messages": sum(x["messages"] for x in user_projects),
            "reports": len(report_days[uid]),
            "reports_expected": expected_reports,
            "active_days": len({d0 for d0 in active_days if d0 >= start}),
        }
        top_chats = sorted(chat_msgs[uid].items(), key=lambda kv: -kv[1])[:5]
        discipline = _discipline(
            uid, a, start, start_dt, today, now, report_days[uid], done_tasks[uid], projects,
            git, commits_by_up, deploys, incidents.get(uid, []),
        )
        result.append({
            "user_id": uid,
            "name": u.name,
            "telegram_username": u.telegram_username,
            "telegram_linked": bool(u.telegram_id),
            "last_activity_at": a.last_at,
            "last_message_at": last_msg.get(uid),
            "active": act.is_active(a.last_at, now),
            "totals": totals,
            "daily": daily,
            "projects": user_projects,
            "chats": [{"chat_id": cid, "name": chat_names.get(cid), "messages": n} for cid, n in top_chats],
            "github": {"identities": git["identities"].get(uid, [])},
            "discipline": discipline,
        })
    return {
        "period": {"days": days, "from": start, "to": today},
        "saturn": {"connected": deploys is not None},
        "github": {
            "connected": git["connected"],
            "can_link": full_access,
            "unmatched": git["unmatched"] if full_access else [],
        },
        "active_window_days": act.ACTIVE_WINDOW_DAYS,
        "developers": result,
    }


# ── GitHub и «Дисциплина» (03.12.2026) ─────────────────────────────────────

GITHUB_SETTINGS_KEY = "github_identities"   # organizations.settings: {user_id: ["login:x", "email:y"]}


def _saved_identities(org) -> dict[int, list[str]]:
    raw = (org.settings or {}).get(GITHUB_SETTINGS_KEY) if isinstance(org.settings, dict) else None
    out: dict[int, list[str]] = {}
    for k, v in (raw or {}).items():
        try:
            out[int(k)] = [str(x).lower() for x in (v or []) if x]
        except (TypeError, ValueError):
            continue
    return out


async def _project_repos(db: AsyncSession, project_ids: list[int], projects: dict) -> tuple[dict, dict]:
    """repo → project_id и repo → ветка, которую выкатывает Saturn.

    Репозиторий проекта берётся из приложений Saturn, связанных с проектом, и из
    ``Project.extra_data["github_repos"]`` (если вписан руками).
    """
    repo_project: dict[str, int] = {}
    deploy_branch: dict[str, Optional[str]] = {}
    if project_ids:
        rows = (await db.execute(
            select(SaturnProject.enceladus_project_id, SaturnApplication.git_repository, SaturnApplication.git_branch)
            .join(SaturnApplication, SaturnApplication.saturn_project_id == SaturnProject.id)
            .where(SaturnProject.enceladus_project_id.in_(project_ids))
        )).all()
        for pid, repo, branch in rows:
            key = gh.repo_key(repo)
            if key:
                repo_project.setdefault(key, pid)
                deploy_branch.setdefault(key, branch)
    for pid, p in projects.items():
        for repo in ((p.extra_data or {}).get("github_repos") or []):
            key = gh.repo_key(repo)
            if key:
                repo_project.setdefault(key, pid)
    return repo_project, deploy_branch


async def _github_block(db, org, users: dict, projects: dict, start_dt: datetime, now: datetime,
                        full_access: bool) -> dict:
    """Коммиты разработчиков: кто (по привязке или почте аккаунта), когда, в каком проекте."""
    saved = _saved_identities(org)
    key_to_uid: dict[str, int] = {}
    identities: dict[int, list[str]] = {}
    for uid, keys in saved.items():
        if uid in users:
            identities[uid] = list(keys)
            for k in keys:
                key_to_uid.setdefault(k, uid)
    # Почта аккаунта — привязка «сама» (её показываем отдельно от ручной).
    for uid, u in users.items():
        for email in [u.email, *(u.additional_emails or [])]:
            if email:
                key_to_uid.setdefault(f"email:{email.lower()}", uid)

    empty = {"connected": gh.github_connected(), "identities": identities, "unmatched": [],
             "commit_times": {}, "by_user_project": {}, "repo_project": {}, "deploy_branch": {},
             "default_branch": {}, "known_users": set(), "repo_commits": {}, "sha_author": {}}
    data = await gh.fetch_activity(start_dt - act.TASK_CODE_LOOKBACK) if gh.github_connected() else None
    if data is None:
        empty["connected"] = False
        return empty

    repo_project, deploy_branch = await _project_repos(db, sorted(projects), projects)
    commit_times: dict[int, list[datetime]] = defaultdict(list)
    by_user_project: dict[tuple[int, int], list[datetime]] = defaultdict(list)
    unmatched: dict[str, dict] = {}
    known_users: set[int] = set()
    repo_commits: dict[str, list[dict]] = defaultdict(list)   # основная ветка, от новых к старым
    sha_author: dict[str, int] = {}
    for c in data["commits"]:
        repo_commits[c["repo"]].append({"at": c["at"], "sha": c["sha"]})
        keys = gh.identity_keys(c["login"], c["email"])
        uid = next((key_to_uid[k] for k in keys if k in key_to_uid), None)
        if uid is not None and c["sha"]:
            sha_author[c["sha"][:12]] = uid
        if uid is None:
            if c["at"] >= start_dt and keys:
                k = keys[0]
                row = unmatched.setdefault(k, {"key": k, "name": c["name"], "commits": 0,
                                               "last_at": None, "repos": set()})
                row["commits"] += 1
                row["repos"].add(c["repo"])
                if row["last_at"] is None or c["at"] > row["last_at"]:
                    row["last_at"] = c["at"]
            continue
        known_users.add(uid)
        commit_times[uid].append(c["at"])
        pid = repo_project.get(c["repo"])
        if pid is not None:
            by_user_project[(uid, pid)].append(c["at"])
    # Человек, у которого есть привязка, — «код виден», даже если коммитов не было.
    known_users |= {uid for uid in identities if identities[uid]}
    unmatched_rows = sorted(
        ({**r, "repos": sorted(r["repos"])[:3]} for r in unmatched.values()),
        key=lambda r: -r["commits"],
    )[:20]
    return {
        "connected": True, "identities": identities, "unmatched": unmatched_rows,
        "commit_times": commit_times, "by_user_project": by_user_project,
        "repo_project": repo_project, "deploy_branch": deploy_branch,
        "default_branch": {r: v.get("default_branch") for r, v in data["repos"].items()},
        "known_users": known_users,
        "repo_commits": {r: sorted(v, key=lambda c: c["at"], reverse=True) for r, v in repo_commits.items()},
        "sha_author": sha_author,
    }


def _app_groups(items: list[dict]) -> dict[str, list[dict]]:
    """Деплои проекта по приложениям (у каждого — свой итог и свои эпизоды)."""
    groups: dict[str, list[dict]] = defaultdict(list)
    for d in items:
        groups[d.get("app_uuid") or ""].append(d)
    return groups


def _app_commits(git: dict, app: dict) -> Optional[list[dict]]:
    """Коммиты основной ветки репозитория приложения; None — сверять не с чем.

    Saturn собирает другую ветку — коммиты основной к этому деплою не относятся.
    """
    repo = gh.repo_key(app.get("repo"))
    if not git["connected"] or not repo or repo not in git["default_branch"]:
        return None
    default = git["default_branch"].get(repo)
    if app.get("branch") and default and app["branch"] != default:
        return None
    return git["repo_commits"].get(repo, [])


def _ship_by_project(deploys: Optional[dict], git: dict, now: datetime) -> dict[int, dict]:
    """Итог проекта: выкачен / ждёт выкатки / сборка сломана (худшее из приложений)."""
    out: dict[int, dict] = {}
    for pid, items in (deploys or {}).items():
        if not items:
            continue
        # Сборка — по приложению (упало одно — сломано); выкаченность — по репозиторию
        # (одно приложение из нескольких на том же репозитории выкатило коммит — код на проде).
        states = [act.ship_state(app_items, None, now) for app_items in _app_groups(items).values()]
        by_repo: dict[tuple, list[dict]] = defaultdict(list)
        for d in items:
            by_repo[(gh.repo_key(d.get("repo")), d.get("branch"))].append(d)
        for repo_items in by_repo.values():
            wait = act.waiting_state(repo_items, _app_commits(git, repo_items[0]), now)
            if wait:
                states.append({**states[0], **wait} if states else wait)
        out[pid] = act.worst_ship(states)
    return out


def _broken_by_user(deploys: Optional[dict], git: dict, users: dict, members: Optional[dict],
                    projects: dict, start_dt: datetime, now: datetime) -> dict[int, list[dict]]:
    """Сломанные сборки за период — на того, чей коммит сломал.

    Автор — по коммиту из GitHub; если коммит не узнан, а деплой ручной/по API —
    тот, кто его нажал (почта участника команды Saturn = почта аккаунта).
    """
    by_email = {}
    for uid, u in users.items():
        for e in [u.email, *(u.additional_emails or [])]:
            if e:
                by_email[e.lower()] = uid
    out: dict[int, list[dict]] = defaultdict(list)
    for pid, items in (deploys or {}).items():
        if not items:
            continue
        for app_items in _app_groups(items).values():
            for st in act.broken_streaks(app_items, now):
                if not st["open"] and (st["start"] is None or st["start"] < start_dt):
                    continue
                uid = git["sha_author"].get((st["commit"] or "")[:12])
                if uid is None and st["trigger"] in ("manual", "api") and members:
                    email = (members.get(st["saturn_user_id"]) or {}).get("email")
                    uid = by_email.get(email or "")
                if uid is None:
                    continue
                out[uid].append({"project_id": pid, "name": projects[pid].name if pid in projects else "",
                                 "hours": st["hours"], "open": st["open"], "start": st["start"]})
    return out


def _discipline(uid, a: act.Activity, start: date, start_dt: datetime, today: date, now: datetime,
                report_days: set[date], tasks: list[dict], projects: dict, git: dict,
                commits_by_up: dict, deploys: Optional[dict], broken: list[dict]) -> dict:
    active = {d for d, t in a.days.items() if t.active}
    worked = {d for d, t in a.days.items() if t.worked}
    code_known = uid in git["known_users"]

    # Задача ↔ код: проекты, у которых известен репозиторий.
    linked = set(git["repo_project"].values()) if git["connected"] and code_known else set()
    user_commits = {pid: times for (u, pid), times in commits_by_up.items() if u == uid}
    tasks_rows = [{
        **t,
        "project_name": projects[t["project_id"]].name if t["project_id"] in projects else "",
        "key": (f"{projects[t['project_id']].prefix}-{t['number']}"
                if t["project_id"] in projects and projects[t["project_id"]].prefix and t["number"] else None),
    } for t in tasks]

    # Выкатка: репозиторий, который Saturn выкатывает с ОСНОВНОЙ ветки (иначе коммиты
    # основной ветки к деплою не относятся), и известен последний успешный деплой.
    pending: dict[int, list[datetime]] = {}
    if git["connected"] and code_known and deploys:
        watched_projects = set()
        for repo, pid in git["repo_project"].items():
            branch = git["deploy_branch"].get(repo)
            default = git["default_branch"].get(repo)
            if branch and default and branch != default:
                continue
            watched_projects.add(pid)
        for pid in watched_projects:
            items = deploys.get(pid)
            if not items:
                continue
            last_ok = next((d["at"] for d in items if d["status"] in act.OK_DEPLOY and d["at"]), None)
            if last_ok is None:
                continue
            pending[pid] = [t for t in user_commits.get(pid, []) if t > last_ok]
    names = {pid: p.name for pid, p in projects.items()}

    msk = [t + DAY_SHIFT for t in git["commit_times"].get(uid, []) if t >= start_dt]
    return {
        "rhythm": act.rhythm(active, start, today, code_known),
        "reports": act.reports_vs_work(report_days, worked, start, today, code_known),
        "tasks_code": act.tasks_vs_code(tasks_rows, user_commits, linked),
        "hours": act.work_hours(msk) if code_known else {"commits": 0, "night": 0, "weekend": 0, "status": "none"},
        "deploy": act.shipping(
            [{"project_id": pid, "name": names.get(pid, ""), "commits": len(t),
              "waiting_days": (now - min(t)).days} for pid, t in pending.items() if t],
            broken,
            known=bool(pending) or bool(broken) or (code_known and bool(deploys)),
        ),
        "code_known": code_known,
    }


class GithubIdentitiesIn(BaseModel):
    identities: list[str]


async def set_developer_github(
    user_id: int,
    body: GithubIdentitiesIn,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Привязать к человеку авторов коммитов («login:ник» / «email:адрес»).

    Только владелец/админ/суперадмин: привязка решает, чей код чей. Один автор —
    один человек: привязка к новому снимает её с прежнего.
    """
    org = await get_user_org(current_user, db)
    if not org:
        raise HTTPException(status_code=400, detail="User not in an organization")
    if not await has_full_access(current_user, org, db):
        raise HTTPException(status_code=403, detail="Привязывать GitHub могут владелец и админы")
    member = (await db.execute(
        select(OrgMember.user_id).where(OrgMember.org_id == org.id, OrgMember.user_id == user_id)
    )).scalar_one_or_none()
    if member is None:
        raise HTTPException(status_code=404, detail="Человек не найден")
    keys: list[str] = []
    for raw in body.identities:
        v = (raw or "").strip().lower()
        if not v:
            continue
        if not v.startswith(("login:", "email:")):
            # «@ник» — это ник, а не почта: «@» спереди срезаем до проверки на «@».
            v = v.lstrip("@")
            v = f"email:{v}" if "@" in v else f"login:{v}"
        if len(v) > 200:
            raise HTTPException(status_code=400, detail="Слишком длинный ник или адрес")
        if v not in keys:
            keys.append(v)
    org = (await db.execute(select(Organization).where(Organization.id == org.id).with_for_update())).scalar_one()
    saved = _saved_identities(org)
    for uid in list(saved):
        if uid != user_id:
            saved[uid] = [k for k in saved[uid] if k not in keys]
            if not saved[uid]:
                del saved[uid]
    if keys:
        saved[user_id] = keys
    else:
        saved.pop(user_id, None)
    settings = dict(org.settings) if isinstance(org.settings, dict) else {}
    settings[GITHUB_SETTINGS_KEY] = {str(k): v for k, v in saved.items()}
    org.settings = settings
    await db.commit()
    logger.info("GITHUB_LINK user=%s keys=%s by=%s", user_id, keys, current_user.id)
    return {"user_id": user_id, "identities": keys}


# ── Каждый день и пятничный разговор (17.12.2026) ───────────────────────────
# Утром бот спрашивает разработчиков «что сделаешь сегодня», в 11:00 подписчику
# приходит сводка; в пятницу руководитель говорит с каждым по карточке недели.
# Правила — services/dev_daily.py.

from ...services import dev_daily  # noqa: E402


def _parse_week(raw: Optional[str], today: date) -> date:
    """Понедельник недели. По умолчанию — текущая (в выходные — только что прошедшая)."""
    if raw:
        try:
            return dev_daily.week_start(date.fromisoformat(raw))
        except ValueError:
            raise HTTPException(status_code=400, detail="Неделя — дата вида 2026-12-14")
    return dev_daily.week_start(today)


async def get_developers_week(
    week: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    org = await get_user_org(current_user, db)
    if not org:
        raise HTTPException(status_code=400, detail="User not in an organization")
    visible = await _visible_user_ids(current_user, org, db)
    today = dev_daily.msk_now().date()
    ws = _parse_week(week, today)
    data = await dev_daily.week_view(db, org, visible, ws, today)
    data["can_edit"] = True
    return data


class WeekGoalIn(BaseModel):
    week_start: date
    goal: Optional[str] = None
    result: Optional[str] = None
    result_note: Optional[str] = None


async def set_developer_week_goal(
    user_id: int,
    body: WeekGoalIn,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Цель недели и её итог — пишет руководитель на пятничном разговоре.

    Кто видит человека на странице (владелец/админ — всех, лид — своих), тот и пишет.
    """
    org = await get_user_org(current_user, db)
    if not org:
        raise HTTPException(status_code=400, detail="User not in an organization")
    visible = await _visible_user_ids(current_user, org, db)
    devs = await dev_daily.developers_of_org(db, org.id)
    if user_id not in devs or (visible is not None and user_id not in visible):
        raise HTTPException(status_code=404, detail="Разработчик не найден")
    fields = body.model_dump(exclude_unset=True)
    fields.pop("week_start", None)
    if "result" in fields and fields["result"] not in (None, *dev_daily.RESULTS):
        raise HTTPException(status_code=400, detail="Итог — done, partial или missed")
    for k in ("goal", "result_note"):
        if isinstance(fields.get(k), str) and len(fields[k]) > 2000:
            raise HTTPException(status_code=400, detail="Слишком длинный текст (до 2000 символов)")
    g = await dev_daily.upsert_goal(db, org.id, user_id, dev_daily.week_start(body.week_start),
                                    current_user.id, fields)
    return {"user_id": user_id, "week_start": g.week_start, **dev_daily._goal_dict(g)}


class DigestIn(BaseModel):
    on: bool


async def get_dev_digest(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    org = await get_user_org(current_user, db)
    if not org:
        raise HTTPException(status_code=400, detail="User not in an organization")
    can = await has_full_access(current_user, org, db)
    return {"can_subscribe": can, "subscribed": current_user.id in dev_daily.digest_subscribers(org),
            "telegram_linked": bool(current_user.telegram_id)}


async def set_dev_digest(
    body: DigestIn,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Утренняя сводка по разработчикам в личку (будни, 11:00 МСК) — вкл/выкл для себя."""
    org = await get_user_org(current_user, db)
    if not org:
        raise HTTPException(status_code=400, detail="User not in an organization")
    if not await has_full_access(current_user, org, db):
        raise HTTPException(status_code=403, detail="Сводка — для владельца и админов")
    if body.on and not current_user.telegram_id:
        raise HTTPException(status_code=400, detail="Сначала привяжите Telegram: откройте бота и нажмите Start")
    await dev_daily.set_subscribed(db, org.id, current_user.id, body.on)
    return {"can_subscribe": True, "subscribed": body.on, "telegram_linked": bool(current_user.telegram_id)}
