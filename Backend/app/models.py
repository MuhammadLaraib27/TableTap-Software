# app/models.py

from datetime import datetime
from decimal import Decimal
from sqlalchemy import String, Boolean, Integer, Numeric, DateTime, ForeignKey, func, CheckConstraint
from sqlalchemy.orm import Mapped, relationship, mapped_column
from app.core.database import Base

class RestaurantTable(Base):

    __tablename__ = "tables"

    id: Mapped[int] = mapped_column(primary_key = True)
    label: Mapped[str] = mapped_column(String(50), unique = True, nullable = False)
    token: Mapped[str] = mapped_column(String(128), unique = True, index = True, nullable = False)
    is_active: Mapped[bool] = mapped_column(Boolean, default = True, nullable = False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone = True), server_default = func.now(), nullable = False)


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(primary_key = True)
    name: Mapped[str] = mapped_column(String(100), unique = True, nullable = False)
    sort_order: Mapped[int] = mapped_column(Integer, default = 0, nullable = False)
    is_active: Mapped[bool] = mapped_column(Boolean, default = True, nullable = False)


class MenuItem(Base):
    __tablename__ = "menu_items"

    id: Mapped[int] = mapped_column(primary_key = True)
    name: Mapped[str] = mapped_column(String(100), nullable = False)
    description: Mapped[str|None] = mapped_column(String(300), nullable = True)
    is_available: Mapped[bool] = mapped_column(Boolean, default = True, nullable = False)
    price: Mapped[Decimal] = mapped_column( Numeric(10, 2), nullable = False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone = True), server_default = func.now(), nullable = False)
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id", ondelete="RESTRICT"), index=True, nullable=False)


class OrderItem(Base):

    __tablename__ = "order_items"

    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_order_items_quantity_positive"),
        )
    id: Mapped[int] = mapped_column(primary_key = True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete = "CASCADE"), index = True, nullable = False)
    menu_item_id: Mapped[int] = mapped_column(ForeignKey("menu_items.id", ondelete = "RESTRICT"), index = True, nullable = False)
    quantity: Mapped[int] = mapped_column(Integer, default = 1, nullable = False)
    price_at_order: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable = False)
    order: Mapped["Order"] = relationship("Order", back_populates = "items")
    menu_item: Mapped["MenuItem"] =relationship("MenuItem")
    
class Order(Base):
    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(primary_key = True)
    table_id: Mapped[int] = mapped_column(ForeignKey("tables.id", ondelete = "RESTRICT"), index = True, nullable= False )
    status: Mapped[str] = mapped_column(String(32), default = "placed", index = True, nullable = False)
    total_amount: Mapped[Decimal] = mapped_column( Numeric(10, 2), nullable = False)
    idempotency_key: Mapped[str | None] = mapped_column(String(256), unique = True, nullable = True)
    notes: Mapped[str|None] = mapped_column(String(500), nullable = True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone = True), server_default = func.now(), nullable = False)

    items: Mapped[list["OrderItem"]] = relationship(
            "OrderItem",
            back_populates="order",
            cascade="all, delete-orphan",
        )


class StaffUser(Base):
    __tablename__ = "staff_users"

    id: Mapped[int] = mapped_column(primary_key = True)
    username: Mapped[str] = mapped_column(String(32), unique = True, nullable =False)
    password_hash: Mapped[str] = mapped_column(String(256), nullable = False)
    role: Mapped[str] = mapped_column(String(32),default = "kitchen", nullable = False)
    is_active: Mapped[bool] = mapped_column(Boolean, default = True, nullable = False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone = True), server_default = func.now(), nullable = False)
