"""Programlama arayüzünde giriş ve yetki kuralları."""
import re
import uuid
from datetime import datetime
from decimal import Decimal

import pytest
import pytest_asyncio
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from backend.core.security import create_access_token
from backend.main import app
from backend.models.service import (
    PlanDefinition,
    ServiceCategory,
    ServiceOffering,
    ServicePackage,
)
from backend.models.user import Role, User

pytestmark = [pytest.mark.real_auth, pytest.mark.asyncio]

OPEN = {
    ("POST", "/api/v1/auth/register"),
    ("POST", "/api/v1/auth/login/access-token"),
}
MIN_API_ROUTES = 59


def api_routes():
    return {
        (method, route.path)
        for route in app.routes
        if isinstance(route, APIRoute) and route.path.startswith("/api/v1")
        for method in route.methods
    }


def fill(path):
    return re.sub(r"\{[^}]+\}", "x", path)


async def make_user(db, role, first_name):
    user_id = str(uuid.uuid4())
    user = User(
        id=user_id,
        email=f"{first_name.lower()}@example.com",
        first_name=first_name,
        last_name="Deneme",
        phone_number="555-000-0000",
        password_hash="x",
        is_active=True,
    )
    user.roles.append(role)
    db.add(user)
    return user_id


@pytest_asyncio.fixture
async def ids(db_session):
    roles = {name: Role(role_name=name) for name in ("ADMIN", "INSTRUCTOR", "MEMBER")}
    db_session.add_all(roles.values())
    result = {
        "admin": await make_user(db_session, roles["ADMIN"], "Yonetici"),
        "instructor": await make_user(db_session, roles["INSTRUCTOR"], "Antrenor"),
        "member": await make_user(db_session, roles["MEMBER"], "Uye"),
    }
    await db_session.commit()
    return result


@pytest_asyncio.fixture
async def sweep_client():
    """Sunucu hatasını istisna yerine durum kodu olarak gösteren istemci."""
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


def auth(user_id):
    return {"Authorization": f"Bearer {create_access_token({'sub': user_id})}"}


async def value(db, stmt):
    result = await db.scalar(stmt)
    await db.commit()
    return result


def new_staff(email):
    return {
        "email": email,
        "first_name": "Yeni",
        "last_name": "Personel",
        "phone_number": "5551112233",
        "password": "Parola123!",
        "is_active": True,
    }


async def test_every_api_route_rejects_anonymous(sweep_client, ids):
    routes = api_routes()
    assert len(routes) >= MIN_API_ROUTES
    assert OPEN <= routes

    statuses = {}
    for method, path in sorted(routes - OPEN):
        response = await sweep_client.request(method, fill(path))
        statuses[(method, path)] = response.status_code

    assert len(statuses) == len(routes) - len(OPEN)
    assert {k: v for k, v in statuses.items() if v != 401} == {}


async def test_member_gets_403_on_every_staff_route(sweep_client, ids):
    routes = api_routes()
    assert len(routes) >= MIN_API_ROUTES
    excluded = {r for r in routes if r[1].startswith("/api/v1/auth/")}

    statuses = {}
    for method, path in sorted(routes - excluded):
        response = await sweep_client.request(
            method, fill(path), headers=auth(ids["member"])
        )
        statuses[(method, path)] = response.status_code

    assert len(statuses) == len(routes) - len(excluded)
    assert {k: v for k, v in statuses.items() if v != 403} == {}


async def test_instructor_lists_members(client, ids):
    response = await client.get("/api/v1/members/", headers=auth(ids["instructor"]))
    assert response.status_code == 200
    assert [m["id"] for m in response.json()] == [ids["member"]]


async def test_instructor_cannot_manage_staff(client, db_session, ids):
    headers = auth(ids["instructor"])
    admin_url = f"/api/v1/staff/{ids['admin']}"
    users_before = await value(db_session, select(func.count(User.id)))

    response = await client.post(
        "/api/v1/staff/?role_name=ADMIN",
        json=new_staff("yeni@example.com"),
        headers=headers,
    )
    assert response.status_code == 403
    response = await client.patch(
        admin_url,
        json={"first_name": "Baska", "password": "Parola123!"},
        headers=headers,
    )
    assert response.status_code == 403
    response = await client.delete(admin_url, headers=headers)
    assert response.status_code == 403

    assert await value(db_session, select(func.count(User.id))) == users_before
    admin = select(User.first_name).where(User.id == ids["admin"])
    assert await value(db_session, admin) == "Yonetici"
    password = select(User.password_hash).where(User.id == ids["admin"])
    assert await value(db_session, password) == "x"


