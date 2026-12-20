# PRAETOR Intelligence

Automated digital surface auditing, risk scoring, PDF report generation, and continuous monitoring platform built with Python and Flask.

PRAETOR Intelligence scans public-facing domains, evaluates network/DNS/TLS and security posture signals, generates structured PDF audit reports, handles server-authoritative Stripe Checkout payments, and runs scheduled monitoring checks.

---

## Key Capabilities

- **SSRF-Hardened Target Scanner (`scan_target.py`, `scan_routes.py`):** Validates resolved DNS records and every HTTP redirect hop against public IP rules (`_is_public_ip`), blocking private, loopback, link-local, multicast, and cloud metadata ranges.
- **Server-Authoritative Stripe Checkout (`app.py`):** Computes plan amounts strictly on the server, creates Checkout Sessions, verifies `Stripe-Signature` webhooks idempotently, and triggers PDF generation and email delivery upon payment confirmation.
- **Automated PDF Reporting (`report_generator.py`, `generate_pdf.py`):** Generates structured audit reports with ReportLab and fails closed if target scan data is incomplete.
- **PostgreSQL & Local Fallback Persistence (`app.py`, `startup.py`):** Persists leads, scan metadata, and PDF report bytes (`BYTEA`) in PostgreSQL (`DATABASE_URL`), with a local JSON fallback for development.
- **Fail-Closed Authentication (`docs/SECURITY_AUTHENTICATION.md`):** Protects `GET /leads` (`Authorization: Bearer <ADMIN_TOKEN>`) and `POST /cron/monitor` (`X-Cron-Secret`) using constant-time `hmac.compare_digest` checks and HTTP 503 fail-closed behavior when secrets are unconfigured.
- **Scheduled Surface Monitoring (`monitor.py`):** Re-evaluates monitored targets via `POST /cron/monitor` and sends alerts via SMTP (`email_sender.py`).

---

## Tech Stack

- **Backend:** Python 3.11, Flask, Flask-CORS, Gunicorn, Werkzeug
- **Database:** PostgreSQL (`psycopg2-binary`), Supabase migrations (`supabase/migrations/`)
- **Payments & Reporting:** Stripe (`stripe`), ReportLab (`reportlab`)
- **Networking & Diagnostics:** `requests`, `urllib3`, `dnspython`, `python-whois`
- **Testing & CI:** `pytest`, GitHub Actions (`.github/workflows/`)

---

## Project Structure

```text
.
├── app.py                   # Core Flask app, Stripe Checkout/webhooks, DB & PDF orchestration
├── seo_server.py            # Public landing, /scan, /runtime-check, /en, robots.txt, sitemap.xml
├── startup.py               # WSGI entrypoint and storage helper exports
├── scan_target.py           # Domain/IP/TLS/HTTP scanner with SSRF protection
├── scan_routes.py           # Scan blueprint/route handlers
├── monitor.py               # Scheduled monitoring runner
├── report_generator.py      # ReportLab PDF generation
├── email_sender.py          # SMTP email delivery (fails closed without credentials)
├── docs/
│   └── SECURITY_AUTHENTICATION.md
├── supabase/migrations/     # SQL schema & role guard migrations
├── tests/
│   ├── test_auth_security.py
│   ├── test_checkout_session.py
│   ├── test_security_and_persistence.py
│   └── test_seo_and_analytics.py
├── Dockerfile
├── render.yaml
├── railway.json
└── requirements.txt
```

---

## Authoritative Pricing

| Plan | Price | Billing |
|---|---:|---|
| Express | MXN $2,999 | One-time |
| Pro | MXN $6,999 | One-time |
| Corporate | MXN $10,999 | One-time |
| Vigilancia / Monitoring | MXN $3,999 | Monthly subscription |

Checkout amounts are defined server-side in `app.py`; client-submitted prices are not authoritative.

---

## Local Setup & Verification

### 1. Install dependencies

```bash
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows: .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt pytest
```

### 2. Configure environment variables

Set the required variables in `.env` (never commit `.env` or credentials):

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL connection string (optional locally; falls back to JSON) |
| `STRIPE_SECRET_KEY` | Stripe API secret key for Checkout sessions |
| `STRIPE_WEBHOOK_SECRET` | Stripe webhook signing secret (`POST /webhook/stripe`) |
| `ADMIN_TOKEN` | Bearer token required for `GET /leads` |
| `CRON_SECRET` | Shared secret required in `X-Cron-Secret` for `POST /cron/monitor` |
| `GMAIL_USER` / `GMAIL_APP_PASSWORD` | SMTP credentials for report delivery (`email_sender.py`) |
| `BASE_URL` | Public base URL for redirects and report links (default `http://localhost:5000`) |
| `CORS_ORIGINS` | Comma-separated allowlist of browser origins |

### 3. Run tests and syntax checks

```bash
python -m pytest -q
python -m compileall -q app.py seo_server.py scan_target.py monitor.py
```

### 4. Run locally

```bash
python startup.py
```

---

## Security and Authentication

See [docs/SECURITY_AUTHENTICATION.md](docs/SECURITY_AUTHENTICATION.md) for the authentication components, request flows, credential handling, and current security boundaries.

---

## Active Development Roadmap

- [ ] Add per-IP rate limiting and request quotas on public `POST /scan` and `GET /runtime-check` routes
- [ ] Move long-running scans and PDF generation to an asynchronous background worker queue
- [ ] Expand integration tests for PostgreSQL persistence and monitoring diff alerts
- [ ] Harden multi-tenant organization bootstrap and role-guard enforcement in Supabase migrations

## Scheduled Monitoring Setup

The repository includes `.github/workflows/praetor-monitor.yml`, which invokes the protected `POST /cron/monitor` endpoint daily at 09:00 UTC and supports manual runs through GitHub Actions.

Configure these **GitHub Actions repository secrets** before enabling scheduled monitoring:

- `PRAETOR_BASE_URL`: production backend base URL (for example, the Render service URL).
- `PRAETOR_CRON_SECRET`: the exact value configured as `CRON_SECRET` in the backend service.

Do not commit either value to the repository or print them in workflow logs. The workflow fails closed when either secret is missing. After configuring them, run the workflow manually once and inspect the JSON response and Render application logs before relying on the daily schedule.

The current backend monitor selects paid Pro, Corporate, and Monitoring leads. Subscription lifecycle handling (renewals, failed invoices, and cancellations) must be completed before treating this selection as a definitive active-entitlement check.
