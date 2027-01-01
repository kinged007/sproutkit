import asyncio
import functools

import bcrypt


@functools.cache
def _unused_hash(rounds: int) -> str:
    return bcrypt.hashpw(b"", bcrypt.gensalt(rounds=rounds)).decode("utf-8")


class PasswordHasher:
    """bcrypt password hashing.

    Slow on purpose (about 0.2 s), so async code must use `hash_async` and
    `verify_async`: they run in a thread, where bcrypt releases the GIL.

    Cost factor comes from settings.password_hash_rounds, read at call time
    so tests can monkeypatch it without reimporting this module."""

    @staticmethod
    def hash(password: str) -> str:
        from src.settings import settings

        return bcrypt.hashpw(
            password.encode("utf-8"), bcrypt.gensalt(rounds=settings.password_hash_rounds)
        ).decode("utf-8")

    @staticmethod
    def verify(password: str, password_hash: str | None) -> bool:
        """False without a hash, after the same work, so timing does not reveal it."""
        from src.settings import settings

        expected = password_hash or _unused_hash(settings.password_hash_rounds)
        try:
            matches = bcrypt.checkpw(password.encode("utf-8"), expected.encode("utf-8"))
        except ValueError:
            return False
        return matches and password_hash is not None

    @classmethod
    async def hash_async(cls, password: str) -> str:
        return await asyncio.to_thread(cls.hash, password)

    @classmethod
    async def verify_async(cls, password: str, password_hash: str | None) -> bool:
        return await asyncio.to_thread(cls.verify, password, password_hash)
