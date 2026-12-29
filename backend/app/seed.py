import logging

from app.auth import hash_password
from app.config import get_settings
from app.db import get_conn
from app.ledger import grant_credits
from app.logging_config import configure_logging

logger = logging.getLogger("edxso.seed")

FICTIONAL_USERS = [
    ("alice@fictional.edxso.demo", "Alice Sharma (Fictional)", "creator", False, 25),
    ("bob@fictional.edxso.demo", "Bob Verma (Fictional)", "creator", False, 25),
    ("admin@fictional.edxso.demo", "EDXSO Ops Admin (Fictional)", "admin", False, 100),
]


def ensure_user(email: str, full_name: str, password: str, role: str, is_synthetic: bool, initial_credits: int) -> None:
    with get_conn() as conn:
        with conn.transaction():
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

    # Seed 50 fictional load-test users so k6 runs cleanly without hammering one account.
    for i in range(1, 51):
        ensure_user(
            f"loadtest-{i:02d}@fictional.edxso.demo",
            f"Load Test Creator {i:02d} (Fictional)",
            settings.demo_user_password,
            "creator",
            True,
            100,
        )

    logger.info("Fictional demo and load-test accounts verified", extra={"event": "seed_complete"})


if __name__ == "__main__":
    configure_logging("edxso-studio-seed")
    run_seed()
