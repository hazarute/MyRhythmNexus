import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.main import app
from backend.api.deps import require_staff
from backend.core.database import Base, get_db

# Import models to ensure they are registered with Base.metadata
from backend.models.user import User, Role
from backend.models.service import ServicePackage, ServiceOffering, PlanDefinition
from backend.models.operation import ClassEvent, Subscription, SubscriptionQrCode

# Use in-memory SQLite for testing
SQLALCHEMY_DATABASE_URL = "sqlite+aiosqlite:///:memory:"

engine = create_async_engine(
    SQLALCHEMY_DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)

TestingSessionLocal = sessionmaker(
    autocommit=False, autoflush=False, bind=engine, class_=AsyncSession
)

async def override_get_db():
    async with TestingSessionLocal() as session:
        yield session

app.dependency_overrides[get_db] = override_get_db

def pytest_configure(config):
    config.addinivalue_line("markers", "real_auth: gerçek kimlik ve yetki kontrolüyle koşar")

def fake_staff():
    user = User(id="test-staff", first_name="Test", last_name="Yonetici")
    user.roles.append(Role(role_name="ADMIN"))
    return user

@pytest.fixture(autouse=True)
def staff_override(request):
    """real_auth işareti olmayan testlerde personel kontrolü sahte yöneticiyle geçilir."""
    if request.node.get_closest_marker("real_auth"):
        yield
        return
    app.dependency_overrides[require_staff] = fake_staff
    yield
    app.dependency_overrides.pop(require_staff, None)

@pytest_asyncio.fixture(scope="function")
async def db_session():
    # Create tables
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    
    async with TestingSessionLocal() as session:
        yield session
    
    # Drop tables
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)

@pytest_asyncio.fixture(scope="function")
async def client():
    # Using ASGITransport for newer httpx versions, or fallback
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
