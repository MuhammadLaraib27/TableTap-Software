from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.deps import get_db, require_role
from app.core.errors import AppException
from app.models.billing import Bill
from app.models.invoice import Invoice
from app.models.order import Order
from app.models.restaurant_settings import RestaurantSettings
from app.models.table import Table
from app.models.table_session import TableSession
from app.schemas.common import Paginated
from app.schemas.invoice import InvoiceLine, InvoiceOut
from app.services import billing_service as billing
from app.utils.media import media_url
from app.utils.money import money_str

router = APIRouter(prefix="/api/v1/admin/invoices", tags=["admin-invoices"],
                   dependencies=[Depends(require_role("admin"))])


@router.get("", response_model=Paginated[dict])
async def list_invoices(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
                        db: AsyncSession = Depends(get_db)):
    """Bill invoices and per-order invoices (older data), newest first."""
    total = (await db.execute(select(func.count()).select_from(Invoice))).scalar() or 0
    OrderTable, BillTable = aliased(Table), aliased(Table)
    rows = (await db.execute(
        select(Invoice, Order, Bill, func.coalesce(OrderTable.table_no, BillTable.table_no))
        .outerjoin(Order, Order.id == Invoice.order_id).outerjoin(OrderTable, OrderTable.id == Order.table_id)
        .outerjoin(Bill, Bill.id == Invoice.bill_id).outerjoin(TableSession, TableSession.id == Bill.table_session_id)
        .outerjoin(BillTable, BillTable.id == TableSession.table_id)
        .order_by(Invoice.issued_at.desc(), Invoice.id.desc())
        .offset((page - 1) * page_size).limit(page_size))).all()
    items = []
    for inv, o, b, table_no in rows:
        items.append({
            "invoice_no": inv.invoice_no, "kind": "bill" if b else "order",
            "bill_id": b.id if b else None, "order_id": o.id if o else None,
            "public_id": o.public_id if o else None, "table_no": table_no,
            "status": ("void" if inv.voided_at else "issued") if b else o.status,
            "total": money_str(b.total if b else o.total), "payment_method": b.method_code if b else None,
            "fiscal_status": inv.fiscal_status, "issued_at": inv.issued_at.isoformat()})
    return Paginated[dict](items=items, total=total, page=page, page_size=page_size)


@router.get("/{invoice_no}", response_model=InvoiceOut)
async def get_invoice(invoice_no: str, db: AsyncSession = Depends(get_db)):
    inv = (await db.execute(select(Invoice).where(Invoice.invoice_no == invoice_no))).scalar_one_or_none()
    if not inv:
        raise AppException(404, "NOT_FOUND", "Not found")
    if inv.bill_id:
        return await billing.bill_invoice(db, inv)
    o = await db.get(Order, inv.order_id)
    t = await db.get(Table, o.table_id)
    s = await db.get(RestaurantSettings, 1)
    return InvoiceOut(
        invoice_no=inv.invoice_no, order_id=o.id, public_id=o.public_id, table_no=t.table_no,
        issued_at=inv.issued_at.isoformat(),
        restaurant_name=s.restaurant_name if s else "TableTap", logo_url=media_url(s.logo_url) if s else None,
        lines=[InvoiceLine(name=i.name_snapshot, price=money_str(i.price_snapshot),
                           quantity=i.quantity, line_total=money_str(i.line_total)) for i in o.items],
        subtotal=money_str(o.subtotal), tax_percent=money_str(o.tax_percent), tax=money_str(o.tax),
        service_charge_percent=money_str(o.service_charge_percent),
        service_charge=money_str(o.service_charge), total=money_str(o.total),
    )
