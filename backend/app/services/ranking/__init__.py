"""Deterministic ranking: hard filters -> three separate scores -> labels -> reasons.

Pure functions with no I/O and no AI. The same input always gives the same order.
"""
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal

from app.core.runtime import Weights
from app.schemas import Intent, Reason, ScorePart
from app.services import taxonomy as tx
from app.services.fx import Rates

FIELD_LABEL = {"price": "price", "availability": "availability", "material": "material", "color": "color",
               "sizes": "sizes", "rating": "rating"}
NEUTRAL = 50


@dataclass
class Item:
    """One offer, as the ranker sees it. None always means unknown."""
    id: str
    title: str
    brand: str | None
    category: str | None
    retailer: str
    url: str
    price: Decimal | None
    currency: str | None
    availability: str
    checked_at: datetime
    color: str | None = None
    color_family: str | None = None
    material: str | None = None
    material_key: str | None = None
    sizes: list[str] | None = None
    rating: tuple[float, float, int] | None = None
    occasions: list[str] = field(default_factory=list)
    styles: list[str] = field(default_factory=list)
    seasons: list[str] = field(default_factory=list)
    gender: str | None = None
    care: bool = False
    positives: list[str] = field(default_factory=list)
    complaints: list[str] = field(default_factory=list)
    text: str = ""
    sources: dict[str, str] = field(default_factory=dict)  # field -> source type
    source_conf: dict[str, float] = field(default_factory=dict)


@dataclass
class Scored:
    item: Item
    price: Decimal  # in the request currency
    match: int
    quality: int | None
    quality_eff: float
    quality_cov: float
    match_parts: list[ScorePart]
    quality_parts: list[ScorePart]
    confidence: str
    confidence_reason: str
    value: int | None = None
    total: int = 0
    labels: list[str] = field(default_factory=list)
    why: list[Reason] = field(default_factory=list)
    why_not: list[Reason] = field(default_factory=list)
    trade_off: str | None = None


def money(v: Decimal | float, cur: str) -> str:
    d = Decimal(str(v))
    return f"{cur} {d:,.0f}" if d == d.to_integral() or cur == "PKR" else f"{cur} {d:,.2f}"


def size_matches(size: str, sizes: list[str]) -> bool:
    return size.upper() in {s.upper() for s in sizes}


def hard_filter(x: Item, it: Intent, rates: Rates) -> tuple[str, str] | None:
    """Returns (code, reason) when a product breaks a requirement."""
    if it.category and x.category and x.category != it.category:
        return "category", f"Different category: {tx.CATEGORIES[x.category].label}"
    if it.item and not it.category:
        named = tx.tokens(it.item.split()[-1])
        if named and not named & tx.tokens(f"{x.title} {x.text} {x.url}"):
            return "category", f"The page does not name it as: {it.item}"
    if it.gender and x.gender and x.gender != it.gender:
        return "gender", f"Made for {x.gender}"
    if x.price is None or not x.currency:
        return "price_unknown", "No reliable price and currency found on the page"
    p = rates.convert(x.price, x.currency, it.budget.currency)
    if p is None:
        return "price_unknown", f"No exchange rate for {x.currency}"
    if it.budget.max is not None and p > Decimal(str(it.budget.max)):
        return "budget", f"Over budget: {money(x.price, x.currency)}, your maximum is {money(it.budget.max, it.budget.currency)}"
    if it.budget.min is not None and p < Decimal(str(it.budget.min)):
        return "min_budget", f"Below your minimum: {money(x.price, x.currency)}"
    if x.availability == "out_of_stock":
        return "stock", "Out of stock per the retailer website"
    if it.size and it.size_required and x.sizes and not size_matches(it.size, x.sizes):
        return "size", f"Size {it.size} is not listed"
    if it.match_mode == "exact" and it.brand and x.brand and it.brand.lower() not in f"{x.brand} {x.title}".lower():
        return "brand", f"Not {it.brand}"
    return None


def key_fields(x: Item) -> list[str]:
    fs = ["price", "availability", "material", "color", "rating"]
    return fs + ["sizes"] if x.category and tx.CATEGORIES[x.category].sizes else fs


