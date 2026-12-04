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


def _dep(at, status, commit="", app="app-1", trigger="webhook", user=None, message=""):
    return {"at": at, "status": status, "commit": commit, "message": message or commit, "app": "backend",
            "app_uuid": app, "repo": "https://github.com/Team/Saturn.git", "branch": "main",
            "trigger": trigger, "saturn_user_id": user}


@pytest.mark.asyncio
async def test_deploys_show_outcome_not_count(client, db_session, organization, admin_user, org_owner, monkeypatch):
    """85% деплоев — автоматические на пуш, их число повторяет GitHub: показываем итог."""
    anna, boris, max_, proj = await _world(db_session, organization, admin_user)
    now = datetime.utcnow()

    async def fake(db, project_ids, since=None):
        return {proj.id: [
            _dep(now - timedelta(hours=1), "failed", "abc", message="fix"),
            _dep(now - timedelta(days=2), "finished", "def", app="app-2"),
            _dep(now - timedelta(days=3), "finished", "0ld"),
        ]}
    monkeypatch.setattr(dev_route, "deploys_by_project", fake)
    r = await client.get("/api/projects/developers?days=30", headers=_h(admin_user))
    d = r.json()["developers"][0]["projects"][0]["deploys"]
    # Одно приложение сломано час назад, другое выкачено — у проекта худшее.
    assert (d["state"], d["message"]) == ("broken", "fix")
    assert "count" not in d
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

    async def fake(db, project_ids, since=None):
        return {
            proj.id: [
                _dep(now, "in_progress", "a"),
                _dep(now - timedelta(hours=1), "queued", "b"),
            ],
            other.id: None,   # Saturn по проекту не ответил
        }
    monkeypatch.setattr(dev_route, "deploys_by_project", fake)
    r = await client.get("/api/projects/developers", headers=_h(admin_user))
    projects = {p["name"]: p["deploys"] for p in r.json()["developers"][0]["projects"]}
    assert projects["Saturn"]["state"] == "running"
    assert projects["Mars"]["unavailable"] is True


# ── «Дисциплина» и GitHub (03.12.2026) ──────────────────────────────────────

def test_rhythm_counts_workdays_and_longest_gap():
    start, today = date(2026, 11, 2), date(2026, 11, 13)   # пн … пт через неделю
    active = {date(2026, 11, 2), date(2026, 11, 3), date(2026, 11, 10), date(2026, 11, 11)}
    r = act.rhythm(active, start, today)
    # 13.11 (сегодня) без дела не считается: день не кончился
    assert (r["workdays"], r["active"]) == (9, 4)
    assert r["longest_gap"] == 4          # 4,5,6,9 ноября (выходные не в счёт)
    assert r["status"] == "bad"


def test_rhythm_without_visible_code_is_not_a_remark():
    """Код не виден — пустой день не значит «не работал» (владелец, 04.12.2026)."""
    start, today = date(2026, 11, 30), date(2026, 12, 4)
    r = act.rhythm(set(), start, today, code_known=False)
    assert (r["workdays"], r["active"], r["status"], r["code_known"]) == (4, 0, "none", False)
    every_day = {date(2026, 11, 30), date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3)}
    assert act.rhythm(every_day, start, today, code_known=False)["status"] == "good"


def test_reports_vs_work_needs_visible_code_for_empty_reports():
    start, today = date(2026, 11, 2), date(2026, 11, 6)
    reports = {date(2026, 11, 2), date(2026, 11, 3)}
    work = {date(2026, 11, 2), date(2026, 11, 4), date(2026, 11, 6)}
    r = act.reports_vs_work(reports, work, start, today, code_known=True)
    assert r["work_without_report"] == ["2026-11-04"]        # 6.11 — сегодня, отчёт ещё впереди
    assert r["report_without_work"] == ["2026-11-03"]
    hidden = act.reports_vs_work(reports, work, start, today, code_known=False)
    assert hidden["report_without_work"] is None


def test_tasks_vs_code_looks_a_week_back_in_project_repos():
    done = datetime(2026, 11, 10, 12)
    tasks = [
        {"id": 1, "title": "С кодом", "project_id": 7, "completed_at": done},
        {"id": 2, "title": "Без кода", "project_id": 7, "completed_at": done},
        {"id": 3, "title": "Проект без репо", "project_id": 8, "completed_at": done},
    ]
    commits = {7: [done - timedelta(days=3)]}
    r = act.tasks_vs_code(tasks[:1] + tasks[2:], commits, {7})
    assert (r["checked"], r["without_code"]) == (1, 0)
    r = act.tasks_vs_code(tasks[1:], {7: [done - timedelta(days=10)]}, {7})
    assert (r["checked"], r["without_code"], r["status"]) == (1, 1, "bad")
    assert act.tasks_vs_code(tasks, {}, set())["status"] == "none"


