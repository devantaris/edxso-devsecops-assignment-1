---
name: EDXSO AI Content Studio
description: Minimalist, high-readability academic-folio workspace for asynchronous AI video ad generation and atomic credit escrow.
colors:
  workspace-paper: "#f8fafc"
  sheet-white: "#ffffff"
  sheet-subtle: "#f1f5f9"
  edxso-navy: "#0f213b"
  ink-muted: "#475569"
  border-rule: "#cbd5e1"
  border-hairline: "#e2e8f0"
  action-cobalt: "#1d4ed8"
  action-cobalt-deep: "#1e40af"
  cobalt-tint: "#eff6ff"
  status-ok-ink: "#047857"
  status-ok-bg: "#ecfdf5"
  status-warn-ink: "#92400e"
  status-warn-bg: "#fffbeb"
  status-err-ink: "#b91c1c"
  status-err-bg: "#fef2f2"
typography:
  headline:
    fontFamily: "Segoe UI, system-ui, -apple-system, Roboto, sans-serif"
    fontSize: "1.0625rem"
    fontWeight: 700
    lineHeight: 1.3
  body:
    fontFamily: "Segoe UI, system-ui, -apple-system, Roboto, sans-serif"
    fontSize: "0.9375rem"
    fontWeight: 400
    lineHeight: 1.5
  label:
    fontFamily: "Segoe UI, system-ui, -apple-system, Roboto, sans-serif"
    fontSize: "0.6875rem"
    fontWeight: 700
    letterSpacing: "0.05em"
  mono-data:
    fontFamily: "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"
    fontSize: "0.8125rem"
    fontWeight: 400
    fontFeature: "tnum"
rounded:
  control: "4px"
  sheet: "6px"
spacing:
  xs: "6px"
  sm: "12px"
  md: "16px"
  lg: "20px"
  xl: "24px"
components:
  button-primary:
    backgroundColor: "{colors.action-cobalt}"
    textColor: "{colors.sheet-white}"
    rounded: "{rounded.control}"
    padding: "11px 18px"
  button-primary-hover:
    backgroundColor: "{colors.action-cobalt-deep}"
  button-secondary:
    backgroundColor: "{colors.sheet-white}"
    textColor: "{colors.edxso-navy}"
    rounded: "{rounded.control}"
    padding: "8px 14px"
  sheet-panel:
    backgroundColor: "{colors.sheet-white}"
    rounded: "{rounded.sheet}"
---

# Design System: EDXSO AI Content Studio

## Overview

**Creative North Star: "The Assessment Folio"**

EDXSO AI Content Studio translates institutional education reports and double-entry clearing statements into an operational web workspace. It rejects dark-mode neon AI dashboards and generic shadow-heavy card grids in favor of crisp white working sheets, deep EDXSO navy headers, hairline structural rules, and transparent escrow state.

Every interactive decision serves clarity during long-running asynchronous work: creators immediately see whether a credit is available, held in reserve during rendering, captured upon completion, or released after retries.

**Key Characteristics:**
- High-contrast light rag paper workspace (`#f8fafc`) anchored by a deep EDXSO navy top bar (`#0f213b`).
- Strict side-by-side column geometry separating brief submission from live queue monitoring and append-only ledger auditing.
- Self-hosted zero-CDN runtime with system UI sans and tabular monospace reserved exclusively for IDs, durations, and credit deltas.

## Colors

Restrained light editorial palette where deep navy carries authority, cobalt marks primary interactive actions, and semantic tints appear only alongside explicit text labels.

### Primary & Neutral
- **EDXSO Navy** (`#0f213b`): Top bar ground, primary ink, and heading authority.
- **Action Cobalt** (`#1d4ed8`) / **Deep Cobalt** (`#1e40af`): Primary submission CTA, active focus outlines, and running status state.
- **Workspace Paper** (`#f8fafc`) & **Sheet White** (`#ffffff`): Outer surface and elevated structural work panes separated by crisp 1px slate rules (`#cbd5e1`).
- **Semantic States** (`#047857`, `#92400e`, `#b91c1c`): Paired strictly with readable pill labels (`Succeeded`, `Queued`, `Failed · Refunded`).

**The Status-With-Text Rule.** Never communicate job or credit state through color alone; every semantic pill pairs color, border contrast, and explicit status copy.

## Typography

**Body & UI Sans:** System UI stack (`Segoe UI`, `system-ui`, `Roboto`, sans-serif) for fast zero-CDN rendering and clean form readability.
**Tabular Monospace:** Monospace with `tabular-nums` reserved strictly for job UUIDs, attempt ratios, render durations, and credit ledger deltas.

### Hierarchy
- **Headline** (700, 17px, line-height 1.3): Panel and navigation headings.
- **Body** (400, 15px, line-height 1.5, max-width 68ch): Forms, helper instructions, and table cells.
- **Label** (700, 11px, uppercase, 0.05em tracking): Table column headers and uppercase metadata tags.

## Layout

- Centered workspace container (`max-width: 1380px`, `24px` outer padding).
- Desktop two-column workbench (`420px` brief composer left, stacked Generation Queue and Append-Only Credit Ledger right with `20px` gaps).
- Responsive collapse at `<= 980px` to single-column flow with horizontal scroll wrappers (`.table-scroll`) around data tables so 390px viewports never clip.

## Elevation & Depth

Flat tonal and border separation only - zero drop shadows. Work panes sit on `#ffffff` against `#f8fafc` using full `1px solid #cbd5e1` rules (`#e2e8f0` for internal rows).

## Shapes

- **Sheets & Panels:** Crisp `6px` border radius with full 1px perimeter border (no one-sided accent bars).
- **Inputs, Buttons & Status Pills:** Compact `4px` / `3px` radius for dense operational scanability.

## Components

- **Credit Escrow Strip:** Three-stage horizontal lifecycle indicator (`Reserve → Render → Capture/Release`) highlighting the selected job's real-time state.
- **Primary Button (`button-primary`):** Solid `#1d4ed8` action with `#1e40af` hover, `2px` cobalt focus ring, and disabled opacity state (`0.65`) while reserving credits.
- **Generation Queue & Ledger Tables:** Keyboard-accessible rows (`tabindex="0"`) with row selection (`#eff6ff` tint) cross-highlighting linked credit ledger entries.

## Do's and Don'ts

### Do:
- **Do** keep API endpoints relative (`/api` via `config.js`) and free of embedded credentials.
- **Do** preserve `1px solid #cbd5e1` borders and explicit state labels on every async status change.

### Don't:
- **Don't** add external CDN scripts, decorative glow shadows, eyebrow labels above headings, or infinite pulsing dots.
- **Don't** expose internal admin reconciliation or fault-injection controls on the primary creator studio surface.
