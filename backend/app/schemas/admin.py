from pydantic import BaseModel, Field

class CategoryIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    sort_order: int = Field(default=0, ge=-100000, le=100000)
    is_active: bool = True

class CategoryPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    sort_order: int | None = Field(default=None, ge=-100000, le=100000)
    is_active: bool | None = None

class CategoryAdminOut(BaseModel):
    id: int
    name: str
    sort_order: int
    is_active: bool

class MenuItemIn(BaseModel):
    category_id: int
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    price: float = Field(gt=0, le=9_999_999.99)
    image_url: str | None = Field(default=None, max_length=300)
    is_available: bool = True
    is_active: bool = True
    sort_order: int = Field(default=0, ge=-100000, le=100000)

class MenuItemPatch(BaseModel):
    category_id: int | None = None
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    price: float | None = Field(default=None, gt=0, le=9_999_999.99)
    image_url: str | None = Field(default=None, max_length=300)
    is_available: bool | None = None
    is_active: bool | None = None
    sort_order: int | None = Field(default=None, ge=-100000, le=100000)

class MenuItemAdminOut(BaseModel):
    id: int
    category_id: int
    name: str
    description: str | None
    price: str
    image_url: str | None
    is_available: bool
    is_active: bool
    sort_order: int

class AvailabilityIn(BaseModel):
    is_available: bool

class TableIn(BaseModel):
    table_no: int = Field(gt=0, le=9999)

class TableAdminOut(BaseModel):
    id: int
    table_no: int
    is_active: bool

class TableActivePatch(BaseModel):
    is_active: bool

class StaffIn(BaseModel):
    username: str = Field(min_length=3, max_length=60, pattern=r"^[A-Za-z0-9._-]+$")
    password: str = Field(min_length=8, max_length=128)
    role: str = Field(pattern=r"^(admin|kitchen|waiter)$")

class StaffPatch(BaseModel):
    role: str | None = Field(default=None, pattern=r"^(admin|kitchen|waiter)$")
    password: str | None = Field(default=None, min_length=8, max_length=128)
    is_active: bool | None = None

class StaffAdminOut(BaseModel):
    id: int
    username: str
    role: str
    is_active: bool

class ImageUploadOut(BaseModel):
    image_url: str


def non_null_patch(body: BaseModel, nullable: tuple[str, ...] = ()) -> dict:
    """model_dump(exclude_unset) but an explicit JSON null on a NOT NULL column is a 422,
    not a database crash."""
    from app.core.errors import AppException
    data = body.model_dump(exclude_unset=True)
    bad = [k for k, v in data.items() if v is None and k not in nullable]
    if bad:
        raise AppException(422, "VALIDATION_ERROR", "Fields cannot be null",
                           {"fields": [{"field": k, "message": "cannot be null"} for k in bad]})
    return data
