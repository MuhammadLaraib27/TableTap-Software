from fastapi import APIRouter, Depends, UploadFile, File
from sqlalchemy.exc import IntegrityError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.deps import get_db, require_role
from app.models.order_item import OrderItem
from app.services.audit import audit
from app.utils.media import media_url
from app.core.errors import AppException
from app.core.config import settings
from app.models.category import Category
from app.models.menu_item import MenuItem
from app.schemas.admin import (CategoryIn, CategoryPatch, CategoryAdminOut,
                                MenuItemIn, MenuItemPatch, MenuItemAdminOut,
                                AvailabilityIn, ImageUploadOut, non_null_patch)
from app.services.image_service import save_image_async, ALLOWED
from app.utils.money import money, money_str

router = APIRouter(prefix="/api/v1/admin", tags=["admin-menu"],
                   dependencies=[Depends(require_role("admin"))])

admin_user = require_role("admin")


def _cat_out(c: Category) -> CategoryAdminOut:
    return CategoryAdminOut(id=c.id, name=c.name, sort_order=c.sort_order, is_active=c.is_active)


# Categories
@router.get("/categories", response_model=list[CategoryAdminOut])
async def list_categories(db: AsyncSession = Depends(get_db)):
    r = await db.execute(select(Category).order_by(Category.sort_order, Category.name))
    return [_cat_out(c) for c in r.scalars().all()]

async def _dup_category(db, name: str, exclude_id: int | None = None):
    q = select(Category.id).where(func.lower(Category.name) == name.lower())
    if exclude_id is not None:
        q = q.where(Category.id != exclude_id)
    if (await db.execute(q)).first():
        raise AppException(409, "CATEGORY_EXISTS", "A category with this name already exists", {"name": name})


@router.post("/categories", response_model=CategoryAdminOut, status_code=201)
async def create_category(body: CategoryIn, staff=Depends(admin_user), db: AsyncSession = Depends(get_db)):
    await _dup_category(db, body.name)
    c = Category(name=body.name, sort_order=body.sort_order, is_active=body.is_active)
    db.add(c)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise AppException(409, "CATEGORY_EXISTS", "A category with this name already exists", {"name": body.name})
    audit(db, staff.id, "category.create", f"category:{c.id}", name=c.name)
    await db.commit(); await db.refresh(c)
    return _cat_out(c)

@router.patch("/categories/{cid}", response_model=CategoryAdminOut)
async def patch_category(cid: int, body: CategoryPatch, staff=Depends(admin_user), db: AsyncSession = Depends(get_db)):
    c = await db.get(Category, cid)
    if not c: raise AppException(404, "NOT_FOUND", "Not found")
    data = non_null_patch(body)
    if "name" in data:
        await _dup_category(db, data["name"], exclude_id=cid)
    for k, v in data.items(): setattr(c, k, v)
    audit(db, staff.id, "category.update", f"category:{cid}", **data)
    await db.commit(); await db.refresh(c)
    return _cat_out(c)

@router.delete("/categories/{cid}", status_code=204)
async def delete_category(cid: int, staff=Depends(admin_user), db: AsyncSession = Depends(get_db)):
    c = await db.get(Category, cid)
    if not c: raise AppException(404, "NOT_FOUND", "Not found")
    n = (await db.execute(select(func.count()).select_from(MenuItem).where(MenuItem.category_id == cid))).scalar() or 0
    if n: raise AppException(409, "CATEGORY_NOT_EMPTY", "Category has items", {"item_count": n})
    audit(db, staff.id, "category.delete", f"category:{cid}", name=c.name)
    await db.delete(c); await db.commit()

# Items
def _item_out(m: MenuItem) -> MenuItemAdminOut:
    return MenuItemAdminOut(id=m.id, category_id=m.category_id, name=m.name, description=m.description,
                            price=money_str(m.price), image_url=media_url(m.image_url), is_available=m.is_available,
                            is_active=m.is_active, sort_order=m.sort_order)

def _store_image_url(v: str | None) -> str | None:
    """Store our own uploads as relative '/media/..' so a domain change cannot break them."""
    base = settings.API_BASE_URL.rstrip("/")
    return v[len(base):] if v and v.startswith(base + "/media/") else v

