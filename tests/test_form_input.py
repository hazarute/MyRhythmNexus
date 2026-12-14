"""Web formlarında girdi denetimi ve üye listeleri."""
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import sessionmaker

from backend.core.database import get_db
from backend.core.security import create_access_token
from backend.main import app
from backend.models.user import Role, User

pytestmark = pytest.mark.asyncio

EMAIL_ERROR = "Geçerli bir e-posta adresi girin"
PHONE_ERROR = "Telefon numarası geçersiz"


@pytest.fixture(autouse=True)
def live_session_settings(db_session):
    """İstekler canlıdaki gibi commit sonrası nesneleri geçersiz kılmayan oturumla çalışır."""
    factory = sessionmaker(db_session.bind, class_=AsyncSession, expire_on_commit=False)

    async def get_session():
        async with factory() as session:
            yield session

    previous = app.dependency_overrides[get_db]
    app.dependency_overrides[get_db] = get_session
    yield
    app.dependency_overrides[get_db] = previous


@pytest_asyncio.fixture
async def member_role(db_session):
    role = Role(role_name="MEMBER")
    db_session.add(role)
    await db_session.commit()
    return role


async def add_member(db, role, email, phone):
    user_id = str(uuid.uuid4())
    user = User(
        id=user_id,
        email=email,
        first_name="Uye",
        last_name="Deneme",
        phone_number=phone,
        password_hash="x",
        is_active=True,
    )
    user.roles.append(role)
    db.add(user)
    await db.commit()
    await db.refresh(role)
    return user_id


async def value(db, stmt):
    result = await db.scalar(stmt)
    await db.commit()
    return result


def register_form(email):
    return {
        "first_name": "Ali",
        "last_name": "Veli",
        "email": email,
        "phone_number": "5551234567",
        "password": "Parola123!",
        "password_confirm": "Parola123!",
    }


async def test_web_register_rejects_bad_email(client, db_session, member_role):
    response = await client.post("/web/auth/register", data=register_form("bozuk"))
    assert response.status_code == 200
    assert EMAIL_ERROR in response.text
    assert await value(db_session, select(func.count(User.id))) == 0


async def test_web_register_accepts_good_email(client, db_session, member_role):
    response = await client.post(
        "/web/auth/register", data=register_form("ali@example.com")
    )
    assert response.status_code == 200
    assert EMAIL_ERROR not in response.text
    assert await value(db_session, select(User.email)) == "ali@example.com"


async def update_profile(client, user_id, **form):
    token = create_access_token({"sub": user_id})
    client.cookies.set("access_token", token)
    return await client.post("/web/profile/update", data=form)


async def test_profile_rejects_bad_phone(client, db_session, member_role):
    user_id = await add_member(
        db_session, member_role, "uye@example.com", "555-123-4567"
    )

    response = await update_profile(client, user_id, first_name="Baska", phone_number="1")
    assert response.status_code == 200
    assert PHONE_ERROR in response.text

    phone = select(User.phone_number).where(User.id == user_id)
    assert await value(db_session, phone) == "555-123-4567"
    name = select(User.first_name).where(User.id == user_id)
    assert await value(db_session, name) == "Uye"


async def test_profile_saves_good_phone(client, db_session, member_role):
    user_id = await add_member(
        db_session, member_role, "uye@example.com", "555-123-4567"
    )

    response = await update_profile(client, user_id, phone_number="0 555 999 88 77")
    assert response.status_code == 200
    assert PHONE_ERROR not in response.text

    phone = select(User.phone_number).where(User.id == user_id)
    assert await value(db_session, phone) == "05559998877"


@pytest.mark.parametrize("query", ["", "?include_inactive=true"])
async def test_member_list_shows_stored_values(client, db_session, member_role, query):
    await add_member(db_session, member_role, "bozuk", "1")
    await add_member(db_session, member_role, "iyi@example.com", "5551234567")

    response = await client.get(f"/api/v1/members/{query}")
    assert response.status_code == 200
    rows = {m["email"]: m["phone_number"] for m in response.json()}
    assert rows == {"bozuk": "1", "iyi@example.com": "555-123-4567"}
