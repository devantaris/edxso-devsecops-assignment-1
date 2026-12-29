import logging
import random
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any

import redis
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel, EmailStr, Field

from app.auth import (
    create_access_token,
    get_current_user,
    hash_password,
    require_admin,
    verify_password,
)
from app.celery_app import celery_app
from app.config import get_settings
from app.db import close_pool, get_conn, get_pool
from app.ledger import (
    IdempotencyConflictError,
    InsufficientCreditsError,
    grant_credits,
    reserve_and_create_job,
)
from app.logging_config import configure_logging, job_id_ctx, request_id_ctx, user_id_ctx
from app.metrics import (
    AUTH_FAILURES_TOTAL,
    CLIENT_TELEMETRY_ERRORS_TOTAL,
    GENERATE_REQUESTS_TOTAL,
    HTTP_REQUEST_DURATION_SECONDS,
    HTTP_REQUESTS_TOTAL,
    SIGNUPS_TOTAL,
)
from app.tasks import generate_video

settings = get_settings()
configure_logging(settings.service_name)
logger = logging.getLogger("edxso.api")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    get_pool()
    logger.info("EDXSO Studio API started", extra={"event": "startup"})
    yield
    close_pool()
    logger.info("EDXSO Studio API stopped", extra={"event": "shutdown"})


app = FastAPI(
    title="EDXSO AI Content Studio API",
    version="0.1.0",
    lifespan=lifespan,
)

if settings.cors_allow_origin:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.cors_allow_origin],
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Request-Id"],
    )


@app.middleware("http")
async def observability_middleware(request: Request, call_next):
    request_id = request.headers.get("X-Request-Id") or str(uuid.uuid4())
    req_token = request_id_ctx.set(request_id)
    usr_token = user_id_ctx.set(None)
    job_token = job_id_ctx.set(None)
    start = time.perf_counter()

    response: Response | None = None
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        response.headers["X-Request-Id"] = request_id
        return response
    finally:
        elapsed = time.perf_counter() - start
        route_obj = request.scope.get("route")
        route_label = route_obj.path if route_obj else request.url.path

        if route_label != "/metrics":
            HTTP_REQUESTS_TOTAL.labels(
                method=request.method,
                route=route_label,
                status_code=str(status_code),
            ).inc()
            HTTP_REQUEST_DURATION_SECONDS.labels(
                method=request.method,
                route=route_label,
            ).observe(elapsed)

            logger.info(
                "HTTP request handled",
                extra={
                    "event": "http_request",
                    "method": request.method,
                    "path": route_label,
                    "status_code": status_code,
                    "duration_ms": round(elapsed * 1000, 2),
                },
            )

        job_id_ctx.reset(job_token)
        user_id_ctx.reset(usr_token)
        request_id_ctx.reset(req_token)


# ---------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------
class RegisterRequest(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=120)
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class GenerateRequest(BaseModel):
    product_name: str = Field(min_length=2, max_length=140)
    target_audience: str = Field(default="K-12 School Leaders", min_length=2, max_length=120)
    prompt: str = Field(min_length=10, max_length=2000)
    simulated_duration_sec: int | None = Field(default=None, ge=1, le=300)
    simulate_fail_times: int = Field(default=0, ge=0, le=5)


class ClientTelemetryError(BaseModel):
    kind: str = Field(min_length=2, max_length=64)
    target_url: str = Field(default="", max_length=300)
    detail: str = Field(default="", max_length=500)


# ---------------------------------------------------------------------
# Health & Metrics
# ---------------------------------------------------------------------
@app.get("/api/health")
def health_check() -> dict[str, Any]:
    db_ok = False
    redis_ok = False
    try:
        with get_conn() as conn:
            conn.execute("SELECT 1").fetchone()
            db_ok = True
    except Exception:
        logger.exception("Health check failed on PostgreSQL")

    try:
        r = redis.Redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=2)
        redis_ok = bool(r.ping())
    except Exception:
        logger.exception("Health check failed on Redis")

    if not (db_ok and redis_ok):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"status": "degraded", "postgres": db_ok, "redis": redis_ok},
        )
    return {"status": "ok", "postgres": True, "redis": True}


@app.get("/metrics")
def metrics() -> Response:
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


