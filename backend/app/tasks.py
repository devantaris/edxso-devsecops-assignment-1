import logging
import random
import time

from app.celery_app import celery_app
from app.config import get_settings
from app.db import get_conn
from app.ledger import capture_job_credit, release_job_credit
from app.logging_config import job_id_ctx, request_id_ctx

logger = logging.getLogger("edxso.worker")


class SimulatedRenderError(RuntimeError):
    """Simulated transient AI video rendering failure."""


@celery_app.task(bind=True, name="app.tasks.generate_video")
def generate_video(self, job_id: str) -> dict:
    """
    Simulate 30-90s AI video ad rendering, supporting safe retries and atomic
    single-settlement credit capture or release.
    """
    settings = get_settings()
    req_headers = getattr(self.request, "headers", None) or {}
    request_id = req_headers.get("request_id") or getattr(self.request, "id", None)

    req_token = request_id_ctx.set(request_id)
    job_token = job_id_ctx.set(job_id)

    try:
        task_id = getattr(self.request, "id", None)
        with get_conn() as conn:
            with conn.transaction():
                job = conn.execute(
                    """
                    UPDATE jobs
                    SET status = 'running',
                        attempts = attempts + 1,
                        started_at = COALESCE(started_at, now()),
                        updated_at = now(),
                        celery_task_id = COALESCE(celery_task_id, %s)
                    WHERE id = %s
                      AND (
                        status = 'queued'
                        OR (status = 'running' AND (celery_task_id = %s OR celery_task_id IS NULL))
                      )
                    RETURNING id, user_id, product_name, target_audience, simulated_duration_sec,
                              simulate_fail_times, attempts, max_attempts, request_id
                    """,
                    (task_id, job_id, task_id),
                ).fetchone()

        if job is None:
            logger.info("Skipping job because it is already terminal or missing", extra={"event": "job_skipped"})
            return {"job_id": job_id, "status": "skipped"}

        if job.get("request_id") and not req_headers.get("request_id"):
            request_id_ctx.set(job["request_id"])

        attempt = job["attempts"]
        duration_sec = job["simulated_duration_sec"]

        logger.info(
            "Worker started video generation",
            extra={"event": "job_started", "attempt": attempt, "duration_ms": duration_sec * 1000},
        )

        # Simulate GPU rendering duration (30-90s by default).
        time.sleep(duration_sec)

        should_fail = (attempt <= job["simulate_fail_times"]) or (
            settings.simulated_failure_rate > 0 and random.random() < settings.simulated_failure_rate
        )

        if should_fail:
            raise SimulatedRenderError(f"Simulated render engine timeout on attempt {attempt}")

        result_summary = {
            "clip_duration_sec": 30,
            "resolution": "1080p",
            "aspect_ratio": "16:9",
            "product_name": job["product_name"],
            "target_audience": job["target_audience"],
            "render_seconds": duration_sec,
            "asset_ref": f"private://renders/{job['user_id']}/{job_id}.mp4",
        }

        with get_conn() as conn:
            captured = capture_job_credit(
                conn,
                job_id=job_id,
                result_summary=result_summary,
                expected_attempt=attempt,
            )

        logger.info(
            "Video generation succeeded",
            extra={"event": "job_succeeded" if captured else "job_capture_skipped", "attempt": attempt},
        )
        return {"job_id": job_id, "status": "succeeded", "captured": captured}

    except SimulatedRenderError as exc:
        logger.warning(
            "Video generation attempt failed: %s",
            exc,
            extra={"event": "job_attempt_failed", "attempt": attempt},
        )
        if attempt < job["max_attempts"]:
            with get_conn() as conn:
                with conn.transaction():
                    conn.execute(
                        """
                        UPDATE jobs
                        SET status = 'queued',
                            error_message = %s,
                            updated_at = now()
                        WHERE id = %s AND status = 'running' AND attempts = %s
                        """,
                        (str(exc), job_id, attempt),
                    )
            backoff_sec = min(2**attempt, 10)
            raise self.retry(exc=exc, countdown=backoff_sec, max_retries=job["max_attempts"])

        with get_conn() as conn:
            released = release_job_credit(
                conn,
                job_id=job_id,
                error_message=f"Failed after {attempt} attempts: {exc}",
                expected_attempt=attempt,
            )
        logger.error(
            "Video generation permanently failed; reserved credit released=%s",
            released,
            extra={"event": "job_failed_final", "attempt": attempt},
        )
        return {"job_id": job_id, "status": "failed", "released": released}

    except Exception as exc:
        logger.exception("Unexpected worker error on job %s", job_id, extra={"event": "job_unexpected_error"})
        with get_conn() as conn:
            row = conn.execute("SELECT attempts, max_attempts FROM jobs WHERE id = %s", (job_id,)).fetchone()
            if row and row["attempts"] >= row["max_attempts"]:
                release_job_credit(conn, job_id=job_id, error_message=f"Unexpected worker failure: {exc}")
        raise
    finally:
        job_id_ctx.reset(job_token)
        request_id_ctx.reset(req_token)
