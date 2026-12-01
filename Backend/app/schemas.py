# app/schemas.py

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

OrderStatus = Literal["placed", "preparing", "ready", "served", "cancelled"]
StaffRole = Literal["kitchen", "waiter", "cashier", "admin"]


# --- Tables (QR Lookup) ---


class TableCreate(BaseModel):
    label: str = Field(..., min_length=1, max_length=50)
    token: str = Field(..., min_length=8, max_length=128)
    is_active: bool = True


class TableOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    label: str
    is_active: bool
    created_at: datetime


# --- Categories & Menu Items ---


class CategoryCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    sort_order: int = Field(default=0, ge=0)
    is_active: bool = True


class CategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    sort_order: int
    is_active: bool


class MenuItemCreate(BaseModel):
    category_id: int = Field(..., gt=0)
    name: str = Field(..., min_length=1, max_length=150)
    description: str | None = Field(default=None, max_length=500)
    price: Decimal = Field(..., gt=Decimal("0.00"), max_digits=10, decimal_places=2)
    is_available: bool = True


class MenuItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    category_id: int
    name: str
    description: str | None
    price: Decimal
    is_available: bool
    created_at: datetime


# --- Orders & Order Items ---


class OrderItemCreate(BaseModel):
    menu_item_id: int = Field(..., gt=0)
    quantity: int = Field(..., ge=1, le=100)


class OrderCreate(BaseModel):
    table_token: str = Field(..., min_length=1, max_length=128)
    items: list[OrderItemCreate] = Field(..., min_length=1)
    notes: str | None = Field(default=None, max_length=500)


class OrderStatusUpdate(BaseModel):
    status: OrderStatus


class OrderItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    menu_item_id: int
    quantity: int
    price_at_order: Decimal
    menu_item: MenuItemOut | None = None


class OrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    table_id: int
    status: OrderStatus
    total_amount: Decimal
    idempotency_key: str | None
    notes: str | None
    created_at: datetime
    items: list[OrderItemOut] = []


# --- Staff Users ---


class StaffUserCreate(BaseModel):
    username: str = Field(..., min_length=3, max_length=80)
    password: str = Field(..., min_length=8, max_length=128)
    role: StaffRole = "kitchen"


class StaffUserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    role: StaffRole
    is_active: bool
    created_at: datetime