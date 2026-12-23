from pydantic import BaseModel, Field

class SettingsOut(BaseModel):
    restaurant_name: str
    logo_url: str | None
    tax_percent: str
    service_charge_percent: str
    updated_at: str

class SettingsPatchIn(BaseModel):
    restaurant_name: str | None = Field(default=None, min_length=1, max_length=120)
    logo_url: str | None = Field(default=None, max_length=300)
    tax_percent: float | None = Field(default=None, ge=0, le=100)
    service_charge_percent: float | None = Field(default=None, ge=0, le=100)