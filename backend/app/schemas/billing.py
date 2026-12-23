from pydantic import BaseModel, Field

from app.schemas.invoice import InvoiceLine


class MethodQuote(BaseModel):
    method: str
    label: str
    kind: str
    tax_percent: str
    tax: str
    service_charge_percent: str
    service_charge: str
    total: str                      # what the guest pays with this method, before any tip


class BillQuoteOut(BaseModel):
    table_no: int
    table_session_id: int
    bill_id: int | None
    status: str                     # open | paid | void
    lines: list[InvoiceLine]
    subtotal: str
    discount_amount: str
    discount_reason: str | None
    unserved_orders: int            # new / preparing / ready: must be served or cancelled before paying
    can_pay: bool
    blockers: list[str]             # e.g. ["ORDERS_NOT_SERVED"], ["NOTHING_TO_BILL"]
    quotes: list[MethodQuote]       # one per enabled payment method


class PayIn(BaseModel):
    method: str = Field(min_length=2, max_length=20)
    tip: float = Field(default=0, ge=0, le=1_000_000)
    amount_tendered: float | None = Field(default=None, gt=0, le=100_000_000)   # cash handed over, for change
    idempotency_key: str | None = Field(default=None, pattern=r"^[A-Za-z0-9._:-]{1,64}$")


class PaymentOut(BaseModel):
    payment_id: int
    bill_id: int
    status: str                     # succeeded | pending | failed
    method: str
    amount: str                     # total paid, tip included
    tip: str
    invoice_no: str | None
    change_due: str | None = None
    redirect_url: str | None = None


class DiscountIn(BaseModel):
    amount: float = Field(ge=0, le=9_999_999.99)     # 0 removes the discount
    reason: str | None = Field(default=None, max_length=200)


class VoidIn(BaseModel):
    reason: str = Field(min_length=3, max_length=200)


class PaymentMethodOut(BaseModel):
    code: str
    label: str
    kind: str
    provider: str
    tax_percent: str
    is_enabled: bool
    sort_order: int


class PaymentMethodIn(BaseModel):
    code: str = Field(pattern=r"^[a-z0-9_]{2,20}$")
    label: str = Field(min_length=1, max_length=60)
    kind: str = Field(default="manual", pattern=r"^(manual|online)$")
    provider: str = Field(default="manual", min_length=1, max_length=30)
    tax_percent: float = Field(ge=0, le=100)
    is_enabled: bool = False
    sort_order: int = Field(default=0, ge=-1000, le=1000)


class PaymentMethodPatch(BaseModel):
    label: str | None = Field(default=None, min_length=1, max_length=60)
    tax_percent: float | None = Field(default=None, ge=0, le=100)
    is_enabled: bool | None = None
    sort_order: int | None = Field(default=None, ge=-1000, le=1000)