def has(x: Item, f: str) -> bool:
    return {"price": x.price is not None, "availability": x.availability != "unknown", "material": bool(x.material_key),
            "color": bool(x.color_family), "rating": x.rating is not None, "sizes": bool(x.sizes)}[f]


def confidence(x: Item, stale: bool) -> tuple[str, str]:
    ks = key_fields(x)
    got = [f for f in ks if has(x, f)]
    miss = [f for f in ks if f not in got]
    llm = [f for f in got if x.sources.get(f) == "llm"]
    shop = [f for f in got if x.sources.get(f) == "shopping"]
    tier = sum(x.source_conf.get(f, .5) for f in got) / len(got) if got else 0
    c = .5 * len(got) / len(ks) + .5 * tier
    level = "High" if not miss and not llm and not shop and not stale else "Medium" if c >= .78 else "Low"
    why = f"{len(got)} of {len(ks)} key fields found"
    if miss:
        why += f"; no {', '.join(FIELD_LABEL[f] for f in miss)}"
    if llm:
        why += f"; {', '.join(FIELD_LABEL[f] for f in llm)} read by AI"
    if shop:
        why += "; from its Google listing, not the shop's own page"
    if stale:
        why += "; last check is old"
    return level, why


def _avg(parts: list[tuple[str, int, float]]) -> int:
    return round(sum(w * s for _, w, s in parts) / sum(w for _, w, _ in parts) * 100)


def _match_parts(x: Item, it: Intent, price: Decimal, liked: set[str]) -> list[tuple[str, int, float]]:
    """A missing field is left out. It lowers confidence, not the score."""
    p: list[tuple[str, int, float]] = []
    if it.category and x.category:
        p.append(("Category", 10, 1.0 if x.category == it.category else 0))
    if it.color and x.color_family:
        near = x.color_family in tx.RELATED_COLORS.get(it.color, ())
        p.append(("Color", 30, 1.0 if x.color_family == it.color else .5 if near else 0))
    if it.occasion and x.occasions:
        p.append(("Occasion", 25, 1.0 if it.occasion in x.occasions else .3))
    if it.season and x.seasons:
        p.append(("Season", 20, 1.0 if it.season in x.seasons else .2))
    if it.style and x.styles:
        p.append(("Style", 15, 1.0 if it.style in x.styles else .4))
    if it.size and x.sizes:
        p.append(("Size", 15, 1.0 if size_matches(it.size, x.sizes) else 0))
    if it.gender and x.gender:
        p.append(("Made for", 10, 1.0 if x.gender == it.gender else 0))
    if it.budget.max:
        p.append(("Budget fit", 15, max(0.0, min(1.0, 1 - (float(price) - it.budget.max) / it.budget.max * 3))))
    if it.keywords:
        want = tx.tokens(" ".join(it.keywords))
        if want:
            p.append(("Your words", 20, len(want & tx.tokens(x.text)) / len(want)))
    if it.brand:
        p.append(("Brand", 20, 1.0 if it.brand.lower() in f"{x.brand or ''} {x.title}".lower() else 0))
    if x.brand and x.brand.lower() in liked:
        p.append(("Preferred brand", 10, 1.0))
    return p or [("No specific wishes given", 10, .5)]


def _quality_parts(x: Item) -> list[tuple[str, int, float]]:
    p: list[tuple[str, int, float]] = []
    if x.material_key:
        p.append(("Material", 35, tx.MATERIALS[x.material_key][1]))
    if x.rating:
        v, scale, n = x.rating
        # Few reviews pull the rating toward 0.7, so 5.0 from 2 people does not beat 4.6 from 200.
        p.append(("Rating, adjusted for review count", 25, (v / scale * n + .7 * 20) / (n + 20)))
    if x.positives or x.complaints:
        p.append(("Recurring review themes", 25, max(0.0, min(1.0, .62 + .12 * len(x.positives) - .17 * len(x.complaints)))))
    if x.care:
        p.append(("Care details given", 15, .85))
    return p


