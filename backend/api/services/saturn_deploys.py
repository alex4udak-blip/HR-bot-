"""Деплои проекта из Saturn — для вкладки «Разработчики» (01.12.2026).

Saturn (Coolify-подобный) отдаёт историю по приложению:
``GET /api/v1/deployments/applications/{uuid}?take=N`` → ``{count, deployments:
[{commit, commit_message, status, created_at, triggered_by, …}]}``. Проект
Энцеладуса связан с проектом Saturn через ``SaturnProject.enceladus_project_id``
(синхронизация — ``services/saturn_sync.py``), у проекта Saturn — приложения.

Кто нажал деплой, Saturn не знает (у нас выкатывают общим токеном API), поэтому
деплои — показатель ПРОЕКТА, а не человека.

Ответы кэшируются в процессе на ``CACHE_SECONDS``: страницу открывают часто, а
история деплоев меняется редко. Нет токена или Saturn не отвечает — ``None``, и
страница пишет «Saturn не подключён», а не «0 деплоев» (ноль был бы враньём).
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timezone
from typing import Optional

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.database import SaturnApplication, SaturnProject
from .saturn_sync import SATURN_API_TOKEN, SATURN_API_URL

logger = logging.getLogger("hr-analyzer.saturn_deploys")

CACHE_SECONDS = 600
TAKE = 100
_cache: dict[str, tuple[float, list[dict]]] = {}


def saturn_connected() -> bool:
    return bool(SATURN_API_TOKEN)


def _parse_dt(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    # В базе всё — UTC без пояса; время со смещением («+03:00») сначала в UTC.
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


async def _fetch_app(client: httpx.AsyncClient, app_uuid: str) -> list[dict]:
    hit = _cache.get(app_uuid)
    if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]
    resp = await client.get(
        f"{SATURN_API_URL.rstrip('/')}/api/v1/deployments/applications/{app_uuid}",
        params={"take": TAKE},
        headers={"Authorization": f"Bearer {SATURN_API_TOKEN}", "Accept": "application/json"},
    )
    resp.raise_for_status()
    data = resp.json()
    items = data.get("deployments", []) if isinstance(data, dict) else data
    deploys = [
        {
            "at": _parse_dt(d.get("created_at")),
            "status": d.get("status"),
            "commit": (d.get("commit") or "")[:12],
            "message": (d.get("commit_message") or "").strip().split("\n")[0][:200],
            "app": d.get("application_name"),
        }
        for d in items
    ]
    _cache[app_uuid] = (time.monotonic(), deploys)
    return deploys


async def deploys_by_project(db: AsyncSession, project_ids: list[int]) -> Optional[dict[int, list[dict]]]:
    """{project_id: [деплой, …]} по всем приложениям проекта; None — Saturn не подключён.

    Проекты без связи с Saturn в ответ не попадают (у них «нет данных», а не 0).
    """
    if not saturn_connected() or not project_ids:
        return None if not saturn_connected() else {}
    rows = (await db.execute(
        select(SaturnProject.enceladus_project_id, SaturnApplication.saturn_uuid)
        .join(SaturnApplication, SaturnApplication.saturn_project_id == SaturnProject.id)
        .where(SaturnProject.enceladus_project_id.in_(project_ids))
    )).all()
    if not rows:
        return {}
    out: dict[int, Optional[list[dict]]] = {pid: [] for pid, _ in rows}
    ok: set[int] = set()
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            results = await asyncio.gather(
                *[_fetch_app(client, uuid) for _, uuid in rows], return_exceptions=True,
            )
    except Exception:
        logger.exception("SATURN_DEPLOYS: не удалось получить деплои")
        return None
    for (pid, uuid), res in zip(rows, results):
        if isinstance(res, Exception):
            logger.warning("SATURN_DEPLOYS: приложение %s — %s", uuid, res)
            continue
        ok.add(pid)
        out[pid].extend(res)
    for pid in out:
        if pid not in ok:
            # Ни одно приложение проекта не ответило: «нет данных», а не «0 деплоев».
            out[pid] = None
        else:
            out[pid].sort(key=lambda d: d["at"] or datetime.min, reverse=True)
    return out
