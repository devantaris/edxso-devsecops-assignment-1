import logging
import time
import uuid

import redis
from prometheus_client import Gauge, start_http_server

from app.celery_app import celery_app
from app.config import get_settings
from app.db import get_conn
from app.ledger import grant_credits, release_job_credit
from app.logging_config import configure_logging, job_id_ctx

settings = get_settings()
configure_logging("edxso-studio-reconciler")
logger = logging.getLogger("edxso.reconciler")

QUEUE_LENGTH_GAUGE = Gauge("studio_queue_length", "Pending Celery messages in Redis queue")
OLDEST_QUEUED_AGE_GAUGE = Gauge("studio_oldest_queued_job_age_seconds", "Age of oldest queued job in seconds")
JOBS_BY_STATUS_GAUGE = Gauge("studio_jobs_status_count", "Current count of jobs by status", ["status"])
JOBS_TERMINAL_10M_GAUGE = Gauge(
    "studio_jobs_terminal_10m_count",
    "Jobs finished in the last 10 minutes by terminal status",
    ["status"],
)
LIVE_WORKERS_GAUGE = Gauge("studio_live_workers", "Number of live Celery worker nodes responding to ping")
LEDGER_MISMATCH_GAUGE = Gauge("studio_credit_ledger_invariant_mismatch", "Accounts whose reserved balance disagrees with ledger")


def collect_active_job_ids() -> tuple[int, set[str]]:
    """Query Celery workers once to find live worker count and actively executing job IDs."""
    inspector = celery_app.control.inspect(timeout=2.0)
    pings = inspector.ping() or {}
    live_workers = len(pings)
    active_job_ids: set[str] = set()

    if live_workers > 0:
        active_map = inspector.active() or {}
        for tasks in active_map.values():
            for task in tasks or []:
                args = task.get("args") or []
                if isinstance(args, list) and args:
                    active_job_ids.add(str(args[0]))

    return live_workers, active_job_ids


