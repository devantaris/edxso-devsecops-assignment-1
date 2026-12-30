# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

Static HTML, CSS, and vanilla JavaScript served by Nginx behind relative `/api` routes, backed by Python FastAPI, Celery, Redis, and PostgreSQL in Docker Compose.

## Users

- **Primary user (EdTech Creator):** Education marketing or school-enablement team member creating product video advertisements inside the EDXSO AI Content Studio while managing a prepaid credit balance.
- **Secondary user (Ops / Admin Reviewer):** Engineer or administrator inspecting job outcomes, reconciliation status, and credit ledger invariants (kept on separate API/admin surfaces).

## Product Purpose

Deliver a reliable, minimalist AI content studio where creators submit product advertisement briefs asynchronously without request timeouts, track rendering status in real time, and trust that every paid credit is reserved atomically and charged only on confirmed completion.

## Positioning

Adapted from the candidate's `LedgerSwitch` payment-switch architecture: unlike synchronous generators that drop timeouts and lose credits, every generation job is backed by an idempotent `reserve → capture / release` append-only credit ledger and isolated worker queue.

## Operating Context

- Desktop-first web workspace also usable on narrow viewports, deployed via Docker Compose behind an Nginx edge proxy.
- Evaluated in a 72-hour DevSecOps & Product Security assessment covering reliability, observability, load handling, and application security.
- Synthetic demo environment only: clearly labeled fictional users (`@fictional.edxso.demo`) and simulated 30–90 second video rendering.

## Capabilities and Constraints

- Submit product ad briefs (`POST /api/generate`) with `Idempotency-Key` protection, returning `202 Accepted` immediately.
- View side-by-side creator brief form, live async job queue (`GET /api/jobs`, `GET /api/jobs/{id}`), and `Available` + `Reserved` credit balance with a compact append-only `credit_ledger` table (`reserve`, `capture`, `release`, `grant`).
- Clean product UI with only a subtle fictional-demo sign-in helper on the authentication view; fault injection and admin reconciliation diagnostics stay off the main creator studio surface.
- Zero external CDN dependencies at runtime; frontend uses relative `/api` origin (never `localhost` or `127.0.0.1` in shipped bundles) and contains zero embedded secrets.

## Brand Commitments

- **Name:** EDXSO AI Content Studio (fictional assessment demo inspired by EDXSO's K–12 EdTech consultancy identity).
- **Voice:** Minimalist, calm, high-readability editorial workspace; plain action labels, clear error recovery, and explicit credit states.
- **Visual alignment:** Close to EDXSO's clean white/slate and deep-navy editorial presentation shown in the assignment brief, without impersonating or scraping EDXSO production systems.

## Evidence on Hand

- Local architecture and credit ledger invariants adapted from `../Ledger Switch` (`README.md`, `V1__ledger.sql`, `docs/DECISIONS.md`).
- Assignment specification in `EDXSO _ DevOps Engineer Intern _ Assignment 1.pdf` and `ASSIGNMENT_BREAKDOWN.md`.
- Synthetic seed users (`alice@fictional.edxso.demo`, `bob@fictional.edxso.demo`, `admin@fictional.edxso.demo`) and 50 load-test accounts.

## Product Principles

1. **Never lose or double-charge a credit:** Reserve atomically, capture strictly once on verified success, and release on failure.
2. **Make async state legible:** Creators always see whether a job is queued, running, retrying, succeeded, or refunded - and why.
3. **Minimalist clarity over chrome:** Keep the brief submission, queue tracker, and credit ledger readable at a glance.
4. **Honest demo boundaries:** Clearly distinguish simulated renders and fictional accounts from production claims.

## Accessibility & Inclusion

- High-contrast text and semantic status labels (never rely on color alone for job or credit states).
- Full keyboard navigation, visible focus states, labeled form controls, and responsive layout down to mobile width.
