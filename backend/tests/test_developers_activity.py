"""Вкладка «Разработчики» (01.12.2026): кто попадает, как считается активность,
кто видит. Правила — services/developer_activity.py, ручка —
routes/projects/developers.py."""
from datetime import date, datetime, timedelta

import pytest

from api.models.database import (
    Chat, ChatType, DepartmentMember, DeptRole, EveningReport, Message, OrgMember, OrgRole,
    Project, ProjectMember, ProjectRole, ProjectTask, TaskStatus, User, UserRole,
)
from api.routes.projects import developers as dev_route
from api.services import developer_activity as act
from api.services.auth import create_access_token, hash_password


# ── правила ──────────────────────────────────────────────────────────────────

def test_workdays_between():
    assert act.workdays_between(date(2026, 11, 23), date(2026, 11, 29)) == 5


def test_is_active_window():
    now = datetime(2026, 12, 1, 12)
    assert act.is_active(now - timedelta(days=act.ACTIVE_WINDOW_DAYS - 1), now)
    assert not act.is_active(now - timedelta(days=act.ACTIVE_WINDOW_DAYS + 1), now)
    assert not act.is_active(None, now)


# ── ручка ───────────────────────────────────────────────────────────────────

async def _user(db, email, name, tg_id=None, nick=None):
    u = User(email=email, password_hash=hash_password("Pass12345"), name=name,
             role=UserRole.admin, is_active=True, telegram_id=tg_id, telegram_username=nick)
    db.add(u)
    await db.flush()
    return u


async def _world(db, org, owner):
    """Два разработчика и менеджер в проекте «Saturn», чат проекта и общий чат."""
    now = datetime.utcnow()
    anna = await _user(db, "anna@t.io", "Анна", tg_id=7001)
    boris = await _user(db, "boris@t.io", "Борис", nick="Boris_Dev")
    max_ = await _user(db, "max@t.io", "Макс (менеджер)", tg_id=7003)
    for u, role in ((anna, OrgRole.member), (boris, OrgRole.member), (max_, OrgRole.member)):
        db.add(OrgMember(org_id=org.id, user_id=u.id, role=role))
    proj = Project(org_id=org.id, name="Saturn", prefix="SAT", color="#58cc02")
    db.add(proj)
    await db.flush()
    db.add_all([
        ProjectMember(project_id=proj.id, user_id=anna.id, role=ProjectRole.developer),
        ProjectMember(project_id=proj.id, user_id=boris.id, role=ProjectRole.developer),
        ProjectMember(project_id=proj.id, user_id=max_.id, role=ProjectRole.manager),
    ])
    db.add_all([
        ProjectTask(project_id=proj.id, title="Готово вовремя", status=TaskStatus.done, assignee_id=anna.id,
                    completed_at=now - timedelta(hours=1), due_date=now + timedelta(days=1)),
        ProjectTask(project_id=proj.id, title="Готово давно", status=TaskStatus.done, assignee_id=anna.id,
                    completed_at=now - timedelta(days=60)),
        ProjectTask(project_id=proj.id, title="Просрочено", status=TaskStatus.in_progress, assignee_id=anna.id,
                    due_date=now - timedelta(days=2)),
        ProjectTask(project_id=proj.id, title="Открыта", status=TaskStatus.todo, assignee_id=boris.id),
    ])
    proj_chat = Chat(telegram_chat_id=-100501, title="Saturn dev", chat_type=ChatType.work,
                     owner_id=owner.id, org_id=org.id, is_active=True, project_id=proj.id)
    other_chat = Chat(telegram_chat_id=-100502, title="Флуд", chat_type=ChatType.work,
                      owner_id=owner.id, org_id=org.id, is_active=True)
    db.add_all([proj_chat, other_chat])
    await db.flush()
    msgs = [
        # Анна — по привязанному Telegram
        Message(chat_id=proj_chat.id, telegram_user_id=7001, username="anna_x", content="пушнула", content_type="text", timestamp=now - timedelta(hours=2)),
        Message(chat_id=other_chat.id, telegram_user_id=7001, username="anna_x", content="ок", content_type="text", timestamp=now - timedelta(days=1)),
        # Борис — Telegram не привязан, узнаём по нику (регистр не важен)
        Message(chat_id=proj_chat.id, telegram_user_id=8002, username="boris_dev", content="смотрю", content_type="text", timestamp=now - timedelta(hours=3)),
        # Чужой человек
        Message(chat_id=proj_chat.id, telegram_user_id=9999, username="stranger", content="?", content_type="text", timestamp=now),
        # Анна, но давно — в период не входит, но «последний раз писал» его видит
        Message(chat_id=other_chat.id, telegram_user_id=7001, username="anna_x", content="старое", content_type="text", timestamp=now - timedelta(days=200)),
    ]
    db.add_all(msgs)
    db.add(EveningReport(org_id=org.id, user_id=anna.id, report_date=(now + timedelta(hours=3)).date(),
                         source_type="text", raw_text="сделала"))
    await db.commit()
    return anna, boris, max_, proj


