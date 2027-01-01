"""Exchange rates per 1 USD. Used only to compare prices; the retailer's own price is always shown."""
from datetime import timedelta
from decimal import Decimal

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import cache_get, cache_set
from app.core.config import get_settings

FALLBACK = {"USD": Decimal("1"), "PKR": Decimal("280"), "AED": Decimal("3.6725")}


class Rates:
    def __init__(self, table: dict[str, Decimal], note: str):
        self.table, self.note = table, note

    def convert(self, amount: Decimal, src: str, dst: str) -> Decimal | None:
        if src == dst:
            return amount
        if src not in self.table or dst not in self.table:
            return None
        return (amount / self.table[src] * self.table[dst]).quantize(Decimal("0.01"))


DEFAULT = Rates(FALLBACK, "Converted with fixed sample rates")


async def load_rates(db: AsyncSession) -> Rates:
    if get_settings().data_mode == "demo":
        return DEFAULT
    c = await cache_get("fx:usd")
    if not c:
        try:
            async with httpx.AsyncClient(timeout=6) as cl:
                d = (await cl.get("https://open.er-api.com/v6/latest/USD")).json()
            c = {"date": d["time_last_update_utc"][:16], "rates": {k: str(d["rates"][k]) for k in ("USD", "PKR", "AED", "GBP", "EUR", "SAR", "INR")}}
            await cache_set("fx:usd", c, timedelta(hours=12))
        except (httpx.HTTPError, KeyError, ValueError):
            return Rates(FALLBACK, "Live exchange rates unavailable, converted with fixed fallback rates")
    from app.services import search
    table = {k: Decimal(v) for k, v in c["rates"].items()}
    search._FX.update(table)
    return Rates(table, f"Converted with rates from exchangerate-api.com, {c['date']}")