@router.get("/items", response_model=list[MenuItemAdminOut])
async def list_items(category_id: int | None = None, is_active: bool | None = None,
                     is_available: bool | None = None, db: AsyncSession = Depends(get_db)):
    q = select(MenuItem)
    if category_id is not None: q = q.where(MenuItem.category_id == category_id)
    if is_active is not None: q = q.where(MenuItem.is_active == is_active)
    if is_available is not None: q = q.where(MenuItem.is_available == is_available)
    r = await db.execute(q.order_by(MenuItem.sort_order, MenuItem.name))
    return [_item_out(m) for m in r.scalars().all()]

async def _require_category(db, category_id: int):
    if not await db.get(Category, category_id):
        raise AppException(422, "VALIDATION_ERROR", "Category not found",
                           {"fields": [{"field": "category_id", "message": "invalid"}]})

@router.post("/items", response_model=MenuItemAdminOut, status_code=201)
async def create_item(body: MenuItemIn, staff=Depends(admin_user), db: AsyncSession = Depends(get_db)):
    await _require_category(db, body.category_id)
    m = MenuItem(category_id=body.category_id, name=body.name, description=body.description,
                 price=money(body.price), image_url=_store_image_url(body.image_url),
                 is_available=body.is_available, is_active=body.is_active, sort_order=body.sort_order)
    db.add(m); await db.flush()
    audit(db, staff.id, "item.create", f"item:{m.id}", name=m.name, price=str(m.price))
    await db.commit(); await db.refresh(m)
    return _item_out(m)

@router.patch("/items/{iid}", response_model=MenuItemAdminOut)
async def patch_item(iid: int, body: MenuItemPatch, staff=Depends(admin_user), db: AsyncSession = Depends(get_db)):
    m = await db.get(MenuItem, iid)
    if not m: raise AppException(404, "NOT_FOUND", "Not found")
    data = non_null_patch(body, nullable=("description", "image_url"))
    if "category_id" in data: await _require_category(db, data["category_id"])
    old_price = m.price
    if "price" in data: data["price"] = money(data["price"])
    if "image_url" in data: data["image_url"] = _store_image_url(data["image_url"])
    for k, v in data.items(): setattr(m, k, v)
    if "price" in data:
        audit(db, staff.id, "item.price_change", f"item:{iid}", old=str(old_price), new=str(data["price"]))
    audit(db, staff.id, "item.update", f"item:{iid}", fields=sorted(data))
    await db.commit(); await db.refresh(m)
    return _item_out(m)

@router.patch("/items/{iid}/availability", response_model=MenuItemAdminOut)
async def toggle_availability(iid: int, body: AvailabilityIn, staff=Depends(admin_user), db: AsyncSession = Depends(get_db)):
    m = await db.get(MenuItem, iid)
    if not m: raise AppException(404, "NOT_FOUND", "Not found")
    m.is_available = body.is_available
    audit(db, staff.id, "item.availability", f"item:{iid}", is_available=body.is_available)
    await db.commit(); await db.refresh(m)
    return _item_out(m)

@router.delete("/items/{iid}", status_code=204)
async def delete_item(iid: int, staff=Depends(admin_user), db: AsyncSession = Depends(get_db)):
    m = await db.get(MenuItem, iid)
    if not m: raise AppException(404, "NOT_FOUND", "Not found")
    used = (await db.execute(select(func.count()).select_from(OrderItem).where(OrderItem.menu_item_id == iid))).scalar() or 0
    if used:
        raise AppException(409, "ITEM_IN_USE", "Item appears in past orders; deactivate it instead (is_active=false)",
                           {"order_lines": used})
    audit(db, staff.id, "item.delete", f"item:{iid}", name=m.name)
    await db.delete(m); await db.commit()

@router.post("/uploads/image", response_model=ImageUploadOut)
async def upload_image(file: UploadFile = File(...)):
    if file.content_type not in ALLOWED:
        raise AppException(422, "VALIDATION_ERROR", "Invalid file type",
                           {"fields": [{"field": "file", "message": "jpeg/png/webp only"}]})
    limit = settings.MAX_UPLOAD_MB * 1024 * 1024
    data = await file.read(limit + 1)   # never buffer more than the limit
    if len(data) > limit:
        raise AppException(422, "VALIDATION_ERROR", "File too large",
                           {"fields": [{"field": "file", "message": f"max {settings.MAX_UPLOAD_MB} MB"}]})
    rel = await save_image_async(data)
    return ImageUploadOut(image_url=media_url(rel))