def test_work_hours():
    base = datetime(2026, 11, 4, 14)                     # среда
    times = [base] * 6 + [datetime(2026, 11, 4, 2), datetime(2026, 11, 7, 13)]
    h = act.work_hours(times)
    assert (h["night"], h["weekend"], h["status"]) == (1, 1, "warn")
    assert act.work_hours(times[:3])["status"] == "none"


def test_ship_state_compares_live_commit_with_main():
    now = datetime(2026, 11, 20, 12)
    deploys = [_dep(now - timedelta(days=3), "finished", "c0ffee0123456789")]
    main = [{"at": now - timedelta(days=2), "sha": "beefbeef0000"},
            {"at": now - timedelta(days=3, hours=1), "sha": "c0ffee012345"}]
    w = act.ship_state(deploys, main, now)
    # После выкаченного коммита в ветке есть ещё один — ждёт 2 дня (или автодеплой не сработал).
    assert (w["state"], w["since"], w["commits"]) == ("waiting", now - timedelta(days=2), 1)
    assert act.ship_state(deploys, main[1:], now)["state"] == "ok"
    assert act.ship_state(deploys, None, now)["state"] == "ok"           # GitHub не видит — не гадаем
    fresh = [{"at": now - timedelta(minutes=5), "sha": "f00d00000000"}] + main[1:]
    assert act.ship_state(deploys, fresh, now)["state"] == "ok"          # пуш только что
    broken = [_dep(now - timedelta(hours=1), "failed", "x"), _dep(now - timedelta(hours=5), "failed", "y"),
              *deploys]
    b = act.ship_state(broken, main, now)
    assert (b["state"], b["since"]) == ("broken", now - timedelta(hours=5))
    assert act.ship_state([_dep(now, "cancelled-by-user")], None, now)["state"] == "none"


def test_broken_streaks_and_shipping():
    now = datetime(2026, 11, 20, 12)
    deploys = [                                  # от новых к старым
        _dep(now - timedelta(hours=2), "failed", "new1"),                    # сломано сейчас
        _dep(now - timedelta(days=1), "finished", "ok2"),
        _dep(now - timedelta(days=3), "failed", "bad2"),
        _dep(now - timedelta(days=4), "failed", "bad1", trigger="manual", user=7),
        _dep(now - timedelta(days=5), "finished", "ok1"),
    ]
    st = act.broken_streaks(deploys, now)
    assert [(s["commit"], s["open"], s["hours"]) for s in st] == [("new1", True, 2.0), ("bad1", False, 72.0)]
    assert st[1]["saturn_user_id"] == 7
    # Сломал и починил за сутки — не замечание; сутки и больше — да.
    quick = [{"project_id": 1, "name": "S", "hours": 2.0, "open": True}]
    assert act.shipping([], quick, known=True)["status"] == "good"
    left = [{"project_id": 1, "name": "S", "hours": 72.0, "open": False}]
    r = act.shipping([], left, known=True)
    assert (r["status"], r["broken"][0]["hours"]) == ("warn", 72.0)
    assert act.shipping([], left * 2, known=True)["status"] == "bad"
    waiting = [{"project_id": 1, "name": "S", "commits": 1, "waiting_days": 10}]
    assert act.shipping(waiting, [], known=True)["status"] == "bad"
    assert act.shipping([], [], known=False)["status"] == "none"


def test_repo_key_normalizes_saturn_and_github_forms():
    from api.services.github_activity import repo_key
    assert repo_key("https://github.com/TruerDev/GAM-Pro") == "truerdev/gam-pro"
    assert repo_key("https://github.com/alex4udak-blip/HR-bot-.git") == "alex4udak-blip/hr-bot-"
    assert repo_key("kpizzy812/mst_push_analytics") == "kpizzy812/mst_push_analytics"
    assert repo_key("git@github.com:Owner/Repo.git") == "owner/repo"
    assert repo_key("") is None and repo_key("просто текст") is None


