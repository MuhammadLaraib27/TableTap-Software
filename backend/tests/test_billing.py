"""Bill, payment, tax-by-method, invoice-at-payment, void, pluggable providers/fiscal hook."""
import asyncio
from decimal import Decimal

import pytest
from sqlalchemy import text

pytestmark = pytest.mark.asyncio(loop_scope="session")
BURGER = {"items": [{"menu_item_id": 1, "quantity": 1}]}      # 590.00 in the seed


def H(t): return {"Authorization": f"Bearer {t}"}


async def serve_all(client, staff, table_no):
    orders = (await client.get(f"/api/v1/admin/orders?table_no={table_no}&status=new,preparing,ready", headers=staff)).json()["items"]
    for o in orders:
        for st in ("preparing", "ready", "served"):
            r = await client.patch(f"/api/v1/admin/orders/{o['id']}/status", headers=staff, json={"status": st})
            assert r.status_code == 200, r.text


async def seated_and_served(client, guest, waiter, body=BURGER):
    h, _, table = await guest()
    assert (await client.post("/api/v1/orders", headers=h, json=body)).status_code == 200
    await serve_all(client, waiter, table[0])
    return h, table[0]


def pay(client, waiter, table_no, method="cash", **kw):
    return client.post(f"/api/v1/staff/tables/{table_no}/payments", headers=waiter, json={"method": method, **kw})


async def test_quote_has_a_total_for_every_enabled_method(client, guest, waiter):
    h, t = await seated_and_served(client, guest, waiter)
    q = (await client.get(f"/api/v1/staff/tables/{t}/bill", headers=waiter)).json()
    by = {x["method"]: x for x in q["quotes"]}
    assert q["subtotal"] == "590.00" and q["can_pay"] and q["blockers"] == []
    assert (by["cash"]["tax"], by["cash"]["total"]) == ("88.50", "678.50")      # 15%
    assert (by["card"]["tax"], by["card"]["total"]) == ("47.20", "637.20")      # 8%
    assert q["lines"] == [{"name": "Classic Zinger", "price": "590.00", "quantity": 1, "line_total": "590.00"}]


async def test_cannot_pay_while_orders_are_in_the_kitchen(client, guest, waiter):
    h, _, table = await guest()
    await client.post("/api/v1/orders", headers=h, json=BURGER)
    q = (await client.get(f"/api/v1/staff/tables/{table[0]}/bill", headers=waiter)).json()
    assert not q["can_pay"] and q["blockers"] == ["ORDERS_NOT_SERVED"]
    r = await pay(client, waiter, table[0])
    assert r.status_code == 409 and r.json()["code"] == "ORDERS_NOT_SERVED"


async def test_nothing_to_bill(client, make_table, waiter):
    tno, _ = await make_table()
    r = await pay(client, waiter, tno)
    assert r.status_code == 409 and r.json()["code"] == "NOTHING_TO_BILL"


async def test_payment_issues_invoice_closes_table_and_kills_guest_tokens(client, guest, waiter, admin, db):
    h, t = await seated_and_served(client, guest, waiter)
    r = await pay(client, waiter, t, "cash", tip=50, amount_tendered=800)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["status"] == "succeeded" and j["amount"] == "728.50" and j["tip"] == "50.00" and j["change_due"] == "71.50"
    assert j["invoice_no"].startswith("INV-")
    # table closed, QR/guest tokens dead
    assert (await client.get(f"/api/v1/staff/tables/{t}", headers=waiter)).json()["is_open"] is False
    assert (await client.get("/api/v1/menu", headers=h)).json()["code"] == "TABLE_CLOSED"
    # receipt
    inv = (await client.get(f"/api/v1/staff/invoices/{j['invoice_no']}", headers=waiter)).json()
    assert (inv["subtotal"], inv["tax"], inv["tip"], inv["total"], inv["status"]) == ("590.00", "88.50", "50.00", "728.50", "issued")
    assert inv["payment_method"] == "Cash" and inv["fiscal_status"] == "not_configured" and inv["lines"][0]["quantity"] == 1
    async with db() as s:   # tip is not taxed; the DB itself enforces total = subtotal - discount + tax + service + tip
        row = (await s.execute(text("select total, tip, tax from bills where id=:i"), {"i": j["bill_id"]})).one()
    assert (row[0], row[1], row[2]) == (Decimal("728.50"), Decimal("50.00"), Decimal("88.50"))
    # a second payment attempt is rejected
    assert (await pay(client, waiter, t)).status_code == 409


async def test_card_uses_the_card_tax_rate(client, guest, waiter):
    h, t = await seated_and_served(client, guest, waiter)
    j = (await pay(client, waiter, t, "card")).json()
    assert j["amount"] == "637.20"


async def test_cash_tendered_must_cover_the_bill(client, guest, waiter):
    h, t = await seated_and_served(client, guest, waiter)
    r = await pay(client, waiter, t, "cash", amount_tendered=100)
    assert r.status_code == 422
    assert (await client.get(f"/api/v1/staff/tables/{t}", headers=waiter)).json()["is_open"] is True


