from contextlib import contextmanager
from typing import Iterator

from psycopg import Connection
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.config import get_settings

_pool: ConnectionPool | None = None


def get_pool() -> ConnectionPool:
    """Lazily initialize a bounded PostgreSQL connection pool."""
    global _pool
    if _pool is None:
        settings = get_settings()
        _pool = ConnectionPool(
            conninfo=settings.database_url,
            min_size=2,
            max_size=20,
            timeout=10.0,
            kwargs={"row_factory": dict_row},
            open=True,
        )
    return _pool


def close_pool() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


@contextmanager
def get_conn() -> Iterator[Connection]:
    """Yield a pooled Postgres connection, rolling back uncommitted changes on error."""
    with get_pool().connection() as conn:
        try:
            yield conn
        except Exception:
            if not conn.closed and conn.info.transaction_status != 0:
                conn.rollback()
            raise
