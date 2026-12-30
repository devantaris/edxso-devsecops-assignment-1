from contextlib import contextmanager
from typing import Iterator

from psycopg import Connection
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.config import get_settings

_pool: ConnectionPool | None = None


def get_pool() -> ConnectionPool:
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
    with get_pool().connection() as conn:
        try:
            yield conn
        except Exception:
            if not conn.closed and conn.info.transaction_status != 0:
                conn.rollback()
            raise


@contextmanager
def get_user_conn(user_id: str) -> Iterator[Connection]:
    """Scope Postgres RLS context strictly to the authenticated user for this transaction."""
    with get_conn() as conn:
        with conn.transaction():
            conn.execute(
                "SELECT set_config('app.current_user_id', %s, true), set_config('app.bypass_rls', 'off', true)",
                (str(user_id),),
            )
            yield conn


@contextmanager
def get_system_conn() -> Iterator[Connection]:
    """Explicit system context for worker settlement, reconciler, and admin overview."""
    with get_conn() as conn:
        with conn.transaction():
            conn.execute(
                "SELECT set_config('app.current_user_id', '', true), set_config('app.bypass_rls', 'on', true)"
            )
            yield conn
