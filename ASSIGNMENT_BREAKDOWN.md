# EDXSO Assignment 1 - Plain-English Breakdown

> Source: `EDXSO _ DevOps Engineer Intern _ Assignment 1.pdf` (5 pages)
> Note: Although the filename says *DevOps Engineer Intern*, the PDF itself is titled **EDXSO - DevSecOps & Product Security Intern · Assignment 1 (Level 1 - Difficult): Production Readiness, Security & IP Protection**.

Here is the entire assignment broken down **section by section in plain English**, translating technical terms into real-life equivalents.

---

# Page 1: What Is the Problem?

### About EDXSO & Objective
- **What EDXSO does:** They build education tools and an AI website where a user uploads a product and clicks a button to generate a video advertisement.
- **Your job in this assignment:** Prove you can do two things at once:
  1. **Keep the app running smoothly** when lots of people use it (DevOps).
  2. **Keep hackers, bots, and nosey users out** so they can't steal user data, waste credits, or copy the company's secret sauce (Security & IP Protection).
- **Important note on wording:** "IP protection" here means *Intellectual Property* - protecting the company's private prompts, workflows, business rules, and code so competitors or AI scrapers can't copy them.

### The Challenge (the core problem)
Imagine a pizza shop where making a pizza takes 5 minutes.
- Right now, when a customer orders, the cashier **stands there frozen for 5 minutes** waiting for the pizza before taking the next order. If the phone line hangs up after 30 seconds, the order fails - **and the shop still keeps the customer's money.**
- Worse, there is **no CCTV camera or alarm** in the shop, so nobody notices orders are failing until customers complain.
- And some recipes (business logic/prompts) might be sitting on the counter where anyone can read them.

In app terms:
- Generating a video takes **1–5 minutes** and costs paid **credits** (like arcade tokens).
- Right now, the app waits synchronously (freezes and holds the connection open until done) → it **times out** → users lose their credits.
- The team has **poor monitoring** → they don't know when things break.

### The Fictional Incident (a story you will analyze later)
Read this timeline like a detective story:
- **10:05 AM (Friday):** Someone manually uploads a new version of the website's *frontend* (the visual part users click on).
- **10:20 AM:** New users can still sign up fine, **but clicking "Generate Video" fails for everyone.** Worst part: **it still steals their credits.**
- **12:40 PM (2+ hours later!):** Nobody on the team noticed! The team only finds out because a **customer texts them on WhatsApp** to complain.
- **1:30 PM:** A developer checks and realizes the live website is accidentally trying to talk to `http://localhost:8000/api`.
  - *Plain English:* `localhost` means "my own laptop." So the developer shipped code that tells *every customer's browser* to ask *their own computer* to make the video - which obviously fails because the server isn't on the customer's laptop!
- **2:10 PM (4 hours total outage!):** They manually put the old version back up. **312 videos failed**, and **none of those people got their credits refunded yet.**

> **One more note on Page 1:** You can use AI tools, *but* you have to honestly write down which tool you used, what you used it for, and what you checked yourself.

---

# Page 2: Part A - Production DevOps (Making It Reliable)

