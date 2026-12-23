from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppException
from app.models.billing import Bill, Payment, PaymentMethod
from app.models.invoice import Invoice
from app.models.order import Order
from app.models.order_item import OrderItem
from app.models.restaurant_settings import RestaurantSettings
from app.models.table import Table
from app.models.table_session import TableSession
from app.schemas.billing import BillQuoteOut, MethodQuote, PaymentOut
from app.schemas.invoice import InvoiceLine, InvoiceOut
from app.services import table_session_service as tss
from app.services.audit import audit
from app.services.fiscal import submit_invoice
from app.services.invoice_service import create_invoice
from app.services.payments import get_provider
from app.utils.enums import ACTIVE_STATUSES
from app.utils.media import media_url
from app.utils.money import money, money_str

ZERO = Decimal("0.00")


# ------------------------------------------------------------------ amounts
def compute(subtotal: Decimal, discount: Decimal, tax_pct: Decimal, sc_pct: Decimal, tip: Decimal = ZERO) -> dict:
    """Tax and service charge apply to the amount AFTER discount. Tip is never taxed."""
    taxable = money(subtotal - discount)
    tax = money(taxable * tax_pct / Decimal("100"))
    sc = money(taxable * sc_pct / Decimal("100"))
    return {"taxable": taxable, "tax": tax, "service_charge": sc,
            "total": money(taxable + tax + sc), "grand_total": money(taxable + tax + sc + tip)}


async def _lines(db: AsyncSession, table_session_id: int) -> list[InvoiceLine]:
    rows = (await db.execute(
        select(OrderItem.name_snapshot, OrderItem.price_snapshot, func.sum(OrderItem.quantity), func.sum(OrderItem.line_total))
        .join(Order, Order.id == OrderItem.order_id)
        .where(Order.table_session_id == table_session_id, Order.status != "cancelled")
        .group_by(OrderItem.name_snapshot, OrderItem.price_snapshot)
        .order_by(OrderItem.name_snapshot))).all()
    return [InvoiceLine(name=n, price=money_str(p), quantity=int(q), line_total=money_str(t)) for n, p, q, t in rows]


async def _order_figures(db: AsyncSession, table_session_id: int) -> tuple[Decimal, int, int]:
    """(subtotal of non-cancelled orders, their count, how many are still in the kitchen)"""
    active = [s.value for s in ACTIVE_STATUSES]
    sub, n, unserved = (await db.execute(
        select(func.coalesce(func.sum(Order.subtotal), 0), func.count(),
               func.count().filter(Order.status.in_(active)))
        .where(Order.table_session_id == table_session_id, Order.status != "cancelled"))).one()
    return money(Decimal(sub)), int(n), int(unserved)


async def _settings(db: AsyncSession) -> RestaurantSettings:
    s = await db.get(RestaurantSettings, 1)
    if not s:
        s = RestaurantSettings(id=1, restaurant_name="TableTap"); db.add(s); await db.flush()
    return s


async def _bill_for(db: AsyncSession, table_session_id: int, *, create: bool, lock: bool = False) -> Bill | None:
    q = select(Bill).where(Bill.table_session_id == table_session_id)
    if lock:
        q = q.with_for_update().execution_options(populate_existing=True)
    bill = (await db.execute(q)).scalar_one_or_none()
    if not bill and create:
        bill = Bill(table_session_id=table_session_id, status="open")
        db.add(bill)
        try:
            await db.flush()
        except IntegrityError:
            await db.rollback()
            raise AppException(409, "CONFLICT", "Please retry")
    return bill


async def enabled_methods(db: AsyncSession) -> list[PaymentMethod]:
    return list((await db.execute(select(PaymentMethod).where(PaymentMethod.is_enabled == True)  # noqa: E712
                                  .order_by(PaymentMethod.sort_order, PaymentMethod.code))).scalars().all())


# ------------------------------------------------------------------ quote
async def quote(db: AsyncSession, table: Table) -> BillQuoteOut:
    ts = await tss.get_open_session(db, table.id)
    if not ts:
        raise AppException(409, "TABLE_NOT_OPEN", "This table is not open", {"table_no": table.table_no})
    subtotal, n_orders, unserved = await _order_figures(db, ts.id)
    bill = await _bill_for(db, ts.id, create=False)
    discount = money(bill.discount_amount) if bill else ZERO
    s = await _settings(db)
    methods = await enabled_methods(db)
    quotes = []
    for m in methods:
        c = compute(subtotal, min(discount, subtotal), Decimal(m.tax_percent), Decimal(s.service_charge_percent))
        quotes.append(MethodQuote(method=m.code, label=m.label, kind=m.kind, tax_percent=money_str(m.tax_percent),
                                  tax=money_str(c["tax"]), service_charge_percent=money_str(s.service_charge_percent),
                                  service_charge=money_str(c["service_charge"]), total=money_str(c["total"])))
    blockers = []
    if n_orders == 0: blockers.append("NOTHING_TO_BILL")
    if unserved: blockers.append("ORDERS_NOT_SERVED")
    if discount > subtotal: blockers.append("DISCOUNT_TOO_LARGE")
    if not methods: blockers.append("NO_PAYMENT_METHOD")
    return BillQuoteOut(
        table_no=table.table_no, table_session_id=ts.id, bill_id=bill.id if bill else None,
        status=bill.status if bill else "open", lines=await _lines(db, ts.id), subtotal=money_str(subtotal),
        discount_amount=money_str(discount), discount_reason=bill.discount_reason if bill else None,
        unserved_orders=unserved, can_pay=not blockers, blockers=blockers, quotes=quotes)


