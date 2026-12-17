"""Каждый день и пятничный разговор с разработчиками (17.12.2026).

Владелец: «задачи они ставят сами себе», «нужно каждый день и в пятницу
разговор с каждым». Правила — services/dev_daily.py, ручки — routes/projects/developers.py.
"""
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import select

from api.models.database import (
    DevDayPlan, DevWeekGoal, EveningReport, OrgMember, OrgRole, Project, ProjectMember,
    ProjectRole, ProjectTask, TaskStatus, User, UserRole,
)
from api.services import dev_daily
from api.services.auth import create_access_token, hash_password

WED = date(2026, 12, 16)
THU = date(2026, 12, 17)
MON = date(2026, 12, 14)


def _h(user):
    return {"Authorization": f"Bearer {create_access_token(data={'sub': str(user.id)})}"}


async def _user(db, email, name, tg_id=None, role=OrgRole.member, org=None):
    u = User(email=email, password_hash=hash_password("Pass12345"), name=name,
             role=UserRole.admin, is_active=True, telegram_id=tg_id)
    db.add(u)
    await db.flush()
    if org is not None:
        db.add(OrgMember(org_id=org.id, user_id=u.id, role=role))
    return u


async def _team(db, org):
    anna = await _user(db, "anna@d.io", "Анна Петрова", tg_id=7001, org=org)
    boris = await _user(db, "boris@d.io", "Борис", tg_id=7002, org=org)
    gleb = await _user(db, "gleb@d.io", "Глеб", org=org)              # Telegram не привязан
    max_ = await _user(db, "max@d.io", "Макс", tg_id=7004, org=org)   # менеджер — не разработчик
    proj = Project(org_id=org.id, name="PWA", prefix="PWA")
    db.add(proj)
    await db.flush()
    db.add_all([
        ProjectMember(project_id=proj.id, user_id=anna.id, role=ProjectRole.developer),
        ProjectMember(project_id=proj.id, user_id=boris.id, role=ProjectRole.developer),
        ProjectMember(project_id=proj.id, user_id=gleb.id, role=ProjectRole.developer),
        ProjectMember(project_id=proj.id, user_id=max_.id, role=ProjectRole.manager),
    ])
    await db.commit()
    return anna, boris, gleb, max_, proj


def test_dates():
    assert dev_daily.prev_workday(MON) == date(2026, 12, 11)    # понедельник → пятница
    assert dev_daily.prev_workday(THU) == WED
    assert dev_daily.week_start(date(2026, 12, 20)) == MON       # воскресенье — та же неделя
    start, end = dev_daily.day_bounds_utc(THU)
    assert start == datetime(2026, 12, 16, 21) and end == datetime(2026, 12, 17, 21)


@pytest.mark.asyncio
async def test_morning_question_once_per_day(db_session, organization):
    anna, boris, gleb, max_, _ = await _team(db_session, organization)
    db_session.add(DevWeekGoal(org_id=organization.id, user_id=anna.id, week_start=MON, goal="Оплата в PWA"))
    await db_session.commit()
    sent = []

    class Forbidden(Exception):
        pass
    Forbidden.__name__ = "TelegramForbiddenError"

    async def send(tg, text):
        if tg == 7002:
            raise Forbidden("bot can't initiate conversation with a user")
        sent.append((tg, text))
        return 555

    stats = await dev_daily.ask_org(db_session, organization.id, THU, send)
    assert stats == {"asked": 1, "no_telegram": 1, "blocked": 1, "failed": 0}
    assert [tg for tg, _ in sent] == [7001]                 # менеджера не спрашиваем
    assert "Анна" in sent[0][1] and "Цель недели: Оплата в PWA" in sent[0][1]
    plans = {p.user_id: p for p in (await db_session.execute(select(DevDayPlan))).scalars()}
    assert plans[anna.id].ask_message_id == 555
    assert plans[boris.id].ask_error == "blocked"
    assert plans[gleb.id].ask_error == "no_telegram"
    # Перезапуск в тот же час — второй раз не спрашиваем.
    again = await dev_daily.ask_org(db_session, organization.id, THU, send)
    assert again == {"asked": 0, "no_telegram": 0, "blocked": 0, "failed": 0}
    assert len(sent) == 1


