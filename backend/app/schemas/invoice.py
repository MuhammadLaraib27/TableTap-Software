from pydantic import BaseModel


class InvoiceLine(BaseModel):
    name: str
    price: str
    quantity: int
    line_total: str


class InvoiceOut(BaseModel):
    invoice_no: str
    order_id: int | None = None          # per-order invoices (older data only)
    public_id: str | None = None
    bill_id: int | None = None           # one invoice per paid bill
    table_no: int
    issued_at: str
    status: str = "issued"               # issued | void
    restaurant_name: str
    logo_url: str | None
    lines: list[InvoiceLine]
    subtotal: str
    discount_amount: str = "0.00"
    discount_reason: str | None = None
    tax_percent: str
    tax: str
    service_charge_percent: str
    service_charge: str
    tip: str = "0.00"
    total: str
    payment_method: str | None = None
    fiscal_status: str | None = None
    fiscal_ref: str | None = None
    void_reason: str | None = None


class ShareOut(BaseModel):
    share_url: str
    share_token: str
