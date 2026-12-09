"""Группа стала супергруппой — чат переходит на новый номер (09.12.2026).

Вечерний итог в чат -5537748684 каждый вечер получал «group chat was upgraded
to a supergroup chat»: бот номер не обновлял.
"""
from datetime import date

import pytest
from sqlalchemy import select

from api.models.database import Chat, EveningReport, Message
from api.services.chat_migration import migrate_chat_id

OLD, NEW = -5537748684, -1004323571465


@pytest.mark.asyncio
async def test_chat_moves_to_new_id(db_session, organization):
    chat = Chat(org_id=organization.id, telegram_chat_id=OLD, title="Команда")
    db_session.add(chat)
    await db_session.flush()
    db_session.add(EveningReport(org_id=organization.id, chat_id=OLD, report_date=date(2026, 12, 8),
                                 source_type="text", raw_text="сделал"))
    await db_session.commit()

    assert await migrate_chat_id(db_session, OLD, NEW) == "moved"
    await db_session.refresh(chat)
    assert chat.telegram_chat_id == NEW
    reports = (await db_session.execute(select(EveningReport.chat_id))).scalars().all()
    assert reports == [NEW]


@pytest.mark.asyncio
async def test_twin_created_by_bot_is_merged_without_deleting(db_session, organization):
    old = Chat(org_id=organization.id, telegram_chat_id=OLD, title="Команда", project_id=None)
    twin = Chat(org_id=organization.id, telegram_chat_id=NEW, title="Команда")
    db_session.add_all([old, twin])
    await db_session.flush()
    db_session.add(Message(chat_id=twin.id, telegram_user_id=1, content="после апгрейда", content_type="text"))
    await db_session.commit()

    assert await migrate_chat_id(db_session, OLD, NEW) == "merged"
    await db_session.refresh(old)
    await db_session.refresh(twin)
    assert old.telegram_chat_id == NEW                       # настройки и история — у старой записи
    assert (twin.telegram_chat_id, twin.is_active) == (OLD, False)   # двойник не удалён, выключен
    owners = (await db_session.execute(select(Message.chat_id))).scalars().all()
    assert owners == [old.id]                                # переписка переехала


@pytest.mark.asyncio
async def test_unknown_chat_is_left_alone(db_session):
    assert await migrate_chat_id(db_session, OLD, NEW) == "none"
