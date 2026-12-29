import hashlib
import json
from typing import Any

from psycopg import Connection
from psycopg.types.json import Jsonb


class InsufficientCreditsError(Exception):
    """Raised when an account does not have at least 1 available credit."""


class IdempotencyConflictError(Exception):
    """Raised when the same Idempotency-Key is reused with a different request payload."""


def compute_request_hash(payload: dict[str, Any]) -> str:
    """Compute a stable SHA-256 digest of normalized request inputs."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def reserve_and_create_job(
    conn: Connection,
    *,
    user_id: str,
    idempotency_key: str,
    product_name: str,
    target_audience: str,
    prompt: str,
    simulated_duration_sec: int,
    simulate_fail_times: int,
    max_attempts: int,
    request_id: str | None,
) -> tuple[dict[str, Any], dict[str, int], bool]:
    """
    Atomically verify idempotency, reserve 1 credit, insert the job, and record a
    'reserve' entry in the append-only credit_ledger.
    """
    req_hash = compute_request_hash(
        {
            "product_name": product_name,
            "target_audience": target_audience,
            "prompt": prompt,
            "simulated_duration_sec": simulated_duration_sec,
            "simulate_fail_times": simulate_fail_times,
        }
    )

    with conn.transaction():
        # Serialize concurrent duplicates using the exact same (user_id, idempotency_key).
        conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"{user_id}:{idempotency_key}",))

        existing = conn.execute(
            """
            SELECT id, user_id, request_hash, product_name, target_audience, status,
                   attempts, max_attempts, simulated_duration_sec, created_at
            FROM jobs
            WHERE user_id = %s AND idempotency_key = %s
            """,
            (user_id, idempotency_key),
        ).fetchone()

        if existing is not None:
            if existing["request_hash"] != req_hash:
                raise IdempotencyConflictError("Idempotency-Key reused with a different request payload")
            acct = conn.execute(
                "SELECT available, reserved FROM accounts WHERE user_id = %s",
                (user_id,),
            ).fetchone()
            return existing, {"available": acct["available"], "reserved": acct["reserved"]}, True

        acct = conn.execute(
            """
            UPDATE accounts
            SET available = available - 1,
                reserved  = reserved + 1,
                updated_at = now()
            WHERE user_id = %s AND available >= 1
            RETURNING available, reserved
            """,
            (user_id,),
        ).fetchone()
        if acct is None:
            raise InsufficientCreditsError("Insufficient available credits")

        job = conn.execute(
            """
            INSERT INTO jobs (
                user_id, idempotency_key, request_hash, product_name, target_audience,
                prompt, simulated_duration_sec, simulate_fail_times, status, max_attempts, request_id
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'queued', %s, %s)
            RETURNING id, user_id, request_hash, product_name, target_audience, status,
                      attempts, max_attempts, simulated_duration_sec, created_at
            """,
            (
                user_id,
                idempotency_key,
                req_hash,
                product_name,
                target_audience,
                prompt,
                simulated_duration_sec,
                simulate_fail_times,
                max_attempts,
                request_id,
            ),
        ).fetchone()

        conn.execute(
            """
            INSERT INTO credit_ledger (user_id, job_id, entry_type, amount, reference, note)
            VALUES (%s, %s, 'reserve', 1, %s, %s)
            """,
            (
                user_id,
                job["id"],
                f"reserve:{job['id']}",
                f"Reserved 1 credit for job {job['id']}",
            ),
        )

    return job, {"available": acct["available"], "reserved": acct["reserved"]}, False


def _settle_job(
    conn: Connection,
    *,
    job_id: str,
    target_status: str,
    entry_type: str,
    note: str,
    error_message: str | None = None,
    result_summary: dict[str, Any] | None = None,
    expected_attempt: int | None = None,
) -> bool:
    """
    Transition a job to a terminal state ('succeeded' or 'failed') and settle its
    reserved credit exactly once via the append-only credit_ledger unique index.
    """
    with conn.transaction():
        job = conn.execute(
            "SELECT id, user_id, status, attempts FROM jobs WHERE id = %s FOR UPDATE",
            (job_id,),
        ).fetchone()
        if job is None or job["status"] in ("succeeded", "failed"):
            return False
        if expected_attempt is not None and job["attempts"] != expected_attempt:
            return False

        conn.execute(
            """
            UPDATE jobs
            SET status = %s,
                error_message = %s,
                result_summary = %s,
                finished_at = now(),
                updated_at = now()
            WHERE id = %s
            """,
            (
                target_status,
                error_message,
                Jsonb(result_summary) if result_summary is not None else None,
                job_id,
            ),
        )

        # Partial unique index `credit_ledger_one_settlement_per_job` prevents double capture/release.
        ledger_row = conn.execute(
            """
            INSERT INTO credit_ledger (user_id, job_id, entry_type, amount, reference, note)
            VALUES (%s, %s, %s, 1, %s, %s)
            ON CONFLICT DO NOTHING
            RETURNING id
            """,
            (
                job["user_id"],
                job_id,
                entry_type,
                f"{entry_type}:{job_id}",
                note,
            ),
        ).fetchone()

        if ledger_row is None:
            return False

        if entry_type == "capture":
            conn.execute(
                """
                UPDATE accounts
                SET reserved = reserved - 1, updated_at = now()
                WHERE user_id = %s AND reserved >= 1
                """,
                (job["user_id"],),
            )
        else:
            conn.execute(
                """
                UPDATE accounts
                SET reserved = reserved - 1, available = available + 1, updated_at = now()
                WHERE user_id = %s AND reserved >= 1
                """,
                (job["user_id"],),
            )

    return True


def capture_job_credit(
    conn: Connection,
    *,
    job_id: str,
    result_summary: dict[str, Any],
    expected_attempt: int | None = None,
) -> bool:
    """Finalize credit deduction upon successful video generation."""
    return _settle_job(
        conn,
        job_id=job_id,
        target_status="succeeded",
        entry_type="capture",
        note=f"Captured 1 credit on job {job_id} completion",
        result_summary=result_summary,
        expected_attempt=expected_attempt,
    )


def release_job_credit(
    conn: Connection,
    *,
    job_id: str,
    error_message: str,
    note: str | None = None,
    expected_attempt: int | None = None,
) -> bool:
    """Refund reserved credit back to available balance on terminal failure or reconciliation."""
    return _settle_job(
        conn,
        job_id=job_id,
        target_status="failed",
        entry_type="release",
        note=note or f"Released 1 credit after job {job_id} failed",
        error_message=error_message,
        expected_attempt=expected_attempt,
    )


def grant_credits(conn: Connection, *, user_id: str, amount: int, reference: str, note: str) -> None:
    """Idempotently grant credits to a user account with an immutable ledger entry."""
    with conn.transaction():
        inserted = conn.execute(
            """
            INSERT INTO credit_ledger (user_id, job_id, entry_type, amount, reference, note)
            VALUES (%s, NULL, 'grant', %s, %s, %s)
            ON CONFLICT (reference) DO NOTHING
            RETURNING id
            """,
            (user_id, amount, reference, note),
        ).fetchone()
        if inserted is not None:
            conn.execute(
                """
                UPDATE accounts
                SET available = available + %s, updated_at = now()
                WHERE user_id = %s
                """,
                (amount, user_id),
            )
