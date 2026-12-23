from pydantic import BaseModel

class MenuItemOut(BaseModel):
    id: int
    name: str
    description: str | None
    price: str           # "590.00"
    image_url: str | None
    is_available: bool
    sort_order: int

class CategoryOut(BaseModel):
    id: int
    name: str
    sort_order: int
    items: list[MenuItemOut]

class RestaurantHeader(BaseModel):
    name: str
    logo_url: str | None

class MenuResponse(BaseModel):
    restaurant: RestaurantHeader
    categories: list[CategoryOut]