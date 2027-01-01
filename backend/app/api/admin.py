import statistics
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends
from sqlalchemy import func, select

from app.api.deps import Db, require_admin
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.runtime import RuntimeConfig, load_config, save_config
from app.models import CatalogItem, Event, ProductEvidence, Retailer
from app.schemas import AdminConfig, Metrics, RetailerIn, RetailerOut, RetailerPatch
from app.workers.queue import dispatch, enqueue

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)])


def provider_flags() -> dict[str, bool]:
    s = get_settings()
    return {"storefront_index": s.storefront_enabled, "tavily": bool(s.tavily_api_key), "serpapi": bool(s.serpapi_api_key),
            "firecrawl": bool(s.firecrawl_api_key), "openai": bool(s.openai_api_key), "google_try_on": s.tryon_provider == "google"}


@router.get("/config", response_model=AdminConfig)
async def get_config(db: Db):
    s = get_settings()
    return AdminConfig(config=await load_config(db), providers=provider_flags(),
                       models={"intent": s.model_intent, "extract": s.model_extract, "explain": s.model_explain, "try_on": s.tryon_provider})


@router.put("/config", response_model=AdminConfig)
async def put_config(body: RuntimeConfig, db: Db):
    await save_config(db, body)
    await db.commit()
    return await get_config(db)


@router.get("/retailers", response_model=list[RetailerOut])
async def retailers(db: Db):
    n = dict((await db.execute(select(CatalogItem.retailer_id, func.count()).group_by(CatalogItem.retailer_id))).all())
    rows = await db.scalars(select(Retailer).order_by(Retailer.is_demo, Retailer.country, Retailer.name))
    return [_ret(r, n.get(r.id, 0)) for r in rows]


def _ret(r: Retailer, n: int) -> RetailerOut:
    m = r.provider_metadata
    return RetailerOut(id=r.id, name=r.name, domain=r.domain, country=r.country, policy_status=r.policy_status, is_demo=r.is_demo,
                       indexed_items=n, last_indexed_at=m.get("last_indexed_at"), last_error=m.get("last_error"))


async def _index(db: Db, r: Retailer):
    await enqueue(db, "index", f"index:{r.id}:manual:{datetime.now(UTC):%Y%m%d%H%M}", {"retailer_id": str(r.id)})


@router.post("/retailers", response_model=RetailerOut, status_code=201)
async def add_retailer(body: RetailerIn, db: Db):
    dom = body.domain.removeprefix("www.")
    if await db.scalar(select(Retailer).where(Retailer.domain == dom)):
        raise AppError("invalid_input", "This retailer already exists.", 409)
    r = Retailer(id=uuid4(), name=body.name, domain=dom, country=body.country, policy_status=body.policy_status, is_demo=False,
                 provider_metadata={"host": body.domain, "platform": "shopify"})
    db.add(r)
    await db.flush()
    if r.policy_status == "approved":
        await _index(db, r)
    await db.commit()
    await dispatch(db)
    return _ret(r, 0)


@router.patch("/retailers/{rid}", response_model=RetailerOut)
async def patch_retailer(rid: UUID, body: RetailerPatch, db: Db):
    r = await db.get(Retailer, rid)
    if not r:
        raise AppError("not_found", "Retailer not found.", 404)
    r.policy_status = body.policy_status
    if body.policy_status == "approved" and not r.is_demo:
        await _index(db, r)
    await db.commit()
    await dispatch(db)
    n = await db.scalar(select(func.count()).select_from(CatalogItem).where(CatalogItem.retailer_id == rid))
    return _ret(r, n or 0)


@router.get("/metrics", response_model=Metrics)
async def metrics(db: Db, days: int = 7):
    days = max(1, min(days, 90))
    since = datetime.now(UTC) - timedelta(days=days)
    ev = (await db.scalars(select(Event).where(Event.timestamp >= since).order_by(Event.timestamp.desc()).limit(50_000))).all()
    done = [e for e in ev if e.event_name == "search_completed"]
    failed = [e for e in ev if e.event_name == "search_failed"]
    runs, subs = done + failed, [e for e in ev if e.event_name == "search_submitted"]

    def total(k, es=runs):
        return sum(int(e.payload.get(k) or 0) for e in es)

    def ratio(a, b):
        return round(a / b, 4) if b else None

    def count(n):
        return sum(e.event_name == n for e in ev)
    ok, bad = total("pages_checked"), total("pages_failed")
    # Repeat user = searched on two or more different days.
    per: dict = {}
    for e in subs:
        per.setdefault(e.user_id, set()).add(e.timestamp.date())
    clicked = {e.user_id for e in ev if e.event_name == "product_click"}
    offers = await db.scalar(select(func.count(func.distinct(ProductEvidence.offer_id))).where(ProductEvidence.captured_at >= since)) or 0
    fields = await db.scalar(select(func.count()).select_from(ProductEvidence).where(
        ProductEvidence.captured_at >= since, ProductEvidence.field.in_(["price", "availability", "material", "color", "rating"]))) or 0
    src = dict((await db.execute(select(ProductEvidence.source_type, func.count()).where(ProductEvidence.captured_at >= since)
                                 .group_by(ProductEvidence.source_type))).all())
    return Metrics(
        days=days, searches=len(runs), search_success_rate=ratio(sum(e.payload.get("results", 0) > 0 for e in done), len(runs)),
        zero_result_rate=ratio(sum(e.payload.get("results", 0) == 0 for e in done), len(runs)), extraction_success_rate=ratio(ok, ok + bad),
        extraction_completeness=ratio(fields, offers * 5), click_through_rate=ratio(len(clicked & set(per)), len(per)),
        repeat_user_rate=ratio(sum(len(v) > 1 for v in per.values()), len(per)), compare_uses=count("compare_used"),
        refine_uses=count("refine_used"), tryon_requests=count("tryon_requested"),
        median_search_seconds=round(statistics.median(e.payload["seconds"] for e in runs), 2) if runs else None,
        cache_hit_rate=ratio(total("cache_hits"), ok), llm_input_tokens=total("input_tokens", runs + subs),
        llm_output_tokens=total("output_tokens", runs + subs), provider_calls=total("provider_calls"), evidence_sources=src,
        recent_events=[{"name": e.event_name, "at": e.timestamp.isoformat(), "payload": e.payload} for e in ev[:40]])


