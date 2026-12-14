"""İlk kurulum hesabı ve kayıt kuralları."""
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from backend.core.config import Settings, settings
from backend.core import init_db
from backend.models.user import Role, User

pytestmark = pytest.mark.asyncio


async def seed_role(db, name):
    db.add(Role(role_name=name))
    await db.commit()


async def user_count(db):
    return await db.scalar(select(func.count(User.id)))


async def test_password_setting_has_no_default(monkeypatch):
    monkeypatch.delenv("FIRST_SUPERUSER_PASSWORD", raising=False)
    assert Settings(_env_file=None, SECRET_KEY="x").FIRST_SUPERUSER_PASSWORD is None


@pytest.mark.parametrize("password", [None, "", "admin123"])
async def test_superuser_skipped_without_usable_password(db_session, monkeypatch, password):
    await seed_role(db_session, "ADMIN")
    monkeypatch.setattr(settings, "FIRST_SUPERUSER_PASSWORD", password)

    assert await init_db.ensure_superuser(db_session) is False
    assert await user_count(db_session) == 0


async def test_superuser_created_once(db_session, monkeypatch):
    await seed_role(db_session, "ADMIN")
    monkeypatch.setattr(settings, "FIRST_SUPERUSER_PASSWORD", "Uzun-Bir-Parola-1")

    assert await init_db.ensure_superuser(db_session) is True
    assert await init_db.ensure_superuser(db_session) is False

    users = (
        await db_session.execute(select(User).options(selectinload(User.roles)))
    ).scalars().all()
    assert [u.email for u in users] == [settings.FIRST_SUPERUSER]
    assert [r.role_name for r in users[0].roles] == ["ADMIN"]


async def test_registered_account_waits_for_approval(client, db_session):
    await seed_role(db_session, "MEMBER")
    account = {
        "email": "yeni@example.com",
        "password": "Parola123!",
        "first_name": "Yeni",
        "last_name": "Uye",
        "phone_number": "5551112233",
        "is_active": True,
    }

    response = await client.post("/api/v1/auth/register", json=account)
    assert response.status_code == 200, response.text
    assert response.json()["is_active"] is False

    response = await client.post(
        "/api/v1/auth/login/access-token",
        data={"username": account["email"], "password": account["password"]},
    )
    assert response.status_code == 400
