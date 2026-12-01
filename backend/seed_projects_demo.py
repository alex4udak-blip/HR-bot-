"""Демо-данные для вкладки «Разработчики» и раздела «Проекты» — ТОЛЬКО локально.

Создаёт в организации Марии (из seed_local.py) пятерых разработчиков с разным
характером, менеджера, три проекта, чаты проектов и общий чат с сообщениями за
60 дней, задачи (закрытые с датами, открытые, просроченные) и вечерние отчёты.

    cd backend && DATABASE_URL=… .venv/bin/python seed_projects_demo.py
    … seed_projects_demo.py --saturn   # + связать «Enceladus» с бэкендом в Saturn
    … seed_projects_demo.py --clean    # убрать всё созданное

--saturn связывает демо-проект с настоящим приложением Saturn (бэкенд
Энцеладуса) — тогда при запущенном с SATURN_API_TOKEN бэкенде видны реальные
деплои (запросы к Saturn только на чтение).

Повторный запуск пересоздаёт набор. Отказывается работать не с localhost.
Всё созданное помечено: почты @dev-demo.local, чаты -100777…, проекты с
extra_data.demo_seed.
"""
import asyncio
import os
import random
import sys
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from api.models.database import (
    Chat, ChatType, EveningReport, Message, OrgMember, OrgRole, Project, ProjectMember,
    ProjectRole, ProjectStatus, ProjectTask, SaturnApplication, SaturnProject, TaskStatus, User,
    UserRole,
)
from api.services.auth import hash_password

DB_URL = os.environ.get("DATABASE_URL", "")
DOMAIN = "@dev-demo.local"
CHAT_BASE = -100777000
SATURN_DEMO_UUID = "demo-enceladus-project"
ENCELADUS_BACKEND_APP = "874dfee7-1b15-418a-b3a6-51ef2becdcea"

# (ключ, имя, telegram_id, ник, характер: доля активных дней, сообщений в день, задач в неделю, отчёты, молчит дней)
PEOPLE = [
    ("vera", "Вера Орлова", 7000001, "vera_codes", 0.95, 9, 4, 0.95, 0),
    ("anna", "Анна Смирнова", 7000002, "anna_sm", 0.8, 5, 3, 0.7, 0),
    ("boris", "Борис Ким", None, "boris_kim", 0.6, 3, 2, 0.4, 1),
    ("gleb", "Глеб Попов", 7000004, "gleb_p", 0.5, 4, 1, 0.3, 20),
    ("dina", "Дина Лис", None, None, 0.7, 0, 2, 0.0, 2),
]
MANAGER = ("oleg", "Олег Менеджеров", 7000009, "oleg_pm")
PROJECTS = [
    ("Enceladus", "ENC", "#58cc02", ["vera", "anna", "boris"]),
    ("Saturn Ads", "SAD", "#1cb0f6", ["vera", "gleb"]),
    ("Мобильное приложение", "MOB", "#ff9600", ["anna", "dina", "boris"]),
]
TASK_TITLES = [
    "Починить вход через Telegram", "Ускорить список кандидатов", "Экспорт в Excel", "Тёмная тема",
    "Push-уведомления", "Фильтр по датам", "Рефакторинг API задач", "Логи деплоя", "Онбординг-экран",
    "Кэш аватарок", "Поиск по нику", "Отчёт по воронке", "Окно подтверждения", "Импорт CSV",
]
CHATTER = ["пушнул фикс", "посмотрю после обеда", "ревью готово", "кто-нибудь видел ошибку на проде?",
           "задеплоил", "созвон в 15?", "+", "ок", "залил миграцию", "тесты зелёные"]


async def _org_id(db: AsyncSession) -> int:
    maria = (await db.execute(select(User).where(User.email == "maria@mstech.io"))).scalar_one_or_none()
    if maria is None:
        raise SystemExit("Сначала запустите seed_local.py — нужна организация Марии")
    om = (await db.execute(select(OrgMember).where(OrgMember.user_id == maria.id))).scalars().first()
    return om.org_id


async def clean(db: AsyncSession) -> None:
    projects = (await db.execute(select(Project))).scalars().all()
    demo_ids = [p.id for p in projects if (p.extra_data or {}).get("demo_seed")]
    chat_ids = (await db.execute(select(Chat.id).where(Chat.telegram_chat_id <= CHAT_BASE, Chat.telegram_chat_id > CHAT_BASE - 100))).scalars().all()
    users = (await db.execute(select(User.id).where(User.email.like(f"%{DOMAIN}")))).scalars().all()
    if chat_ids:
        await db.execute(delete(Message).where(Message.chat_id.in_(chat_ids)))
        await db.execute(delete(Chat).where(Chat.id.in_(chat_ids)))
    if users:
        await db.execute(delete(EveningReport).where(EveningReport.user_id.in_(users)))
    if demo_ids:
        await db.execute(delete(ProjectTask).where(ProjectTask.project_id.in_(demo_ids)))
        await db.execute(delete(ProjectMember).where(ProjectMember.project_id.in_(demo_ids)))
    sp = (await db.execute(select(SaturnProject).where(SaturnProject.saturn_uuid == SATURN_DEMO_UUID))).scalar_one_or_none()
    if sp:
        await db.execute(delete(SaturnApplication).where(SaturnApplication.saturn_project_id == sp.id))
        await db.delete(sp)
    if demo_ids:
        await db.execute(delete(Project).where(Project.id.in_(demo_ids)))
    if users:
        await db.execute(delete(OrgMember).where(OrgMember.user_id.in_(users)))
        await db.execute(delete(User).where(User.id.in_(users)))
    await db.commit()
    print(f"Убрано: проектов {len(demo_ids)}, чатов {len(chat_ids)}, людей {len(users)}")


