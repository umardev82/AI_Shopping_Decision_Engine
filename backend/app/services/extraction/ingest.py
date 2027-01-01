"""Validate extracted facts, normalize them, and store product, offer and evidence.

This is the only path into the products and offers tables. Models never write to the database.
"""
import json
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import urljoin

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ProviderError
from app.models import Offer, Product, ProductEvidence, Retailer
from app.schemas import OfferOut
from app.services import taxonomy as tx
from app.services.extraction.parser import Extracted
from app.services.extraction.reviews import themes
from app.services.normalization import (
    canonical_url,
    dedupe_key,
    domain_of,
    norm_title,
    normalize_size,
    parse_availability,
    parse_currency,
    parse_price,
)
from app.services.ranking import Item

TLD_COUNTRY = {"pk": "PK", "ae": "AE"}
TRYON_CATEGORIES = {"kurta", "womens_suit", "jacket", "tshirt", "shirt", "trousers", "dress"}


async def get_retailer(db: AsyncSession, domain: str) -> Retailer:
    r = await db.scalar(select(Retailer).where(Retailer.domain == domain))
    if r:
        return r
    await db.execute(insert(Retailer).values(id=uuid.uuid4(), name=domain, domain=domain, policy_status="review", is_demo=False,
                                             provider_metadata={}, country=TLD_COUNTRY.get(domain.rsplit(".", 1)[-1]))
                     .on_conflict_do_nothing(index_elements=["domain"]))
    return await db.scalar(select(Retailer).where(Retailer.domain == domain))


async def reuse_llm_facts(db: AsyncSession, url: str, ex: Extracted, ttl_hours: int) -> None:
    """Descriptions change slowly, so AI-read fields are reused within the specs TTL."""
    since = datetime.now(UTC) - timedelta(hours=ttl_hours)
    rows = (await db.scalars(select(ProductEvidence).join(Offer).where(
        Offer.url == canonical_url(url), ProductEvidence.source_type == "llm", ProductEvidence.captured_at > since))).all()
    for e in rows:
        ex.put(e.field, e.raw_value, "llm", json.loads(e.normalized_value) if e.field == "sizes" and e.normalized_value else None)


async def ingest(db: AsyncSession, page_url: str, ex: Extracted, sponsored: bool = False) -> Offer:
    title = ex.get("title")
    if not ex.is_product or not title:
        raise ProviderError("not_a_product_page", page_url)
    url, now = canonical_url(page_url), datetime.now(UTC)
    retailer = await get_retailer(db, domain_of(url))
    ev: dict[str, tuple[str, str | None, str, float]] = {}

    def keep(name: str, value: str | None):
        f = ex.facts[name]
        ev[name] = (f.raw, value, f.source, f.confidence)

    title = str(title)[:500]
    keep("title", title)
    price = currency = price_raw = None
    if "price" in ex.facts:
        amount, code = ex.get("price")
        price, currency = parse_price(amount), parse_currency(code, str(amount), retailer.country)
        price_raw = ex.facts["price"].raw[:80]
        if price is None or currency is None:
            price = currency = None  # a number without a sure currency is not a price
        else:
            keep("price", f"{price} {currency}")
    availability = parse_availability(ex.get("availability"))
    if availability != "unknown":
        keep("availability", availability)
    brand = str(ex.get("brand"))[:200] if ex.get("brand") else None
    if brand:
        keep("brand", brand)
    if "color" in ex.facts and (c := tx.find_color(ex.facts["color"].raw)):
        keep("color", c)
    if "material" in ex.facts and (m := tx.find_material(ex.facts["material"].raw)):
        keep("material", m)
    category = tx.find_category(title) or tx.find_category(ex.description[:300])
    sized = category and tx.CATEGORIES[category].sizes
    if "sizes" in ex.facts and sized:
        sizes = list(dict.fromkeys(s for v in ex.get("sizes") if (s := normalize_size(str(v)))))
        if sizes:
            keep("sizes", json.dumps(sizes))
    rating = ex.get("rating")
    if rating:
        keep("rating", f"{rating[0] / rating[1]:.2f}")
    image = ex.get("image")
    if image and (image := urljoin(page_url, str(image))).startswith("http"):
        image = image.replace("http://", "https://", 1)
        keep("image", image)
    else:
        image = None
    for f in ("occasions", "styles", "seasons"):
        if f in ex.facts:
            keep(f, json.dumps(ex.get(f)))
    for f in ("gender", "care"):
        if f in ex.facts:
            keep(f, str(ex.get(f)))
    pos, neg = themes(ex.reviews)
    if pos or neg:
        ev["reviews"] = (" | ".join(ex.reviews)[:1500], json.dumps({"positive": pos, "complaints": neg}), "jsonld", .85)

    color_family = ev["color"][1] if "color" in ev else None
    key = dedupe_key(title, brand, color_family, ex.get("gtin"), retailer.domain)
    await db.execute(insert(Product).values(
        id=uuid.uuid4(), dedupe_key=key, title=title, normalized_title=norm_title(title), brand=brand, category=category,
        gtin=ex.get("gtin"), attributes_json={}).on_conflict_do_nothing(index_elements=["dedupe_key"]))
    product = await db.scalar(select(Product).where(Product.dedupe_key == key))
    vals = dict(product_id=product.id, retailer_id=retailer.id, sku=(str(ex.get("sku"))[:120] if ex.get("sku") else None),
                price=price, price_raw=price_raw, currency=currency, availability=availability,
                rating_value=rating[0] if rating else None, rating_scale=rating[1] if rating else None,
                review_count=rating[2] if rating else None, positive_signals=pos, complaints=neg,
                images=[{"url": image, "role": "main", "source_url": url}] if image else [],
                sponsored=sponsored, checked_at=now, specs_checked_at=now)
    offer_id = (await db.execute(insert(Offer).values(id=uuid.uuid4(), url=url, **vals)
                                 .on_conflict_do_update(index_elements=["url"], set_=vals).returning(Offer.id))).scalar_one()
    await db.execute(delete(ProductEvidence).where(ProductEvidence.offer_id == offer_id))
    db.add_all(ProductEvidence(offer_id=offer_id, field=f, raw_value=raw[:2000], normalized_value=norm, source_type=src,
                               source_url=url, confidence=conf, captured_at=now) for f, (raw, norm, src, conf) in ev.items())
    await db.flush()
    return await db.get(Offer, offer_id, populate_existing=True)


