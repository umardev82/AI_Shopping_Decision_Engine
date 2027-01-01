from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from fastapi import APIRouter, Request
from sqlalchemy import select

from app.api.deps import CurrentUser, Db, client_key, own_session
from app.api.profile import prefs_out
from app.core.cache import rate_limit
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.runtime import PRESETS, Weights, load_config
from app.models import Event, Offer, Product, ProductEvidence, Retailer, SearchSession, UserPreference
from app.schemas import (
    BrandOption,
    ClarifyRequest,
    CompareRequest,
    CompareResponse,
    Evidence,
    EvidenceResponse,
    Intent,
    RefineRequest,
    RefineResponse,
    RerankRequest,
    SearchRequest,
    SearchResponse,
)
from app.services import intent as intents
from app.services import taxonomy as tx
from app.services.extraction.ingest import offer_out
from app.services.fx import load_rates
from app.services.llm import Usage, get_llm
from app.services.ranking import REFINE_NOTE, hard_filter, has, key_fields, rank, refine, refine_mode
from app.services.results import items_for, liked_brands, score_session, search_response, session_recs, to_card
from app.workers.queue import dispatch, enqueue

router = APIRouter(prefix="/api", tags=["search"])


async def known_brands(db: Db) -> list[str]:
    if get_settings().data_mode == "live":
        return sorted({b for g in tx.BRANDS.values() for b in g})
    return sorted(set(await db.scalars(select(Product.brand).join(Offer).join(Retailer).where(
        Product.brand.is_not(None), Retailer.is_demo).distinct().limit(2000))) | demo_brands())


def brand_options() -> list[BrandOption]:
    if get_settings().data_mode == "demo":
        return [BrandOption(value=b, label=b, groups=list(tx.BRANDS)) for b in sorted(demo_brands())]
    names = dict.fromkeys(b for g in tx.BRANDS.values() for b in g)
    return [BrandOption(value=b, label=b, groups=[g for g, v in tx.BRANDS.items() if b in v]) for b in names]


def demo_brands() -> set[str]:
    from app.services.search.demo_data import DEMO
    return {d.brand for d in DEMO}


async def _start(db: Db, s: SearchSession) -> None:
    """Queue a run. The run number makes older runs harmless."""
    s.run += 1
    s.status, s.stage, s.clarification, s.error_code = "queued", None, None, None
    s.progress, s.coverage, s.finished_at = [], {}, None
    await db.flush()
    await enqueue(db, "search", f"search:{s.id}:{s.run}", {"session_id": str(s.id), "run": s.run})
    await db.commit()
    await dispatch(db)


@router.post("/search", response_model=SearchResponse, status_code=202)
async def create_search(body: SearchRequest, request: Request, db: Db, user: CurrentUser):
    await rate_limit(f"search:{client_key(request)}", 30, timedelta(minutes=1))
    usage = Usage()
    pref = prefs_out(user, await db.get(UserPreference, user.id))
    it, parser = await intents.parse(body.query, body.filters, pref, await known_brands(db), get_llm(), usage)
    cfg = await load_config(db)
    w = cfg.default_weights if body.priority == "balanced" else PRESETS[body.priority]
    s = SearchSession(id=uuid4(), user_id=user.id, raw_query=body.query, parsed_intent=it.model_dump(), parser=parser, country=it.country,
                      data_mode=get_settings().data_mode, weights=w.model_dump(), status="queued", progress=[], coverage={}, run=0,
                      created_at=datetime.now(UTC))
    db.add(s)
    db.add(Event(user_id=user.id, event_name="search_submitted", payload={"session_id": str(s.id), "category": it.category,
                                                                         "country": it.country, "parser": parser, **vars(usage)}))
    if q := intents.clarify(it, set()):
        s.status, s.clarification = "needs_clarification", {**q.model_dump(), "asked": []}
        await db.commit()
    else:
        await _start(db, s)
    return await search_response(db, s, cfg.stale_after_min)


@router.get("/search/{session_id}", response_model=SearchResponse)
async def get_search(session_id: UUID, db: Db, user: CurrentUser):
    return await search_response(db, await own_session(db, user, session_id), (await load_config(db)).stale_after_min)


