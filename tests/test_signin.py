"""Giriş davranışı: deneme sınırı ve web oturumu."""
import asyncio
import uuid

import pytest

from backend.core.security import create_access_token, hash_password
from backend.models.user import Role, User

pytestmark = pytest.mark.asyncio

API = "/api/v1/auth/login/access-token"
WEB = "/web/auth/login"
MESSAGE = "Çok fazla deneme. 15 dakika sonra tekrar deneyin."
PASSWORD = "Parola123!"


# Sayaçlar modül düzeyinde durduğu için her test kendi e-postasını kullanır.
async def make_member(db, email, active=True):
    user_id = str(uuid.uuid4())
    user = User(
        id=user_id,
        email=email,
        first_name="Deneme",
        last_name="Uye",
        phone_number="555-000-0000",
        password_hash=hash_password(PASSWORD),
        is_active=active,
    )
    user.roles.append(Role(role_name="MEMBER"))
    db.add(user)
    await db.commit()
    return user_id


async def api_login(client, email, password=PASSWORD, ip="10.0.0.1"):
    return await client.post(
        API,
        data={"username": email, "password": password},
        headers={"X-Real-IP": ip},
    )


async def web_login(client, email, password=PASSWORD, ip="10.0.0.1"):
    return await client.post(
        WEB,
        data={"email": email, "password": password},
        headers={"X-Real-IP": ip},
    )


async def test_api_blocks_after_ten_failures(client, db_session):
    email = "api@example.com"
    await make_member(db_session, email)

    for _ in range(10):
        assert (await api_login(client, email, "yanlis")).status_code == 400

    response = await api_login(client, email)
    assert response.status_code == 429
    assert response.json()["detail"] == MESSAGE
    # Büyük harf ve boşluk ayrı sayaç açmaz.
    assert (await api_login(client, "  API@example.com ")).status_code == 429


async def test_web_blocks_after_ten_failures(client, db_session):
    email = "web@example.com"
    await make_member(db_session, email)

    for _ in range(10):
        response = await web_login(client, email, "yanlis")
        assert "Geçersiz email veya şifre" in response.text
        assert MESSAGE not in response.text

    response = await web_login(client, email)
    assert MESSAGE in response.text
    assert "access_token" not in response.headers.get("set-cookie", "")


async def test_other_address_is_not_blocked(client, db_session):
    email = "iki-adres@example.com"
    await make_member(db_session, email)

    for _ in range(10):
        await api_login(client, email, "yanlis", ip="10.0.0.1")

    assert (await api_login(client, email, ip="10.0.0.1")).status_code == 429
    assert (await api_login(client, email, ip="10.0.0.2")).status_code == 200
    response = await web_login(client, email, ip="10.0.0.3")
    assert response.status_code == 302


@pytest.mark.parametrize("login, ok", [(api_login, 200), (web_login, 302)])
async def test_successful_login_resets_counters(client, db_session, login, ok):
    email = f"sifirlama-{ok}@example.com"
    await make_member(db_session, email)

    # 9 hata aynı adresten, 40 hata farklı adreslerden: iki sayaç da sınırın hemen altında.
    for _ in range(9):
        await login(client, email, "yanlis")
    for i in range(40):
        await login(client, email, "yanlis", ip=f"10.1.0.{i}")
    assert (await login(client, email)).status_code == ok

    for _ in range(9):
        await login(client, email, "yanlis")
    for i in range(40):
        await login(client, email, "yanlis", ip=f"10.2.0.{i}")
    assert (await login(client, email)).status_code == ok


@pytest.mark.parametrize("login", [api_login, web_login])
async def test_changing_address_is_limited_by_email(client, db_session, login):
    email = f"cok-adres-{login.__name__}@example.com"
    await make_member(db_session, email)

    for i in range(50):
        response = await login(client, email, "yanlis", ip=f"10.3.0.{i}")
        assert response.status_code != 429
        assert MESSAGE not in response.text

    response = await login(client, email, ip="10.3.1.1")
    assert MESSAGE in response.text
    if login is api_login:
        assert response.status_code == 429


async def test_parallel_attempts_are_limited(client, db_session):
    email = "paralel@example.com"
    await make_member(db_session, email)

    responses = await asyncio.gather(
        *(api_login(client, email, "yanlis") for _ in range(25))
    )

    codes = [r.status_code for r in responses]
    assert (codes.count(400), codes.count(429)) == (10, 15)


async def test_web_login_sends_no_diagnostic_headers(client, db_session):
    email = "baslik@example.com"
    await make_member(db_session, email)

    failed = await web_login(client, email, "yanlis")
    unknown = await web_login(client, "yok@example.com", "yanlis")
    succeeded = await web_login(client, email)
    assert succeeded.status_code == 302

    for response in (failed, unknown, succeeded):
        assert [h for h in response.headers if h.lower().startswith("x-login-")] == []


def cookie(user_id):
    return {"Cookie": f"access_token={create_access_token({'sub': user_id})}"}


@pytest.mark.parametrize("active, status", [(True, 200), (False, 401)])
async def test_web_session_follows_account_state(client, db_session, active, status):
    user_id = await make_member(db_session, "oturum@example.com", active=active)

    response = await client.get("/web/profile", headers=cookie(user_id))
    assert response.status_code == status


async def test_inactive_account_sees_login_page(client, db_session):
    user_id = await make_member(db_session, "pasif@example.com", active=False)

    response = await client.get(WEB, headers=cookie(user_id))
    assert response.status_code == 200


def test_window_expires(monkeypatch):
    from backend.core import login_limiter as module

    now = [1000.0]
    monkeypatch.setattr(module.time, "monotonic", lambda: now[0])
    limiter = module.LoginLimiter(max_attempts=2, window_seconds=60)

    limiter.record_failure("a")
    limiter.record_failure("a")
    limiter.record_failure("b")
    assert limiter.is_blocked("a")
    assert not limiter.is_blocked("b")

    now[0] += 61
    assert not limiter.is_blocked("a")
    limiter.record_failure("c")
    # Süresi dolan kayıtlar bellekte birikmez.
    assert list(limiter._failures) == ["c"]

    limiter.record_failure("c")
    limiter.reset("c")
    assert not limiter.is_blocked("c")