@pytest.mark.asyncio
async def test_reply_becomes_plan(db_session, organization):
    anna, *_ = await _team(db_session, organization)

    async def send(tg, text):
        return 100

    await dev_daily.ask_org(db_session, organization.id, THU, send)

    # Не спрашивали в этот день — сообщение не план.
    assert await dev_daily.match_plan_message(db_session, 7001, None, WED) is None
    # Ответ на чужое сообщение бота — не план (например, чат заявки).
    assert await dev_daily.match_plan_message(db_session, 7001, 999, THU) is None
    # Незнакомый Telegram.
    assert await dev_daily.match_plan_message(db_session, 1234, None, THU) is None

    plan_id, mode = await dev_daily.match_plan_message(db_session, 7001, None, THU)
    assert mode == "first"
    plan = await dev_daily.save_plan(db_session, plan_id, "  тесты оплаты  ", mode)
    plan.reply_message_id = 101
    await db_session.commit()
    assert plan.text == "тесты оплаты" and plan.answered_at

    plan_id, mode = await dev_daily.match_plan_message(db_session, 7001, None, THU)
    assert mode == "append"
    await dev_daily.save_plan(db_session, plan_id, "ревью у Бориса", mode)

    plan_id, mode = await dev_daily.match_plan_message(db_session, 7001, 101, THU)
    assert mode == "replace"
    plan = await dev_daily.save_plan(db_session, plan_id, "только ревью", mode)
    assert plan.text == "только ревью"


@pytest.mark.asyncio
async def test_admin_developer_free_text_is_not_appended(db_session, organization):
    """Владелец, который сам в проекте разработчик: свободный вопрос в личке — AI-сводка, не план."""
    boss = await _user(db_session, "boss@d.io", "Босс", tg_id=7100, role=OrgRole.owner, org=organization)
    proj = Project(org_id=organization.id, name="X", prefix="X")
    db_session.add(proj)
    await db_session.flush()
    db_session.add(ProjectMember(project_id=proj.id, user_id=boss.id, role=ProjectRole.developer))
    db_session.add(DevDayPlan(org_id=organization.id, user_id=boss.id, plan_date=THU,
                              ask_message_id=300, text="план есть", reply_message_id=301))
    await db_session.commit()
    assert await dev_daily.match_plan_message(db_session, 7100, None, THU) is None
    assert (await dev_daily.match_plan_message(db_session, 7100, 301, THU))[1] == "replace"


@pytest.mark.asyncio
async def test_digest_puts_problems_on_top(db_session, organization):
    anna, boris, gleb, max_, proj = await _team(db_session, organization)
    db_session.add_all([
        # Анна: вчера обещала, сдала отчёт и закрыла задачу; сегодня ответила.
        DevDayPlan(org_id=organization.id, user_id=anna.id, plan_date=WED, ask_message_id=1, text="оплата"),
        DevDayPlan(org_id=organization.id, user_id=anna.id, plan_date=THU, ask_message_id=2, text="тесты оплаты"),
        EveningReport(org_id=organization.id, user_id=anna.id, report_date=WED, source_type="text", raw_text="ok"),
        ProjectTask(project_id=proj.id, title="Оплата", status=TaskStatus.done, assignee_id=anna.id,
                    completed_at=datetime(2026, 12, 16, 12)),
        # Борис: вчера обещал — следов нет; сегодня молчит.
        DevDayPlan(org_id=organization.id, user_id=boris.id, plan_date=WED, ask_message_id=3, text="<b>верстка</b>"),
        DevDayPlan(org_id=organization.id, user_id=boris.id, plan_date=THU, ask_message_id=4),
        # Глеб: Telegram не привязан.
        DevDayPlan(org_id=organization.id, user_id=gleb.id, plan_date=THU, ask_error="no_telegram"),
    ])
    await db_session.commit()
    text = await dev_daily.build_digest(db_session, organization, THU)
    attention, fine = text.split("В порядке")
    assert "Требуют внимания · 2" in attention
    assert "Борис" in attention and "не ответил, что делает сегодня" in attention
    assert "вчера обещал — следов нет" in attention
    assert "&lt;b&gt;верстка" in attention          # текст разработчика экранирован
    assert "Глеб" in attention and "Telegram не привязан" in attention
    assert "Анна Петрова" in fine and "«оплата» → отчёт ✓ · 1 задача" in fine
    assert "сегодня: тесты оплаты" in fine
    assert "Макс" not in text
    assert "GITHUB_TOKEN" in text                    # в тестах GitHub не подключён


