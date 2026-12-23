import secrets
from datetime import datetime
from sqlalchemy import Integer, String, Boolean, DateTime, CheckConstraint
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func
from app.db.base import Base

def _sig(): return secrets.token_hex(32)

class Table(Base):
    __tablename__ = "tables"
    __table_args__ = (CheckConstraint("table_no > 0", name="ck_table_no_positive"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    table_no: Mapped[int] = mapped_column(Integer, unique=True, index=True)
    sig: Mapped[str] = mapped_column(String(64), unique=True, default=_sig)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    sig_rotated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())