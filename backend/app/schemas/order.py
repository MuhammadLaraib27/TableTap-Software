from pydantic import BaseModel, Field

class OrderItemIn(BaseModel):
    menu_item_id: int
    quantity: int = Field(ge=1, le=20)
    note: str | None = Field(default=None, max_length=200)

class OrderCreateIn(BaseModel):
    items: list[OrderItemIn] = Field(min_length=1, max_length=30)

class OrderItemOut(BaseModel):
    id: int
    menu_item_id: int | None
    name: str
    price: str
    quantity: int
    note: str | None
    line_total: str

class StatusHistoryOut(BaseModel):
    from_status: str | None
    to_status: str
    changed_by_staff_id: int | None
    changed_at: str

class OrderOut(BaseModel):
    id: int
    public_id: str
    table_no: int
    table_session_id: int | None = None
    session_id: str | None = None   # only returned to the guest who owns the order
    status: str
    items: list[OrderItemOut]
    subtotal: str
    tax_percent: str
    tax: str
    service_charge_percent: str
    service_charge: str
    total: str
    created_at: str
    updated_at: str
    invoice_no: str | None = None
    status_history: list[StatusHistoryOut] | None = None

class StatusUpdateIn(BaseModel):
    status: str