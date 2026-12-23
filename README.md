# 🍽️ TableTap API

**QR-code table ordering backend for restaurants.** Guests scan the QR on their table, browse the menu, and place orders from their phone, with no app and no account. The kitchen sees orders live, and the admin manages menu, tables, staff, invoices and reports.

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-async-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-asyncpg-4169E1?logo=postgresql&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-ready-2496ED?logo=docker&logoColor=white)
![Version](https://img.shields.io/badge/version-1.0.0-blue)

> **Status:** first release (v1.0.0). Cash/card payment is recorded by staff (online methods are prepared but not installed), and tax-authority submission is only a hook (see [`AUDIT.md`](./AUDIT.md) for the pre-release audit: what was fixed and what is still open before a real restaurant should use it).

---

## Table of contents

1. [How it works](#how-it-works)
2. [Features](#features)
3. [Tech stack](#tech-stack)
4. [Quick start](#quick-start)
5. [Configuration](#configuration)
6. [API overview](#api-overview)
7. [Real-time kitchen feed (WebSocket)](#real-time-kitchen-feed-websocket)
8. [Business rules](#business-rules)
9. [Security model](#security-model)
10. [Project structure](#project-structure)
11. [Known limitations & roadmap](#known-limitations--roadmap)
12. [Production checklist](#production-checklist)

---

## How it works

```mermaid
sequenceDiagram
    participant G as Guest (phone)
    participant A as TableTap API
    participant K as Kitchen screen

    G->>A: Scan QR → POST /api/v1/session {table_no, sig}
    A-->>G: Customer JWT (30 min) + session_id
    G->>A: GET /menu
    G->>A: POST /orders/preview
    G->>A: POST /orders (Idempotency-Key)
    A-->>K: WebSocket: order.created
    K->>A: PATCH /admin/orders/{id}/status → preparing
    A-->>K: WebSocket: order.updated
    G->>A: GET /orders/{id} (check status / invoice)
```

**Order lifecycle**

```mermaid
stateDiagram-v2
    [*] --> new
    new --> preparing
    new --> cancelled
    preparing --> ready
    preparing --> cancelled
    ready --> served
    ready --> cancelled
    served --> [*]
    cancelled --> [*]
```

---

## Features

Legend: ✅ implemented · 🚧 stub / partial · ❌ not available yet

### 👤 Guest (customer)

| Feature | Status |
|---|---|
| Scan table QR and start a session with no signup | ✅ |
| Short-lived customer token (30 min, configurable) with `POST /session/refresh` to renew it | ✅ |
| Browse menu grouped by category, with images, descriptions and live availability | ✅ |
| Restaurant name and logo in menu header | ✅ |
| **Price preview** (subtotal, tax, service charge, total) before ordering | ✅ |
| Place an order with per-line quantity (1–20) and per-line note (max 200 chars) | ✅ |
| **Idempotent ordering** via `Idempotency-Key` header (safe retries on weak networks) | ✅ |
| Anti-spam limits: active orders per session and per table, plus an orders/minute cap per table | ✅ |
| Order history for the current session and single-order status lookup | ✅ |
| Invoice view (JSON) for each order, with a unique invoice number | ✅ |
| Share link for an invoice | 🚧 token is issued, but the link points at the PDF endpoint (501) |
| Invoice **PDF** download / shared PDF | 🚧 returns `501 NOT_IMPLEMENTED` |
| Real-time status push to the guest | ❌ (guest polls the order endpoint) |
| Cancel / edit own order, call waiter, online payment | ❌ |

### 👨‍🍳 Kitchen staff

| Feature | Status |
|---|---|
| Secure login with revocable sessions | ✅ |
| **Live order feed over WebSocket** (`order.created`, `order.updated`) | ✅ |
| List and filter orders (status, table, pagination) | ✅ |
| Order detail with full **status history** (who changed what, when) | ✅ |
| Move orders through `new → preparing → ready → served` or cancel | ✅ (invalid jumps rejected with `409`) |

### 🛠️ Admin

| Area | Features | Status |
|---|---|---|
| **Menu** | CRUD categories (ordering, show/hide), CRUD items (price, description, image, sort order), quick availability toggle ("sold out"), image upload (auto-resized to max 800 px, converted to WebP) | ✅ |
| **Tables & QR** | Create tables, generate **signed QR code PNGs** with a "Table N" caption, regenerate a table's QR (old QR and sessions become invalid instantly), activate/deactivate tables | ✅ |
| **Settings** | Restaurant name, logo, tax %, service-charge % (single settings record) | ✅ |
| **Staff** | Create staff (admin / kitchen), change role, reset password, deactivate; protection against removing the last admin or locking yourself out; changing a password signs out the user's other devices | ✅ |
| **Invoices** | Paginated list, lookup by invoice number | ✅ |
| **Reports** | Daily report: order count, cancelled count, subtotal, tax, service charge, total, top-10 items | ✅ |
| **Orders** | Same views as kitchen, plus status control | ✅ |

### ⚙️ Platform

| Feature | Details |
|---|---|
| Role-based access control | `admin` and `kitchen`, enforced per router |
| Server-side pricing | Decimal arithmetic, half-up rounding, price/name **snapshots** on every order line |
| Data integrity | DB CHECK constraints (price ≥ 0, quantity 1–20, `total = subtotal + tax + service charge`, valid roles) |
| Rate limiting | Per-IP and per-session limits (slowapi) + login brute-force throttle |
| Invoice numbering | `INV-YYYYMMDD-0001`, resets daily in the restaurant's timezone |
| Consistent errors | One JSON envelope: `{code, message, details}` for every error, including validation |
| Timezone-aware | Reports and invoice dates use `TIMEZONE` (default `Asia/Karachi`) |
| Interactive docs | Swagger UI at `/docs`, OpenAPI at `/openapi.json` |
| Health endpoint | `GET /health` |
| Docker | Non-root image with fonts for QR captions and a healthcheck |
| Demo data | `scripts/seed.py` creates a demo restaurant ("Night Bite") with menu, tables and users |

---

## Tech stack

| Layer | Technology |
|---|---|
| Framework | FastAPI (async), Pydantic v2, pydantic-settings |
| Database | PostgreSQL via SQLAlchemy 2.x async + asyncpg |
| Auth | PyJWT (HS256), argon2-cffi |
| Real-time | Native FastAPI WebSockets |
| Images / QR | Pillow, `qrcode` |
| Rate limiting | slowapi / limits |
| Packaging | Docker, Docker Compose |

---

## Quick start

### Requirements
- Python 3.12+
- PostgreSQL 14+ (running and reachable)

### 1. Database (example using Docker)

```bash
docker run -d --name tabletap-db \
  -e POSTGRES_USER=tabletap -e POSTGRES_PASSWORD=tabletap -e POSTGRES_DB=tabletap \
  -p 5432:5432 postgres:16
```

### 2. Run the API locally

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cd backend
cp .env.example .env
# edit .env → set DATABASE_URL. Local dev keeps DEBUG=true; anything else needs JWT_SECRET (openssl rand -hex 32)

python -m scripts.seed                 # demo data (refuses to run unless DEBUG=true)
uvicorn app.main:app --reload
```

- API: <http://localhost:8000>
- Swagger UI: <http://localhost:8000/docs>
- Health: <http://localhost:8000/health>

**Database schema:** for local development tables are created on startup (`AUTO_CREATE_TABLES=true`). For production set `AUTO_CREATE_TABLES=false` and run `alembic upgrade head`.

**Tests:** `pip install -r requirements-dev.txt && pytest` (uses a throw-away PostgreSQL via `pgserver`, or `TEST_DATABASE_URL`).

### 3. Demo accounts (created by the seed script)

| Role | Username | Password |
|---|---|---|
| Admin | `admin` | `admin12345` |
| Kitchen | `kitchen` | `kitchen12345` |

> ⚠️ **Development only.** The seed script refuses to run unless `DEBUG=true`. In production create the first admin with `python -m scripts.create_admin --username <name>` (prompts for a password).

### 4. Get a table QR code

```bash
# log in as admin
TOKEN=$(curl -s -X POST http://localhost:8000/api/v1/staff/login \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"admin12345"}' | python -c "import sys,json; print(json.load(sys.stdin)['access_token'])")

# download the QR for table 1
curl -H "Authorization: Bearer $TOKEN" \
  http://localhost:8000/api/v1/admin/tables/1/qr.png -o table-1.png
```

The QR encodes `FRONTEND_BASE_URL/?table_no=<n>&sig=<signature>`. Your frontend reads those two values and calls `POST /api/v1/session`.

### Docker Compose

`docker-compose.yml` runs the **API only** (no database). It loads every setting from `backend/.env` (`env_file`), stores uploads in a named volume, and the image has a `HEALTHCHECK`.

```bash
cd backend
cp .env.example .env     # set DATABASE_URL, DEBUG=false, JWT_SECRET=<openssl rand -hex 32>, AUTO_CREATE_TABLES=false
docker compose up --build
docker compose run --rm api alembic upgrade head
docker compose run --rm api python -m scripts.create_admin --username owner
```

Behind a reverse proxy set `FORWARDED_ALLOW_IPS=<proxy ip>` (never `*`), otherwise all guests share one IP for rate limiting. *(The Docker files were written but not built or run during development; test them before relying on them.)*

---

## Configuration

All settings come from environment variables or a `.env` file.

| Variable | Default | Description |
|---|---|---|
| `DATABASE_URL` | `postgresql+asyncpg://tabletap:tabletap@localhost:5432/tabletap` | Async SQLAlchemy URL |
| `JWT_SECRET` | *(none)* | **Required** outside DEBUG: 32+ random chars; placeholders like `change-me…`/`dev-…` are rejected at startup |
| `JWT_ALG` | `HS256` | JWT algorithm |
| `DEBUG` | `false` | `true` only for local dev: skips the secret check and enables `/docs` |
| `ENABLE_DOCS` | `false` | Expose `/docs` and `/openapi.json` even when `DEBUG=false` |
| `AUTO_CREATE_TABLES` | `true` | `false` in production; use Alembic |
| `LOG_LEVEL` | `INFO` | Python log level (requests get an `X-Request-ID`) |
| `CUSTOMER_REFRESH_GRACE_HOURS` | `6` | An expired guest token can still be refreshed for this long |
| `STAFF_TOKEN_HOURS` | `24` | Absolute lifetime of a staff token |
| `FISCAL_PROVIDER` | `none` | Key of a tax-authority integration (none is bundled; see `services/fiscal.py`) |
| `TABLE_ACCESS_MODE` | `staff_open` | `staff_open` (staff opens tables) or `open_qr` (first scan opens it) |
| `TABLE_SESSION_MAX_HOURS` | `8` | An open table closes itself after this long |
| `TABLE_ORDERS_PER_MINUTE` | `6` | Orders per minute for one table (all guests together) |
| `BUSINESS_DAY_START_HOUR` | `0` | Hour the business day starts (invoice numbers and reports); e.g. `5` for late-night places |
| `MAX_IMAGE_PIXELS` | `25000000` | Reject larger uploaded images |
| `CUSTOMER_TOKEN_MINUTES` | `30` | Guest token lifetime |
| `MAX_ACTIVE_ORDERS_PER_SESSION` | `3` | Active orders (new/preparing/ready) per guest session |
| `MAX_ACTIVE_ORDERS_PER_TABLE` | `8` | Active orders per table |
| `STAFF_SESSION_IDLE_DAYS` | `30` | Staff session expires after this many idle days |
| `FRONTEND_BASE_URL` | `http://localhost:3000` | Base URL placed inside QR codes |
| `API_BASE_URL` | `http://localhost:8000` | Used to build image and share URLs |
| `CORS_ORIGINS` | `http://localhost:3000,http://localhost:8000` | Comma-separated allowed origins |
| `TIMEZONE` | `Asia/Karachi` | IANA timezone for invoices and reports |
| `MEDIA_DIR` | `./media` | Where uploaded images are stored |
| `MAX_UPLOAD_MB` | `2` | Max image upload size |

---

## API overview

Base path: `/api/v1`. Authenticate with `Authorization: Bearer <token>`. Full schemas are in Swagger UI (`/docs`).

### Guest endpoints (customer token)

| Method | Path | Description |
|---|---|---|
| POST | `/session` | Exchange `{table_no, sig}` for a customer token and a **server-generated** `session_id`. Requires the table to be **open** (`409 TABLE_NOT_OPEN` otherwise) *(no auth, 60/min per IP; a client-sent `session_id` is ignored)* |
| POST | `/session/refresh` | Renew the guest token (same `session_id`); send the old token as Bearer, valid or expired by < `CUSTOMER_REFRESH_GRACE_HOURS` |
| GET | `/menu` | Categories with items |
| POST | `/orders/preview` | Calculate totals without saving |
| POST | `/orders` | Place an order (`Idempotency-Key` header supported, 10/min per session) |
| GET | `/orders` | Orders of the current session |
| GET | `/orders/{id}` | One order |
| GET | `/orders/{id}/invoice` | Invoice as JSON |
| GET | `/orders/{id}/invoice.pdf` | 🚧 `501` |
| POST | `/orders/{id}/invoice/share` | Get a share link and token |
| GET | `/invoices/shared/{token}.pdf` | 🚧 `501` *(no auth)* |

### Staff auth

| Method | Path | Description |
|---|---|---|
| POST | `/staff/login` | Username + password → staff token *(10/min per IP + brute-force throttle)* |
| POST | `/staff/logout` | Revoke the current session |
| GET | `/staff/me` | Current user |
| GET | `/staff/tables`, `/staff/tables/{n}` | Floor view: open/closed, active orders, running total *(admin, waiter, kitchen)* |
| POST | `/staff/tables/{n}/open`, `/staff/tables/{n}/close` | Seat guests / end the sitting; close with `{force:true}` is admin-only *(admin, waiter)* |
| GET | `/staff/tables/{n}/bill` | Bill with a total for every enabled payment method *(admin, waiter)* |
| POST | `/staff/tables/{n}/payments` | Pay the whole bill (`method`, `tip`, `amount_tendered`, `idempotency_key`): issues the invoice and closes the table *(admin, waiter)* |
| POST | `/staff/tables/{n}/discount` | Discount with a mandatory reason *(admin)* |
| GET | `/staff/invoices/{no}`, `/staff/payment-methods` | Receipt JSON; methods the waiter can pick |
| POST | `/admin/bills/{id}/void` | Void a paid bill (number is never reused) *(admin)* |
| GET/POST/PATCH | `/admin/payment-methods` | Methods and **their tax rates**, owned by the admin |
| POST | `/staff/me/password` | Change own password `{current_password, new_password}` (other devices are signed out) |

### Orders (admin + kitchen)

| Method | Path | Description |
|---|---|---|
| GET | `/admin/orders` | List with `status` (comma-separated), `table_no`, `date_from`, `date_to` (YYYY-MM-DD), `page`, `page_size` |
| GET | `/admin/orders/{id}` | Detail with status history |
| PATCH | `/admin/orders/{id}/status` | Move to a new status |

### Admin only

| Group | Endpoints |
|---|---|
| Categories | `GET/POST /admin/categories`, `PATCH/DELETE /admin/categories/{id}` |
| Items | `GET/POST /admin/items`, `PATCH/DELETE /admin/items/{id}`, `PATCH /admin/items/{id}/availability` |
| Images | `POST /admin/uploads/image` (jpeg / png / webp) |
| Tables | `GET /admin/tables`, `POST /admin/tables/qr`, `POST /admin/tables/{no}/qr/regenerate`, `GET /admin/tables/{no}/qr.png`, `PATCH /admin/tables/{no}/active` |
| Settings | `GET/PATCH /admin/settings` |
| Staff | `GET/POST /admin/staff`, `PATCH /admin/staff/{id}` |
| Invoices | `GET /admin/invoices`, `GET /admin/invoices/{invoice_no}` |
| Reports | `GET /admin/reports/daily?date=YYYY-MM-DD` |

### Example: place an order

```bash
curl -X POST http://localhost:8000/api/v1/orders \
  -H "Authorization: Bearer $CUSTOMER_TOKEN" \
  -H "Idempotency-Key: 7c9e6679-7425-40de-944b-e07fc1f90ae7" \
  -H "Content-Type: application/json" \
  -d '{"items":[{"menu_item_id":1,"quantity":2,"note":"no onions"}]}'
```

### Error format

Every error uses the same envelope:

```json
{ "code": "ITEM_UNAVAILABLE", "message": "Some items are unavailable", "details": { "item_ids": [3] } }
```

| Code | HTTP | Meaning |
|---|---|---|
| `VALIDATION_ERROR` | 422 | Invalid input (`details.fields[]` lists each field) |
| `INVALID_TOKEN` / `TOKEN_EXPIRED` | 401 | Missing, bad or expired token |
| `INVALID_QR` | 401 | Wrong signature, inactive table or regenerated QR |
| `INVALID_CREDENTIALS` | 401 | Wrong staff username/password |
| `FORBIDDEN` | 403 | Role not allowed |
| `NOT_FOUND` | 404 | Resource does not exist (or is not yours) |
| `ITEM_UNAVAILABLE` | 409 | Item missing, inactive, sold out or duplicated in the order |
| `INVALID_STATUS_TRANSITION` | 409 | Order status change not allowed |
| `CATEGORY_NOT_EMPTY`, `TABLE_EXISTS`, `USERNAME_TAKEN`, `LAST_ADMIN` | 409 | Conflicts |
| `TOO_MANY_ACTIVE_ORDERS`, `RATE_LIMITED` | 429 | Limits reached (`Retry-After` header on login throttling) |
| `NOT_IMPLEMENTED` | 501 | Feature not built yet (PDF) |
| `INTERNAL_ERROR` | 500 | Unexpected server error |

---

## Real-time kitchen feed (WebSocket)

Endpoint: `ws://<host>/ws/kitchen`

1. Connect.
2. Within **5 seconds** send `{"type":"auth","token":"<staff access_token>"}`.
3. Receive `{"type":"auth_ok"}`.
4. Receive events:

```json
{ "event": "order.created", "data": { "...full OrderOut..." } }
{ "event": "order.updated", "data": { "...full OrderOut..." } }
```

Close codes: `4001` = missing/invalid auth or timeout, `4003` = user inactive or role not allowed.

> The connection hub is in-memory, so run **one API worker** until a shared message bus is added.

---

## Business rules

- **Pricing:** `line = price × qty`; `tax = subtotal × tax%`; `service charge = subtotal × service%`; `total = subtotal + tax + service charge`. All amounts use 2 decimals, rounded half-up. The tax and service rates in force are copied onto each order.
- **Order limits:** 1–30 distinct lines, quantity 1–20 per line, no duplicate items in one order, note ≤ 200 characters.
- **Active orders** are `new`, `preparing` or `ready`. Limits: 3 per session, 8 per table (configurable).
- **Unavailable items:** an item must be both `is_active` and `is_available` to be ordered. `is_available` is the quick "sold out" switch; `is_active` hides the item completely.
- **Billing:** one bill per table sitting; the bill is paid in full by one payment, which freezes the amounts, issues the invoice and closes the table. Tax and service charge are calculated on (subtotal − discount) using the **payment method's** tax rate; tip is not taxed. Order totals shown to guests are estimates.
- **Invoice numbers:** one invoice per paid bill, `INV-YYYYMMDD-NNNN`, allocated atomically; the counter resets each business day (`TIMEZONE`, `BUSINESS_DAY_START_HOUR`).
- **Idempotency:** `Idempotency-Key` (1–64 chars) is scoped to the guest session and saved in the same transaction as the order.
- **Reports:** `order_count`/`total` = value *ordered* (non-cancelled). There is no payment step, so `served_total` and `by_status` are included to show what was actually served.
- **QR regeneration** immediately invalidates the old QR and all customer tokens issued before the change.
- **Images:** JPEG/PNG/WebP up to `MAX_UPLOAD_MB`, resized to max 800 px wide, saved as WebP (quality 85) with a random file name.
- **Categories** with items cannot be deleted. Deactivate them instead.

---

## Security model

| Concern | Approach |
|---|---|
| Table authenticity | Per-table 256-bit random signature in the QR, constant-time comparison |
| Guest isolation | Guests only see orders of their own **server-issued** session; session ids are never shown to staff or on the WebSocket |
| Staff passwords | argon2id (run in a worker thread), real dummy verification for unknown users |
| Staff sessions | Server-side session table + token expiry (`STAFF_TOKEN_HOURS`); logout, password change and deactivation revoke sessions **and close that user's WebSocket** |
| Brute force | `10/min` per IP on login + per-user/IP failure throttle |
| Privilege checks | `require_role()` at router level; role is read from the database on every request |
| Money tampering | All prices computed server-side; clients only send item IDs and quantities |
| File uploads | Re-encoded with Pillow (metadata stripped), random file names, size limit |
| CORS | Explicit origin allow-list, no cookies |

See [`AUDIT.md`](./AUDIT.md) for weaknesses and recommended fixes.

---

## Project structure

```
backend/
├── app/
│   ├── main.py                  # app factory, CORS, handlers, routers, /health
│   ├── core/
│   │   ├── config.py            # settings (env vars)
│   │   ├── security.py          # JWT + argon2
│   │   ├── deps.py              # DB session, staff/customer auth, require_role
│   │   ├── errors.py            # AppException + JSON handlers
│   │   └── rate_limit.py        # slowapi limiter
│   ├── db/                      # engine, session, Base
│   ├── models/                  # 17 SQLAlchemy models (incl. audit_log, table_sessions, bills, payments, payment_methods)
│   ├── schemas/                 # Pydantic request/response models
│   ├── routers/
│   │   ├── customer.py          # guest API
│   │   ├── staff_auth.py        # login / logout / me
│   │   ├── staff_orders.py      # order list / detail / status
│   │   ├── admin_menu.py        # categories, items, image upload
│   │   ├── admin_tables.py      # tables + QR
│   │   ├── admin_settings.py    # restaurant settings
│   │   ├── admin_staff.py       # staff management
│   │   ├── admin_invoices.py    # invoices
│   │   ├── admin_reports.py     # daily report
│   │   └── ws.py                # /ws/kitchen
│   ├── services/                # order, auth, invoice, QR, image, WS manager
│   └── utils/                   # enums, money helpers
├── alembic/                     # migrations (0001 baseline, 0002 table sessions, 0003 billing)
├── tests/                       # pytest regression suite
├── scripts/seed.py              # demo data (DEBUG only)
├── scripts/create_admin.py      # first admin / password reset
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
└── .env.example
```

**Database tables:** `settings`, `tables`, `categories`, `menu_items`, `orders`, `order_items`, `order_status_history`, `invoices`, `invoice_counters`, `staff_users`, `staff_sessions`, `idempotency_keys`, `audit_log`.

---

## Known limitations & roadmap

See [`AUDIT.md`](./AUDIT.md) for the full status of every audit finding. Still open:

- **Table sessions:** with the default `TABLE_ACCESS_MODE=staff_open` a QR scan only works while staff has the table open, and closing the table kills every guest token. `open_qr` mode restores the old behaviour (a scan opens the table) for venues without waiters; in that mode the QR is still a long-lived credential.
- **Tax compliance is yours to finish.** Rates are per payment method and editable by the admin, but TableTap does not know the legal rates, and invoices are not submitted to any tax authority (SRB/FBR): `services/fiscal.py` is only the hook. Confirm requirements with the authority / a tax adviser before relying on these invoices.
- **No online payments yet** (the provider interface and API are ready); one payment settles a whole bill (no split payments); voiding a bill keeps the invoice number but there is no separate credit-note numbering.
- Run a **single worker**: rate limits, the login throttle and the WebSocket hub are in-memory (Redis planned).
- Invoice PDF endpoints are stubs; no guest live updates (polling), no guest cancellation.
- Login throttle can lock a real user for 60 s after 5 wrong guesses from the same IP.

**Planned:** table sessions · payments & bill closing · tax by payment method · PDF invoices · Redis · item modifiers · richer reports.

---

## Production checklist

- [ ] `DEBUG=false`, a random `JWT_SECRET` (`openssl rand -hex 32`), `AUTO_CREATE_TABLES=false`, `alembic upgrade head`
- [ ] First admin created with `python -m scripts.create_admin` (the seed script refuses to run outside DEBUG)
- [ ] HTTPS in front of the API; `FORWARDED_ALLOW_IPS=<proxy ip>`
- [ ] `CORS_ORIGINS`, `FRONTEND_BASE_URL`, `API_BASE_URL` set to real domains
- [ ] `/docs` stays off unless you set `ENABLE_DOCS=true`
- [ ] Database backups; `media/` on a persistent volume
- [ ] One API worker (until Redis is added)
- [ ] Keep `TABLE_ACCESS_MODE=staff_open`; train waiters (open table → serve orders → bill → pay)
- [ ] Admin sets the real **tax rate of every enabled payment method** (the seed's 15%/8% are demo numbers); confirm tax/invoice rules with your authority

---

## License

Apache License 2.0. See [`LICENSE`](./LICENSE).
