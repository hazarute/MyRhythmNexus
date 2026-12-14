"""Lisans servisinin sunduğu adresler. Yalnız lisans bağımlılıklarıyla da koşar."""
import os
import tempfile

# Servis ayarlarını import sırasında okur; geçici veritabanı önce tanımlanır.
os.environ["LICENSE_DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/license.db"

import asyncio

from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient

from license_server.main import app


def request(method, path, **kwargs):
    async def send():
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.request(method, path, **kwargs)

    return asyncio.run(send())


def test_license_list_is_not_served():
    assert request("GET", "/api/v1/licenses/").status_code == 404


def test_license_create_is_not_served():
    body = {
        "customer_id": 1,
        "license_key": "MRN-DENEME",
        "expires_at": "2030-01-01T00:00:00",
    }
    assert request("POST", "/api/v1/licenses/", json=body).status_code == 404


def test_customer_create_is_not_served():
    body = {"name": "Deneme", "email": "deneme@example.com"}
    assert request("POST", "/api/v1/customers/", json=body).status_code == 404


def test_validate_rejects_unknown_key():
    body = {"license_key": "bilinmeyen", "hardware_id": "cihaz"}
    response = request("POST", "/api/v1/license/validate", json=body)
    assert response.status_code == 200
    assert response.json()["valid"] is False


def test_only_expected_routes():
    served = {
        (method, route.path)
        for route in app.routes
        if isinstance(route, APIRoute)
        for method in route.methods
    }
    assert served == {("POST", "/api/v1/license/validate"), ("GET", "/")}
    assert request("GET", "/").status_code == 200
