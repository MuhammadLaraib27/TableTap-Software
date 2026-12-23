import json
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog

log = logging.getLogger("tabletap.audit")


def audit(db: AsyncSession, staff_id: int | None, action: str, target: str | None = None, **detail) -> None:
    """Queue an audit row in the caller's transaction (it commits together with the change)."""
    text = json.dumps(detail, default=str, ensure_ascii=False) if detail else None
    db.add(AuditLog(staff_id=staff_id, action=action, target=target, detail=text))
    log.info("audit staff=%s action=%s target=%s %s", staff_id, action, target, text or "")