@router.post("/search/{session_id}/clarify", response_model=SearchResponse, status_code=202)
async def clarify(session_id: UUID, body: ClarifyRequest, request: Request, db: Db, user: CurrentUser):
    await rate_limit(f"search:{client_key(request)}", 30, timedelta(minutes=1))
    s = await own_session(db, user, session_id)
    if s.data_mode != get_settings().data_mode:
        raise AppError("invalid_input", "This search used a different data mode. Please start a new search.", 409)
    q = None
    if body.intent:
        it = body.intent
    else:
        if not s.clarification or s.clarification["key"] != body.key:
            raise AppError("invalid_input", "There is no open question with this key.", 409)
        try:
            it = intents.apply_answer(Intent.model_validate(s.parsed_intent), body.key, body.answer)
        except ValueError as e:
            raise AppError("invalid_input", "That answer is not valid.") from e
        it = intents.apply_context(it, _no_filters(), prefs_out(user, await db.get(UserPreference, user.id)))
        asked = {*s.clarification.get("asked", []), body.key}
        q = intents.clarify(it, asked)
    s.parsed_intent, s.country = it.model_dump(), it.country
    db.add(Event(user_id=user.id, event_name="intent_edited" if body.intent else "clarification_answered",
                 payload={"session_id": str(s.id), "key": body.key, "skipped": not body.answer}))
    if q:
        s.clarification = {**q.model_dump(), "asked": sorted(asked)}
        await db.commit()
    else:
        await _start(db, s)
    return await search_response(db, s, (await load_config(db)).stale_after_min)


def _no_filters():
    from app.schemas import Filters
    return Filters()


@router.post("/search/{session_id}/rerank", response_model=SearchResponse)
async def rerank(session_id: UUID, body: RerankRequest, db: Db, user: CurrentUser):
    s, cfg = await own_session(db, user, session_id), await load_config(db)
    if s.status != "completed":
        raise AppError("invalid_input", "This search has not finished yet.", 409)
    w = body.weights or (cfg.default_weights if body.priority in (None, "balanced") else PRESETS[body.priority])
    s.weights = w.model_dump()
    recs, rates = await session_recs(db, s), await load_rates(db)
    cards, _ = score_session(s, recs, rates, cfg.stale_after_min, await liked_brands(db, user.id))
    by = {r.offer_id: r for r in recs}
    for c in cards:
        r = by[c.offer.offer_id]
        r.rank, r.value_score, r.total_score = c.rank, c.value_score, c.total_score
    db.add(Event(user_id=user.id, event_name="reranked", payload={"session_id": str(s.id), **s.weights}))
    await db.commit()
    return await search_response(db, s, cfg.stale_after_min)


@router.post("/refine", response_model=RefineResponse)
async def refine_results(body: RefineRequest, db: Db, user: CurrentUser):
    """Find cheaper, better, similar, closer or better-value products around one offer."""
    s, cfg = await own_session(db, user, body.session_id), await load_config(db)
    mode = body.mode or refine_mode(body.text or "")
    if not mode:
        raise AppError("invalid_input", "Try words like cheaper, better quality or similar.")
    recs = [r for r in await session_recs(db, s) if r.status != "sponsored"]
    if not body.offer_id and not (ranked := sorted((r for r in recs if r.rank), key=lambda r: r.rank)):
        raise AppError("insufficient_candidates", "There is no result to refine yet.")
    base_id = body.offer_id or ranked[0].offer_id
    base = await db.get(Offer, base_id)
    if not base or base.id not in {r.offer_id for r in recs}:
        raise AppError("not_found", "This product is not in the current search.", 404)
    it = Intent.model_validate(s.parsed_intent)
    it.category = base.product.category or it.category
    it.budget.max = it.budget.min = None
    since = datetime.now(UTC) - timedelta(hours=24)
    pool = (await db.scalars(select(Offer).join(Product, Offer.product_id == Product.id).join(Retailer, Offer.retailer_id == Retailer.id).where(
        Product.category == base.product.category, Retailer.country == s.country, Retailer.is_demo.is_(s.data_mode == "demo"),
        Retailer.policy_status != "blocked", Offer.sponsored.is_(False), Offer.checked_at > since).limit(200))).unique().all()
    pool = {o.id: o for o in [*pool, base] if o.id == base.id or o.product_id != base.product_id}
    items, rates = await items_for(db, list(pool.values())), await load_rates(db)
    ok = [x for x in items.values() if x.id == str(base.id) or hard_filter(x, it, rates) is None]
    if items[str(base.id)].price is None:
        raise AppError("invalid_input", "This product has no confirmed price to compare with.")
    now = datetime.now(UTC)
    rows = refine(rank(ok, it, Weights.model_validate(s.weights), rates, now, cfg.stale_after_min, await liked_brands(db, user.id)), str(base.id), mode)[:6]
    mx = Intent.model_validate(s.parsed_intent).budget.max
    for r in rows:
        r.labels = []
        r.trade_off = f"Over your budget by {it.budget.currency} {float(r.price) - mx:,.0f}" if mx and float(r.price) > mx else None
    by = {str(k): v for k, v in pool.items()}
    db.add(Event(user_id=user.id, event_name="refine_used", payload={"session_id": str(s.id), "mode": mode, "results": len(rows)}))
    await db.commit()
    return RefineResponse(mode=mode, base=offer_out(base, items[str(base.id)], cfg.stale_after_min), note=REFINE_NOTE[mode],
                          results=[to_card(r, offer_out(by[r.item.id], r.item, cfg.stale_after_min), None, it.budget.currency) for r in rows])