async def _github_world(db, organization, admin_user, monkeypatch):
    """Анна закрыла задачу без кода, Борис коммитит под ником, чей-то коммит без хозяина."""
    from api.models.database import SaturnApplication, SaturnProject
    from api.services import github_activity as gh_mod
    anna, boris, max_, proj = await _world(db, organization, admin_user)
    sp = SaturnProject(saturn_uuid="sp-1", name="Saturn", enceladus_project_id=proj.id)
    db.add(sp)
    await db.flush()
    db.add(SaturnApplication(saturn_uuid="app-1", saturn_project_id=sp.id, name="backend",
                             git_repository="https://github.com/Team/Saturn.git", git_branch="main"))
    await db.commit()
    now = datetime.utcnow()
    commits = [
        {"repo": "team/saturn", "login": "boris-gh", "email": "b@x.io", "name": "Boris", "at": now - timedelta(days=2), "sha": "b0b0b0b0b0b0"},
        {"repo": "team/saturn", "login": None, "email": "anna@t.io", "name": "Anna", "at": now - timedelta(days=20), "sha": "a11a11a11a11"},
        {"repo": "team/saturn", "login": "ghost", "email": "g@x.io", "name": "Ghost", "at": now - timedelta(hours=5), "sha": "9405795a0000"},
    ]

    async def fake_fetch(since):
        return {"repos": {"team/saturn": {"default_branch": "main"}}, "commits": commits}
    monkeypatch.setenv("GITHUB_TOKEN", "test")
    monkeypatch.setattr(gh_mod, "fetch_activity", fake_fetch)
    return anna, boris, proj


@pytest.mark.asyncio
async def test_discipline_from_github(client, db_session, organization, admin_user, org_owner, monkeypatch):
    anna, boris, proj = await _github_world(db_session, organization, admin_user, monkeypatch)
    # Ник Бориса привязывает руководитель; Анна узнаётся сама — по почте аккаунта.
    r = await client.put(f"/api/projects/developers/{boris.id}/github",
                         json={"identities": ["@Boris-GH"]}, headers=_h(admin_user))
    assert r.status_code == 200, r.text
    assert r.json()["identities"] == ["login:boris-gh"]

    r = await client.get("/api/projects/developers?days=30", headers=_h(admin_user))
    data = r.json()
    assert data["github"]["connected"] is True
    assert [u["key"] for u in data["github"]["unmatched"]] == ["login:ghost"]
    devs = {d["name"]: d for d in data["developers"]}
    a = devs["Анна"]["discipline"]
    assert a["code_known"] is True
    # Задача «Готово вовремя» закрыта час назад, коммит Анны — 20 дней назад: кода к ней нет
    assert (a["tasks_code"]["checked"], a["tasks_code"]["without_code"]) == (1, 1)
    ex = a["tasks_code"]["examples"][0]
    assert (ex["title"], ex["project_name"]) == ("Готово вовремя", "Saturn")
    b = devs["Борис"]
    assert b["github"]["identities"] == ["login:boris-gh"]
    assert sum(day["commits"] for day in b["daily"]) == 1
    assert b["discipline"]["code_known"] is True


@pytest.mark.asyncio
async def test_github_link_is_for_owners_and_moves_between_people(client, db_session, organization, admin_user, org_owner, monkeypatch):
    anna, boris, proj = await _github_world(db_session, organization, admin_user, monkeypatch)
    r = await client.put(f"/api/projects/developers/{anna.id}/github", json={"identities": ["ghost"]}, headers=_h(anna))
    assert r.status_code == 403
    await client.put(f"/api/projects/developers/{anna.id}/github", json={"identities": ["ghost"]}, headers=_h(admin_user))
    await client.put(f"/api/projects/developers/{boris.id}/github", json={"identities": ["ghost"]}, headers=_h(admin_user))
    data = (await client.get("/api/projects/developers", headers=_h(admin_user))).json()
    ids = {d["name"]: d["github"]["identities"] for d in data["developers"]}
    assert ids == {"Анна": [], "Борис": ["login:ghost"]}   # один автор — один человек