def build_item(o: Offer, evidence: list[ProductEvidence]) -> Item:
    """Rebuild the ranker's view from evidence rows only, so a value without evidence cannot appear."""
    e = {x.field: x for x in evidence}

    def norm(f):
        return e[f].normalized_value if f in e else None

    def lst(f):
        return json.loads(norm(f)) if norm(f) else []

    return Item(
        id=str(o.id), title=o.product.title, brand=o.product.brand, category=o.product.category, retailer=o.retailer.name,
        url=o.url, price=o.price if "price" in e else None, currency=o.currency if "price" in e else None,
        availability=o.availability if "availability" in e else "unknown", checked_at=o.checked_at,
        color=e["color"].raw_value if "color" in e else None, color_family=norm("color"),
        material=e["material"].raw_value if "material" in e else None, material_key=norm("material"),
        sizes=lst("sizes") or None,
        rating=(o.rating_value, o.rating_scale, o.review_count) if "rating" in e and o.review_count else None,
        occasions=lst("occasions"), styles=lst("styles"), seasons=lst("seasons"), gender=norm("gender"), care="care" in e,
        positives=o.positive_signals if "reviews" in e else [], complaints=o.complaints if "reviews" in e else [],
        text=" ".join(filter(None, [o.product.title, o.product.brand, *(e[f].raw_value for f in ("material", "color", "occasions") if f in e)])),
        sources={k: v.source_type for k, v in e.items()}, source_conf={k: v.confidence for k, v in e.items()})


def offer_out(o: Offer, x: Item, stale_after_min: int) -> OfferOut:
    return OfferOut(
        offer_id=o.id, product_id=o.product_id, title=x.title, brand=x.brand, category=x.category,
        retailer_name=o.retailer.name, retailer_domain=o.retailer.domain, canonical_url=o.url, price_amount=x.price,
        currency=x.currency, price_raw=o.price_raw, availability_status=x.availability, availability_checked_at=o.checked_at,
        from_google="shopping" in (x.sources.get("price"), x.sources.get("availability")),
        is_stale=datetime.now(UTC) - o.checked_at > timedelta(minutes=stale_after_min), material=x.material, color=x.color,
        color_family=x.color_family, size_options=x.sizes, rating_value=x.rating[0] if x.rating else None,
        rating_scale=x.rating[1] if x.rating else None, review_count=x.rating[2] if x.rating else None,
        positive_signals=x.positives, complaints=x.complaints, image_url=o.images[0]["url"] if o.images else None,
        sponsored=o.sponsored, is_demo=o.retailer.is_demo, tryon_supported=x.category in TRYON_CATEGORIES)