@pytest.mark.asyncio
async def test_monday_digest_looks_at_friday(db_session, organization):
    anna, *_ = await _team(db_session, organization)
    db_session.add(EveningReport(org_id=organization.id, user_id=anna.id, report_date=date(2026, 12, 11),
                                 source_type="text", raw_text="ok"))
    await db_session.commit()
    text = await dev_daily.build_digest(db_session, organization, MON)
    assert "в пт: плана не было → отчёт ✓" in text


@pytest.mark.asyncio
async def test_week_view_and_goal(client, db_session, organization, admin_user, org_owner, monkeypatch):
    anna, boris, gleb, max_, proj = await _team(db_session, organization)
    monkeypatch.setattr(dev_daily, "msk_now", lambda now=None: datetime(2026, 12, 18, 15))   # пятница
    db_session.add_all([
        DevWeekGoal(org_id=organization.id, user_id=anna.id, week_start=MON, goal="Оплата в PWA"),
        DevDayPlan(org_id=organization.id, user_id=anna.id, plan_date=date(2026, 12, 15), ask_message_id=1,
                   text="вёрстка корзины"),
        DevDayPlan(org_id=organization.id, user_id=anna.id, plan_date=WED, ask_message_id=2),
        ProjectTask(project_id=proj.id, title="Хвост", status=TaskStatus.todo, assignee_id=anna.id,
                    due_date=datetime(2026, 12, 10)),
    ])
    await db_session.commit()

    r = await client.get("/api/projects/developers/week", headers=_h(admin_user))
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["week_start"] == "2026-12-14" and data["next_week_start"] == "2026-12-21"
    a = next(d for d in data["developers"] if d["name"] == "Анна Петрова")
    assert [d["date"] for d in a["days"]][0] == "2026-12-14" and len(a["days"]) == 5
    assert a["goal"]["goal"] == "Оплата в PWA" and a["next_goal"] is None
    assert a["overdue"] == 1
    qs = " ".join(a["questions"])
    assert "Оплата в PWA" in qs
    assert "Не ответил утром: ср" in qs
    assert "В вт обещал «вёрстка корзины» — следов нет" in qs
    assert "Просрочено задач: 1" in qs
    assert "Макс" not in [d["name"] for d in data["developers"]]

    # Итог недели и цель на следующую.
    r = await client.put(f"/api/projects/developers/{anna.id}/week-goal", headers=_h(admin_user),
                         json={"week_start": "2026-12-14", "result": "partial", "result_note": "без возвратов"})
    assert r.status_code == 200, r.text
    assert r.json()["goal"] == "Оплата в PWA"           # не переданное поле не стёрто
    r = await client.put(f"/api/projects/developers/{anna.id}/week-goal", headers=_h(admin_user),
                         json={"week_start": "2026-12-23", "goal": "Возвраты в PWA"})   # любой день → понедельник
    assert r.status_code == 200 and r.json()["week_start"] == "2026-12-21"
    a = next(d for d in (await client.get("/api/projects/developers/week", headers=_h(admin_user))).json()["developers"]
             if d["name"] == "Анна Петрова")
    assert a["goal"]["result"] == "partial" and a["next_goal"]["goal"] == "Возвраты в PWA"

    bad = await client.put(f"/api/projects/developers/{anna.id}/week-goal", headers=_h(admin_user),
                           json={"week_start": "2026-12-14", "result": "почти"})
    assert bad.status_code == 400
    not_dev = await client.put(f"/api/projects/developers/{max_.id}/week-goal", headers=_h(admin_user),
                               json={"week_start": "2026-12-14", "goal": "x"})
    assert not_dev.status_code == 404
    # Сам разработчик чужую неделю не смотрит и цели себе не пишет.
    assert (await client.get("/api/projects/developers/week", headers=_h(anna))).status_code == 403
    assert (await client.put(f"/api/projects/developers/{anna.id}/week-goal", headers=_h(anna),
                             json={"week_start": "2026-12-14", "goal": "x"})).status_code == 403


