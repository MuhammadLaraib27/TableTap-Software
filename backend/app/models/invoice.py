from datetime import datetime
from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func
from app.db.base import Base


class Invoice(Base):
    """An invoice belongs to a paid BILL (bill_id). Per-order invoices (order_id) are only kept for older data."""
    __tablename__ = "invoices"
    __table_args__ = (CheckConstraint("order_id IS NOT NULL OR bill_id IS NOT NULL", name="ck_invoice_has_owner"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("orders.id"), unique=True, nullable=True)
    bill_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("bills.id"), unique=True, nullable=True)
    invoice_no: Mapped[str] = mapped_column(String(24), unique=True, index=True)
    share_token: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Tax-authority submission (see services/fiscal.py). 'not_configured' until an integration exists.
    fiscal_status: Mapped[str] = mapped_column(String(20), default="not_configured")
    fiscal_ref: Mapped[str | None] = mapped_column(String(100), nullable=True)
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    void_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
