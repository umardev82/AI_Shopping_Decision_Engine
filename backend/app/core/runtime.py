"""Configuration that admins may change without a deploy (spec rule 9)."""
from typing import Literal

from pydantic import BaseModel, Field, model_validator
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AppConfig


class Weights(BaseModel):
    match: int = Field(40, ge=0, le=100)
    quality: int = Field(35, ge=0, le=100)
    value: int = Field(25, ge=0, le=100)

    @model_validator(mode="after")
    def _nonzero(self):
        if self.match + self.quality + self.value == 0:
            raise ValueError("at least one weight must be above zero")
        return self


Priority = Literal["balanced", "quality", "value", "match"]
PRESETS: dict[str, Weights] = {
    "balanced": Weights(match=40, quality=35, value=25),
    "quality": Weights(match=25, quality=55, value=20),
    "value": Weights(match=25, quality=30, value=45),
    "match": Weights(match=60, quality=25, value=15),
}


class RuntimeConfig(BaseModel):
    tryon_daily_limit: int = Field(3, ge=0, le=50)
    stale_after_min: int = Field(90, ge=5, le=10080)
    offer_ttl_min: int = Field(30, ge=1, le=1440)
    search_ttl_min: int = Field(120, ge=1, le=10080)
    specs_ttl_hours: int = Field(168, ge=1, le=2160)
    max_extract: int = Field(14, ge=3, le=40)
    max_per_retailer: int = Field(5, ge=1, le=20)
    default_weights: Weights = PRESETS["balanced"]


async def load_config(db: AsyncSession) -> RuntimeConfig:
    row = await db.get(AppConfig, "runtime")
    return RuntimeConfig.model_validate(row.value) if row else RuntimeConfig()


async def save_config(db: AsyncSession, cfg: RuntimeConfig) -> None:
    v = cfg.model_dump(mode="json")
    await db.execute(insert(AppConfig).values(key="runtime", value=v).on_conflict_do_update(
        index_elements=["key"], set_={"value": v}))