# ---------------------------------------------------------------------
# Authentication & User Profile
# ---------------------------------------------------------------------
@app.post("/api/auth/register", status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest) -> dict[str, Any]:
    email_norm = payload.email.strip().lower()
    pw_hash = hash_password(payload.password)

    with get_conn() as conn:
        existing = conn.execute("SELECT id FROM users WHERE email = %s", (email_norm,)).fetchone()
        if existing is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")

        with conn.transaction():
            user = conn.execute(
                """
                INSERT INTO users (email, full_name, password_hash, role, is_synthetic)
                VALUES (%s, %s, %s, 'creator', FALSE)
                RETURNING id, email, full_name, role
                """,
                (email_norm, payload.full_name.strip(), pw_hash),
            ).fetchone()
            conn.execute(
                "INSERT INTO accounts (user_id, available, reserved) VALUES (%s, 0, 0)",
                (user["id"],),
            )

        grant_credits(
            conn,
            user_id=str(user["id"]),
            amount=10,
            reference=f"signup-bonus:{user['id']}",
            note="Starter synthetic trial credits on registration",
        )

    SIGNUPS_TOTAL.inc()
    token = create_access_token(str(user["id"]), user["email"], user["role"])
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": str(user["id"]),
            "email": user["email"],
            "full_name": user["full_name"],
            "role": user["role"],
        },
    }


@app.post("/api/auth/login")
def login(payload: LoginRequest) -> dict[str, Any]:
    email_norm = payload.email.strip().lower()
    with get_conn() as conn:
        user = conn.execute(
            "SELECT id, email, full_name, password_hash, role FROM users WHERE email = %s",
            (email_norm,),
        ).fetchone()

    if user is None or not verify_password(payload.password, user["password_hash"]):
        AUTH_FAILURES_TOTAL.labels(reason="bad_credentials").inc()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")

    token = create_access_token(str(user["id"]), user["email"], user["role"])
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": str(user["id"]),
            "email": user["email"],
            "full_name": user["full_name"],
            "role": user["role"],
        },
    }


@app.get("/api/me")
def get_me(current_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    user_id = str(current_user["id"])
    with get_conn() as conn:
        acct = conn.execute(
            "SELECT available, reserved, updated_at FROM accounts WHERE user_id = %s",
            (user_id,),
        ).fetchone()
        ledger = conn.execute(
            """
            SELECT id, job_id, entry_type, amount, reference, note, created_at
            FROM credit_ledger
            WHERE user_id = %s
            ORDER BY id DESC
            LIMIT 25
            """,
            (user_id,),
        ).fetchall()

    return {
        "user": {
            "id": user_id,
            "email": current_user["email"],
            "full_name": current_user["full_name"],
            "role": current_user["role"],
        },
        "credits": {
            "available": acct["available"] if acct else 0,
            "reserved": acct["reserved"] if acct else 0,
            "updated_at": acct["updated_at"] if acct else None,
        },
        "recent_ledger": ledger,
    }


# ---------------------------------------------------------------------
# Video Ad Jobs & Credit Ledger
# ---------------------------------------------------------------------
@app.post("/api/generate", status_code=status.HTTP_202_ACCEPTED)
def create_generation_job(
    payload: GenerateRequest,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    if not idempotency_key or not idempotency_key.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Idempotency-Key header is required",
        )

    clean_key = idempotency_key.strip()
    if len(clean_key) > 128:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Idempotency-Key must be at most 128 characters",
        )

    duration_sec = payload.simulated_duration_sec or random.randint(
        settings.simulated_duration_min_sec,
        settings.simulated_duration_max_sec,
    )
    user_id = str(current_user["id"])
    request_id = request_id_ctx.get()

    try:
        with get_conn() as conn:
            job, credits, replayed = reserve_and_create_job(
                conn,
                user_id=user_id,
                idempotency_key=clean_key,
                product_name=payload.product_name.strip(),
                target_audience=payload.target_audience.strip(),
                prompt=payload.prompt.strip(),
                simulated_duration_sec=duration_sec,
                simulate_fail_times=payload.simulate_fail_times,
                max_attempts=settings.job_max_attempts,
                request_id=request_id,
            )
    except InsufficientCreditsError as exc:
        GENERATE_REQUESTS_TOTAL.labels(outcome="insufficient_credits").inc()
        raise HTTPException(status_code=status.HTTP_402_PAYMENT_REQUIRED, detail=str(exc)) from exc
    except IdempotencyConflictError as exc:
        GENERATE_REQUESTS_TOTAL.labels(outcome="conflict").inc()
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    job_id_str = str(job["id"])
    job_id_ctx.set(job_id_str)

    if replayed:
        GENERATE_REQUESTS_TOTAL.labels(outcome="replayed").inc()
        response.headers["Idempotent-Replayed"] = "true"
        return {
            "job_id": job_id_str,
            "status": job["status"],
            "attempts": job["attempts"],
            "max_attempts": job["max_attempts"],
            "simulated_duration_sec": job["simulated_duration_sec"],
            "credits": credits,
            "replayed": True,
        }

    # Publish after DB commit so workers never pick up uncommitted rows.
    try:
        async_result = celery_app.send_task(
            "app.tasks.generate_video",
            args=[job_id_str],
            headers={"request_id": request_id},
        )
        with get_conn() as conn:
            with conn.transaction():
                conn.execute(
                    "UPDATE jobs SET celery_task_id = %s, enqueued_at = now(), updated_at = now() WHERE id = %s",
                    (async_result.id, job_id_str),
                )
        GENERATE_REQUESTS_TOTAL.labels(outcome="accepted").inc()
    except Exception:
        # Job + credit reserve are safely committed; reconciler republishes unpublished jobs.
        GENERATE_REQUESTS_TOTAL.labels(outcome="broker_fallback").inc()
        logger.exception("Broker unavailable during enqueue; deferred to reconciler")

    logger.info("Video generation job queued", extra={"event": "job_queued"})
    return {
        "job_id": job_id_str,
        "status": job["status"],
        "attempts": job["attempts"],
        "max_attempts": job["max_attempts"],
        "simulated_duration_sec": job["simulated_duration_sec"],
        "credits": credits,
        "replayed": False,
    }


