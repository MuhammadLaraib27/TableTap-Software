from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_db, require_role
from app.models.restaurant_settings import RestaurantSettings
from app.schemas.admin import non_null_patch
from app.schemas.settings import SettingsOut, SettingsPatchIn
from app.services.audit import audit
from app.utils.media import media_url
from app.utils.money import money, money_str

router = APIRouter(prefix="/api/v1/admin/settings", tags=["admin-settings"],
                   dependencies=[Depends(require_role("admin"))])


def _out(s: RestaurantSettings) -> SettingsOut:
    return SettingsOut(restaurant_name=s.restaurant_name, logo_url=media_url(s.logo_url),
                       tax_percent=money_str(s.tax_percent), service_charge_percent=money_str(s.service_charge_percent),
                       updated_at=s.updated_at.isoformat())


async def _get_or_create(db) -> RestaurantSettings:
    s = await db.get(RestaurantSettings, 1)
    if not s:
        s = RestaurantSettings(id=1); db.add(s); await db.flush(); await db.refresh(s)
    return s


@router.get("", response_model=SettingsOut)
async def get_settings(db: AsyncSession = Depends(get_db)):
    s = await _get_or_create(db)
    await db.commit()
    return _out(s)


@router.patch("", response_model=SettingsOut)
async def patch_settings(body: SettingsPatchIn, staff=Depends(require_role("admin")), db: AsyncSession = Depends(get_db)):
    s = await _get_or_create(db)
    data = non_null_patch(body, nullable=("logo_url",))
    old = {"tax_percent": str(s.tax_percent), "service_charge_percent": str(s.service_charge_percent)}
    if "tax_percent" in data: s.tax_percent = money(data.pop("tax_percent"))
    if "service_charge_percent" in data: s.service_charge_percent = money(data.pop("service_charge_percent"))
    for k, v in data.items(): setattr(s, k, v)
    audit(db, staff.id, "settings.update", "settings", old=old,
          new={"tax_percent": str(s.tax_percent), "service_charge_percent": str(s.service_charge_percent)},
          other=sorted(data))
    await db.commit(); await db.refresh(s)
    return _out(s)