@pytest.mark.asyncio
async def test_github_off_means_no_code_verdicts(client, db_session, organization, admin_user, org_owner, monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    await _world(db_session, organization, admin_user)
    data = (await client.get("/api/projects/developers", headers=_h(admin_user))).json()
    assert data["github"]["connected"] is False
    d = data["developers"][0]["discipline"]
    assert d["tasks_code"]["status"] == "none" and d["hours"]["status"] == "none"
    # Без кода пустые дни — не «не работал»: замечания по ритму нет (04.12.2026).
    assert d["rhythm"]["status"] in ("good", "none") and d["rhythm"]["code_known"] is False


@pytest.mark.asyncio
async def test_broken_build_is_on_author_of_commit(client, db_session, organization, admin_user, org_owner, monkeypatch):
    """Коммит Бориса уронил сборку два дня назад, успешного деплоя с тех пор нет."""
    anna, boris, proj = await _github_world(db_session, organization, admin_user, monkeypatch)
    await client.put(f"/api/projects/developers/{boris.id}/github", json={"identities": ["boris-gh"]},
                     headers=_h(admin_user))
    now = datetime.utcnow()

    async def fake(db, project_ids, since=None):
        return {proj.id: [
            _dep(now - timedelta(hours=1), "failed", "9405795a0000ffff"),          # чужой коммит поверх
            _dep(now - timedelta(days=2) + timedelta(minutes=5), "failed", "b0b0b0b0b0b0ffff"),  # коммит Бориса
            _dep(now - timedelta(days=21), "finished", "a11a11a11a11ffff"),
        ]}
    monkeypatch.setattr(dev_route, "deploys_by_project", fake)
    data = (await client.get("/api/projects/developers?days=30", headers=_h(admin_user))).json()
    devs = {d["name"]: d for d in data["developers"]}
    dep_b = devs["Борис"]["discipline"]["deploy"]
    assert dep_b["broken_now"] is True and dep_b["status"] in ("warn", "bad")
    assert dep_b["broken"][0]["name"] == "Saturn"
    assert devs["Анна"]["discipline"]["deploy"]["broken"] == []
    assert devs["Борис"]["projects"][0]["deploys"]["state"] == "broken"


@pytest.mark.asyncio
async def test_saturn_deploys_are_paged_until_period_start(monkeypatch):
    """Раньше бралось 100 последних — у активного приложения это 3–57 дней, и 30/90 дней обрезались."""
    import httpx
    from api.services import saturn_deploys as sd
    now = datetime(2026, 12, 3, 12)
    all_items = [{"created_at": (now - timedelta(hours=4 * i)).isoformat() + "Z", "status": "finished",
                  "commit": f"{i:040x}", "commit_message": "m", "triggered_by": "webhook"} for i in range(350)]
    calls = []

    def handler(request):
        skip, take = int(request.url.params["skip"]), int(request.url.params["take"])
        calls.append(skip)
        return httpx.Response(200, json={"count": 350, "deployments": all_items[skip:skip + take]})

    sd._cache.clear()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        rows = await sd._fetch_app(client, "app-x", now - timedelta(days=30))
    assert calls == [0, 100]                   # 30 дней = 180 деплоев: две страницы, дальше не идём
    assert rows[-1]["at"] < now - timedelta(days=30)   # есть и выкаченный ДО периода
    assert rows[0]["trigger"] == "webhook"


@pytest.mark.asyncio
async def test_saturn_rate_limit_is_waited_and_cache_reused(monkeypatch):
    """У Saturn лимит 200 запросов: 429 — подождать и повторить; 90 дней покрывают и 30."""
    import httpx
    from api.services import saturn_deploys as sd
    now = datetime(2026, 12, 3, 12)
    items = [{"created_at": (now - timedelta(days=i)).isoformat() + "Z", "status": "finished",
              "commit": f"{i:040x}", "commit_message": "m"} for i in range(95)]
    calls = []

    def handler(request):
        calls.append(request.url.params["skip"])
        if len(calls) == 1:
            return httpx.Response(429, headers={"retry-after": "0"})
        return httpx.Response(200, json={"deployments": items})

    sleeps = []

    async def no_sleep(sec):
        sleeps.append(sec)
    monkeypatch.setattr(sd.asyncio, "sleep", no_sleep)
    sd._cache.clear()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        rows = await sd._fetch_app(client, "app-y", now - timedelta(days=90))
        again = await sd._fetch_app(client, "app-y", now - timedelta(days=30))
    assert len(rows) == 95 and again is rows
    assert calls == ["0", "0"] and sleeps == [0.0]       # 429, повтор; второй период — из кэша


def test_waiting_is_per_repository_not_per_app():
    """Из одного репозитория собирают несколько приложений; пересобирается только то, чьи файлы менялись."""
    now = datetime(2026, 12, 3, 12)
    main = [{"at": now - timedelta(days=1), "sha": "3a87f748aaaa"}, {"at": now - timedelta(days=1, hours=1), "sha": "3c1714a7bbbb"}]
    worker = [_dep(now - timedelta(days=1, minutes=50), "finished", "3c1714a7bbbb", app="w")]
    system = [_dep(now - timedelta(days=1) + timedelta(minutes=2), "finished", "3a87f748aaaa", app="s")]
    assert act.waiting_state(worker, main, now)["state"] == "waiting"      # одно приложение «отстало»
    assert act.waiting_state(worker + system, main, now) is None           # но репозиторий выкачен
