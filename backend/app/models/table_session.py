from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.db.base import Base


class TableSession(Base):
    """One sitting at a table: opened by staff (or the first QR scan in open_qr mode),
    closed when the bill is settled, manually, or by timeout. Guest tokens are bound to it,
    so closing it instantly invalidates every guest's access (a QR photo becomes useless)."""
    __tablename__ = "table_sessions"
    __table_args__ = (
        # at most ONE open session per table, enforced by the database (race-proof)
        Index("uq_one_open_session_per_table", "table_id", unique=True, postgresql_where=text("status = 'open'")),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    table_id: Mapped[int] = mapped_column(Integer, ForeignKey("tables.id"), index=True)
    status: Mapped[str] = mapped_column(String(10), default="open", index=True)       # open | closed
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    opened_by_staff_id: Mapped[int | None] = mapped_column(Integer, nullable=True)   # None = opened by QR scan
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_by_staff_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    close_reason: Mapped[str | None] = mapped_column(String(20), nullable=True)      # manual | forced | timeout | billed
