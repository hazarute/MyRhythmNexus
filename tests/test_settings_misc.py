"""Ayar varsayılanları ve küçük davranışlar."""
import os
import subprocess
import sys
import uuid
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import Settings
from backend.core.security import create_access_token
from backend.models.service import (
    PlanDefinition,
    ServiceCategory,
    ServiceOffering,
    ServicePackage,
)
from backend.models.user import Role, User

BASE = "https://site.test/"
DASHBOARD = "https://site.test/web/dashboard"
ROOT = Path(__file__).resolve().parents[1]
INNER = "ic-ayrinti-metni"


def test_environment_defaults_to_production(monkeypatch):
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    assert Settings(_env_file=None, SECRET_KEY="x").ENVIRONMENT == "production"


@pytest.mark.parametrize(
    "target, expected",
    [
        (None, DASHBOARD),
        ("", DASHBOARD),
        ("/web/subscriptions/1", "https://site.test/web/subscriptions/1"),
        ("web/profile", "https://site.test/web/profile"),
        ("https://site.test/web/x", "https://site.test/web/x"),
        ("http://site.test/web/x", "http://site.test/web/x"),
        ("https://baska.example", DASHBOARD),
        ("//baska.example", DASHBOARD),
        ("/\\baska.example", DASHBOARD),
        ("https://site.test.baska.example", DASHBOARD),
        ("https://baska.example\\@site.test", DASHBOARD),
        ("https://site.test@baska.example", DASHBOARD),
        ("/web/x?e=a@b", DASHBOARD),
        ("/web\\x", DASHBOARD),
        ("javascript:alert(1)", DASHBOARD),
        ("https:/baska.example", DASHBOARD),
        ("ftp://site.test/web/x", DASHBOARD),
        ("http://[", DASHBOARD),
        ("\t//baska.example", DASHBOARD),
        ("/web/x\n", DASHBOARD),
    ],
)
def test_safe_target(target, expected):
    from backend.web.routes.qr import safe_target

    assert safe_target(target, BASE) == expected


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "target, expected",
    [
        ("/web/auth/login", "http://test/web/auth/login"),
        ("https://baska.example/x", "http://test/web/dashboard"),
    ],
)
async def test_bridge_page_uses_safe_target(client, target, expected):
    response = await client.get("/web/qr-bridge", params={"target": target})
    assert response.status_code == 200
    assert f'var targetUrl = "{expected}";' in response.text


@pytest.mark.asyncio
async def test_debug_address_is_gone(client):
    assert (await client.get("/web/debug/measurements")).status_code == 404


PROBE = """
import asyncio
from httpx import ASGITransport, AsyncClient
from backend.main import app

async def main():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        for path in ("/openapi.json", "/docs", "/redoc"):
            print((await c.get(path)).status_code)

asyncio.run(main())
"""


@pytest.mark.parametrize("environment, status", [("production", "404"), ("development", "200")])
def test_api_listing_only_in_development(environment, status):
    env = dict(os.environ, ENVIRONMENT=environment, SECRET_KEY="x", PYTHONDONTWRITEBYTECODE="1")
    result = subprocess.run(
        [sys.executable, "-c", PROBE],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == [status] * 3


async def add(db, *rows):
    db.add_all(rows)
    await db.commit()


def failing(error):
    async def fail(*args, **kwargs):
        raise error
    return fail


@pytest.mark.asyncio
async def test_member_delete_error_is_generic(client, db_session, monkeypatch):
    member_id = str(uuid.uuid4())
    await add(db_session, User(
        id=member_id, email="silinecek@example.com", first_name="A", last_name="B",
        password_hash="x", is_active=True,
    ))
    monkeypatch.setattr(User, "hard_delete", failing(RuntimeError(INNER)))

    response = await client.delete(f"/api/v1/members/{member_id}")
    assert response.status_code == 500
    assert response.json()["detail"] == "Silme işlemi başarısız"


def category():
    return ServiceCategory(id=1, name="Pilates")


def offering():
    return ServiceOffering(id="hizmet", name="Reformer", default_duration_minutes=60)


def plan():
    return PlanDefinition(
        id="plan", name="10 Ders", access_type="SESSION_BASED",
        sessions_granted=10, cycle_period="monthly",
    )


def package():
    return ServicePackage(
        id="paket", name="Reformer 10", category_id=1,
        offering_id="hizmet", plan_id="plan", price=Decimal("1000"),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "path, rows",
    [
        ("/api/v1/services/categories/{}", [category]),
        ("/api/v1/services/offerings/{}", [offering]),
        ("/api/v1/services/plans/{}", [plan]),
        ("/api/v1/services/packages/{}", [category, offering, plan, package]),
    ],
)
async def test_service_delete_error_is_generic(client, db_session, monkeypatch, path, rows):
    objects = [make() for make in rows]
    target = str(objects[-1].id or "")
    await add(db_session, *objects)
    monkeypatch.setattr(AsyncSession, "delete", failing(RuntimeError(INNER)))

    response = await client.delete(path.format(target))
    assert response.status_code == 500, response.text
    assert response.json()["detail"] == "Silme işlemi başarısız"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error, detail",
    [
        (RuntimeError(INNER), "Beklenmeyen bir hata oluştu. Lütfen tekrar deneyin."),
        (
            DBAPIError("SELECT 1", {}, Exception(INNER)),
            "Veritabanı hatası. Lütfen tekrar deneyin.",
        ),
        (
            DBAPIError("SELECT 1", {}, Exception("numeric field overflow")),
            "Ödeme tutarı çok yüksek. Lütfen daha küçük bir tutar giriniz.",
        ),
    ],
)
async def test_sale_error_is_generic(client, db_session, monkeypatch, error, detail):
    admin = User(
        id="yonetici", email="satis@example.com", first_name="A", last_name="B",
        password_hash="x", is_active=True,
    )
    admin.roles.append(Role(role_name="ADMIN"))
    await add(db_session, admin, category(), offering(), plan(), package())
    monkeypatch.setattr(AsyncSession, "commit", failing(error))

    response = await client.post(
        "/api/v1/sales/subscriptions-with-events",
        json={
            "member_user_id": "yonetici",
            "package_id": "paket",
            "start_date": "2026-12-14T10:00:00",
        },
        headers={"Authorization": f"Bearer {create_access_token({'sub': 'yonetici'})}"},
    )
    assert response.status_code == 400, response.text
    assert response.json()["detail"] == detail
