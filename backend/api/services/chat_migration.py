"""Группа стала супергруппой — у чата новый номер в Telegram.

Telegram при «апгрейде» группы меняет её id: старый (-5537748684) больше не
принимает сообщений («group chat was upgraded to a supergroup chat»), новый
(-100…) приходит в ошибке как ``migrate_to_chat_id`` и служебным сообщением в
сам чат. До 09.12.2026 бот номер не обновлял: вечерний итог в такой чат каждый
вечер уходил в пустоту, а переписка новой супергруппы копилась в отдельной
записи без проекта и настроек.

Что делаем (ничего не удаляем):
- записи с новым номером ещё нет — у старой записи меняется номер;
- бот уже завёл запись супергруппы — номера меняются местами: настройки,
  проект и история остаются у старой (теперь с новым номером), её сообщения
  переезжают туда же, а запись-двойник получает мёртвый старый номер и
  выключается;
- в таблицах, где номер чата хранится как есть (вечерние отчёты, задачи из
  чата, предложения задач), старый номер меняется на новый.
Маркер ``CHAT_MIGRATE``.
"""
import logging

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.database import Chat, EveningReport, Message, PendingTaskSuggestion, ProjectTask

logger = logging.getLogger("hr-analyzer.chat_migration")


async def migrate_chat_id(db: AsyncSession, old_tg: int, new_tg: int) -> str:
    """Перевести чат со старого номера Telegram на новый. Возвращает
    ``moved`` / ``merged`` / ``none`` (старого чата у нас нет — нечего переносить)."""
    if not old_tg or not new_tg or old_tg == new_tg:
        return "none"
    old = (await db.execute(select(Chat).where(Chat.telegram_chat_id == old_tg))).scalar_one_or_none()
    if old is None:
        return "none"
    twin = (await db.execute(select(Chat).where(Chat.telegram_chat_id == new_tg))).scalar_one_or_none()

    if twin is not None:
        # Уникальный номер: меняем местами через временное значение.
        twin.telegram_chat_id = -(abs(old_tg) + abs(new_tg))
        await db.flush()
        old.telegram_chat_id = new_tg
        await db.flush()
        twin.telegram_chat_id = old_tg
        twin.is_active = False
        moved = await db.execute(update(Message).where(Message.chat_id == twin.id).values(chat_id=old.id))
        result = "merged"
        extra = f", двойник #{twin.id} выключен, сообщений перенесено: {moved.rowcount}"
    else:
        old.telegram_chat_id = new_tg
        result = "moved"
        extra = ""

    await db.execute(update(EveningReport).where(EveningReport.chat_id == old_tg).values(chat_id=new_tg))
    await db.execute(update(PendingTaskSuggestion).where(PendingTaskSuggestion.chat_id == old_tg).values(chat_id=new_tg))
    await db.execute(update(ProjectTask).where(ProjectTask.source_chat_id == old_tg).values(source_chat_id=new_tg))
    await db.commit()
    logger.info(f"CHAT_MIGRATE {result}: чат #{old.id} «{old.title}» {old_tg} → {new_tg}{extra}")
    return result