async def _cards_for(db: Db, user, s: SearchSession, ids: list[UUID]) -> tuple[list, dict]:
    """Score chosen offers against the whole result set, so values match the result page."""
    cfg = await load_config(db)
    recs = await session_recs(db, s)
    offers = {o.id: o for o in await db.scalars(select(Offer).where(Offer.id.in_({*ids, *(r.offer_id for r in recs if r.status == "eligible")})))}
    if any(i not in offers or offers[i].retailer.is_demo != (s.data_mode == "demo") for i in ids):
        raise AppError("not_found", "One of these products was not found.", 404)
    items, rates = await items_for(db, list(offers.values())), await load_rates(db)
    it = Intent.model_validate(s.parsed_intent)
    priced = [x for x in items.values() if x.price is not None and rates.convert(x.price, x.currency, it.budget.currency) is not None]
    rows = {r.item.id: r for r in rank(priced, it, Weights.model_validate(s.weights), rates, s.finished_at or datetime.now(UTC),
                                       cfg.stale_after_min, await liked_brands(db, user.id))}
    cards = [to_card(rows[str(i)], offer_out(offers[i], items[str(i)], cfg.stale_after_min), None, it.budget.currency) for i in ids if str(i) in rows]
    return cards, {i: (offers[i], items[str(i)]) for i in ids}


@router.post("/compare", response_model=CompareResponse)
async def compare(body: CompareRequest, db: Db, user: CurrentUser):
    ids = list(dict.fromkeys(body.offer_ids))
    if len(ids) < 2:
        raise AppError("invalid_input", "Choose at least two different products.")
    cards, _ = await _cards_for(db, user, await own_session(db, user, body.session_id), ids)
    if len(cards) < 2:
        raise AppError("insufficient_candidates", "Fewer than two of these products have a confirmed price.")

    def best(f, low=False):
        v = {c.offer.offer_id: f(c) for c in cards if f(c) is not None}
        t = (min if low else max)(v.values()) if v else None
        return [k for k, x in v.items() if x == t] if len(set(v.values())) > 1 else []
    db.add(Event(user_id=user.id, event_name="compare_used", payload={"count": len(cards)}))
    await db.commit()
    return CompareResponse(items=cards, best={
        "price": best(lambda c: c.price_converted, True), "match": best(lambda c: c.match_score), "quality": best(lambda c: c.quality_score),
        "value": best(lambda c: c.value_score), "total": best(lambda c: c.total_score)})


@router.get("/search/{session_id}/evidence/{offer_id}", response_model=EvidenceResponse)
async def evidence(session_id: UUID, offer_id: UUID, db: Db, user: CurrentUser):
    s = await own_session(db, user, session_id)
    cards, objs = await _cards_for(db, user, s, [offer_id])
    o, x = objs[offer_id]
    rows = (await db.scalars(select(ProductEvidence).where(ProductEvidence.offer_id == offer_id).order_by(ProductEvidence.field))).all()
    return EvidenceResponse(
        offer=offer_out(o, x, (await load_config(db)).stale_after_min), missing_fields=[f for f in key_fields(x) if not has(x, f)],
        evidence=[Evidence.model_validate(e, from_attributes=True) for e in rows],
        # A paid placement is never scored.
        card=cards[0] if cards and not o.sponsored else None)
