import secrets
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.deps import get_db, require_role
from app.core.errors import AppException
from app.models.table import Table
from app.schemas.admin import TableIn, TableAdminOut, TableActivePatch
from app.services.audit import audit
from app.services.qr_service import generate_qr_png_async

router = APIRouter(prefix="/api/v1/admin/tables", tags=["admin-tables"],
                   dependencies=[Depends(require_role("admin"))])

def _out(t: Table) -> TableAdminOut:
    return TableAdminOut(id=t.id, table_no=t.table_no, is_active=t.is_active)

@router.get("", response_model=list[TableAdminOut])
async def list_tables(db: AsyncSession = Depends(get_db)):
    r = await db.execute(select(Table).order_by(Table.table_no))
    return [_out(t) for t in r.scalars().all()]

@router.post("/qr", response_model=TableAdminOut, status_code=201)
async def create_table_qr(body: TableIn, staff=Depends(require_role("admin")), db: AsyncSession = Depends(get_db)):
    existing = (await db.execute(select(Table).where(Table.table_no == body.table_no))).scalar_one_or_none()
    if existing:
        raise AppException(409, "TABLE_EXISTS", "Table already exists", {"table_no": body.table_no})
    t = Table(table_no=body.table_no, is_active=True)
    db.add(t)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise AppException(409, "TABLE_EXISTS", "Table already exists", {"table_no": body.table_no})
    audit(db, staff.id, "table.create", f"table:{body.table_no}")
    await db.commit(); await db.refresh(t)
    return _out(t)

@router.post("/{table_no}/qr/regenerate", response_model=TableAdminOut)
async def regenerate_qr(table_no: int, staff=Depends(require_role("admin")), db: AsyncSession = Depends(get_db)):
    t = (await db.execute(select(Table).where(Table.table_no == table_no))).scalar_one_or_none()
    if not t: raise AppException(404, "NOT_FOUND", "Table not found")
    t.sig = secrets.token_hex(32)
    t.sig_rotated_at = datetime.now(timezone.utc)
    audit(db, staff.id, "table.qr_regenerate", f"table:{table_no}")
    await db.commit(); await db.refresh(t)
    return _out(t)

@router.get("/{table_no}/qr.png")
async def get_qr(table_no: int, db: AsyncSession = Depends(get_db)):
    t = (await db.execute(select(Table).where(Table.table_no == table_no))).scalar_one_or_none()
    if not t: raise AppException(404, "NOT_FOUND", "Table not found")
    png = await generate_qr_png_async(t.table_no, t.sig)
    return Response(content=png, media_type="image/png",
                    headers={"Content-Disposition": f'inline; filename="table-{table_no}.png"'})

@router.patch("/{table_no}/active", response_model=TableAdminOut)
async def toggle_active(table_no: int, body: TableActivePatch, staff=Depends(require_role("admin")), db: AsyncSession = Depends(get_db)):
    t = (await db.execute(select(Table).where(Table.table_no == table_no))).scalar_one_or_none()
    if not t: raise AppException(404, "NOT_FOUND", "Table not found")
    t.is_active = body.is_active
    audit(db, staff.id, "table.active", f"table:{table_no}", is_active=body.is_active)
    await db.commit(); await db.refresh(t)
    return _out(t)