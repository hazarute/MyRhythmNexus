from sqlalchemy import select
from sqlalchemy.exc import ProgrammingError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession
from backend.core.database import SessionLocal
from backend.core.config import settings
from backend.core.security import hash_password
from backend.models.user import User, Role, Instructor
from backend.models.operation import MeasurementType
import asyncio
import os
from alembic.config import Config
from alembic import command

async def ensure_superuser(db: AsyncSession) -> bool:
    """İlk yönetici hesabını açar; hesap oluşturduysa True döner."""
    result = await db.execute(select(User).where(User.email == settings.FIRST_SUPERUSER))
    if result.scalar_one_or_none():
        print(f"Superuser already exists: {settings.FIRST_SUPERUSER}")
        return False

    password = settings.FIRST_SUPERUSER_PASSWORD
    if not password or password == "admin123":
        print("WARNING: Superuser not created. Set FIRST_SUPERUSER_PASSWORD to a new password.")
        return False

    result = await db.execute(select(Role).where(Role.role_name == "ADMIN"))
    admin_role = result.scalar_one()

    user = User(
        email=settings.FIRST_SUPERUSER,
        first_name="Admin",
        last_name="User",
        password_hash=hash_password(password),
        is_active=True,
    )
    user.roles.append(admin_role)
    db.add(user)
    await db.commit()
    await db.refresh(user)

    # 3. Create Instructor Profile for Admin
    instructor = Instructor(user_id=user.id, bio="System Admin")
    db.add(instructor)
    await db.commit()

    print(f"Superuser created: {settings.FIRST_SUPERUSER}")
    return True


async def init_db():
    async with SessionLocal() as db:
        # If DB tables are missing, run alembic migrations automatically
        try:
            result = await db.execute(select(Role).where(Role.role_name == "ADMIN"))
        except (ProgrammingError, OperationalError):
            # Find alembic config in the project root
            project_root = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
            alembic_cfg = Config(os.path.join(project_root, "alembic.ini"))
            await asyncio.to_thread(command.upgrade, alembic_cfg, "head")
            # re-run the query after migrations
            result = await db.execute(select(Role).where(Role.role_name == "ADMIN"))

        # 1. Create Roles
        admin_role = result.scalar_one_or_none()
        if not admin_role:
            admin_role = Role(role_name="ADMIN")
            db.add(admin_role)
            
        result = await db.execute(select(Role).where(Role.role_name == "MEMBER"))
        member_role = result.scalar_one_or_none()
        if not member_role:
            member_role = Role(role_name="MEMBER")
            db.add(member_role)
            
        await db.commit()
        
        # 2. Create Superuser
        await ensure_superuser(db)
        
        # 4. Initialize Measurement Types
        measurement_types_data = [
            # Genel Vücut Ölçüleri
            {"type_key": "height", "type_name": "Boy", "unit": "cm"},
            {"type_key": "weight", "type_name": "Kilo", "unit": "kg"},
            # Üst Vücut
            {"type_key": "neck", "type_name": "Boyun", "unit": "cm"},
            {"type_key": "shoulder", "type_name": "Omuz", "unit": "cm"},
            {"type_key": "chest", "type_name": "Göğüs", "unit": "cm"},
            {"type_key": "arm_bicep", "type_name": "Kol (Pazu)", "unit": "cm"},
            {"type_key": "forearm", "type_name": "Ön Kol", "unit": "cm"},
            # Gövde
            {"type_key": "waist", "type_name": "Bel", "unit": "cm"},
            {"type_key": "love_handle", "type_name": "Simit", "unit": "cm"},
            {"type_key": "hip", "type_name": "Kalça", "unit": "cm"},
            {"type_key": "hip_seat", "type_name": "Basen", "unit": "cm"},
            # Alt Vücut
            {"type_key": "thigh", "type_name": "Bacak (Üst)", "unit": "cm"},
            {"type_key": "calf", "type_name": "Kalf (Baldır)", "unit": "cm"},
        ]
        
        for mt_data in measurement_types_data:
            result = await db.execute(select(MeasurementType).where(MeasurementType.type_key == mt_data["type_key"]))
            if not result.scalar_one_or_none():
                mt = MeasurementType(**mt_data)
                db.add(mt)
        
        await db.commit()
        print("Measurement types initialized.")
