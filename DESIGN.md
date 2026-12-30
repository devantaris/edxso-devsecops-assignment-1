# Design notes: Studio UI

One simple web app served statically by Nginx (`frontend/index.html`, `styles.css`, `app.js`, `config.js`) with no build step and no external CDN scripts or fonts. The visual styling was shaped with the **impeccable** UI skill to keep the workspace clean, high-contrast, and close to EDXSO's white-and-navy look instead of dark neon SaaS templates.

## Layout and look

- **Colors:** Light gray workspace (`#f8fafc`), white panels (`#ffffff`) separated by crisp `1px solid #cbd5e1` borders, deep navy header bar (`#0f213b`), and cobalt primary button (`#1d4ed8`). Zero drop shadows or decorative glow effects.
- **Type:** System UI font (`Segoe UI`, `system-ui`, `Roboto`, sans-serif) for forms and text; tabular monospace (`tabular-nums`) for job UUIDs, attempt counts, render times, and credit deltas so numbers line up cleanly.
- **Two-column workbench:** Brief composer on the left (`420px`), stacked **Generation Queue** and **Credit Ledger** tables on the right (`20px` gap), collapsing into one scrollable column on narrow screens (`<= 980px`).
- **Three-step status strip:** Shows `1. Reserve -> 2. Render (30-90s) -> 3. Capture / Release` right above the tables.

## UI rules I kept

- **Status is never color-only:** Every badge pairs color with clear text (`Queued`, `Running`, `Succeeded`, `Failed (Refunded)`).
- **Relative config only:** `frontend/config.js` only exposes `apiBaseUrl: "/api"` with `Cache-Control: no-store`. No `localhost` URLs and no secrets in shipped JS.
- **Honest demo boundary:** Login includes a small fictional demo account helper (`alice@fictional.edxso.demo`, `bob@fictional.edxso.demo`) for testing, while `simulate_fail_times` and admin diagnostics stay off the creator UI.