@app.get("/api/jobs")
def list_my_jobs(current_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT id AS job_id, product_name, target_audience, status, attempts, max_attempts,
                   simulated_duration_sec, error_message, result_summary,
                   created_at, started_at, finished_at
            FROM jobs
            WHERE user_id = %s
            ORDER BY created_at DESC
            LIMIT 50
            """,
            (str(current_user["id"]),),
        ).fetchall()
    return {"jobs": rows}


@app.get("/api/jobs/{job_id}")
def get_job_status(job_id: uuid.UUID, current_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    job_id_ctx.set(str(job_id))
    with get_conn() as conn:
        job = conn.execute(
            """
            SELECT id AS job_id, product_name, target_audience, status, attempts, max_attempts,
                   simulated_duration_sec, error_message, result_summary,
                   created_at, enqueued_at, started_at, finished_at, updated_at
            FROM jobs
            WHERE id = %s AND user_id = %s
            """,
            (str(job_id), str(current_user["id"])),
        ).fetchone()
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return job


# ---------------------------------------------------------------------
# Frontend Error Telemetry & Admin Operations
# ---------------------------------------------------------------------
@app.post("/api/telemetry/client-error", status_code=status.HTTP_202_ACCEPTED)
def report_client_error(payload: ClientTelemetryError) -> dict[str, str]:
    CLIENT_TELEMETRY_ERRORS_TOTAL.labels(kind=payload.kind).inc()
    logger.warning(
        "Frontend client error beacon: kind=%s target=%s detail=%s",
        payload.kind,
        payload.target_url,
        payload.detail,
        extra={"event": "frontend_client_error"},
    )
    return {"status": "recorded"}


@app.get("/api/admin/overview")
def admin_overview(_admin: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    with get_conn() as conn:
        counts = conn.execute(
            """
            SELECT status, count(*) AS total
            FROM jobs
            GROUP BY status
            """
        ).fetchall()
        mismatches = conn.execute(
            """
            SELECT a.user_id, a.available, a.reserved,
                   COALESCE(sum(CASE
                       WHEN l.entry_type = 'reserve' THEN l.amount
                       WHEN l.entry_type IN ('capture', 'release') THEN -l.amount
                       ELSE 0
                   END), 0) AS ledger_open_reserved
            FROM accounts a
            LEFT JOIN credit_ledger l ON l.user_id = a.user_id
            GROUP BY a.user_id, a.available, a.reserved
            HAVING a.reserved <> COALESCE(sum(CASE
                       WHEN l.entry_type = 'reserve' THEN l.amount
                       WHEN l.entry_type IN ('capture', 'release') THEN -l.amount
                       ELSE 0
                   END), 0)
            """
        ).fetchall()
        recent_jobs = conn.execute(
            """
            SELECT j.id AS job_id, u.email, j.product_name, j.status, j.attempts,
                   j.max_attempts, j.error_message, j.created_at, j.finished_at
            FROM jobs j
            JOIN users u ON u.id = j.user_id
            ORDER BY j.created_at DESC
            LIMIT 25
            """
        ).fetchall()

    return {
        "job_counts": {row["status"]: row["total"] for row in counts},
        "ledger_mismatches": mismatches,
        "ledger_balanced": len(mismatches) == 0,
        "recent_jobs": recent_jobs,
    }