async def test_discount_is_admin_only_needs_reason_and_reduces_tax_base(client, guest, waiter, admin):
    h, t = await seated_and_served(client, guest, waiter)
    url = f"/api/v1/staff/tables/{t}/discount"
    assert (await client.post(url, headers=waiter, json={"amount": 90, "reason": "x"})).status_code == 403
    assert (await client.post(url, headers=admin, json={"amount": 90})).status_code == 422                 # no reason
    assert (await client.post(url, headers=admin, json={"amount": 9999, "reason": "too much"})).status_code == 422
    q = (await client.post(url, headers=admin, json={"amount": 90, "reason": "Birthday"})).json()
    cash = next(x for x in q["quotes"] if x["method"] == "cash")
    assert q["discount_amount"] == "90.00" and cash["tax"] == "75.00" and cash["total"] == "575.00"   # (590-90)*1.15
    j = (await pay(client, waiter, t, "cash")).json()
    assert j["amount"] == "575.00"


async def test_payment_is_idempotent_and_concurrent_payments_create_one_invoice(client, guest, waiter, admin, db):
    h, t = await seated_and_served(client, guest, waiter)
    rs = await asyncio.gather(*[pay(client, waiter, t, "cash", idempotency_key="pay-1") for _ in range(4)])
    assert {r.status_code for r in rs} <= {200, 409}
    assert [r.status_code for r in rs].count(200) >= 1
    ok = [r.json() for r in rs if r.status_code == 200]
    assert len({o["payment_id"] for o in ok}) == 1 and len({o["invoice_no"] for o in ok}) == 1
    replay = await pay(client, waiter, t, "cash", idempotency_key="pay-1")
    assert replay.status_code == 200 and replay.json()["payment_id"] == ok[0]["payment_id"]
    async with db() as s:
        n = (await s.execute(text("select count(*) from invoices where bill_id=:b"), {"b": ok[0]["bill_id"]})).scalar()
    assert n == 1


async def test_two_waiters_paying_the_same_table_only_one_wins(client, guest, waiter, admin):
    h, t = await seated_and_served(client, guest, waiter)
    rs = await asyncio.gather(pay(client, waiter, t, "cash"), pay(client, admin, t, "card"))
    assert sorted(r.status_code for r in rs) == [200, 409]


async def test_many_tables_paid_at_once_get_unique_invoice_numbers(client, guest, waiter):
    tables = []
    for _ in range(8):
        _, t = await seated_and_served(client, guest, waiter); tables.append(t)
    rs = await asyncio.gather(*[pay(client, waiter, t) for t in tables])
    assert [r.status_code for r in rs] == [200] * 8
    nos = [r.json()["invoice_no"] for r in rs]
    assert len(set(nos)) == 8


async def test_void_keeps_the_invoice_number_and_excludes_it_from_the_report(client, guest, waiter, admin):
    h, t = await seated_and_served(client, guest, waiter)
    j = (await pay(client, waiter, t)).json()
    assert (await client.post(f"/api/v1/admin/bills/{j['bill_id']}/void", headers=waiter, json={"reason": "wrong table"})).status_code == 403
    assert (await client.post(f"/api/v1/admin/bills/{j['bill_id']}/void", headers=admin, json={"reason": "x"})).status_code == 422
    r = await client.post(f"/api/v1/admin/bills/{j['bill_id']}/void", headers=admin, json={"reason": "Charged twice"})
    assert r.status_code == 200 and r.json()["status"] == "void"
    inv = (await client.get(f"/api/v1/admin/invoices/{j['invoice_no']}", headers=admin)).json()
    assert inv["status"] == "void" and inv["void_reason"] == "Charged twice"
    assert (await client.post(f"/api/v1/admin/bills/{j['bill_id']}/void", headers=admin, json={"reason": "again"})).status_code == 409
    rep = (await client.get("/api/v1/admin/reports/daily", headers=admin)).json()["payments"]
    assert rep["void_bills"] >= 1
    items = (await client.get("/api/v1/admin/invoices?page_size=100", headers=admin)).json()["items"]
    row = next(i for i in items if i["invoice_no"] == j["invoice_no"])
    assert row["kind"] == "bill" and row["status"] == "void"


async def test_report_payments_section(client, guest, waiter, admin):
    h, t = await seated_and_served(client, guest, waiter)
    before = (await client.get("/api/v1/admin/reports/daily", headers=admin)).json()["payments"]
    await pay(client, waiter, t, "cash", tip=10)
    after = (await client.get("/api/v1/admin/reports/daily", headers=admin)).json()["payments"]
    assert after["paid_bills"] == before["paid_bills"] + 1
    assert Decimal(after["expected_cash"]) - Decimal(before["expected_cash"]) == Decimal("688.50")
    assert Decimal(after["tips"]) - Decimal(before["tips"]) == Decimal("10.00")


