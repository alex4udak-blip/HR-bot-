"""Повторное «Объединить» уже объединённой пары (Влада, 03.12.2026).

Днепровский 9683/9684: слияние в карточке 9683 прошло, а в другой вкладке
осталась открытой влитая 9684. «Объединить» оттуда давало 404 — «Не удалось
объединить профили», и резюме «не грузилось». Теперь повторное слияние — успех
с пометкой already_merged, а вкладка узнаёт выжившего через /merged-into.
"""
import pytest

from api.models.database import Entity, EntityStatus, EntityType


async def _mk(db, org_id, name, **kw):
    e = Entity(org_id=org_id, type=EntityType.candidate, name=name, status=EntityStatus.new, **kw)
    db.add(e)
    await db.flush()
    return e


def _h(token):
    return {"Authorization": f"Bearer {token}"}


async def _pair(db, org_id, user_id):
    a = await _mk(db, org_id, "Днепровский Кирилл", email="kir@x.com", created_by=user_id)
    b = await _mk(db, org_id, "Днепровский Кирилл", email="kir2@x.com", created_by=user_id,
                  extra_data={"hidden_duplicate_id": a.id})
    a.extra_data = {"hidden_duplicate_id": b.id}
    await db.commit()
    return a.id, b.id


@pytest.mark.asyncio
async def test_merge_again_from_the_merged_side(client, db_session, organization, admin_user, org_owner, admin_token):
    survivor_id, gone_id = await _pair(db_session, organization.id, admin_user.id)
    r = await client.post(f"/api/entities/{survivor_id}/merge-shadow",
                          json={"duplicate_id": gone_id}, headers=_h(admin_token))
    assert r.status_code == 200, r.text
    assert r.json().get("already_merged") is None

    # Вторая вкладка: открыта влитая анкета, жмут «Объединить» с её стороны.
    r = await client.post(f"/api/entities/{gone_id}/merge-shadow",
                          json={"duplicate_id": survivor_id}, headers=_h(admin_token))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["already_merged"] is True and body["merged_entity_id"] == survivor_id

    # И с той же стороны ещё раз (двойной клик) — тоже не ошибка.
    r = await client.post(f"/api/entities/{survivor_id}/merge-shadow",
                          json={"duplicate_id": gone_id}, headers=_h(admin_token))
    assert r.status_code == 200, r.text
    assert r.json()["already_merged"] is True

    r = await client.get(f"/api/entities/{gone_id}/merged-into", headers=_h(admin_token))
    assert r.status_code == 200
    assert r.json() == {"entity_id": survivor_id, "name": "Днепровский Кирилл", "alive": False}


@pytest.mark.asyncio
async def test_merged_into_for_alive_and_unknown(client, db_session, organization, admin_user, org_owner, admin_token):
    a_id, b_id = await _pair(db_session, organization.id, admin_user.id)
    r = await client.get(f"/api/entities/{a_id}/merged-into", headers=_h(admin_token))
    assert r.json()["alive"] is True and r.json()["entity_id"] is None
    # Удалена не слиянием — следа нет.
    await db_session.delete(await db_session.get(Entity, b_id))
    await db_session.commit()
    r = await client.get(f"/api/entities/{b_id}/merged-into", headers=_h(admin_token))
    assert r.json() == {"entity_id": None, "name": None, "alive": False}
    # Чужая пара, где влитая не та, с кем сравнивают, — по-прежнему 404.
    r = await client.post(f"/api/entities/{b_id}/merge-shadow",
                          json={"duplicate_id": a_id}, headers=_h(admin_token))
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_similar_id_is_not_a_match(client, db_session, organization, admin_user, org_owner, admin_token):
    """«"entity_id": 96840» попадает под текстовый отбор по 9684, но не совпадает."""
    gone = 9684
    other = await _mk(db_session, organization.id, "Другой", email="o@x.com",
                      extra_data={"merged_from": [{"entity_id": gone * 10, "name": "x"}]})
    await db_session.commit()
    r = await client.get(f"/api/entities/{gone}/merged-into", headers=_h(admin_token))
    assert r.json()["entity_id"] is None
    assert other.id != gone