def reconcile_once(redis_client: redis.Redis) -> None:
    live_workers, active_job_ids = collect_active_job_ids()
    LIVE_WORKERS_GAUGE.set(live_workers)

    queue_len = redis_client.llen("celery")
    QUEUE_LENGTH_GAUGE.set(queue_len)

    with get_conn() as conn:
        # 1. Re-publish committed jobs whose broker enqueue failed or stayed null > 15s.
        unpublished = conn.execute(
            """
            SELECT id, request_id
            FROM jobs
            WHERE status = 'queued'
              AND enqueued_at IS NULL
              AND created_at < now() - interval '15 seconds'
            ORDER BY created_at ASC
            LIMIT 50
            """
        ).fetchall()
        for row in unpublished:
            jid = str(row["id"])
            tok = job_id_ctx.set(jid)
            try:
                async_res = celery_app.send_task(
                    "app.tasks.generate_video",
                    args=[jid],
                    headers={"request_id": row["request_id"]},
                )
                with conn.transaction():
                    conn.execute(
                        "UPDATE jobs SET celery_task_id = %s, enqueued_at = now(), updated_at = now() WHERE id = %s",
                        (async_res.id, jid),
                    )
                logger.warning("Re-published committed job missing broker enqueue", extra={"event": "reconcile_republish"})
            finally:
                job_id_ctx.reset(tok)

        # 2. Recover jobs whose worker crashed mid-execution (past expected runtime + grace, and not active).
        stale_running = conn.execute(
            """
            SELECT id, attempts, max_attempts, request_id
            FROM jobs
            WHERE status = 'running'
              AND updated_at < now() - make_interval(secs => simulated_duration_sec + %s)
            ORDER BY updated_at ASC
            LIMIT 50
            """,
            (settings.job_stale_grace_sec,),
        ).fetchall()

        for row in stale_running:
            jid = str(row["id"])
            if jid in active_job_ids:
                continue
            tok = job_id_ctx.set(jid)
            try:
                if row["attempts"] < row["max_attempts"]:
                    new_task_id = str(uuid.uuid4())
                    with conn.transaction():
                        updated = conn.execute(
                            """
                            UPDATE jobs
                            SET status = 'queued',
                                celery_task_id = %s,
                                error_message = 'Recovered after worker interruption; requeuing',
                                enqueued_at = now(),
                                updated_at = now()
                            WHERE id = %s AND status = 'running' AND attempts = %s
                            RETURNING id
                            """,
                            (new_task_id, jid, row["attempts"]),
                        ).fetchone()
                    if updated:
                        celery_app.send_task(
                            "app.tasks.generate_video",
                            args=[jid],
                            task_id=new_task_id,
                            headers={"request_id": row["request_id"]},
                        )
                        logger.warning("Requeued orphaned job from crashed worker", extra={"event": "reconcile_requeue"})
                else:
                    released = release_job_credit(
                        conn,
                        job_id=jid,
                        error_message="Worker crashed repeatedly; exhausted max attempts",
                        note=f"Reconciler released 1 credit for abandoned job {jid}",
                        expected_attempt=row["attempts"],
                    )
                    logger.error(
                        "Abandoned job exhausted attempts; credit released=%s",
                        released,
                        extra={"event": "reconcile_release"},
                    )
            finally:
                job_id_ctx.reset(tok)

        # 3. Expire jobs stuck queued past the maximum queue timeout (default 1 hour).
        expired_queued = conn.execute(
            """
            SELECT id
            FROM jobs
            WHERE status = 'queued'
              AND created_at < now() - make_interval(secs => %s)
            ORDER BY created_at ASC
            LIMIT 50
            """,
            (settings.job_queue_timeout_sec,),
        ).fetchall()
        for row in expired_queued:
            jid = str(row["id"])
            tok = job_id_ctx.set(jid)
            try:
                released = release_job_credit(
                    conn,
                    job_id=jid,
                    error_message="Job expired in queue before processing",
                    note=f"Reconciler released 1 credit after queue timeout for job {jid}",
                )
                logger.warning("Expired stale queued job; released=%s", released, extra={"event": "reconcile_expired"})
            finally:
                job_id_ctx.reset(tok)

        # 4. Keep synthetic probe account funded so synthetic monitoring never runs dry.
        synth = conn.execute(
            """
            SELECT u.id, a.available
            FROM users u
            JOIN accounts a ON a.user_id = u.id
            WHERE u.email = %s AND u.is_synthetic = TRUE
            """,
            (settings.synthetic_probe_email,),
        ).fetchone()
        if synth and synth["available"] < 20:
            grant_credits(
                conn,
                user_id=str(synth["id"]),
                amount=100,
                reference=f"synth-topup:{int(time.time())}",
                note="Automatic synthetic probe balance top-up",
            )

        # 5. Update status, oldest-job, 10m failure-rate, and ledger-invariant Prometheus gauges.
        status_counts = {"queued": 0, "running": 0, "succeeded": 0, "failed": 0}
        for row in conn.execute("SELECT status, count(*) AS cnt FROM jobs GROUP BY status").fetchall():
            status_counts[row["status"]] = row["cnt"]
        for st, cnt in status_counts.items():
            JOBS_BY_STATUS_GAUGE.labels(status=st).set(cnt)

        term_counts = {"succeeded": 0, "failed": 0}
        for row in conn.execute(
            """
            SELECT status, count(*) AS cnt
            FROM jobs
            WHERE status IN ('succeeded', 'failed')
              AND finished_at >= now() - interval '10 minutes'
            GROUP BY status
            """
        ).fetchall():
            term_counts[row["status"]] = row["cnt"]
        for st, cnt in term_counts.items():
            JOBS_TERMINAL_10M_GAUGE.labels(status=st).set(cnt)

        oldest_row = conn.execute(
            """
            SELECT COALESCE(EXTRACT(EPOCH FROM (now() - min(created_at))), 0) AS age_sec
            FROM jobs
            WHERE status = 'queued'
            """
        ).fetchone()
        OLDEST_QUEUED_AGE_GAUGE.set(float(oldest_row["age_sec"]))

        mismatch_row = conn.execute(
            """
            SELECT count(*) AS bad_accounts
            FROM (
                SELECT a.user_id
                FROM accounts a
                LEFT JOIN credit_ledger l ON l.user_id = a.user_id
                GROUP BY a.user_id, a.reserved
                HAVING a.reserved <> COALESCE(sum(CASE
                    WHEN l.entry_type = 'reserve' THEN l.amount
                    WHEN l.entry_type IN ('capture', 'release') THEN -l.amount
                    ELSE 0
                END), 0)
            ) t
            """
        ).fetchone()
        bad_accounts = mismatch_row["bad_accounts"]
        LEDGER_MISMATCH_GAUGE.set(bad_accounts)
        if bad_accounts > 0:
            logger.error(
                "Credit ledger invariant mismatch detected on %s account(s)",
                bad_accounts,
                extra={"event": "ledger_invariant_mismatch"},
            )


def main() -> None:
    start_http_server(9101)
    logger.info("Reconciler started with metrics on :9101", extra={"event": "reconciler_start"})
    redis_client = redis.Redis.from_url(settings.redis_url, decode_responses=True)

    while True:
        try:
            reconcile_once(redis_client)
        except Exception:
            logger.exception("Reconciliation cycle error", extra={"event": "reconcile_error"})
        time.sleep(settings.reconcile_interval_sec)


if __name__ == "__main__":
    main()