def rank(items: list[Item], it: Intent, w: Weights, rates: Rates, now: datetime, stale_after_min: int,
         liked_brands: list[str] = ()) -> list[Scored]:
    cur = it.budget.currency
    liked = {b.lower() for b in liked_brands}
    rows: list[Scored] = []
    for x in items:
        price = rates.convert(x.price, x.currency, cur)
        mp, qp = _match_parts(x, it, price, liked), _quality_parts(x)
        cov = sum(q[1] for q in qp) / 100
        raw = _avg(qp) if qp else None
        lvl, why = confidence(x, now - x.checked_at > timedelta(minutes=stale_after_min))
        rows.append(Scored(
            item=x, price=price, match=_avg(mp), quality=raw if cov >= .4 else None,
            # Thin evidence counts as neutral rather than bad or good.
            quality_eff=cov * raw + (1 - cov) * NEUTRAL if raw is not None else NEUTRAL, quality_cov=cov,
            match_parts=[ScorePart(label=a, weight=b, score=round(c * 100)) for a, b, c in mp],
            quality_parts=[ScorePart(label=a, weight=b, score=round(c * 100)) for a, b, c in qp],
            confidence=lvl, confidence_reason=why))
    n = len(rows)
    if not n:
        return rows
    mq = sum(r.quality_eff for r in rows) / n
    mp_ = float(sum(r.price for r in rows)) / n
    for r in rows:
        if n > 1:
            r.value = round(max(3, min(98, 55 + (r.quality_eff - mq) * .9 + (mp_ - float(r.price)) / mp_ * 45)))
        parts = [(w.match, r.match), (w.quality, r.quality_eff)] + ([(w.value, r.value)] if r.value is not None else [])
        den = sum(a for a, _ in parts)
        r.total = round(sum(a * b for a, b in parts) / den) if den else r.match
        _explain(r, it, now, stale_after_min, liked)
    rows.sort(key=lambda r: (-r.total, r.price, r.item.id))
    _label(rows, cur)
    return rows


def _label(rows: list[Scored], cur: str) -> None:
    solid = [r for r in rows if r.confidence != "Low"]
    if solid:
        max(solid, key=lambda r: (r.match, r.total)).labels.append("Best Match")
        if len(solid) > 1:
            max(solid, key=lambda r: (r.value or 0, r.total)).labels.append("Best Value")
            min(solid, key=lambda r: (r.price, -r.total)).labels.append("Best Budget")
        strong = [r for r in solid if r.quality is not None and r.quality_cov >= .6]
        if strong:
            max(strong, key=lambda r: (r.quality, r.total)).labels.append("Best Quality Evidence")
    top = rows[0]
    for i, r in enumerate(rows[1:], 1):
        d = r.price - top.price
        if d < 0:
            r.trade_off = f"Saves {money(-d, cur)} compared with #1" + (", with weaker quality evidence" if r.quality_eff < top.quality_eff - 2 else "")
        elif d > 0 and r.quality_eff > top.quality_eff + 2:
            r.trade_off = f"Stronger quality evidence than #1, for {money(d, cur)} more"
        elif r.match > top.match:
            r.trade_off = "Closer to your request than #1, but lower overall"
        elif d > 0:
            r.trade_off = f"Costs {money(d, cur)} more than #1"
        if i < 6 and not r.labels and r.trade_off:
            r.labels.append("Alternative")


