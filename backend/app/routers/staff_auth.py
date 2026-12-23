from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_db, get_current_staff, get_staff_context, StaffContext
from app.core.errors import AppException
from app.core.rate_limit import limiter
from app.core.security import averify_password
from app.models.staff_user import StaffUser
from app.schemas.auth import StaffLoginRequest, StaffTokenResponse, StaffMeResponse, PasswordChangeIn
from app.services import auth_service
from app.services.audit import audit

router = APIRouter(prefix="/api/v1/staff", tags=["staff-auth"])


@router.post("/login", response_model=StaffTokenResponse)
@limiter.limit("10/minute")
async def login(request: Request, body: StaffLoginRequest, db: AsyncSession = Depends(get_db)):
    ip = request.client.host if request.client else "unknown"
    ua = request.headers.get("User-Agent")
    result = await auth_service.login_staff(
        db, username=body.username, password=body.password, ip=ip, user_agent=ua,
    )
    return StaffTokenResponse(**result)


@router.post("/logout", status_code=204)
async def logout(ctx: StaffContext = Depends(get_staff_context),
                 db: AsyncSession = Depends(get_db)):
    await auth_service.logout_staff(db, jti=ctx.jti)
    return Response(status_code=204)


@router.get("/me", response_model=StaffMeResponse)
async def me(user: StaffUser = Depends(get_current_staff)):
    return StaffMeResponse(
        id=user.id, username=user.username, role=user.role, is_active=user.is_active
    )


@router.post("/me/password", status_code=204)
@limiter.limit("5/minute")
async def change_my_password(request: Request, body: PasswordChangeIn,
                             ctx: StaffContext = Depends(get_staff_context),
                             db: AsyncSession = Depends(get_db)):
    """Staff can change their own password (other devices are signed out)."""
    if not await averify_password(body.current_password, ctx.user.password_hash):
        raise AppException(401, "INVALID_CREDENTIALS", "Current password is wrong")
    audit(db, ctx.user.id, "staff.password_change", f"staff:{ctx.user.id}")
    await auth_service.change_staff_password(db, staff=ctx.user, new_password=body.new_password,
                                             current_jti=ctx.jti)
    return Response(status_code=204)
