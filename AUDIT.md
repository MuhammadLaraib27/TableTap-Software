# TableTap audit: 20 December 2026

Pre-release audit of the first working code base (every file read, then the app was run against real PostgreSQL
with the pinned dependencies: 28 checks, plus `ruff`, `bandit`, `pip-audit`). This file records each finding and
what was done about it before the 1.0.0 release.
**[V]** = reproduced by running it, **[R]** = found by reading the code.

Status: ✅ fixed and covered by a test in `backend/tests/test_regressions.py` · 🟡 reduced / partly done · ⛔ open (needs a product decision) · ➖ not changed

## High

| ID | Finding | Status | What changed |
|---|---|---|---|
| H-1 | Invoice counter race: 10 concurrent orders gave 2 successes, 8 × HTTP 500 **[V]** | ✅ | Atomic `INSERT … ON CONFLICT DO UPDATE … RETURNING`; 12 concurrent orders now all succeed with unique numbers |
| H-2 | Static QR is a permanent ordering credential; no staff confirmation **[R]** | ✅ | Table sessions: staff opens the table, guest tokens are bound to that sitting, closing/timeout kills them, per-sitting order cap. `TABLE_ACCESS_MODE=open_qr` keeps the old behaviour |
| H-3 | Limits bypassed with fresh sessions; honest guests blocked **[V]** | 🟡 | Orders/minute cap per **table** (all sessions), rate limits on menu/preview/reads, limit checks now serialised per table (no race). Cap of 8 active orders per table still depends on staff marking orders served/cancelled |
| H-4 | Client-chosen `session_id` (fixation); leaked to staff/WS; 37+ chars → 500 **[V]** | ✅ | Server generates the id; `POST /session/refresh` renews tokens; `session_id` hidden from staff API and WebSocket |
| H-5 | Tax/invoice model not fit for Karachi (payment-method-based rate, SRB POS integration) **[R]** | 🟡 | Tax rate per payment method (admin-owned), bill/payment/invoice-at-payment, void, tips, discounts, `expected_cash`. ⛔ Still open: no integration with SRB/FBR (only the `fiscal` hook), and the legal rates must be confirmed by you |
| H-6 | No migrations; `alembic.ini` was empty **[V]** | ✅ | Alembic wired up, baseline `0001`, `alembic check` clean; `AUTO_CREATE_TABLES` flag |
| H-7 | No tests, CI, logging, audit trail **[V]** | ✅ | 33 regression tests, GitHub Actions workflow (*not run*), request logging with `X-Request-ID`, `audit_log` table |

## Medium

| ID | Finding | Status | What changed |
|---|---|---|---|
| M-1 | Username enumeration by timing (134 ms vs 2 ms) **[V]** | ✅ | Valid dummy hash; now ≈167 ms vs ≈166 ms |
| M-2 | argon2 / Pillow / QR block the event loop (468–567 ms stalls) **[V]** | ✅ | Run in worker threads; stall during 5 concurrent logins ≈53 ms |
| M-3 | WebSocket not revoked on deactivation/logout/password change **[V]** | ✅ | Sockets are closed (code 4003); WS auth now checks idle expiry and session owner like HTTP |
| M-4 | Staff JWT without `exp`; staff cannot change own password; first admin only via known seed password **[V]** | ✅ | `STAFF_TOKEN_HOURS`, `POST /staff/me/password`, `scripts.create_admin`, seed refuses outside DEBUG |
| M-5 | Idempotency: 2nd session with same key → order saved but HTTP 500, no live event **[V]** | ✅ | Key scoped to session, saved in the same transaction, format validated |
| M-6 | 10+ inputs caused HTTP 500 **[V]** | ✅ | `null` PATCH → 422; duplicate category → 409; bad category/price/date/status → 422; deleting an ordered item → 409 `ITEM_IN_USE`; fake image → 422; global `IntegrityError` → 409 |
| M-7 | Deactivated category still orderable **[V]** | ✅ | Order path checks category |
| M-8 | Daily report counted unserved orders as revenue; midnight cut-off **[V]** | 🟡 | Added `served_total`, `by_status`, half-open window, `BUSINESS_DAY_START_HOUR`. `total` is still value *ordered* (no payment step exists) |
| M-9 | Order list: unknown `table_no` returned everything; unused date filters; N+1 **[V]** | ✅ | Fixed; constant: 7 SQL statements (incl. auth) for 30 rows, was 31 for 13 rows |
| M-10 | Images: EXIF rotation lost, MIME spoofing, size read after buffering, absolute URLs in DB **[V]** | ✅ | `exif_transpose`, content-based validation, bounded read, pixel limit, relative URLs. ➖ Old files are still not deleted |
| M-11 | Docker/compose gaps (env not passed, proxy headers, root-owned bind mount, no HEALTHCHECK, bloated image) **[R]** | 🟡 | `env_file`, named volume, `--proxy-headers`, HEALTHCHECK, `.dockerignore`, 13-package requirements. **Not built or run** |
| M-12 | `.env.example` secret passed the production check; `/docs` always on **[V]** | ✅ | Placeholders rejected, `DEBUG` defaults to `false`, `/docs` needs `DEBUG` or `ENABLE_DOCS` |
| M-13 | 5 wrong guesses lock the real user out (same IP) **[V]** | 🟡 | Throttle memory is now bounded. Lock-out behaviour unchanged (needs Redis + smarter policy) |
| M-14 | Customer token 30 min, no refresh **[R]** | ✅ | `POST /session/refresh` (**frontend must adopt it**) |
| M-15 | Slow WS client could stall order requests **[R]** | ✅ | Parallel sends with a 2 s timeout. ➖ Hub is still in-memory: one worker only |

## Low

Unused imports removed; `docs` and README corrected (licence, quick-start paths, version, share-link status, session/refresh); root `.gitignore`;
status transitions lock the order row; self-demote error now returns 403; `GET /admin/settings` no longer leaves an uncommitted write.
Not changed: kitchen role still sees prices/totals; `note`, `logo_url`, `image_url` are stored as typed (the frontend must escape them).

## Notes

- The frontend is built against the 1.0.0 API: see `docs/FRONTEND_GUIDE.md` and `docs/openapi.json`.
- Start with a fresh database; migrations begin at `0001`. After deploying, open the tables (`POST /staff/tables/{n}/open`) before guests can order, and set the real tax rate on each payment method.
- Open items for the next releases are listed in the README under *Known limitations*.
