# Payments Gateway API

![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.141-009688?logo=fastapi&logoColor=white)
![MySQL](https://img.shields.io/badge/MySQL-8.0%2B-4479A1?logo=mysql&logoColor=white)
![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy-2.0-D71F00)
![Alembic](https://img.shields.io/badge/Alembic-1.18-6BA81E)
![Pytest](https://img.shields.io/badge/Pytest-29%20passed-0A9EDC?logo=pytest&logoColor=white)

A production-oriented REST API for payment processing built with **FastAPI**, **MySQL 8.0+**, **SQLAlchemy 2.0**, and **Alembic**. It implements JWT authentication with Argon2 password hashing, idempotent payment creation, configurable rule-based fraud detection, partial and full refunds with concurrency protection, and verified Stripe webhooks (with a zero-config mock provider for local development).

---

## Features

- **Authentication & Authorization**
  - User registration (`POST /users/`) and authenticated profile retrieval (`GET /users/me`)
  - OAuth2 password-flow login (`POST /auth/login`) issuing signed JWT bearer tokens (`PyJWT`)
  - Secure Argon2 password hashing and verification (`pwdlib` + `argon2-cffi`)
  - Strict per-user ownership isolation on payment and refund endpoints
- **MySQL 8.0+ Persistence & Precision**
  - SQLAlchemy 2.0 ORM with `PyMySQL` (+ `cryptography` for `caching_sha2_password` auth)
  - Connection pooling (`pool_pre_ping`, `pool_recycle`, configurable `pool_size` / `max_overflow` / `pool_timeout`)
  - UTF-8 MB4 encoding and UTC session timezone (`SET time_zone = '+00:00'`)
  - Exact monetary math using Python `Decimal` and MySQL `DECIMAL(18, 2)` columns (never floats)
- **Idempotent Payment Creation**
  - Requires `Idempotency-Key` header on `POST /payments/`
  - Same key + same user + same parameters returns the original payment
  - Same key + different parameters or different user returns `409 Conflict`
  - Unique database constraint + `IntegrityError` recovery prevents duplicates under concurrent requests
- **Configurable Rule-Based Fraud Detection**
  - High-value transaction rule (`high_amount`)
  - Rapid repeated-payment rule within a sliding UTC window (`rapid_repeated_payments`)
  - Stores `is_suspicious`, `fraud_score`, and `fraud_reasons` on each payment
  - Suspicious payment review endpoint (`GET /payments/fraud/suspicious`)
- **Transactional Refund Management**
  - Supports partial refunds, multiple partial refunds, and full refunds after partial refunds
  - InnoDB row-level locking (`SELECT ... FOR UPDATE`) serializes concurrent refunds and prevents over-refunding
  - Rejects refunds on non-refundable states (`pending`, `failed`, `refunded`)
  - Full audit trail in `refunds` table exposed via `GET /payments/{payment_id}/refunds`
- **Stripe Webhooks & Provider Abstraction**
  - Supports both `mock` (default, no API keys needed) and `stripe` providers
  - Handles `payment_intent.succeeded` and `payment_intent.payment_failed`
  - HMAC webhook signature verification when `PAYMENT_PROVIDER=stripe`
  - Row locking + unique `webhook_event_id` constraint guarantees duplicate webhooks are processed only once
- **Migrations & Automated Testing**
  - Reversible Alembic migration chain verified on MySQL 8.0+ (`upgrade head` and `downgrade base`)
  - 29 automated Pytest tests running against an isolated `payments_db_test` MySQL database

---

## Architecture

The application follows a clean layered architecture separating HTTP transport, domain logic, security, and database persistence:

```text
Client (Swagger UI / Postman / curl / Frontend)
  |
  v
FastAPI Application (app/main.py)
  |  Lifespan startup check -> MySQL connectivity (SELECT 1)
  |
  +---- Routers (HTTP layer, validation, status codes, row-locked transactions)
  |       |-- app/routers/users.py      (/users/, /users/me)
  |       |-- app/routers/auth.py       (/auth/login)
  |       |-- app/routers/payments.py   (/payments/, /refund, /refunds, /fraud/suspicious)
  |       +-- app/routers/webhooks.py   (/webhooks/stripe)
  |
  +---- Schemas (Pydantic v2 request/response contracts, Decimal validation)
  |       |-- app/schemas/user.py
  |       |-- app/schemas/payment.py
  |       +-- app/schemas/refund.py
  |
  +---- Services (Business rules & external integrations)
  |       |-- app/services/fraud_service.py     (configurable rules & risk scoring)
  |       +-- app/services/payment_service.py   (state machine, Mock/Stripe adapter)
  |
  +---- Core (Cross-cutting configuration & security)
  |       |-- app/core/config.py        (Pydantic Settings, URL-encoded MySQL URL)
  |       +-- app/core/security.py      (Argon2 hashing, JWT encode/decode, get_current_user)
  |
  +---- Database Layer (ORM models & pooled session lifecycle)
  |       |-- app/database/database.py  (Engine, SessionLocal, get_db with rollback)
  |       +-- app/models/               (User, Payment, Refund)
  |
  v
MySQL 8.0+ (InnoDB, utf8mb4, session time_zone='+00:00')
  |-- users      (PK id, UNIQUE email)
  |-- payments   (PK id, FK user_id, DECIMAL(18,2), UNIQUE idempotency_key / intent / event)
  +-- refunds    (PK id, FK payment_id, DECIMAL(18,2), UNIQUE provider_refund_id)
```

### Key Architectural Design Decisions

1. **Money Safety:** All monetary inputs, calculations, and columns use Python `Decimal` and MySQL `DECIMAL(18, 2)`. Conversion to Stripe integer minor units (e.g., paise/cents) happens only at the provider boundary via exact decimal arithmetic.
2. **Concurrency & Consistency:**
   - *Idempotency:* Unique index on `payments.idempotency_key` combined with `IntegrityError` rollback and re-query guarantees concurrent duplicate submissions return the single committed payment.
   - *Refunds & Webhooks:* InnoDB row-level locks (`SELECT ... FOR UPDATE`) serialize simultaneous refund or webhook requests targeting the same payment row, preventing race-condition over-refunds and double webhook processing (webhook DB work runs via `run_in_threadpool` so row locks never block the asyncio event loop).
3. **Timezone Determinism:** Every PyMySQL connection executes `SET time_zone = '+00:00'` on connect so MySQL `CURRENT_TIMESTAMP` aligns cleanly with UTC timestamps used by the rapid-payment fraud detection window on Windows machines in any local timezone.
4. **Database Session Hygiene:** `get_db()` rolls back on unhandled exceptions and always closes the session, returning healthy connections to the pool (`pool_pre_ping=True`, `pool_recycle=1800`).
5. **Payment State Machine:** Status transitions are enforced centrally in `app/services/payment_service.py`:
   - `pending` → `succeeded` | `failed`
   - `succeeded` → `partially_refunded` | `refunded`
   - `partially_refunded` → `partially_refunded` | `refunded`
   - `failed`, `refunded` → terminal (no further transitions)

---

## Tech Stack

| Layer | Technology |
|-------|------------|
| Runtime & Framework | Python 3.13, FastAPI 0.141, Uvicorn 0.52 |
| Database & Driver | MySQL 8.0+, PyMySQL 1.2, `cryptography` |
| ORM & Migrations | SQLAlchemy 2.0, Alembic 1.18 |
| Validation & Config | Pydantic v2, `pydantic-settings`, `python-dotenv` |
| Security | `PyJWT` (JWT), `pwdlib` + `argon2-cffi` (Argon2) |
| Payments | Mock provider / Stripe SDK 12.3 |
| Testing | Pytest 9.1, HTTPX (`TestClient`) |

---

## Database Schema

- **`users`**: `id` (PK), `email` (UNIQUE, indexed), `full_name`, `hashed_password`, `is_active`, `created_at` (`DATETIME`, default `CURRENT_TIMESTAMP`)
- **`payments`**: `id` (PK), `user_id` (FK → `users.id`, indexed), `amount` (`DECIMAL(18, 2)`), `currency` (`VARCHAR(3)`), `status` (indexed), `stripe_payment_intent_id` (UNIQUE, nullable), `idempotency_key` (UNIQUE, non-null), `webhook_event_id` (UNIQUE, nullable), `is_suspicious`, `fraud_score`, `fraud_reasons`, `refunded_amount` (`DECIMAL(18, 2)`), `created_at`, `updated_at`
- **`refunds`**: `id` (PK), `payment_id` (FK → `payments.id`, indexed), `amount` (`DECIMAL(18, 2)`), `provider_refund_id` (UNIQUE, indexed), `status`, `created_at`

---

## API Endpoints

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| `GET` | `/` | None | Application metadata and running status |
| `GET` | `/health` | None | Health check endpoint |
| `POST` | `/users/` | None | Register a new user account |
| `GET` | `/users/me` | Bearer JWT | Get authenticated user's profile |
| `POST` | `/auth/login` | Form (`username`, `password`) | Authenticate and issue JWT access token |
| `POST` | `/payments/` | Bearer JWT + `Idempotency-Key` | Create a payment (runs idempotency & fraud checks) |
| `GET` | `/payments/` | Bearer JWT | List user payments (`status_filter`, `skip`, `limit`) |
| `GET` | `/payments/{payment_id}` | Bearer JWT | Retrieve a single payment owned by the user |
| `GET` | `/payments/fraud/suspicious` | Bearer JWT | List suspicious payments flagged by fraud rules |
| `POST` | `/payments/{payment_id}/refund` | Bearer JWT | Create a partial or full refund |
| `GET` | `/payments/{payment_id}/refunds` | Bearer JWT | List refund history for a payment |
| `POST` | `/webhooks/stripe` | Stripe signature (in `stripe` mode) | Process `payment_intent.*` webhook events |

Interactive documentation is available at `http://127.0.0.1:8000/docs` (Swagger UI) and `http://127.0.0.1:8000/redoc`.

---

## Environment Variables

Copy `.env.example` to `.env` and fill in your local credentials:

```env
DATABASE_HOST=localhost
DATABASE_PORT=3306
DATABASE_NAME=payments_db
DATABASE_USER=root
DATABASE_PASSWORD=your_mysql_password

SECRET_KEY=your_secret_key
JWT_ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=30

PAYMENT_PROVIDER=mock

STRIPE_SECRET_KEY=
STRIPE_WEBHOOK_SECRET=
```

Optional overrides supported by `app/core/config.py`:

| Variable | Default | Purpose |
|----------|---------|---------|
| `TEST_DATABASE_NAME` | `<DATABASE_NAME>_test` | Dedicated MySQL database used by Pytest |
| `DATABASE_POOL_SIZE` | `10` | SQLAlchemy connection pool size |
| `DATABASE_MAX_OVERFLOW` | `20` | Extra connections allowed above pool size |
| `DATABASE_POOL_TIMEOUT` | `30` | Seconds to wait for a pooled connection |
| `DATABASE_POOL_RECYCLE` | `1800` | Seconds before recycling idle MySQL connections |
| `FRAUD_HIGH_AMOUNT_THRESHOLD` | `100000.00` | Amount threshold triggering `high_amount` (`+50`) |
| `FRAUD_RAPID_PAYMENT_WINDOW_MINUTES` | `5` | Sliding UTC window for rapid payments |
| `FRAUD_RAPID_PAYMENT_COUNT` | `3` | Prior payment count triggering `rapid_repeated_payments` (`+30`) |
| `FRAUD_SCORE_THRESHOLD` | `50` | Minimum score marking `is_suspicious=True` |

> **Security:** `.env` and `*.pem` / `*.key` are excluded via `.gitignore`. Never commit real credentials or API keys.

---

## Windows Local Setup

### 1. Install and Start MySQL Server 8.0+

Install **MySQL Server 8.0** via MySQL Installer for Windows (if not already installed). Confirm the service is running:

```powershell
Get-Service -Name "MySQL80"
Start-Service -Name "MySQL80"   # Run PowerShell as Administrator if stopped
```

### 2. Create the MySQL Database

Open MySQL Command Line Client (or `mysql -u root -p`) and run:

```sql
CREATE DATABASE payments_db CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
```

### 3. Clone, Create Virtual Environment & Install Dependencies

```powershell
git clone <repository-url>
cd payments-api-main
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

*(In Command Prompt `cmd.exe`, activate with `.venv\Scripts\activate.bat`.)*

### 4. Configure `.env`

```powershell
Copy-Item .env.example .env
```

Set `DATABASE_USER`, `DATABASE_PASSWORD`, and generate a strong `SECRET_KEY`:

```powershell
python -c "import secrets; print(secrets.token_hex(32))"
```

### 5. Run Alembic Migrations

```powershell
python -m alembic upgrade head
```

### 6. Start the FastAPI Server

```powershell
uvicorn app.main:app --reload
```

- **API Base URL:** http://127.0.0.1:8000
- **Health Check:** http://127.0.0.1:8000/health
- **Swagger UI:** http://127.0.0.1:8000/docs

---

## Stripe Configuration

By default, `PAYMENT_PROVIDER=mock` works locally with no Stripe account or keys.

To enable Stripe test mode:

1. Set `PAYMENT_PROVIDER=stripe` in `.env`.
2. Set `STRIPE_SECRET_KEY` to your Stripe test secret key.
3. Set `STRIPE_WEBHOOK_SECRET` to your webhook signing secret (from the Stripe Dashboard or `stripe listen --forward-to http://127.0.0.1:8000/webhooks/stripe`).

---

## Deploying to Render (Production with Remote MySQL 8)

A Render Blueprint is included at `render.yaml`:

- **Build Command:** `pip install --upgrade pip && pip install -r requirements.txt`
- **Start Command:** `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
- **Health Check Path:** `/health`
- **Python Version:** `3.13.3` (`PYTHON_VERSION`)

Set your hosted MySQL 8 credentials and SSL/TLS settings as Render environment variables:

- `DATABASE_HOST`, `DATABASE_PORT`, `DATABASE_NAME`, `DATABASE_USER`, `DATABASE_PASSWORD`
- `DATABASE_SSL=true`
- `DATABASE_SSL_CA` *(optional path to CA certificate uploaded as a Render Secret File, e.g. `/etc/secrets/ca.pem`)*
- `DATABASE_SSL_VERIFY=true` *(keep `true` for proper certificate verification)*
- `SECRET_KEY` *(auto-generated by `render.yaml`)*
- `PAYMENT_PROVIDER=mock` *(switch to `stripe` with `STRIPE_SECRET_KEY` and `STRIPE_WEBHOOK_SECRET` when ready)*

### Running Alembic Migrations Against Remote MySQL

- **Paid Render plan (Starter+):** uncomment `preDeployCommand: python -m alembic upgrade head` in `render.yaml`.
- **Free Render plan:** run migrations once from the Render Shell (or locally with the remote `DATABASE_*` env vars set), or temporarily chain migrations in the start command:
  ```bash
  python -m alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT
  ```

---

## Automated Testing

Tests run against an isolated MySQL test database (`payments_db_test` by default, or `TEST_DATABASE_NAME`) so development data in `payments_db` is never modified.

```powershell
python -m pytest -v
```

### Latest Verified Test Results (MySQL 8.0.42)

```text
29 passed, 0 failed, 0 errors, 1 warning
```

- **`tests/test_auth.py` (3 passed):** Registration, Argon2 hashing, duplicate email `409`, JWT login, `/users/me`, invalid & non-numeric JWT `401`
- **`tests/test_health.py` (1 passed):** `/health` returns `200 {"status": "healthy"}`
- **`tests/test_payments.py` (8 passed):** Decimal payment creation, retrieval/listing, cross-user `404` isolation, idempotency replay & `409` conflict, 5-thread concurrent idempotency race, safe payment, high-amount fraud flagging + `/payments/fraud/suspicious`, rapid repeated-payment detection
- **`tests/test_refunds.py` (10 passed):** Partial refund, multiple partial refunds + refund history, full refund after partial, over-refund `400`, failed/pending state rejection `400`, unauthenticated `401`, zero/negative `422`, 4-thread concurrent refund locking (`SELECT ... FOR UPDATE`)
- **`tests/test_webhooks.py` (7 passed):** `payment_intent.succeeded`, `payment_intent.payment_failed`, duplicate event ignore, 5-thread concurrent duplicate webhook protection, Stripe HMAC signature verification (missing/invalid/valid), unsupported event ignored, missing payment `404`

*(The single warning is a Starlette deprecation notice regarding `httpx` vs `httpx2` in `TestClient`.)*

### Alembic Migration Verification

Verified on MySQL `8.0.42`:
- `python -m alembic upgrade head` (`payments_db` → `a29d131a1f5f (head)`)
- Full reversibility cycle `downgrade base` → `upgrade head` (`payments_db_test`)

---

## Screenshots

To showcase this project on GitHub, capture screenshots of the live API and store them under `docs/screenshots/`:

1. Start the server (`uvicorn app.main:app --reload`).
2. Capture screenshots of:
   - `docs/screenshots/swagger-ui.png` — Interactive endpoints at `http://127.0.0.1:8000/docs`
   - `docs/screenshots/health-check.png` — `GET /health` response (`{"status": "healthy"}`)
   - `docs/screenshots/payment-fraud-flow.png` — Payment creation, idempotency replay, and flagged high-value fraud response
   - `docs/screenshots/refund-history.png` — Partial/full refund and `GET /payments/{id}/refunds` response
   - `docs/screenshots/pytest-results.png` — Terminal output of `python -m pytest -v` (`29 passed`)
   - `docs/screenshots/mysql-schema.png` — `SHOW TABLES;` and `DESCRIBE payments;` in MySQL Workbench or CLI
3. Embed them in this section once captured:

```markdown
![Swagger UI](docs/screenshots/swagger-ui.png)
![Pytest Results](docs/screenshots/pytest-results.png)
```

---

## Project Structure

```text
payments-api-main/
├── alembic/
│   ├── versions/
│   │   ├── f9a29bc3527c_create_users_table.py
│   │   ├── 4ae3f871cec9_create_payments_table.py
│   │   ├── 8ffe0d4ad4c6_add_payment_idempotency_key.py
│   │   ├── f42476c0b938_add_webhook_event_id.py
│   │   ├── 3b10ebb277c7_add_fraud_detection_fields.py
│   │   ├── 9207f91a1238_add_refund_id.py
│   │   ├── 95e7b467c5ab_add_refunded_amount.py
│   │   ├── 90452eccee6d_create_refunds_table.py
│   │   └── a29d131a1f5f_remove_legacy_refund_id.py
│   ├── env.py
│   ├── README
│   └── script.py.mako
├── app/
│   ├── core/
│   │   ├── __init__.py
│   │   ├── config.py
│   │   └── security.py
│   ├── database/
│   │   ├── __init__.py
│   │   └── database.py
│   ├── models/
│   │   ├── __init__.py
│   │   ├── payment.py
│   │   ├── refund.py
│   │   └── user.py
│   ├── routers/
│   │   ├── __init__.py
│   │   ├── auth.py
│   │   ├── payments.py
│   │   ├── users.py
│   │   └── webhooks.py
│   ├── schemas/
│   │   ├── __init__.py
│   │   ├── payment.py
│   │   ├── refund.py
│   │   └── user.py
│   ├── services/
│   │   ├── fraud_service.py
│   │   └── payment_service.py
│   ├── __init__.py
│   └── main.py
├── tests/
│   ├── __init__.py
│   ├── conftest.py
│   ├── test_auth.py
│   ├── test_health.py
│   ├── test_payments.py
│   ├── test_refunds.py
│   └── test_webhooks.py
├── .env.example
├── .gitignore
├── alembic.ini
├── requirements.txt
└── README.md
```
