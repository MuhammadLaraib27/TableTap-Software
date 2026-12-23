from fastapi import APIRouter, Depends
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.deps import get_db, require_role, get_staff_context, StaffContext
from app.core.errors import AppException
from app.core.security import ahash_password
from app.models.staff_user import StaffUser
from app.schemas.admin import StaffIn, StaffPatch, StaffAdminOut, non_null_patch
from app.services.audit import audit
from sqlalchemy.exc import IntegrityError
from app.services import auth_service

router = APIRouter(prefix="/api/v1/admin/staff", tags=["admin-staff"],
                   dependencies=[Depends(require_role("admin"))])

def _out(u: StaffUser) -> StaffAdminOut:
    return StaffAdminOut(id=u.id, username=u.username, role=u.role, is_active=u.is_active)

@router.get("", response_model=list[StaffAdminOut])
async def list_staff(db: AsyncSession = Depends(get_db)):
    r = await db.execute(select(StaffUser).order_by(StaffUser.id))
    return [_out(u) for u in r.scalars().all()]

@router.post("", response_model=StaffAdminOut, status_code=201)
async def create_staff(body: StaffIn, ctx: StaffContext = Depends(get_staff_context), db: AsyncSession = Depends(get_db)):
    u = StaffUser(username=body.username.lower(), password_hash=await ahash_password(body.password),
                  role=body.role, is_active=True)
    db.add(u)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise AppException(409, "USERNAME_TAKEN", "Username already exists")
    audit(db, ctx.user.id, "staff.create", f"staff:{u.id}", username=u.username, role=u.role)
    await db.commit()
    await db.refresh(u)
    return _out(u)


@router.patch("/{uid}", response_model=StaffAdminOut)
async def patch_staff(
    uid: int,
    body: StaffPatch,
    ctx: StaffContext = Depends(get_staff_context),
    db: AsyncSession = Depends(get_db),
):
    if ctx.user.role != "admin":
        raise AppException(403, "FORBIDDEN", "Admin only")

    u = await db.get(StaffUser, uid)
    if not u:
        raise AppException(404, "NOT_FOUND", "Not found")

    data = non_null_patch(body)

    # Self lockout protection
    if uid == ctx.user.id and (
        data.get("is_active") is False or (data.get("role") and data["role"] != "admin")
    ):
        raise AppException(403, "FORBIDDEN", "Cannot disable or demote yourself")

    # Last-admin protection
    if data.get("role") == "kitchen" or data.get("is_active") is False:
        if u.role == "admin":
            n = (await db.execute(
                select(func.count()).select_from(StaffUser).where(
                    StaffUser.role == "admin",
                    StaffUser.is_active == True,
                    StaffUser.id != uid,
                )
            )).scalar() or 0
            if n == 0:
                raise AppException(409, "LAST_ADMIN", "At least one admin must remain")

    # Apply everything in ONE transaction, then revoke sessions (and close WebSockets).
    revoke_all = revoke_others = False
    if "password" in data:
        u.password_hash = await ahash_password(data.pop("password"))
        revoke_others = True
    if "role" in data:
        u.role = data.pop("role")
    if "is_active" in data:
        u.is_active = data.pop("is_active")
        revoke_all = u.is_active is False
    audit(db, ctx.user.id, "staff.update", f"staff:{uid}", fields=sorted(body.model_dump(exclude_unset=True)))
    await db.commit()
    await db.refresh(u)
    if revoke_all:
        await auth_service.revoke_all_sessions(db, staff_id=uid)
    elif revoke_others:
        await auth_service.revoke_other_sessions(db, staff_id=uid, keep_jti=ctx.jti)
    return _out(u)