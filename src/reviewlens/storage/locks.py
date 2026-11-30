import hashlib

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def lock_scope(session: AsyncSession, scope_key: str) -> None:
    """Transaction-scoped lock; never hold this transaction during HTTP operations."""
    lock_id = int.from_bytes(hashlib.sha256(scope_key.encode()).digest()[:8], "big", signed=True)
    await session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": lock_id})
