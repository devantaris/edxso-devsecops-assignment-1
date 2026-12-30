import logging
from pathlib import Path

from psycopg import sql

from app.auth import hash_password
from app.config import get_settings
from app.db import get_system_conn
from app.ledger import grant_credits
from app.logging_config import configure_logging

logger = logging.getLogger("edxso.seed")

FICTIONAL_USERS = [
    ("alice@fictional.edxso.demo", "Alice Sharma (Fictional)", "creator", False, 25),
    ("bob@fictional.edxso.demo", "Bob Verma (Fictional)", "creator", False, 25),
    ("admin@fictional.edxso.demo", "EDXSO Ops Admin (Fictional)", "admin", False, 100),
]


def ensure_least_privilege_db_and_rls() -> None:
    settings = get_settings()
    if not settings.app_db_password:
        raise RuntimeError("APP_DB_PASSWORD must be set to configure least-privilege DB role")

    role_ident = sql.Identifier(settings.app_db_user)
    pw_lit = sql.Literal(settings.app_db_password)
    with get_system_conn() as conn:
        exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (settings.app_db_user,)).fetchone()
        if exists is None:
            conn.execute(
                sql.SQL(
                    "CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS"
                ).format(role_ident, pw_lit)
            )
        else:
            conn.execute(
                sql.SQL(
                    "ALTER ROLE {} WITH LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS"
                ).format(role_ident, pw_lit)
            )

        conn.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(role_ident))
        conn.execute(sql.SQL("GRANT SELECT, INSERT ON TABLE users TO {}").format(role_ident))
        conn.execute(sql.SQL("GRANT SELECT, INSERT, UPDATE ON TABLE accounts TO {}").format(role_ident))
        conn.execute(sql.SQL("GRANT SELECT, INSERT, UPDATE ON TABLE jobs TO {}").format(role_ident))
        conn.execute(sql.SQL("GRANT SELECT, INSERT ON TABLE credit_ledger TO {}").format(role_ident))
        conn.execute(sql.SQL("GRANT USAGE, SELECT ON SEQUENCE credit_ledger_id_seq TO {}").format(role_ident))
        conn.execute(sql.SQL("REVOKE UPDATE, DELETE, TRUNCATE ON TABLE credit_ledger FROM {}").format(role_ident))

        # Apply RLS policies idempotently so existing pgdata volumes receive them on restart.
        rls_sql_path = Path("/app/db_rls.sql")
        if rls_sql_path.exists():
            conn.execute(rls_sql_path.read_text(encoding="utf-8"))


def ensure_user(email: str, full_name: str, password: str, role: str, is_synthetic: bool, initial_credits: int) -> None:
    with get_system_conn() as conn:
        existing = conn.execute("SELECT id FROM users WHERE email = %s", (email,)).fetchone()
        if existing is None:
            pw_hash = hash_password(password)
            row = conn.execute(
                """
                INSERT INTO users (email, full_name, password_hash, role, is_synthetic)
                VALUES (%s, %s, %s, %s, %s)
                RETURNING id
                """,
                (email, full_name, pw_hash, role, is_synthetic),
            ).fetchone()
            user_id = row["id"]
            conn.execute(
                "INSERT INTO accounts (user_id, available, reserved) VALUES (%s, 0, 0) ON CONFLICT DO NOTHING",
                (user_id,),
            )
        else:
            user_id = existing["id"]

        grant_credits(
            conn,
            user_id=str(user_id),
            amount=initial_credits,
            reference=f"seed-grant:{email}",
            note=f"Initial fictional seed grant for {email}",
        )


def run_seed() -> None:
    settings = get_settings()
    ensure_least_privilege_db_and_rls()

    if not settings.seed_demo_users:
        logger.info("Skipping demo user seeding because SEED_DEMO_USERS is false")
        return

    if not settings.demo_user_password:
        raise RuntimeError("DEMO_USER_PASSWORD must be set when SEED_DEMO_USERS=true")

    for email, name, role, is_synth, credits in FICTIONAL_USERS:
        ensure_user(email, name, settings.demo_user_password, role, is_synth, credits)

    probe_pw = settings.synthetic_probe_password or settings.demo_user_password
    ensure_user(
        settings.synthetic_probe_email,
        "Synthetic Monitoring Probe (Fictional)",
        probe_pw,
        "creator",
        True,
        500,
    )

    for i in range(1, 51):
        ensure_user(
            f"loadtest-{i:02d}@fictional.edxso.demo",
            f"Load Test Creator {i:02d} (Fictional)",
            settings.demo_user_password,
            "creator",
            True,
            100,
        )

    logger.info("Least-privilege role, RLS, and fictional accounts verified", extra={"event": "seed_complete"})


if __name__ == "__main__":
    configure_logging("edxso-studio-seed")
    run_seed()