def _h(user):
    return {"Authorization": f"Bearer {create_access_token(data={'sub': str(user.id)})}"}


@pytest.mark.asyncio
async def test_owner_sees_developers_with_activity(client, db_session, organization, admin_user, org_owner):
    anna, boris, max_, proj = await _world(db_session, organization, admin_user)
    r = await client.get("/api/projects/developers?days=30", headers=_h(admin_user))
    assert r.status_code == 200, r.text
    data = r.json()
    names = [d["name"] for d in data["developers"]]
    assert names == ["Анна", "Борис"]          # менеджер не разработчик
    a = data["developers"][0]
    assert a["totals"]["tasks_done"] == 1       # давняя задача вне периода
    assert a["totals"]["tasks_overdue"] == 1
    assert a["totals"]["messages"] == 2         # проектный + общий, без старого
    assert a["totals"]["project_messages"] == 1
    assert a["totals"]["reports"] == 1
    assert a["telegram_linked"] is True
    assert a["active"] is True
    assert a["totals"]["tasks_on_time"] == 1
    assert "xp" not in a and "streak" not in a and "rules" not in data   # без игры (владелец)
    p = a["projects"][0]
    assert (p["name"], p["role"], p["tasks_done"], p["messages"]) == ("Saturn", "developer", 1, 1)
    assert p["deploys"] is None                  # Saturn в тестах не подключён
    assert len(a["daily"]) == 30
    b = data["developers"][1]
    assert b["telegram_linked"] is False
    assert b["totals"]["messages"] == 1          # по нику
    assert b["totals"]["tasks_open"] == 1
    assert data["saturn"]["connected"] is False


@pytest.mark.asyncio
async def test_member_without_lead_role_gets_403(client, db_session, organization, admin_user, org_owner):
    anna, *_ = await _world(db_session, organization, admin_user)
    r = await client.get("/api/projects/developers", headers=_h(anna))
    assert r.status_code == 403


@pytest.mark.asyncio
async def test_lead_sees_only_own_department(client, db_session, organization, admin_user, org_owner, department):
    anna, boris, max_, proj = await _world(db_session, organization, admin_user)
    db_session.add_all([
        DepartmentMember(department_id=department.id, user_id=max_.id, role=DeptRole.lead),
        DepartmentMember(department_id=department.id, user_id=anna.id, role=DeptRole.member),
    ])
    await db_session.commit()
    r = await client.get("/api/projects/developers", headers=_h(max_))
    assert r.status_code == 200, r.text
    assert [d["name"] for d in r.json()["developers"]] == ["Анна"]