## Task 1: Background job queue
*Plain English:* Fix the "frozen cashier" problem using a **ticket system**.
1. **"Build a minimal web app so `POST /api/generate` creates a job and returns a job ID immediately."**
   - You build a small fake AI Video Studio website (it doesn't have to actually make real AI videos).
   - When a user clicks "Generate", the server immediately hands back a ticket number (like `"Job #123 - we're working on it!"`) in a fraction of a second instead of making the user wait 5 minutes.
2. **"Use a separate worker container and a queue (Redis + Celery/RQ/BullMQ). Simulate generation with a 30–90 second sleep."**
   - Think of **Redis / queue** as a *ticket rail* in a restaurant kitchen.
   - Think of the **worker** as the *cook* in the back running in its own separate box (container). It grabs tickets off the rail one by one.
   - Since you're not calling a real paid AI video API, the cook just waits (`sleep`) for 30–90 seconds to pretend it's rendering a video, then marks the ticket "done."
3. **"Add `GET /api/jobs/{id}` for job status, safe retries and failure handling."**
   - The user can keep checking their ticket number (`GET /api/jobs/123`) to ask: *"Is it waiting, running, done, or failed?"*
   - If the cook trips and drops the dish (a temporary error), the system safely tries again instead of crashing forever. If it fails too many times, it clearly marks it as "failed."
4. **"Safe credit handling: reserve or record consistently, deduct only on success, no double-charging on retries. Explain how failed/abandoned jobs are reconciled."**
   - Think of a **hotel deposit hold** on your credit card:
     - When you click Generate → *put 1 credit on hold (reserve)*, don't permanently delete it yet.
     - If the video **succeeds** → *finalize (deduct)* that 1 credit.
     - If it **retries** → make sure it doesn't charge you a *second* credit (use an idempotency key / ledger so each job ID can only ever charge once).
     - If it **fails or gets stuck/abandoned** (e.g., the worker crashes halfway through) → explain and build a cleanup rule (*reconciliation*) that finds stuck holds and releases/refunds the credit back to the user.

## Task 2: Infrastructure as code & deployment
*Plain English:* Make it so anyone can start your whole system with **one command**, with no guesswork.
1. **"Define app, worker, queue, database, networking, and secret references using Terraform, Pulumi, or Docker Compose + scripts."**
   - **Docker Compose** is the simplest free choice here. It's like a blueprint file listing every piece (frontend, API, worker, Redis queue, Postgres database) and how they plug into each other.
2. **"Make the stack reproducible. Document setup, deployment, rollback, and environment configuration."**
   - If a grader downloads your repo on a fresh computer, they should be able to follow your instructions to start it up, update it, and *undo an update (rollback)* if a new version breaks (like the Friday incident!).
3. **"Do not commit secrets. Provide `.env.example` with placeholders only."**
   - Never put real passwords or API keys into GitHub. Put fake placeholders like `DATABASE_PASSWORD=change_me_here` in a template file called `.env.example`.

## Task 3: Monitoring, alerting & operational visibility
*Plain English:* Install **CCTV cameras, dashboards, and loud alarms** so you never rely on WhatsApp complaints again.
1. **"Collect request rate, error rate, response time, queue length, job failure rate, and worker health."**
   - Track 6 basic vital signs (like a car dashboard):
     - *Request rate:* How many people are knocking on our door per second?
     - *Error rate:* What % of requests are failing?
     - *Response time:* How slow is the API?
     - *Queue length:* How many tickets are piling up waiting for the cook?
     - *Job failure rate:* How many video jobs are failing?
     - *Worker health:* Is the cook alive or did they pass out?
   - **Prometheus** collects these numbers; **Grafana** draws pretty live charts of them. (All free locally via Docker!)
2. **"Build 1 dashboard + at least 3 actionable alerts. At least 1 must detect the fictional incident within 5 minutes."**
   - An *alert* is an automatic alarm rule (e.g., *"If zero jobs succeed / error rate jumps above 20% / API stops receiving generate requests while users are signing up for 5 minutes → fire an alarm!"*).
   - Notice the trick in the fictional incident: if the frontend calls `localhost:8000`, the *real backend server* might see **zero** errors on `/api/generate` because the requests never even reach it! So you have to think smart: e.g., monitor a **frontend health/synthetic check**, or compare sign-ups vs. `/api/generate` traffic, or track frontend JS network errors reported back to monitoring! That shows real engineering thinking.
3. **"Structured JSON logs with a `request_id` or `job_id`."**
   - Instead of messy text messages like `"something broke"`, print neat, searchable records like:
     `{"time": "...", "level": "error", "request_id": "abc-123", "job_id": "job-45", "msg": "worker timed out"}`.
   - That way, if one user says "my video broke," you search their ID and instantly see their entire journey from click → API → queue → worker → failure.

## Task 4: Load test
*Plain English:* Stress-test your app by sending **50 fake users at the same time** to see what breaks.
1. **"Use k6, Locust, or JMeter to simulate 50 users creating jobs concurrently."**
   - Write a small script that pretends to be 50 people smashing "Generate Video" simultaneously.
2. **"Report throughput, response time, failures, and queue behavior. Identify what broke first, what you changed, and before/after results."**
   - Run it **once** → measure the real numbers (requests/sec, how fast, how many failed, how big the queue grew).
   - Notice what struggled first (e.g., database connection limit ran out, API slowed down, or 1 worker couldn't keep up with 50 jobs so queue backed up).
   - Fix/tune **something** (e.g., add more workers, tune DB pool, add rate limit, tweak queue settings).
   - Run the exact same test **again** → show the improved numbers side by side (*before vs. after*).
3. **"Do not claim results you didn't measure. Include script + exact test environment."**
   - Be 100% honest: write down your laptop specs (CPU, RAM, OS) and attach the actual test script and real outputs.

### Visual output required for Part A
- **System architecture diagram:** A clean picture showing how all parts connect (User → Edge/Security → Frontend → API → Queue → Worker → Database, plus Monitoring).
- **Live dashboard screenshot** + **screenshot (or video) of at least 1 alert actually firing.**

---

# Page 3: Part B - Application Security & IP Protection (Defending It)

## Task 5: Incident postmortem (2–4 pages)
*Plain English:* Write a professional "what went wrong and how do we stop it happening again?" report for the Friday `localhost:8000` incident.
1. **"Blameless postmortem":** Don't say *"Dave the intern messed up."* Focus on *"Our system allowed a bad URL to reach production with no automated check."*
   - Must include: **Summary**, **Impact** (4h 05m downtime, 312 failed jobs, lost trust/money), **Root cause** (why it happened), **Detection gap** (why it took 2.5 hrs via WhatsApp instead of 5 mins via alert), **Timeline**, and **at least 5 corrective actions** (each with an *owner* like "Frontend Lead" and *priority* like P0/P1/P2).
2. **"Practical plan to identify affected users and reconcile/refund failed-generation credits."**
   - Explain step-by-step how you'd pull the list of 312 failed jobs from the database/logs (between 10:05–14:10 IST), verify they didn't get their video and weren't already refunded, credit them back safely (once only!), check the totals match, and notify them politely.
3. **"Explain which deployment controls, tests, and alerts would have prevented or shortened it."**
   - Examples: automated CI/CD build (no manual Friday deploys!), rejecting `localhost` URLs in production builds, automated smoke tests right after deploy, instant rollback, and a 5-minute alert.

## Task 6: Application security & IP protection
*Plain English:* Put on your "friendly hacker" hat and test **your own** demo app to find leaks, weak locks, and ways bots could steal data. *(Never touch EDXSO's real sites or any third-party website!)*
1. **"Map the application attack surface."**
   - Make an inventory of every door into your app: website pages, API endpoints (`/api/generate`, `/api/jobs/{id}`, `/api/admin`, etc.), user types (guest, normal user, admin), database tables, file storage, and any external services.
2. **"Inspect frontend bundles and network traffic."**
   - Open Browser DevTools (or inspect the built JS files) like an attacker would. Check if you accidentally leaked: secret API keys, private server URLs, internal config, or proprietary AI prompts.
   - *Key distinction:* Explain the difference between **public config** (safe for users to see, like a public API URL `https://api.myapp.com`) and **true secrets** (must NEVER be in frontend code, like a database password, Stripe secret key, or private AI system prompt).
3. **"Test authentication and authorization."**
   - **Authentication** = *Who are you?* (logging in).
   - **Authorization** = *What are you allowed to touch?*
   - Test with two fake users (Alice and Bob): Can Alice change the job ID in the URL to peek at **Bob's video job** or credits? Can a normal user call an **admin-only endpoint**? If yes, that's a classic bug (IDOR / broken access control) - fix it and prove the fix worked!
4. **"Audit database permissions and Row Level Security (RLS), storage access, and object-level auth."**
   - Does your app connect to the database with a super-admin password, or a limited account (*least privilege* = only what it needs)?
   - If you use Postgres (or Supabase), use **RLS** (a database-level lock ensuring Alice's login can literally only read Alice's rows, even if the API code has a bug).
   - Make sure uploaded/generated files aren't sitting in a wide-open public folder where anyone who guesses a link can download another customer's video.
5. **"Configure Cloudflare or an equivalent edge layer (WAF, rate limits, bot challenges). Explain what they can and cannot stop."**
   - An **edge layer** is like a security guard standing *outside* the building before traffic reaches your app.
   - **WAF (Web Application Firewall):** Blocks known sketchy attack patterns (like SQL injection).
   - **Rate limiting:** Stops one person from hammering a button 1,000 times a minute.
   - **Bot challenge:** Checks if the visitor is a real human browser or a simple script (e.g., Turnstile / JS check).
   - *Free option:* You can put Cloudflare free tier in front of a free deployed demo, **or** configure an equivalent local edge proxy (like Nginx/Caddy with rate limiting + WAF rules/headers/bot rules) - and be honest about the difference and what these controls **cannot** stop (for example, a slow, logged-in attacker using a real browser, or a bug in your own API permissions).
6. **"Run a controlled scraping test against your own demo content."**
   - Write a harmless script that rapidly requests your demo app's pages/API (like a bot trying to scrape everything).
   - Show that your app **detects and slows/blocks it** (e.g., HTTP `429 Too Many Requests`, alert firing, logs showing the bot).
7. **"Produce a findings register."**
   - A clean spreadsheet/table listing every security issue you found in your own app: *how serious it is (High/Med/Low), what part of the app, proof/evidence, why the business cares, how to fix it, who owns it, and what happened when you tested again after fixing it.*

## Task 7: DevSecOps & security automation
*Plain English:* Make the robot (GitHub Actions / CI pipeline) automatically check your code for mistakes **every time you push code**, so bad stuff can't sneak in.
1. **Dependency vulnerability scanning:** Automatically check your third-party libraries (npm/pip packages) for known security holes (e.g., `pip-audit`, `npm audit`, Trivy).
2. **Secret scanning:** Automatically scan your repo to catch accidentally committed passwords/keys (e.g., `gitleaks`).
3. **Container image scanning:** Automatically scan your Docker image for outdated/vulnerable software inside it (e.g., `Trivy`).
4. **CI/CD security gates:** Wire these scans into GitHub Actions, and clearly write down:
   - What **BLOCKS** a release (red stop sign - e.g., leaked secret, critical CVE, `localhost` URL in prod config).
   - What only prints a **WARNING** (yellow caution - e.g., low-severity dependency update).
5. **At least 2 security alerts:** Configure alerts for sketchy activity, such as:
   - Lots of failed logins / `401`/`403` unauthorized attempts.
   - Sudden weird spike in API calls (possible scraper/bot).
   - Unexpected admin action or a new critical vulnerability.
6. **Short incident response runbook:** A step-by-step emergency checklist someone can follow at 3 AM when hacked:
   - **Triage** (how bad is it?) → **Contain** (stop the bleeding) → **Preserve evidence** (save logs, don't wipe them!) → **Remediate** (fix the hole) → **Recover** (bring service back safely) → **Communicate** (tell the team/users).

### Visual output required for Part B
- **Security architecture / trust-boundary diagram:** Same system diagram, but with dashed lines showing *"unsafe outside world"* vs. *"checked edge"* vs. *"trusted private backend"* vs. *"locked-down database."*
- **Visual security assessment:** An attack-surface map, risk heatmap, or findings chart connecting **Asset → Threat → Control → Evidence** (e.g., *API → Scraping → Rate Limit → 429 test screenshot*).
- **Before/after evidence for at least 2 fixes:** Screenshot/log showing the vulnerability *worked before* you fixed it, and *was blocked after* you fixed it.

---

# Page 4: What to Submit & How You're Graded

### The 7 deliverables checklist
1. **GitHub repo** (all code, worker, queue, Docker/IaC, GitHub Actions, security & load-test scripts)
2. **Architecture visuals** (system diagram + security/trust-boundary diagram)
3. **Monitoring evidence** (dashboard screenshot + alert firing screenshot/video)
4. **Security evidence** (visual risk assessment, findings register, before/after proof for ≥2 fixes)
5. **Test reports** (load test before/after report + security test method & results)
6. **Incident postmortem** (2–4 pages, blameless)
7. **Runbooks** (setup/deploy/rollback guide, incident response checklist, honest list of known limitations)

### Grading weights (where to focus most energy)
- **20%** DevOps & infrastructure *(working queue, Docker setup, safe credits)*
- **20%** Application & API security *(finding/fixing auth bugs, secrets, API risks)*
- **15%** Database security *(least privilege, RLS, proving Alice can't see Bob's data)*
- **15%** Bot & scraping protection *(edge rules, real scraping test, honest limits)*
- **10%** Monitoring & incident response *(alerts, traceable JSON logs, runbook)*
- **10%** CI/CD security automation *(working GitHub Actions scans + gates)*
- **10%** Visual communication & documentation *(clear diagrams, neat tables, honest reporting)*

> **Key reassurance:** They explicitly say they do **not** expect a giant enterprise app in 72 hours. A small, clean, genuinely tested app where you honestly explain limitations beats a flashy fake one.

---

# Page 5: Rules, Plan & The Final Question

- **Suggested 72-hour pace:**
  - *Hours 0–8:* Plan architecture & attack surface.
  - *Hours 8–24:* Build app + queue + worker + Docker + basic monitoring.
  - *Hours 24–48:* Add security controls, DB locks, edge rules, CI scans, findings register.
  - *Hours 48–64:* Run load test + scraping test + before/after fixes + screenshots.
  - *Hours 64–72:* Write postmortem, polish diagrams/runbooks, submit.
- **Safety rules:**
  - Free tiers only (don't spend money or attach cards).
  - Only test **your own** demo app.
  - No real secrets or real personal data (mark fake data as fictional).
  - No destructive/DoS attacks on real services.
  - Disclose AI tool usage honestly (tool, task, and what you verified yourself).
- **The big question you must answer in your docs:**
  > *"If an AI browser agent or an unauthorized user interacts with a web application, how would you determine what they can see, what they can access, what they can extract, and what controls would reduce that risk?"*
  - *Plain English:* Think of a smart AI bot browsing your site like a human. How do you figure out what's visible in the browser/HTML/network calls, what API data it can pull, how fast it can scrape your whole site, and how do you lock that down?
