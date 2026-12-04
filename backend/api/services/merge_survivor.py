"""Куда влили удалённую анкету: «выживший» после «Объединить».

04.12.2026 (Влада, Днепровский 9683/9684): слияние прошло, а в соседней вкладке
осталась открытой влитая анкета 9684. Карточка показывала её из старого списка,
сервер на всё отвечал 404 — «Не удалось объединить», «резюме не грузится».
Чтобы вкладка могла сама перейти на выжившего, а повторное «Объединить» не было
ошибкой, нужно знать, куда анкету влили.

След слияния — контейнер в ``extra_data.merged_from`` выжившего
(``{"entity_id": <влитый>, ...}``, см. similarity.merge_entities). Цепочки
слияний там уже расплющены: у последнего выжившего лежат все влитые id.
"""
from __future__ import annotations

from typing import Optional

from sqlalchemy import String, cast, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.database import Entity


def merged_ids(extra) -> set[int]:
    """id анкет, влитых в карточку с этим extra_data."""
    mf = extra.get("merged_from") if isinstance(extra, dict) else None
    if not isinstance(mf, list):
        return set()
    out = set()
    for c in mf:
        if isinstance(c, dict) and isinstance(c.get("entity_id"), int):
            out.add(c["entity_id"])
    return out


async def merge_survivor(db: AsyncSession, org_id: int, entity_id: int) -> Optional[Entity]:
    """Живая карточка организации, в которую влили ``entity_id``, или None.

    Текстовый отбор по ``"entity_id": N`` только сужает выборку (JSON хранится
    текстом, json.dumps пишет ровно так), точная проверка — по разобранному
    merged_from: «"entity_id": 96840» под отбор попадёт, но не пройдёт.
    """
    needle = f'%"entity_id": {int(entity_id)}%'
    rows = (await db.execute(
        select(Entity).where(
            Entity.org_id == org_id,
            Entity.id != entity_id,
            cast(Entity.extra_data, String).like(needle),
        )
    )).scalars().all()
    for e in rows:
        if entity_id in merged_ids(e.extra_data):
            return e
    return None
