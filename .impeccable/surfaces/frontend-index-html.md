---
version: 1
slug: "frontend-index-html"
primary_target: "frontend/index.html"
related_targets: []
---

# Surface Brief — EDXSO AI Content Studio

- **Scope:** `frontend/index.html`, `frontend/styles.css`, `frontend/app.js`, `frontend/config.js`
- **Mode:** `operate`
- **Audience:** K–12 EdTech creators creating product video ad briefs asynchronously and verifying prepaid credit safety.
- **Job:** Sign in, submit a brief (`POST /api/generate`), monitor live job progress (`GET /api/jobs/{id}`), and audit every `reserve`, `capture`, and `release` ledger entry.
- **Constraints:** Relative `/api` origin only (via `config.js`, zero `localhost` references); zero external CDN fonts or scripts; subtle fictional-demo sign-in helper strictly on the login view; keep fault injection and admin ops off the creator studio screen.

## Direction contract

- **THESIS:** An academic assessment folio turned live async studio — refusing dark neon AI-SaaS cards and generic gray CRUD tables in favor of crisp EDXSO navy headers, calm white rag sheets, and verifiable credit escrow.
- **OWN-WORLD:** `#F8FAFC` outer workspace, `#FFFFFF` bordered sheets (`1px solid #CBD5E1`), deep EDXSO navy `#0F213B` top header and primary typography, `#1D4ED8` primary submit action, semantic pill badges paired with explicit text (`Queued`, `Running`, `Succeeded`, `Failed · Refunded`), and tabular numerals (`font-variant-numeric: tabular-nums`) strictly on job IDs, durations, and credit deltas.
- **STORY:** A creator signs in (with an unobtrusive fictional-demo account fill helper on the auth panel), submits a brief that immediately reserves 1 credit and opens a queued job row, watches live 3s polling move it from `Queued → Running → Succeeded` (or `Failed · Refunded`), and confirms the corresponding immutable entry in the append-only credit ledger below.
- **FIRST VIEWPORT:** Fixed 60px EDXSO navy header with live `Available` and `Held in Reserve` balances; a compact 3-step Credit Escrow Strip directly underneath (`1. Reserve Atomically → 2. Render Async (30–90s) → 3. Capture / Release Once`); and a two-column workbench (`420px` brief composer left, live Generation Queue table stacked over the Append-Only Credit Ledger right).
- **FORM:** Assessment Folio (grounded candidate #4 of 7, `seed:e181d4839302e807`; proceeded unattended after >8 minutes with no response on the visual decision page, aligned with user's pinned minimalist EDXSO readability brief; raised by Crouwel Grid strict column geometry and Saville Sleeve zero-ornament restraint).
- **FINISH:** "unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance"