@pytest.mark.asyncio
async def test_digest_subscription(client, db_session, organization, admin_user, org_owner):
    anna, *_ = await _team(db_session, organization)
    r = await client.get("/api/projects/developers/digest", headers=_h(admin_user))
    assert r.json() == {"can_subscribe": True, "subscribed": False, "telegram_linked": False}
    r = await client.put("/api/projects/developers/digest", headers=_h(admin_user), json={"on": True})
    assert r.status_code == 400                      # без Telegram слать некуда
    admin_user.telegram_id = 5555
    await db_session.commit()
    r = await client.put("/api/projects/developers/digest", headers=_h(admin_user), json={"on": True})
    assert r.status_code == 200 and r.json()["subscribed"] is True
    await db_session.refresh(organization)
    assert dev_daily.digest_subscribers(organization) == [admin_user.id]
    r = await client.put("/api/projects/developers/digest", headers=_h(anna), json={"on": True})
    assert r.status_code == 403
    r = await client.put("/api/projects/developers/digest", headers=_h(admin_user), json={"on": False})
    await db_session.refresh(organization)
    assert dev_daily.digest_subscribers(organization) == []
    # Отметка «сводка за день отправлена» — одна на человека и день.
    assert await dev_daily.claim_digest(db_session, admin_user.id, THU) is True
    assert await dev_daily.claim_digest(db_session, admin_user.id, THU) is False


@pytest.mark.asyncio
async def test_bot_routes_plan_before_free_text(db_session, organization, monkeypatch):
    """Ответ в личке ловит обработчик плана, и стоит он РАНЬШЕ свободного вопроса (AI-сводка)."""
    from contextlib import asynccontextmanager
    from types import SimpleNamespace

    import api.bot as botmod

    anna, *_ = await _team(db_session, organization)
    db_session.add(DevDayPlan(org_id=organization.id, user_id=anna.id, plan_date=THU, ask_message_id=10))
    await db_session.commit()

    @asynccontextmanager
    async def session():
        yield db_session
    monkeypatch.setattr(botmod, "async_session", session)
    monkeypatch.setattr(dev_daily, "msk_now", lambda now=None: datetime(2026, 12, 17, 10, 30))

    replies = []

    async def reply(text):
        replies.append(text)
        return SimpleNamespace(message_id=11)

    msg = SimpleNamespace(chat=SimpleNamespace(type="private"), text="починю логин",
                          from_user=SimpleNamespace(id=7001), reply_to_message=None, reply=reply)
    found = await botmod._day_plan_filter(msg)
    assert found and found["day_plan"][1] == "first"
    await botmod.on_day_plan(msg, day_plan=found["day_plan"])
    plan = (await db_session.execute(select(DevDayPlan))).scalar_one()
    assert plan.text == "починю логин" and plan.reply_message_id == 11
    assert replies[0].startswith("✅ Записал план")

    cmd = SimpleNamespace(chat=SimpleNamespace(type="private"), text="/help",
                          from_user=SimpleNamespace(id=7001), reply_to_message=None)
    assert await botmod._day_plan_filter(cmd) is False

    names = [h.callback.__name__ for h in botmod.dp.message.handlers]
    assert names.index("on_day_plan") < names.index("cmd_ai_digest")


def test_split_html_keeps_blocks():
    import api.bot as botmod
    text = "\n\n".join(f"<b>Человек {i}</b>\n" + "x" * 300 for i in range(30))
    parts = botmod._split_html(text)
    assert len(parts) > 1 and all(len(p) <= 3800 for p in parts)
    assert "\n\n".join(parts) == text
