"""Turn stored recommendations into API responses. Ranking is recomputed from saved snapshots."""
from datetime import timedelta
from decimal import Decimal

from pydantic import TypeAdapter
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.runtime import Weights
from app.models import Offer, ProductEvidence, Recommendation, SearchSession, UserPreference
from app.schemas import (
    Coverage,
    Excluded,
    Intent,
    OfferOut,
    OtherOffer,
    Relaxation,
    ResultCard,
    SearchResponse,
)
from app.services.extraction.ingest import build_item
from app.services.fx import Rates, load_rates
from app.services.ranking import Item, Scored, money, rank

ItemT = TypeAdapter(Item)


async def items_for(db: AsyncSession, offers: list[Offer]) -> dict[str, Item]:
    ev: dict = {o.id: [] for o in offers}
    if ev:
        for e in await db.scalars(select(ProductEvidence).where(ProductEvidence.offer_id.in_(ev))):
            ev[e.offer_id].append(e)
    return {str(o.id): build_item(o, ev[o.id]) for o in offers}


async def liked_brands(db: AsyncSession, user_id) -> list[str]:
    p = await db.get(UserPreference, user_id)
    return list(p.brands) if p else []


def to_card(r: Scored, offer: OfferOut, rank_no: int | None, cur: str, summary: str | None = None,
            others: list[OtherOffer] = ()) -> ResultCard:
    return ResultCard(
        offer=offer, rank=rank_no, labels=r.labels, match_score=r.match, quality_score=r.quality, value_score=r.value,
        total_score=r.total, price_converted=r.price, converted_currency=cur, confidence=r.confidence,
        confidence_reason=r.confidence_reason, why=r.why, why_not=r.why_not, trade_off=r.trade_off, summary=summary,
        match_parts=r.match_parts, quality_parts=r.quality_parts, other_offers=list(others))


async def session_recs(db: AsyncSession, s: SearchSession) -> list[Recommendation]:
    return list(await db.scalars(select(Recommendation).where(Recommendation.session_id == s.id)))


def score_session(s: SearchSession, recs: list[Recommendation], rates: Rates, stale: int, liked: list[str],
                  ) -> tuple[list[ResultCard], list[Scored]]:
    it = Intent.model_validate(s.parsed_intent)
    live = [r for r in recs if r.status == "eligible"]
    items = {str(r.offer_id): ItemT.validate_python(r.explanation["item"]) for r in live}
    # Age is judged at the time of the search, so an old result page does not re-rank by itself.
    now = s.finished_at or s.created_at
    rows = rank(list(items.values()), it, Weights.model_validate(s.weights), rates, now, stale, liked)
    by = {str(r.offer_id): r for r in live}
    cards = []
    for i, r in enumerate(rows, 1):
        rec = by[r.item.id]
        offer = OfferOut.model_validate(rec.explanation["offer"])
        offer.is_stale = _age_min(offer) > stale
        others = [OtherOffer.model_validate(o) for o in rec.explanation.get("other_offers", [])]
        cards.append(to_card(r, offer, i, it.budget.currency, rec.explanation.get("summary"), others))
    return cards, rows


def _age_min(o: OfferOut) -> float:
    from datetime import UTC, datetime
    return (datetime.now(UTC) - o.availability_checked_at) / timedelta(minutes=1)


def recommendation_level(cards: list[ResultCard]) -> tuple[str, str]:
    top = cards[:3]
    if not top:
        return "Low", "No result met all your conditions"
    hi, lo = sum(c.confidence == "High" for c in top), sum(c.confidence == "Low" for c in top)
    lvl = "High" if hi == len(top) else "Low" if lo > len(top) / 2 else "Medium"
    return lvl, f"{hi} of the top {len(top)} result{'s have' if len(top) > 1 else ' has'} complete, well-sourced data"


def relaxations(it: Intent, recs: list[Recommendation], rates: Rates) -> list[Relaxation]:
    codes: dict[str, list[Recommendation]] = {}
    for r in recs:
        if r.status == "excluded":
            codes.setdefault(r.exclusion_code or "", []).append(r)
    out, cur = [], it.budget.currency
    if "budget" in codes:
        prices = []
        for r in codes["budget"]:
            x = ItemT.validate_python(r.explanation["item"])
            if p := rates.convert(x.price, x.currency, cur):
                prices.append(p)
        if prices:
            step = Decimal(500 if cur == "PKR" else 10)
            v = (min(prices) / step).to_integral_value(rounding="ROUND_CEILING") * step
            n = it.model_copy(deep=True)
            n.budget.max = float(v)
            out.append(Relaxation(label=f"Raise maximum to {money(v, cur)}", intent=n))
    if "min_budget" in codes:
        n = it.model_copy(deep=True)
        n.budget.min = None
        out.append(Relaxation(label="Remove minimum budget", intent=n))
    if "size" in codes:
        n = it.model_copy(deep=True)
        n.size_required = False
        out.append(Relaxation(label="Show products without my size", intent=n))
    if "brand" in codes:
        n = it.model_copy(deep=True)
        n.match_mode = "similar"
        out.append(Relaxation(label="Include similar brands", intent=n))
    if it.color:
        n = it.model_copy(deep=True)
        n.color = None
        out.append(Relaxation(label="Any color", intent=n))
    return out


async def search_response(db: AsyncSession, s: SearchSession, stale: int) -> SearchResponse:
    it = Intent.model_validate(s.parsed_intent)
    cards, excluded, sponsored, relax, fx_note = [], [], None, [], None
    cov = Coverage.model_validate({k: v for k, v in s.coverage.items() if k in Coverage.model_fields})
    if s.status == "completed":
        recs, rates = await session_recs(db, s), await load_rates(db)
        cards, _ = score_session(s, recs, rates, stale, await liked_brands(db, s.user_id))
        cov.recommendation_level, cov.recommendation_reason = recommendation_level(cards)
        for r in recs:
            o = OfferOut.model_validate(r.explanation["offer"])
            if r.status == "excluded":
                excluded.append(Excluded(title=o.title, retailer_name=o.retailer_name, code=r.exclusion_code or "",
                                         reason=r.explanation.get("reason", "")))
            elif r.status == "sponsored":
                sponsored = o
        if not cards:
            relax = relaxations(it, recs, rates)
        if any(c.offer.currency != c.converted_currency for c in cards):
            fx_note = rates.note
    return SearchResponse(
        session_id=s.id, status=s.status, stage=s.stage, query=s.raw_query, intent=it, parser=s.parser, data_mode=s.data_mode,
        created_at=s.created_at, clarification=s.clarification, error_code=s.error_code, progress=s.progress,
        weights=Weights.model_validate(s.weights), coverage=cov, results=cards, sponsored=sponsored, excluded=excluded,
        relaxations=relax, fx_note=fx_note)