async def test_instructor_patches_self(client, db_session, ids):
    headers = auth(ids["instructor"])
    url = f"/api/v1/staff/{ids['instructor']}"
    active = select(User.is_active).where(User.id == ids["instructor"])

    response = await client.patch(url, json={"first_name": "Degisti"}, headers=headers)
    assert response.status_code == 200
    assert response.json()["first_name"] == "Degisti"

    response = await client.patch(url, json={"is_active": False}, headers=headers)
    assert response.status_code == 403
    assert await value(db_session, active) is True

    # Masaüstü düzenleme penceresi değişmeyen aktiflik değerini de gönderir.
    response = await client.patch(
        url,
        json={
            "first_name": "Antrenor",
            "last_name": "Deneme",
            "email": "antrenor@example.com",
            "phone_number": "5551234567",
            "is_active": 1,
        },
        headers=headers,
    )
    assert response.status_code == 200


async def make_package(db):
    category = ServiceCategory(name="Pilates")
    offering = ServiceOffering(name="Reformer", default_duration_minutes=60)
    plan = PlanDefinition(
        name="10 Ders",
        access_type="SESSION_BASED",
        sessions_granted=10,
        cycle_period="monthly",
    )
    db.add_all([category, offering, plan])
    await db.flush()
    package_id = str(uuid.uuid4())
    db.add(
        ServicePackage(
            id=package_id,
            name="Reformer 10",
            category_id=category.id,
            offering_id=offering.id,
            plan_id=plan.id,
            price=Decimal("1000"),
        )
    )
    await db.commit()
    return package_id


@pytest.mark.parametrize("actor", ["admin", "instructor"])
async def test_daily_flow(client, db_session, ids, actor):
    headers = auth(ids[actor])
    package_id = await make_package(db_session)

    response = await client.post(
        "/api/v1/sales/subscriptions-with-events",
        json={
            "member_user_id": ids["member"],
            "package_id": package_id,
            "start_date": datetime.now().isoformat(),
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text
    subscription_id = response.json()["id"]

    response = await client.get(
        f"/api/v1/checkin/subscriptions/{subscription_id}/qr-code", headers=headers
    )
    assert response.status_code == 200, response.text
    qr_token = response.json()["qr_token"]

    response = await client.get(
        "/api/v1/checkin/scan", params={"qr_token": qr_token}, headers=headers
    )
    assert response.status_code == 200, response.text
    assert response.json()["valid"] is True
    assert response.json()["remaining_sessions"] == 10

    response = await client.post(
        "/api/v1/checkin/check-in", json={"qr_token": qr_token}, headers=headers
    )
    assert response.status_code == 200, response.text
    assert response.json()["success"] is True
    assert response.json()["remaining_sessions"] == 9

    response = await client.post(
        "/api/v1/sales/payments",
        json={
            "subscription_id": subscription_id,
            "amount_paid": 250,
            "payment_method": "NAKIT",
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["recorded_by_user_id"] == ids[actor]


async def test_instructor_cannot_change_admin_via_members(client, db_session, ids):
    headers = auth(ids["instructor"])
    url = f"/api/v1/members/{ids['admin']}"

    response = await client.put(
        url, json={"first_name": "Baska", "password": "Parola123!"}, headers=headers
    )
    assert response.status_code == 403
    response = await client.delete(url, headers=headers)
    assert response.status_code == 403

    admin = select(User.first_name).where(User.id == ids["admin"])
    assert await value(db_session, admin) == "Yonetici"
    password = select(User.password_hash).where(User.id == ids["admin"])
    assert await value(db_session, password) == "x"


async def test_instructor_updates_self_and_member(client, ids):
    headers = auth(ids["instructor"])
    for key in ("instructor", "member"):
        response = await client.put(
            f"/api/v1/members/{ids[key]}",
            json={"first_name": "Degisti"},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        assert response.json()["first_name"] == "Degisti"


async def test_instructor_cannot_delete_or_deactivate_self_via_members(client, db_session, ids):
    headers = auth(ids["instructor"])
    url = f"/api/v1/members/{ids['instructor']}"
    active = select(User.is_active).where(User.id == ids["instructor"])

    for payload in ({"is_active": False}, {"is_active": None}):
        response = await client.put(url, json=payload, headers=headers)
        assert response.status_code == 403
    response = await client.delete(url, headers=headers)
    assert response.status_code == 403
    assert await value(db_session, active) is True

    # Değişmeyen aktiflik değeri reddedilmez.
    response = await client.put(
        url, json={"first_name": "Degisti", "is_active": True}, headers=headers
    )
    assert response.status_code == 200, response.text


async def test_admin_deletes_own_record_via_members(client, ids):
    headers = auth(ids["admin"])
    url = f"/api/v1/members/{ids['admin']}"

    response = await client.delete(url, headers=headers)
    assert response.status_code == 200, response.text


async def test_admin_creates_staff(client, ids):
    response = await client.post(
        "/api/v1/staff/", json=new_staff("yeni@example.com"), headers=auth(ids["admin"])
    )
    assert response.status_code == 200, response.text
    assert [r["role_name"] for r in response.json()["roles"]] == ["INSTRUCTOR"]


async def test_admin_manages_staff(client, ids):
    headers = auth(ids["admin"])
    url = f"/api/v1/staff/{ids['instructor']}"

    response = await client.patch(url, json={"is_active": False}, headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["is_active"] is False
    response = await client.delete(url, headers=headers)
    assert response.status_code == 200, response.text