async def test_new_orders_no_longer_get_a_per_order_invoice(client, guest):
    h, _, _ = await guest()
    assert (await client.post("/api/v1/orders", headers=h, json=BURGER)).json()["invoice_no"] is None


# ------------------------------------------------------------------ admin owns the tax rates / methods
async def test_admin_changes_tax_rate_and_it_applies_to_the_next_bill(client, guest, waiter, admin):
    assert (await client.patch("/api/v1/admin/payment-methods/cash", headers=waiter, json={"tax_percent": 1})).status_code == 403
    try:
        r = await client.patch("/api/v1/admin/payment-methods/cash", headers=admin, json={"tax_percent": 10})
        assert r.status_code == 200 and r.json()["tax_percent"] == "10.00"
        h, t = await seated_and_served(client, guest, waiter)
        q = (await client.get(f"/api/v1/staff/tables/{t}/bill", headers=waiter)).json()
        assert next(x for x in q["quotes"] if x["method"] == "cash")["total"] == "649.00"
    finally:
        await client.patch("/api/v1/admin/payment-methods/cash", headers=admin, json={"tax_percent": 15})
    assert (await client.patch("/api/v1/admin/payment-methods/cash", headers=admin, json={"tax_percent": 101})).status_code == 422
    assert (await client.patch("/api/v1/admin/payment-methods/cash", headers=admin, json={"tax_percent": None})).status_code == 422


async def test_disabled_methods_are_not_payable_and_last_method_cannot_be_disabled(client, guest, waiter, admin):
    try:
        await client.patch("/api/v1/admin/payment-methods/card", headers=admin, json={"is_enabled": False})
        h, t = await seated_and_served(client, guest, waiter)
        assert (await pay(client, waiter, t, "card")).json()["code"] == "METHOD_UNAVAILABLE"
        assert "card" not in [m["code"] for m in (await client.get("/api/v1/staff/payment-methods", headers=waiter)).json()]
        r = await client.patch("/api/v1/admin/payment-methods/cash", headers=admin, json={"is_enabled": False})
        assert r.status_code == 409 and r.json()["code"] == "LAST_METHOD"
    finally:
        await client.patch("/api/v1/admin/payment-methods/card", headers=admin, json={"is_enabled": True})


async def test_online_method_can_be_prepared_now_and_enabled_when_the_provider_exists(client, guest, waiter, admin, monkeypatch):
    from app.services import payments
    body = {"code": "jazzcash", "label": "JazzCash", "kind": "online", "provider": "jazzcash", "tax_percent": 8, "is_enabled": True}
    r = await client.post("/api/v1/admin/payment-methods", headers=admin, json=body)
    assert r.status_code == 409 and r.json()["code"] == "PROVIDER_NOT_CONFIGURED"      # no provider installed yet
    assert (await client.post("/api/v1/admin/payment-methods", headers=admin, json={**body, "is_enabled": False})).status_code == 201

    class FakeGateway:                                    # what a real JazzCash class would look like
        async def charge(self, *, method, amount, bill_id):
            return payments.ChargeResult(status="pending", provider_ref="JC-1", redirect_url="https://pay.example/JC-1")
        async def refund(self, **kw): return None

    monkeypatch.setitem(payments.PROVIDERS, "jazzcash", FakeGateway())
    assert (await client.patch("/api/v1/admin/payment-methods/jazzcash", headers=admin, json={"is_enabled": True})).status_code == 200
    try:
        h, t = await seated_and_served(client, guest, waiter)
        j = (await pay(client, waiter, t, "jazzcash")).json()
        assert j["status"] == "pending" and j["redirect_url"].startswith("https://pay.example") and j["invoice_no"] is None
        assert (await client.get(f"/api/v1/staff/tables/{t}", headers=waiter)).json()["is_open"] is True   # not settled until confirmed
    finally:
        await client.patch("/api/v1/admin/payment-methods/jazzcash", headers=admin, json={"is_enabled": False})


async def test_fiscal_hook_stores_result_and_never_blocks_the_sale(client, guest, waiter, admin, monkeypatch):
    from app.services import fiscal
    from app.core.config import settings

    class Ok:
        async def submit(self, **kw): return fiscal.FiscalResult(status="submitted", ref="SRB-123")
    class Broken:
        async def submit(self, **kw): raise RuntimeError("authority down")

    monkeypatch.setitem(fiscal.FISCAL_PROVIDERS, "ok", Ok()); monkeypatch.setitem(fiscal.FISCAL_PROVIDERS, "broken", Broken())
    for key, status, ref in (("ok", "submitted", "SRB-123"), ("broken", "failed", None)):
        monkeypatch.setattr(settings, "FISCAL_PROVIDER", key)
        h, t = await seated_and_served(client, guest, waiter)
        j = await pay(client, waiter, t)
        assert j.status_code == 200
        inv = (await client.get(f"/api/v1/staff/invoices/{j.json()['invoice_no']}", headers=waiter)).json()
        assert (inv["fiscal_status"], inv["fiscal_ref"]) == (status, ref)
