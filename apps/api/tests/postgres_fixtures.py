"""Throwaway Postgres for the tests that SQLite cannot cover."""

import os
import shutil
import signal
import tempfile
from contextlib import suppress
from pathlib import Path

import asyncpg
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.db import embedded as embedded_mod
from src.db.base import Base
from src.db.embedded import _kill_postmaster, _server_alive, embedded_uri
from tests.conftest import wait_for


def _raw_dsn(sqlalchemy_url: str) -> str:
    return sqlalchemy_url.replace("postgresql+asyncpg://", "postgresql://", 1)


def _reset_embedded() -> None:
    # embedded_uri() caches its server per process and would hand out a stopped one.
    embedded_mod._started = False
    embedded_mod._handle = None


@pytest.fixture(scope="module")
def postgres_url() -> str:
    """URL of a throwaway Postgres, or skip when none can be had.

    $TEST_POSTGRES_URL wins when set; otherwise the repo's embedded Postgres
    (the pgserver path `db-check.sh` uses) starts on a scratch directory, so
    the existing `api-test` CI job runs this without a database service. The
    fixture stops the scratch postmaster it started and removes the directory.
    """
    override = os.environ.get("TEST_POSTGRES_URL")
    if override:
        if not _server_alive(_raw_dsn(override)):
            pytest.skip("TEST_POSTGRES_URL is not reachable")
        yield override
        return

    scratch = Path(tempfile.mkdtemp(prefix="saas-test-pg-"))
    saved = os.environ.get("EMBEDDED_DB_DIR")
    os.environ["EMBEDDED_DB_DIR"] = str(scratch)
    # SIGTERM would otherwise end the run without `finally`, leaving the postmaster up.
    previous_sigterm = signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        _reset_embedded()
        try:
            url = embedded_uri()
        except Exception as exc:  # pgserver missing or cannot start on this host
            pytest.skip(f"postgres unavailable: {exc}")
        yield url
    finally:
        # A failed start can also leave a postmaster running.
        with suppress(Exception):
            _kill_postmaster()
        _reset_embedded()
        shutil.rmtree(scratch, ignore_errors=True)
        signal.signal(signal.SIGTERM, previous_sigterm)
        os.environ.pop("EMBEDDED_DB_DIR", None)
        if saved is not None:
            os.environ["EMBEDDED_DB_DIR"] = saved


@pytest.fixture
async def pg_session_factory(postgres_url) -> async_sessionmaker[AsyncSession]:
    """All tables on an empty Postgres, dropped again afterwards.

    Models are the source of truth and render natively on Postgres
    (StringUUID, src/db/base.py), so create_all is safe.
    """
    engine = create_async_engine(postgres_url)
    try:
        async with engine.begin() as conn:
            # pg_catalog lists every schema, including tables this role cannot read.
            existing = (
                await conn.scalars(
                    text(
                        "select n.nspname || '.' || c.relname from pg_class c "
                        "join pg_namespace n on n.oid = c.relnamespace "
                        "where c.relkind in ('r', 'p', 'v', 'm', 'f') "
                        "and n.nspname !~ '^pg_' and n.nspname <> 'information_schema' "
                        "order by 1"
                    )
                )
            ).all()
            if existing:
                # No URL and no traceback: both would print the password.
                pytest.fail(
                    "Refusing to use TEST_POSTGRES_URL: the database already has "
                    f"{len(existing)} table(s) or view(s), e.g. {', '.join(existing[:5])}. "
                    "This fixture creates and drops tables. Point it at an empty "
                    "database or unset it.",
                    pytrace=False,
                )
            await conn.run_sync(Base.metadata.create_all)
        yield async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
    finally:
        await engine.dispose()


async def _wait_for_blocked_pid(dsn: str, pid: int, timeout_s: float = 10.0) -> bool:
    """Poll until another backend is blocking `pid`'s current statement.

    False on timeout, which the caller turns into a loud failure instead of a
    silent pass without the lock wait.
    """
    conn = await asyncpg.connect(dsn, timeout=5)
    try:
        return await wait_for(
            lambda: conn.fetchval("select pg_blocking_pids($1)", pid),
            timeout_secs=timeout_s,
            interval=0.05,
        )
    finally:
        await conn.close()