async def seed(db: AsyncSession, with_saturn: bool) -> None:
    rnd = random.Random(42)
    org_id = await _org_id(db)
    now = datetime.utcnow()
    today = (now + timedelta(hours=3)).date()

    users: dict[str, User] = {}
    for key, name, tg, nick, *_ in [*PEOPLE, (*MANAGER, 0, 0, 0, 0, 0)]:
        u = User(email=f"{key}{DOMAIN}", password_hash=hash_password("Demo1234!"), name=name,
                 role=UserRole.admin, is_active=True, telegram_id=tg, telegram_username=nick)
        db.add(u)
        await db.flush()
        db.add(OrgMember(org_id=org_id, user_id=u.id, role=OrgRole.member))
        users[key] = u

    projects: dict[str, Project] = {}
    for name, prefix, color, devs in PROJECTS:
        p = Project(org_id=org_id, name=name, prefix=prefix, color=color, status=ProjectStatus.active,
                    extra_data={"demo_seed": True}, created_by=users["oleg"].id,
                    start_date=now - timedelta(days=70), target_date=now + timedelta(days=40))
        db.add(p)
        await db.flush()
        projects[name] = p
        db.add(ProjectMember(project_id=p.id, user_id=users["oleg"].id, role=ProjectRole.manager))
        for k in devs:
            db.add(ProjectMember(project_id=p.id, user_id=users[k].id, role=ProjectRole.developer))

    chats = {}
    for i, (name, *_rest) in enumerate(PROJECTS):
        c = Chat(telegram_chat_id=CHAT_BASE - i, title=f"{name} · dev", chat_type=ChatType.work,
                 owner_id=users["oleg"].id, org_id=org_id, is_active=True, project_id=projects[name].id)
        db.add(c)
        chats[name] = c
    general = Chat(telegram_chat_id=CHAT_BASE - 50, title="Общий рабочий", chat_type=ChatType.work,
                   owner_id=users["oleg"].id, org_id=org_id, is_active=True)
    db.add(general)
    await db.flush()

    task_n = 0
    for key, name, tg, nick, p_active, msgs_day, tasks_week, p_report, silent in PEOPLE:
        u = users[key]
        my_projects = [pn for pn, _, _, devs in PROJECTS if key in devs]
        for back in range(60, -1, -1):
            day = today - timedelta(days=back)
            if back < silent:
                continue
            weekend = day.weekday() >= 5
            if rnd.random() > (p_active * (0.25 if weekend else 1)):
                continue
            base = datetime.combine(day, datetime.min.time()) - timedelta(hours=3)
            # сообщения
            if tg or nick:
                for _ in range(max(0, int(rnd.gauss(msgs_day, msgs_day / 3)))):
                    chat = chats[rnd.choice(my_projects)] if rnd.random() < 0.7 else general
                    db.add(Message(chat_id=chat.id, telegram_user_id=tg or (8000000 + len(key)),
                                   username=nick, first_name=name.split()[0], content=rnd.choice(CHATTER),
                                   content_type="text", timestamp=base + timedelta(hours=rnd.uniform(9, 20))))
            # закрытые задачи
            if not weekend and rnd.random() < tasks_week / 5:
                task_n += 1
                proj = projects[rnd.choice(my_projects)]
                done_at = base + timedelta(hours=rnd.uniform(10, 19))
                due = done_at + timedelta(days=rnd.choice([-2, 1, 3]))
                db.add(ProjectTask(project_id=proj.id, title=rnd.choice(TASK_TITLES), status=TaskStatus.done,
                                   assignee_id=u.id, completed_at=done_at, due_date=due, task_number=task_n,
                                   created_at=done_at - timedelta(days=rnd.randint(1, 6))))
            # вечерний отчёт
            if not weekend and rnd.random() < p_report:
                db.add(EveningReport(org_id=org_id, user_id=u.id, report_date=day, source_type="text",
                                     raw_text="Сделал: …", author_name=name,
                                     created_at=base + timedelta(hours=19)))
        # открытые и просроченные
        for i in range(rnd.randint(1, 4)):
            task_n += 1
            proj = projects[rnd.choice(my_projects)]
            overdue = i == 0 and key in ("boris", "gleb")
            db.add(ProjectTask(project_id=proj.id, title=rnd.choice(TASK_TITLES),
                               status=rnd.choice([TaskStatus.todo, TaskStatus.in_progress, TaskStatus.review]),
                               assignee_id=u.id, task_number=task_n,
                               due_date=now - timedelta(days=3) if overdue else now + timedelta(days=rnd.randint(2, 14))))

    if with_saturn:
        sp = SaturnProject(saturn_uuid=SATURN_DEMO_UUID, name="demo: Enceladus", enceladus_project_id=projects["Enceladus"].id)
        db.add(sp)
        await db.flush()
        db.add(SaturnApplication(saturn_uuid=ENCELADUS_BACKEND_APP, saturn_project_id=sp.id, name="backend"))
    await db.commit()
    print(f"Создано: {len(PEOPLE)} разработчиков + менеджер, {len(PROJECTS)} проекта, задач {task_n}"
          + (", Saturn связан" if with_saturn else ""))


async def main() -> None:
    if "localhost" not in DB_URL and "127.0.0.1" not in DB_URL:
        raise SystemExit("Отказ: DATABASE_URL не локальный. Скрипт только для локальной базы.")
    engine = create_async_engine(DB_URL, echo=False)
    Session = async_sessionmaker(engine, expire_on_commit=False)
    async with Session() as db:
        await clean(db)
        if "--clean" not in sys.argv:
            await seed(db, with_saturn="--saturn" in sys.argv)
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