# ------------------------------------------------------------------ discount
async def set_discount(db: AsyncSession, table: Table, staff_id: int, amount: Decimal, reason: str | None) -> BillQuoteOut:
    ts = await tss.get_open_session(db, table.id)
    if not ts:
        raise AppException(409, "TABLE_NOT_OPEN", "This table is not open")
    amount = money(amount)
    subtotal, _, _ = await _order_figures(db, ts.id)
    if amount > subtotal:
        raise AppException(422, "VALIDATION_ERROR", "Discount is larger than the bill",
                           {"fields": [{"field": "amount", "message": f"max {money_str(subtotal)}"}]})
    if amount > 0 and not (reason and reason.strip()):
        raise AppException(422, "VALIDATION_ERROR", "A reason is required",
                           {"fields": [{"field": "reason", "message": "required when a discount is given"}]})
    bill = await _bill_for(db, ts.id, create=True, lock=True)
    old = bill.discount_amount
    bill.discount_amount = amount
    bill.discount_reason = reason.strip() if amount > 0 and reason else None
    bill.discount_by_staff_id = staff_id
    audit(db, staff_id, "bill.discount", f"table:{table.table_no}", old=str(old), new=str(amount), reason=bill.discount_reason)
    await db.commit()
    return await quote(db, table)


# ------------------------------------------------------------------ pay
async def _payment_out(db: AsyncSession, p: Payment, bill: Bill, change: Decimal | None = None, redirect: str | None = None) -> PaymentOut:
    inv = (await db.execute(select(Invoice).where(Invoice.bill_id == bill.id))).scalar_one_or_none()
    return PaymentOut(payment_id=p.id, bill_id=bill.id, status=p.status, method=p.method_code, amount=money_str(p.amount),
                      tip=money_str(bill.tip), invoice_no=inv.invoice_no if inv else None,
                      change_due=money_str(change) if change is not None else None, redirect_url=redirect)


async def pay(db: AsyncSession, table: Table, staff_id: int, *, method_code: str, tip: Decimal,
              tendered: Decimal | None, idempotency_key: str | None) -> tuple[PaymentOut, dict | None]:
    """Settle the table's bill in ONE transaction: payment, frozen amounts, invoice, table close.
    Returns (result, event) where event is the WebSocket payload to broadcast (None on a replay)."""
    scoped = f"{staff_id}:{idempotency_key}" if idempotency_key else None
    if scoped:
        prev = (await db.execute(select(Payment).where(Payment.idempotency_key == scoped))).scalar_one_or_none()
        if prev:
            return await _payment_out(db, prev, await db.get(Bill, prev.bill_id)), None

    ts = await tss.get_open_session(db, table.id)
    if not ts:
        raise AppException(409, "TABLE_NOT_OPEN", "This table is not open (already paid or closed?)", {"table_no": table.table_no})
    # serialise everything that touches this sitting; re-read the row so a concurrent payment is seen
    locked = (await db.execute(select(TableSession).where(TableSession.id == ts.id).with_for_update()
                               .execution_options(populate_existing=True))).scalar_one()
    if locked.status != "open":
        raise AppException(409, "TABLE_NOT_OPEN", "This table is not open (already paid or closed?)", {"table_no": table.table_no})

    method = await db.get(PaymentMethod, method_code)
    if not method or not method.is_enabled:
        raise AppException(409, "METHOD_UNAVAILABLE", "This payment method is not available", {"method": method_code})
    provider = get_provider(method)

    subtotal, n_orders, unserved = await _order_figures(db, ts.id)
    if n_orders == 0:
        raise AppException(409, "NOTHING_TO_BILL", "There are no orders to bill; just close the table")
    if unserved:
        raise AppException(409, "ORDERS_NOT_SERVED", "Serve or cancel the orders still in the kitchen first", {"unserved_orders": unserved})
    bill = await _bill_for(db, ts.id, create=True, lock=True)
    if bill.status != "open":
        raise AppException(409, "BILL_NOT_OPEN", "This bill is already settled")
    if bill.discount_amount > subtotal:
        raise AppException(409, "DISCOUNT_TOO_LARGE", "The discount is larger than the bill; fix it first")

    s = await _settings(db)
    tip = money(tip)
    c = compute(subtotal, money(bill.discount_amount), Decimal(method.tax_percent), Decimal(s.service_charge_percent), tip)
    due = c["grand_total"]
    change = None
    if tendered is not None:
        if money(tendered) < due:
            raise AppException(422, "VALIDATION_ERROR", "Amount handed over is less than the bill",
                               {"fields": [{"field": "amount_tendered", "message": f"at least {money_str(due)}"}]})
        change = money(tendered) - due

    result = await provider.charge(method=method, amount=due, bill_id=bill.id)
    payment = Payment(bill_id=bill.id, method_code=method.code, amount=due, status=result.status,
                      provider_ref=result.provider_ref, idempotency_key=scoped, created_by_staff_id=staff_id)
    db.add(payment)
    if result.status != "succeeded":      # online providers: the bill stays open until the gateway confirms
        await db.commit(); await db.refresh(payment)
        return await _payment_out(db, payment, bill, redirect=result.redirect_url), None

    bill.status, bill.paid_at, bill.paid_by_staff_id = "paid", datetime.now(timezone.utc), staff_id
    bill.subtotal, bill.tax_percent, bill.tax = subtotal, money(method.tax_percent), c["tax"]
    bill.service_charge_percent, bill.service_charge = money(s.service_charge_percent), c["service_charge"]
    bill.tip, bill.total, bill.method_code = tip, due, method.code
    await db.flush()
    inv = await create_invoice(db, bill_id=bill.id)
    fiscal = await submit_invoice(invoice_no=inv.invoice_no, total=money_str(due), tax=money_str(c["tax"]), issued_at=datetime.now(timezone.utc).isoformat())
    inv.fiscal_status, inv.fiscal_ref = fiscal.status, fiscal.ref
    locked.status, locked.closed_at, locked.closed_by_staff_id, locked.close_reason = "closed", datetime.now(timezone.utc), staff_id, "billed"
    audit(db, staff_id, "bill.paid", f"table:{table.table_no}", bill=bill.id, invoice=inv.invoice_no, method=method.code,
          total=str(due), tip=str(tip), discount=str(bill.discount_amount))
    table_no, bill_id, invoice_no, session_id = table.table_no, bill.id, inv.invoice_no, ts.id
    await db.commit()
    await db.refresh(payment)
    event = {"event": "bill.paid", "data": {"table_no": table_no, "bill_id": bill_id, "invoice_no": invoice_no,
                                            "total": money_str(due), "method": method.code, "session_id": session_id}}
    return await _payment_out(db, payment, bill, change=change), event


