# TableTap API v1.0: notes for the frontend developer

**Start with [`../docs/FRONTEND_GUIDE.md`](../docs/FRONTEND_GUIDE.md)** (flows, error codes, WebSocket events) and `../docs/openapi.json`. Full documentation is in the [root README](../README.md).

## Run the backend
```bash
# PostgreSQL running, then:
cp .env.example .env          # set DATABASE_URL; keep DEBUG=true for local work
pip install -r requirements.txt
python -m scripts.seed        # demo data, needs DEBUG=true
uvicorn app.main:app --reload # Swagger UI at /docs (DEBUG only)
```
Demo logins (development only): `admin / admin12345`, `kitchen / kitchen12345`, `waiter / waiter12345`. Seeded tables start open.

## Guest flow
1. QR opens `FRONTEND_BASE_URL/?table_no=N&sig=<64 hex>`. Read both values, then **remove `sig` from the address bar** (`history.replaceState`) so it does not stay in history/logs.
2. A waiter must **open the table** first (`POST /staff/tables/{n}/open`), otherwise `409 TABLE_NOT_OPEN`. Then `POST /api/v1/session {table_no, sig}` → `{access_token, session_id, expires_in}`. Store `access_token` and `session_id`.
3. Before/after the token expires (30 min) call `POST /api/v1/session/refresh` with the old token as `Authorization: Bearer …`. It works up to `CUSTOMER_REFRESH_GRACE_HOURS` after expiry. If it fails with 401, ask the guest to scan again.
4. `POST /api/v1/orders` with a fresh UUID in `Idempotency-Key`; **reuse the same key when retrying the same order**.
5. Poll `GET /api/v1/orders/{id}` for status (no push to guests yet).

## Kitchen / admin
- `POST /api/v1/staff/login` → token (valid `STAFF_TOKEN_HOURS`, default 24 h).
- WebSocket `/ws/kitchen`: send `{"type":"auth","token":"…"}` within 5 s. The server closes it with code `4003` if the user is deactivated or logs out; reconnect/redirect to login.
- Errors always look like `{code, message, details}`.
