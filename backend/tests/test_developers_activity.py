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

def test_streak_weekend_does_not_break_and_today_has_grace():
    # пятница 27.11.2026, понедельник 30.11, вторник 01.12 — «сегодня» пустой
    fri, mon = date(2026, 11, 27), date(2026, 11, 30)
    thu = date(2026, 11, 26)
    cur, best = act.streaks({thu, fri, mon}, today=date(2026, 12, 1))
    assert (cur, best) == (3, 3)


def test_streak_breaks_on_empty_workday():
    cur, best = act.streaks({date(2026, 11, 23), date(2026, 11, 24), date(2026, 11, 26)}, today=date(2026, 11, 26))
    assert (cur, best) == (1, 2)   # среда 25.11 пустая — серия оборвалась


def test_streak_empty():
    assert act.streaks(set(), today=date(2026, 12, 1)) == (0, 0)


def test_xp_caps_chatter():
    day = act.DayTotals(tasks_done=2, on_time=1, messages=100, reports=1)
    assert day.xp == 2 * act.XP_TASK + act.XP_ON_TIME + act.XP_MESSAGES_DAY_CAP + act.XP_REPORT


def test_workdays_between():
    assert act.workdays_between(date(2026, 11, 23), date(2026, 11, 29)) == 5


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
    assert a["streak"]["current"] >= 1
    assert a["xp"]["period"] == act.XP_TASK + act.XP_ON_TIME + 2 * act.XP_MESSAGE + act.XP_REPORT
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
