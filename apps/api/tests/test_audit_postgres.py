"""Audit rows on a Postgres database built by the migrations, not by create_all."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import inspect, select, text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.db.base import Base, StringUUID
from src.models.audit import AuditLogEntry
from src.services.audit import AuditService
from tests.test_api_key_expiry import postgres_url  # noqa: F401 (fixture)


@pytest.fixture
async def migrated(postgres_url):  # noqa: F811
    # A database of its own: TEST_POSTGRES_URL may name one that holds data.
    name = f"audit_{uuid.uuid4().hex}"
    admin = create_async_engine(postgres_url, isolation_level="AUTOCOMMIT")
    async with admin.connect() as conn:
        await conn.execute(text(f"CREATE DATABASE {name}"))
    url = make_url(postgres_url).set(database=name).render_as_string(hide_password=False)
    engine = create_async_engine(url)
    try:
        await asyncio.to_thread(
            subprocess.run,
            [sys.executable, "-m", "alembic", "upgrade", "heads"],
            cwd=Path(__file__).parents[1],
            env={**os.environ, "DATABASE_URL": url},
            check=True,
            capture_output=True,
        )
        yield engine
    finally:
        await engine.dispose()
        async with admin.connect() as conn:
            await conn.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
        await admin.dispose()


async def test_migrated_uuid_columns_match_the_models(migrated):
    def mismatches(conn) -> list[str]:
        inspector = inspect(conn)
        return [
            f"{table.name}.{column['name']}"
            for table in Base.metadata.sorted_tables
            if inspector.has_table(table.name)
            for column in inspector.get_columns(table.name)
            if column["name"] in table.c
            and isinstance(table.c[column["name"]].type, StringUUID)
            != isinstance(column["type"], PGUUID)
        ]

    async with migrated.connect() as conn:
        assert await conn.run_sync(mismatches) == []


async def _record(engine, resource_id: str) -> str:
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        await AuditService(session).record(
            workspace_id=str(uuid.uuid4()),
            resource_type="notification",
            resource_id=resource_id,
            action="test.recorded",
            source_event_id=str(uuid.uuid4()),
        )
    async with factory() as session:
        return (await session.execute(select(AuditLogEntry.resource_id))).scalar_one()


@pytest.mark.parametrize("resource_id", [str(uuid.uuid4()), "all"], ids=["uuid", "all"])
async def test_audit_entry_is_saved(migrated, resource_id):
    assert await _record(migrated, resource_id) == resource_id


async def test_audit_entry_stores_the_canonical_id(migrated):
    resource_id = str(uuid.uuid4())
    assert await _record(migrated, f"urn:uuid:{resource_id.upper()}") == resource_id
