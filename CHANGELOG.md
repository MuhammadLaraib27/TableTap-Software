# Changelog

All notable changes are listed here, newest first. Versions follow [Semantic Versioning](https://semver.org): MAJOR.MINOR.PATCH.

## [Unreleased]

## [1.0.0] - 2026-12-23

First release. QR table ordering backend for one restaurant.

### Added
- **Guest ordering:** scan a table QR, browse the menu, preview and place orders (idempotent, rate-limited), follow order status.
- **Table sessions:** staff open a table before guests can order; closing the table (or paying) ends every guest's access; automatic timeout.
- **Kitchen / floor:** live orders over WebSocket, status flow `new → preparing → ready → served`, floor view of all tables.
- **Billing:** one bill per table sitting, payment methods with admin-owned tax rates, tip, admin discount with reason, invoice issued at payment, void, `expected_cash` in the daily report.
- **Pluggable payments and tax-authority hook:** provider interface for online methods and a `fiscal` integration point (none bundled).
- **Admin:** menu and categories, image upload, tables and QR codes, staff and roles (`admin`, `kitchen`, `waiter`), settings, reports, invoices, audit log.
- **Operations:** Alembic migrations, request logging with request ids, secure-by-default configuration, Docker files, GitHub Actions workflow, 60 automated tests.
- Documentation: `README.md`, `docs/FRONTEND_GUIDE.md`, `docs/openapi.json`, `docs/PAYMENTS_DESIGN.md`, `AUDIT.md`.

### Known limitations
See *Known limitations* in the README (no online payments yet, no tax-authority integration, single worker, PDF invoices not implemented).