def _explain(r: Scored, it: Intent, now: datetime, stale_after: int, liked: set[str]) -> None:
    x = r.item

    def yes(t, f=None):
        r.why.append(Reason(text=t, field=f, source_url=x.url if f else None))

    def no(t, f=None):
        r.why_not.append(Reason(text=t, field=f, source_url=x.url if f else None))

    if it.color:
        want = tx.COLORS[it.color][0]
        if not x.color_family:
            no("Color not stated on the page")
        elif x.color_family == it.color:
            yes(f"Color matches: {tx.COLORS[x.color_family][0]}", "color")
        elif x.color_family in tx.RELATED_COLORS.get(it.color, ()):
            yes(f"Close color: {tx.COLORS[x.color_family][0]}, you asked for {want}", "color")
        else:
            no(f"Color is {tx.COLORS[x.color_family][0]}, not {want}", "color")
    if it.occasion:
        occ = tx.OCCASIONS[it.occasion][0]
        if it.occasion in x.occasions:
            yes(f"The page describes it for {occ}", "occasions")
        else:
            no(f"The page does not mention {occ}")
    if it.season:
        if it.season in x.seasons:
            yes(f"The page describes it for {it.season}", "seasons")
        elif x.seasons:
            no(f"The page describes it for {' and '.join(x.seasons)}, not {it.season}", "seasons")
        else:
            no(f"The page does not mention {it.season}")
    if it.budget.max:
        yes(f"Within budget: {money(x.price, x.currency)} of {money(it.budget.max, it.budget.currency)}", "price")
    if it.size:
        if not x.sizes:
            if x.category and tx.CATEGORIES[x.category].sizes:
                no("Size list not found on the page")
        elif size_matches(it.size, x.sizes):
            yes(f"Size {it.size} is listed", "sizes")
        else:
            no(f"Size {it.size} is not listed", "sizes")
    if it.gender and not x.gender:
        no(f"The page does not say it is for {it.gender}")
    if x.brand and x.brand.lower() in liked:
        yes("One of your preferred brands", "brand")
    if x.material_key:
        prior = tx.MATERIALS[x.material_key][1]
        label = x.material_key.replace("_", " ").replace("pu", "PU").replace("full grain", "full-grain")
        if prior >= .76:
            yes(f"Material: {label}", "material")
        elif prior < .55:
            no(f"Material: {label}, usually less durable", "material")
    else:
        no("Material not stated on the page")
    if x.rating:
        v, s, n = x.rating
        t = f"Rated {v:g}/{s:g} from {n:,} review{'s' if n != 1 else ''} on {x.retailer}"
        if v / s >= .86 and n >= 5:
            yes(t, "rating")
        elif v / s < .8:
            no(t, "rating")
        elif n < 5:
            no(f"Only {n} review{'s' if n != 1 else ''} so far", "rating")
    else:
        no("No ratings found on the page")
    for t in x.positives:
        yes(t, "reviews")
    for t in reversed(x.complaints):
        r.why_not.insert(0, Reason(text=t, field="reviews", source_url=x.url))
    if x.availability == "unknown":
        no("Stock not stated on the page")
    elif x.availability == "preorder":
        no("Pre-order only, per the retailer website", "availability")
    if now - x.checked_at > timedelta(minutes=stale_after):
        no("Price and stock may be outdated, the last check is old")


REFINE_NOTE = {
    "cheaper": "Lower price, sorted by how well they match your request.",
    "better": "Stronger quality evidence. Your budget is not applied here, so some may cost more.",
    "similar": "Closest in color, style, occasion and price.",
    "match": "Sorted by personal match only.",
    "value": "Sorted by value: quality evidence for the price.",
}


def refine(rows: list[Scored], base_id: str, mode: str) -> list[Scored]:
    b = next(r for r in rows if r.item.id == base_id)
    rest = [r for r in rows if r.item.id != base_id]
    if mode == "cheaper":
        return sorted((r for r in rest if r.price < b.price), key=lambda r: (-r.match, r.price))
    if mode == "better":
        return sorted((r for r in rest if r.quality is not None and r.quality > (b.quality or 0) + 2), key=lambda r: (-r.quality, r.price))
    if mode == "value":
        return sorted((r for r in rest if (r.value or 0) > (b.value or 0)), key=lambda r: -(r.value or 0))
    if mode == "match":
        return sorted(rest, key=lambda r: (-r.match, -r.total))

    def sim(r: Scored) -> float:
        x, y = r.item, b.item
        s = 40.0 if x.color_family and x.color_family == y.color_family else 20.0 if x.color_family in tx.RELATED_COLORS.get(y.color_family or "", ()) else 0
        s += 25 if set(x.styles) & set(y.styles) else 0
        s += 15 if set(x.occasions) & set(y.occasions) else 0
        s += 10 if x.material_key and x.material_key == y.material_key else 0
        return s + 10 * (1 - min(1.0, abs(float(r.price - b.price)) / max(float(b.price), 1)))
    return sorted(rest, key=lambda r: -sim(r))


def refine_mode(text: str) -> str | None:
    import re
    t = text.lower()
    for mode, p in (("cheaper", r"cheap|less expensive|lower price|sast|kam (?:price|qeemat|keemat)|budget"),
                    ("value", r"value|worth"), ("better", r"better|quality|behtar|ach+[ai]|durable|mazboot"),
                    ("similar", r"similar|alike|same style|milt|jais[ae]"), ("match", r"match|closer|qareeb")):
        if re.search(p, t):
            return mode
    return None
