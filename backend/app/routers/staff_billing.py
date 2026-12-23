from decimal import Decimal

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_db, require_role
from app.core.errors import AppException
from app.models.billing import PaymentMethod
from app.models.invoice import Invoice
from app.models.staff_user import StaffUser
from app.models.table import Table
from app.schemas.admin import non_null_patch
from app.schemas.billing import (BillQuoteOut, DiscountIn, PayIn, PaymentMethodIn, PaymentMethodOut,
                                 PaymentMethodPatch, PaymentOut, VoidIn)
from app.schemas.invoice import InvoiceOut
from app.services import billing_service as billing
from app.services.audit import audit
from app.services.payments import PROVIDERS
from app.services.ws_manager import ws_manager
from app.utils.money import money, money_str

router = APIRouter(tags=["billing"])
front_of_house = require_role("admin", "waiter")
admin_only = require_role("admin")


def _method_out(m: PaymentMethod) -> PaymentMethodOut:
    return PaymentMethodOut(code=m.code, label=m.label, kind=m.kind, provider=m.provider,
                            tax_percent=money_str(m.tax_percent), is_enabled=m.is_enabled, sort_order=m.sort_order)


async def _table(db: AsyncSession, table_no: int) -> Table:
    t = (await db.execute(select(Table).where(Table.table_no == table_no))).scalar_one_or_none()
    if not t:
        raise AppException(404, "NOT_FOUND", "Table not found")
    return t


# ------------------------------------------------------------------ staff: bill & payment
@router.get("/api/v1/staff/payment-methods", response_model=list[PaymentMethodOut])
async def list_enabled_methods(user: StaffUser = Depends(front_of_house), db: AsyncSession = Depends(get_db)):
    return [_method_out(m) for m in await billing.enabled_methods(db)]


@router.get("/api/v1/staff/tables/{table_no}/bill", response_model=BillQuoteOut)
async def get_bill(table_no: int, user: StaffUser = Depends(front_of_house), db: AsyncSession = Depends(get_db)):
    """What the table owes, with the exact total for EVERY enabled payment method."""
    return await billing.quote(db, await _table(db, table_no))


@router.post("/api/v1/staff/tables/{table_no}/discount", response_model=BillQuoteOut)
async def set_discount(table_no: int, body: DiscountIn, user: StaffUser = Depends(admin_only), db: AsyncSession = Depends(get_db)):
    """Admin only. amount=0 removes the discount; a reason is mandatory otherwise."""
    return await billing.set_discount(db, await _table(db, table_no), user.id, Decimal(str(body.amount)), body.reason)


@router.post("/api/v1/staff/tables/{table_no}/payments", response_model=PaymentOut)
async def pay_bill(table_no: int, body: PayIn, user: StaffUser = Depends(front_of_house), db: AsyncSession = Depends(get_db)):
    """Record payment of the WHOLE bill. On success the invoice is issued and the table closes."""
    table = await _table(db, table_no)
    out, event = await billing.pay(db, table, user.id, method_code=body.method, tip=Decimal(str(body.tip)),
                                   tendered=Decimal(str(body.amount_tendered)) if body.amount_tendered is not None else None,
                                   idempotency_key=body.idempotency_key)
    if event:
        await ws_manager.broadcast(event)
        await ws_manager.broadcast({"event": "table.closed", "data": {"table_no": table_no, "session_id": event["data"]["session_id"], "reason": "billed"}})
    return out


@router.get("/api/v1/staff/invoices/{invoice_no}", response_model=InvoiceOut)
async def staff_invoice(invoice_no: str, user: StaffUser = Depends(front_of_house), db: AsyncSession = Depends(get_db)):
    """The receipt document for printing (bill invoices only)."""
    inv = (await db.execute(select(Invoice).where(Invoice.invoice_no == invoice_no, Invoice.bill_id.is_not(None)))).scalar_one_or_none()
    if not inv:
        raise AppException(404, "NOT_FOUND", "Invoice not found")
    return await billing.bill_invoice(db, inv)


# ------------------------------------------------------------------ admin: void
@router.post("/api/v1/admin/bills/{bill_id}/void")
async def void_bill(bill_id: int, body: VoidIn, user: StaffUser = Depends(admin_only), db: AsyncSession = Depends(get_db)):
    bill = await billing.void_bill(db, bill_id, user.id, body.reason)
    await ws_manager.broadcast({"event": "bill.voided", "data": {"bill_id": bill.id}})
    return {"bill_id": bill.id, "status": bill.status}


# ------------------------------------------------------------------ admin: payment methods
@router.get("/api/v1/admin/payment-methods", response_model=list[PaymentMethodOut])
async def list_methods(user: StaffUser = Depends(admin_only), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(PaymentMethod).order_by(PaymentMethod.sort_order, PaymentMethod.code))).scalars().all()
    return [_method_out(m) for m in rows]


def _check_provider(provider: str, enabling: bool):
    if enabling and provider not in PROVIDERS:
        raise AppException(409, "PROVIDER_NOT_CONFIGURED",
                           f"Provider '{provider}' is not installed on this server, so this method cannot be enabled yet",
                           {"provider": provider})


@router.post("/api/v1/admin/payment-methods", response_model=PaymentMethodOut, status_code=201)
async def create_method(body: PaymentMethodIn, user: StaffUser = Depends(admin_only), db: AsyncSession = Depends(get_db)):
    if body.kind == "manual" and body.provider != "manual":
        raise AppException(422, "VALIDATION_ERROR", "Manual methods use provider 'manual'",
                           {"fields": [{"field": "provider", "message": "must be 'manual'"}]})
    _check_provider(body.provider, body.is_enabled)
    m = PaymentMethod(code=body.code, label=body.label, kind=body.kind, provider=body.provider,
                      tax_percent=money(Decimal(str(body.tax_percent))), is_enabled=body.is_enabled, sort_order=body.sort_order)
    db.add(m)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise AppException(409, "METHOD_EXISTS", "A payment method with this code already exists", {"code": body.code})
    audit(db, user.id, "payment_method.create", f"method:{body.code}", tax=str(m.tax_percent), enabled=m.is_enabled)
    await db.commit(); await db.refresh(m)
    return _method_out(m)


@router.patch("/api/v1/admin/payment-methods/{code}", response_model=PaymentMethodOut)
async def patch_method(code: str, body: PaymentMethodPatch, user: StaffUser = Depends(admin_only), db: AsyncSession = Depends(get_db)):
    """The admin owns the tax rate of every payment method. It applies to bills paid from now on."""
    m = await db.get(PaymentMethod, code)
    if not m:
        raise AppException(404, "NOT_FOUND", "Payment method not found")
    data = non_null_patch(body)
    if data.get("is_enabled") is True:
        _check_provider(m.provider, True)
    if data.get("is_enabled") is False and m.is_enabled:
        others = [x for x in await billing.enabled_methods(db) if x.code != code]
        if not others:
            raise AppException(409, "LAST_METHOD", "At least one payment method must stay enabled")
    old = {"tax_percent": str(m.tax_percent), "is_enabled": m.is_enabled}
    if "tax_percent" in data:
        data["tax_percent"] = money(Decimal(str(data["tax_percent"])))
    for k, v in data.items():
        setattr(m, k, v)
    audit(db, user.id, "payment_method.update", f"method:{code}", old=old, new={k: str(v) for k, v in data.items()})
    await db.commit(); await db.refresh(m)
    return _method_out(m)
