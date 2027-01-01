"""Index approved retailers' public product feeds (/products.json, allowed by robots.txt).

The index only finds candidates. Facts shown to users always come from the product page itself.
"""
import json
import re
from datetime import UTC, datetime

from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ProviderError
from app.models import CatalogItem, Retailer
from app.services import taxonomy as tx
from app.services.extraction.fetcher import SafeFetcher
from app.services.extraction.parser import plain
from app.services.normalization import canonical_url, parse_price

PAGES = 4  # up to 1,000 newest products per retailer and run


def to_row(p: dict, host: str, retailer_id, now: datetime) -> dict | None:
    handle, title = p.get("handle"), (p.get("title") or "").strip()
    if not title or not re.fullmatch(r"[\w%.-]+", handle or ""):
        return None
    tags = p.get("tags") or []
    tags = tags if isinstance(tags, list) else str(tags).split(",")
    meta = f"{p.get('product_type') or ''} {p.get('vendor') or ''} {' '.join(map(str, tags[:40]))}"
    desc = plain(p.get("body_html") or "")[:600]
    vs = p.get("variants") or []
    prices = [v for v in (parse_price(x.get("price")) for x in vs) if v]
    avail = [x.get("available") for x in vs if x.get("available") is not None]
    opts = " ".join(str(v) for o in p.get("options") or [] if "colo" in str(o.get("name", "")).lower() for v in o.get("values", []))
    return dict(url=canonical_url(f"https://{host}/products/{handle}"), retailer_id=retailer_id, title=title[:500],
                category=tx.find_category(title) or tx.find_category(str(p.get("product_type") or "")) or tx.find_category(desc),
                gender=tx.find_gender(title) or tx.find_gender(meta), color=tx.find_color(title) or tx.find_color(opts) or tx.find_color(desc),
                price=min(prices) if prices else None, available=any(avail) if avail else None,
                search_text=f"{title} {meta} {opts} {desc}"[:3000].lower(), indexed_at=now)


async def index_retailer(db: AsyncSession, r: Retailer, fetcher: SafeFetcher) -> int:
    now, host, n = datetime.now(UTC), r.provider_metadata.get("host") or r.domain, 0
    err = None
    try:
        for page in range(1, PAGES + 1):
            res = await fetcher.fetch(f"https://{host}/products.json?limit=250&page={page}")
            try:
                items = json.loads(res.body)["products"]
            except (json.JSONDecodeError, KeyError, TypeError) as e:
                raise ProviderError("no_product_feed", r.domain) from e
            host = res.url.split("/")[2]
            rows = {x["url"]: x for p in items if (x := to_row(p, host, r.id, now))}
            if rows:
                st = insert(CatalogItem).values(list(rows.values()))
                await db.execute(st.on_conflict_do_update(index_elements=["url"], set_={
                    c: st.excluded[c] for c in ("title", "category", "gender", "color", "price", "available", "search_text", "indexed_at")}))
                n += len(rows)
                await db.commit()
            if len(items) < 250:
                await db.execute(delete(CatalogItem).where(CatalogItem.retailer_id == r.id, CatalogItem.indexed_at < now))
                break
    except ProviderError as e:
        err = e.code
    r.provider_metadata = {**r.provider_metadata, "host": host, "last_error": err, **({"last_indexed_at": now.isoformat()} if n else {})}
    await db.commit()
    return n