@pytest.mark.asyncio
async def test_deploys_shown_per_project(client, db_session, organization, admin_user, org_owner, monkeypatch):
    anna, boris, max_, proj = await _world(db_session, organization, admin_user)
    now = datetime.utcnow()

    async def fake(db, project_ids):
        return {proj.id: [
            {"at": now - timedelta(hours=1), "status": "failed", "commit": "abc", "message": "fix", "app": "backend"},
            {"at": now - timedelta(days=2), "status": "finished", "commit": "def", "message": "feat", "app": "frontend"},
            {"at": now - timedelta(days=90), "status": "finished", "commit": "0ld", "message": "old", "app": "backend"},
        ]}
    monkeypatch.setattr(dev_route, "deploys_by_project", fake)
    r = await client.get("/api/projects/developers?days=30", headers=_h(admin_user))
    d = r.json()["developers"][0]["projects"][0]["deploys"]
    assert (d["count"], d["failed"], d["last_status"], d["last_message"]) == (2, 1, "failed", "fix")
    assert r.json()["saturn"]["connected"] is True


# ── найдено при проверке 02.12.2026 ─────────────────────────────────────────

def test_saturn_time_with_offset_goes_to_utc():
    from api.services.saturn_deploys import _parse_dt
    assert _parse_dt("2026-12-02T12:00:00+03:00") == datetime(2026, 12, 2, 9, 0)
    assert _parse_dt("2026-12-02T12:00:00Z") == datetime(2026, 12, 2, 12, 0)
    assert _parse_dt("мусор") is None


@pytest.mark.asyncio
async def test_task_due_today_is_not_overdue(client, db_session, organization, admin_user, org_owner):
    """Срок «сегодня» хранится полуночью — задача ещё не просрочена."""
    anna, boris, max_, proj = await _world(db_session, organization, admin_user)
    today_midnight = datetime.combine((datetime.utcnow() + timedelta(hours=3)).date(), datetime.min.time())
    db_session.add(ProjectTask(project_id=proj.id, title="Сегодня", status=TaskStatus.todo,
                               assignee_id=boris.id, due_date=today_midnight))
    await db_session.commit()
    r = await client.get("/api/projects/developers", headers=_h(admin_user))
    b = [d for d in r.json()["developers"] if d["name"] == "Борис"][0]
    assert b["totals"]["tasks_open"] == 2
    assert b["totals"]["tasks_overdue"] == 0


@pytest.mark.asyncio
async def test_deactivated_developer_hidden(client, db_session, organization, admin_user, org_owner):
    anna, boris, max_, proj = await _world(db_session, organization, admin_user)
    boris.is_active = False
    await db_session.commit()
    r = await client.get("/api/projects/developers", headers=_h(admin_user))
    assert [d["name"] for d in r.json()["developers"]] == ["Анна"]


@pytest.mark.asyncio
async def test_running_deploy_is_not_failed_and_silent_saturn_is_not_zero(
        client, db_session, organization, admin_user, org_owner, monkeypatch):
    anna, boris, max_, proj = await _world(db_session, organization, admin_user)
    other = Project(org_id=organization.id, name="Mars", prefix="MRS")
    db_session.add(other)
    await db_session.flush()
    db_session.add(ProjectMember(project_id=other.id, user_id=anna.id, role=ProjectRole.developer))
    await db_session.commit()
    now = datetime.utcnow()

    async def fake(db, project_ids):
        return {
            proj.id: [
                {"at": now, "status": "in_progress", "commit": "a", "message": "идёт", "app": "backend"},
                {"at": now - timedelta(hours=1), "status": "queued", "commit": "b", "message": "ждёт", "app": "backend"},
            ],
            other.id: None,   # Saturn по проекту не ответил
        }
    monkeypatch.setattr(dev_route, "deploys_by_project", fake)
    r = await client.get("/api/projects/developers", headers=_h(admin_user))
    projects = {p["name"]: p["deploys"] for p in r.json()["developers"][0]["projects"]}
    assert (projects["Saturn"]["count"], projects["Saturn"]["failed"]) == (2, 0)
    assert projects["Mars"]["unavailable"] is True