# ------------------------------------------------------------------ void
async def void_bill(db: AsyncSession, bill_id: int, staff_id: int, reason: str) -> Bill:
    bill = (await db.execute(select(Bill).where(Bill.id == bill_id).with_for_update()
                             .execution_options(populate_existing=True))).scalar_one_or_none()
    if not bill:
        raise AppException(404, "NOT_FOUND", "Bill not found")
    if bill.status != "paid":
        raise AppException(409, "BILL_NOT_PAID", "Only a paid bill can be voided", {"status": bill.status})
    payments = (await db.execute(select(Payment).where(Payment.bill_id == bill.id, Payment.status == "succeeded"))).scalars().all()
    for p in payments:
        m = await db.get(PaymentMethod, p.method_code)
        await get_provider(m).refund(method=m, amount=p.amount, provider_ref=p.provider_ref)
        p.status = "refunded"
    now = datetime.now(timezone.utc)
    bill.status, bill.voided_at, bill.void_reason, bill.voided_by_staff_id = "void", now, reason.strip(), staff_id
    inv = (await db.execute(select(Invoice).where(Invoice.bill_id == bill.id))).scalar_one_or_none()
    if inv:
        inv.voided_at, inv.void_reason = now, reason.strip()   # the number stays used, never reissued
    audit(db, staff_id, "bill.void", f"bill:{bill.id}", reason=reason.strip(), total=str(bill.total))
    await db.commit()
    return bill


# ------------------------------------------------------------------ invoice document
async def bill_invoice(db: AsyncSession, inv: Invoice) -> InvoiceOut:
    bill = await db.get(Bill, inv.bill_id)
    ts = await db.get(TableSession, bill.table_session_id)
    table = await db.get(Table, ts.table_id)
    s = await db.get(RestaurantSettings, 1)
    method = await db.get(PaymentMethod, bill.method_code) if bill.method_code else None
    return InvoiceOut(
        invoice_no=inv.invoice_no, bill_id=bill.id, table_no=table.table_no, issued_at=inv.issued_at.isoformat(),
        status="void" if inv.voided_at else "issued", restaurant_name=s.restaurant_name if s else "TableTap",
        logo_url=media_url(s.logo_url) if s else None, lines=await _lines(db, ts.id), subtotal=money_str(bill.subtotal),
        discount_amount=money_str(bill.discount_amount), discount_reason=bill.discount_reason,
        tax_percent=money_str(bill.tax_percent), tax=money_str(bill.tax),
        service_charge_percent=money_str(bill.service_charge_percent), service_charge=money_str(bill.service_charge),
        tip=money_str(bill.tip), total=money_str(bill.total), payment_method=method.label if method else None,
        fiscal_status=inv.fiscal_status, fiscal_ref=inv.fiscal_ref, void_reason=inv.void_reason)
