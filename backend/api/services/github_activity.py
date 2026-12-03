"""Коммиты из GitHub — для блока «Дисциплина» на вкладке «Разработчики» (03.12.2026).

Владелец: «нам не надо много технических данных, больше про дисциплину и
организованность». Поэтому из GitHub берём только КОГДА и КТО коммитил и в
какой репозиторий: этого хватает на ритм, «отчёт против дела», «задача ↔ код»,
ночь/выходные и выкатку. Строки, размеры, пул-реквесты не тянем.

Доступ — токен ``GITHUB_TOKEN`` аккаунта, которого добавляют соавтором в
репозитории разработчиков (``user/repos`` с affiliation owner/collaborator/
organization_member видит и приватные). Ограниченный (fine-grained) токен к
ЧУЖИМ репозиториям не пускает — нужен классический с ``repo``.

Берём основную ветку репозитория (``commits`` без ``sha``): обход всех веток —
десятки запросов на репозиторий, а для ритма и выкатки важна именно основная.

Ответ кэшируется в процессе на ``CACHE_SECONDS`` (страницу открывают часто,
лимит GitHub — 5000 запросов в час). Нет токена или GitHub не ответил —
``None``: страница пишет «GitHub не подключён», а не «0 коммитов».
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from datetime import datetime, timezone
from typing import Optional

import httpx

logger = logging.getLogger("hr-analyzer.github_activity")

API = "https://api.github.com"
CACHE_SECONDS = 600
MAX_PAGES = 10          # 1000 коммитов на репозиторий за период — с запасом
PARALLEL = 8
_cache: dict[str, tuple[float, Optional[dict]]] = {}


def github_token() -> Optional[str]:
    return os.getenv("GITHUB_TOKEN") or None


def github_connected() -> bool:
    return bool(github_token())


_REPO_RE = re.compile(r"github\.com[/:]([^/\s]+)/([^/\s#?]+?)(?:\.git)?/?$", re.I)


def repo_key(value: Optional[str]) -> Optional[str]:
    """«https://github.com/Owner/Repo.git», «git@github.com:Owner/Repo», «Owner/Repo» → «owner/repo»."""
    if not value:
        return None
    v = value.strip()
    m = _REPO_RE.search(v)
    if m:
        return f"{m.group(1)}/{m.group(2)}".lower()
    if re.fullmatch(r"[\w.-]+/[\w.-]+", v):
        return v.removesuffix(".git").lower()
    return None


def identity_keys(login: Optional[str], email: Optional[str]) -> list[str]:
    """Ключи автора коммита: «login:имя» и «email:адрес» (в нижнем регистре)."""
    keys = []
    if login:
        keys.append(f"login:{login.lower()}")
    if email:
        keys.append(f"email:{email.lower()}")
    return keys


def _parse_dt(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


async def _get_pages(client: httpx.AsyncClient, url: str, params: dict) -> list:
    out: list = []
    page = 1
    while page <= MAX_PAGES:
        resp = await client.get(url, params={**params, "per_page": 100, "page": page})
        if resp.status_code == 409:   # пустой репозиторий
            return out
        resp.raise_for_status()
        items = resp.json()
        if not isinstance(items, list):
            return out
        out.extend(items)
        if len(items) < 100:
            break
        page += 1
    return out


async def fetch_activity(since: datetime) -> Optional[dict]:
    """{"repos": {repo: {"default_branch"}}, "commits": [{repo, login, email, name, at, sha}]}.

    ``since`` — наивное UTC. None — GitHub не подключён или не ответил вовсе.
    """
    token = github_token()
    if not token:
        return None
    key = since.strftime("%Y-%m-%d")
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    since_iso = since.replace(microsecond=0).isoformat() + "Z"
    try:
        async with httpx.AsyncClient(timeout=20, headers=headers) as client:
            repos_raw = await _get_pages(
                client, f"{API}/user/repos",
                {"affiliation": "owner,collaborator,organization_member", "sort": "pushed"},
            )
            repos = {
                r["full_name"].lower(): {"default_branch": r.get("default_branch")}
                for r in repos_raw
                if (_parse_dt(r.get("pushed_at")) or datetime.min) >= since
            }
            sem = asyncio.Semaphore(PARALLEL)

            async def one(repo: str):
                async with sem:
                    return await _get_pages(client, f"{API}/repos/{repo}/commits", {"since": since_iso})

            results = await asyncio.gather(*[one(r) for r in repos], return_exceptions=True)
    except Exception as exc:  # сеть, 401 и т.п. — «не подключён», а не ноль
        logger.warning("GITHUB_ACTIVITY: не удалось получить репозитории — %s", exc)
        return None

    commits = []
    for repo, res in zip(repos, results):
        if isinstance(res, Exception):
            logger.warning("GITHUB_ACTIVITY: %s — %s", repo, res)
            repos[repo]["failed"] = True
            continue
        for c in res:
            author = (c.get("commit") or {}).get("author") or {}
            at = _parse_dt(author.get("date"))
            if at is None:
                continue
            commits.append({
                "repo": repo,
                "login": ((c.get("author") or {}).get("login") or "").lower() or None,
                "email": (author.get("email") or "").lower() or None,
                "name": author.get("name"),
                "at": at,
                "sha": (c.get("sha") or "")[:12],
            })
    data = {"repos": repos, "commits": commits}
    _cache[key] = (time.monotonic(), data)
    return data
