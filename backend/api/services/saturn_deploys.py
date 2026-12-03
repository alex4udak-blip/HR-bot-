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

С 03.12.2026 история берётся за ВЕСЬ период постранично (``skip``): раньше бралось
100 последних, а у активного приложения это 3–57 дней, и за 30/90 дней цифры
молча обрезались. 85% деплоев Saturn запускает сам на каждый пуш, поэтому их
число повторяет GitHub — страница показывает не счётчик, а ИТОГ: выкачен код,
ждёт или сборка сломана. Кто нажал ручной деплой — ``user_id`` +
``/teams/current/members`` (почта).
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
MAX_PAGES = 20            # 2000 деплоев приложения за период — с запасом
# У API Saturn лимит — 200 запросов (x-ratelimit-limit), общий с синхронизацией
# проектов. Постраничная история дороже прежней одной страницы, поэтому: не больше
# PARALLEL запросов сразу, на 429 — пауза и повтор, кэш одного приложения
# переиспользуется для любого периода короче уже загруженного.
PARALLEL = 4
RETRIES = 2
OK_STATUSES = {"finished", "success"}
FAILED_STATUSES = {"failed", "error"}
RUNNING_STATUSES = {"in_progress", "queued"}
_cache: dict[tuple, tuple] = {}
_sems: dict[int, asyncio.Semaphore] = {}


def _semaphore() -> asyncio.Semaphore:
    """Свой на каждый цикл событий (семафор привязывается к циклу)."""
    loop = id(asyncio.get_running_loop())
    if loop not in _sems:
        _sems.clear()
        _sems[loop] = asyncio.Semaphore(PARALLEL)
    return _sems[loop]


async def _get(client: httpx.AsyncClient, url: str, params: Optional[dict] = None) -> httpx.Response:
    """GET с уважением к лимиту Saturn: 429 — подождать (Retry-After, не дольше 10 с) и повторить."""
    async with _semaphore():
        for attempt in range(RETRIES + 1):
            resp = await client.get(url, params=params, headers=_headers())
            if resp.status_code != 429 or attempt == RETRIES:
                resp.raise_for_status()
                return resp
            try:
                wait = min(float(resp.headers.get("retry-after", 2)), 10.0)
            except ValueError:
                wait = 2.0
            await asyncio.sleep(wait)
    raise RuntimeError("unreachable")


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


def _headers() -> dict:
    return {"Authorization": f"Bearer {SATURN_API_TOKEN}", "Accept": "application/json"}


def _trigger(d: dict) -> str:
    """webhook (пуш), manual (кнопка в панели), api (токен)."""
    t = d.get("triggered_by")
    if t in ("webhook", "manual", "api"):
        return t
    if d.get("is_webhook"):
        return "webhook"
    if d.get("is_api"):
        return "api"
    return "manual"


def _row(d: dict) -> dict:
    return {
        "at": _parse_dt(d.get("created_at")),
        "finished_at": _parse_dt(d.get("finished_at")),
        "status": d.get("status"),
        "commit": (d.get("commit") or "").lower(),
        "message": (d.get("commit_message") or "").strip().split("\n")[0][:200],
        "app": d.get("application_name"),
        "trigger": _trigger(d),
        "saturn_user_id": d.get("user_id"),
    }


async def _fetch_app(client: httpx.AsyncClient, app_uuid: str, since: datetime) -> list[dict]:
    """Деплои приложения от новых к старым — до первого старше ``since`` включительно.

    Один деплой ДО периода тоже нужен: по нему видно, был ли код выкачен на старте.
    """
    key = (app_uuid,)
    hit = _cache.get(key)
    # Загружено за 90 дней — подходит и для 30, и для 7 (лишнее отбросит вызывающий).
    if hit and time.monotonic() - hit[0] < CACHE_SECONDS and hit[2] <= since:
        return hit[1]
    url = f"{SATURN_API_URL.rstrip('/')}/api/v1/deployments/applications/{app_uuid}"
    out: list[dict] = []
    for page in range(MAX_PAGES):
        resp = await _get(client, url, {"take": TAKE, "skip": page * TAKE})
        data = resp.json()
        items = data.get("deployments", []) if isinstance(data, dict) else data
        rows = [_row(d) for d in items]
        out.extend(rows)
        if len(items) < TAKE or any(r["at"] and r["at"] < since and r["status"] in OK_STATUSES for r in rows):
            break
    _cache[key] = (time.monotonic(), out, since)
    return out


async def saturn_members() -> Optional[dict[int, dict]]:
    """{user_id Saturn: {"email", "name"}} — чтобы назвать того, кто нажал деплой."""
    if not saturn_connected():
        return None
    hit = _cache.get(("members",))
    if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await _get(client, f"{SATURN_API_URL.rstrip('/')}/api/v1/teams/current/members")
            items = resp.json()
    except Exception as exc:
        logger.warning("SATURN_DEPLOYS: участники команды — %s", exc)
        return None
    out = {
        m["id"]: {"email": (m.get("email") or "").lower() or None, "name": m.get("name")}
        for m in (items if isinstance(items, list) else []) if isinstance(m, dict) and m.get("id") is not None
    }
    _cache[("members",)] = (time.monotonic(), out)
    return out


async def deploys_by_project(db: AsyncSession, project_ids: list[int],
                             since: Optional[datetime] = None) -> Optional[dict[int, Optional[list[dict]]]]:
    """{project_id: [деплой, …] от новых к старым} по всем приложениям проекта.

    У каждого деплоя — ``app_uuid``, ``repo`` и ``branch`` приложения: итог «выкачено /
    ждёт / сломано» считается по приложению. None — Saturn не подключён; значение
    None у проекта — ни одно его приложение не ответило. Проекты без связи с
    Saturn в ответ не попадают (у них «нет данных», а не 0).
    """
    if not saturn_connected():
        return None
    if not project_ids:
        return {}
    since = since or datetime.utcnow()
    rows = (await db.execute(
        select(SaturnProject.enceladus_project_id, SaturnApplication.saturn_uuid,
               SaturnApplication.git_repository, SaturnApplication.git_branch)
        .join(SaturnApplication, SaturnApplication.saturn_project_id == SaturnProject.id)
        .where(SaturnProject.enceladus_project_id.in_(project_ids))
    )).all()
    if not rows:
        return {}
    out: dict[int, Optional[list[dict]]] = {r[0]: [] for r in rows}
    ok: set[int] = set()
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            results = await asyncio.gather(
                *[_fetch_app(client, r[1], since) for r in rows], return_exceptions=True,
            )
    except Exception:
        logger.exception("SATURN_DEPLOYS: не удалось получить деплои")
        return None
    for (pid, uuid, repo, branch), res in zip(rows, results):
        if isinstance(res, Exception):
            logger.warning("SATURN_DEPLOYS: приложение %s — %s", uuid, res)
            continue
        ok.add(pid)
        out[pid].extend({**d, "app_uuid": uuid, "repo": repo, "branch": branch} for d in res)
    for pid in out:
        if pid not in ok:
            # Ни одно приложение проекта не ответило: «нет данных», а не «0 деплоев».
            out[pid] = None
        else:
            out[pid].sort(key=lambda d: d["at"] or datetime.min, reverse=True)
    return out
