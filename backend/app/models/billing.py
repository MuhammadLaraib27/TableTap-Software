from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.db.base import Base


class PaymentMethod(Base):
    """How a guest can pay. The tax rate belongs to the METHOD (in Sindh it differs between
    cash and card/wallet/QR) and is edited by the admin: changing a rate needs no deploy.
    Adding an online method later = a row here + a provider class (see services/payments.py)."""
    __tablename__ = "payment_methods"
    __table_args__ = (
        CheckConstraint("kind IN ('manual','online')", name="ck_pm_kind"),
        CheckConstraint("tax_percent >= 0 AND tax_percent <= 100", name="ck_pm_tax_range"),
    )
    code: Mapped[str] = mapped_column(String(20), primary_key=True)
    label: Mapped[str] = mapped_column(String(60))
    kind: Mapped[str] = mapped_column(String(10), default="manual")      # manual: staff records it | online: gateway
    provider: Mapped[str] = mapped_column(String(30), default="manual")  # key in the provider registry
    tax_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0.00"))
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)


class Bill(Base):
    """One per table sitting. Amounts are frozen when it is paid."""
    __tablename__ = "bills"
    __table_args__ = (
        CheckConstraint("status IN ('open','paid','void')", name="ck_bill_status"),
        CheckConstraint("discount_amount >= 0 AND tip >= 0", name="ck_bill_non_negative"),
        CheckConstraint("status = 'open' OR total = subtotal - discount_amount + tax + service_charge + tip",
                        name="ck_bill_total_consistency"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    table_session_id: Mapped[int] = mapped_column(Integer, ForeignKey("table_sessions.id"), unique=True)
    status: Mapped[str] = mapped_column(String(10), default="open", index=True)
    discount_amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0.00"))
    discount_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    discount_by_staff_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    subtotal: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0.00"))
    tax_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0.00"))
    tax: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0.00"))
    service_charge_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0.00"))
    service_charge: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0.00"))
    tip: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0.00"))
    total: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0.00"))
    method_code: Mapped[str | None] = mapped_column(String(20), ForeignKey("payment_methods.code"), nullable=True)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    paid_by_staff_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    void_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    voided_by_staff_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Payment(Base):
    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_payment_amount_positive"),
        CheckConstraint("status IN ('pending','succeeded','failed','refunded')", name="ck_payment_status"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bill_id: Mapped[int] = mapped_column(Integer, ForeignKey("bills.id"), index=True)
    method_code: Mapped[str] = mapped_column(String(20), ForeignKey("payment_methods.code"))
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    status: Mapped[str] = mapped_column(String(12), default="succeeded")
    provider_ref: Mapped[str | None] = mapped_column(String(100), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(100), unique=True, nullable=True)
    created_by_staff_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
