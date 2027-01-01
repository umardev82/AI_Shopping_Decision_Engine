"""Query planning, provider adapters, merging and candidate pre-ranking."""
import asyncio
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Protocol

import httpx
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.countries import COUNTRIES
from app.core.errors import ProviderError
from app.models import CatalogItem, Retailer
from app.schemas import Intent
from app.services import taxonomy as tx
from app.services.normalization import canonical_url, domain_of, parse_currency
from app.services.search.demo_data import DEMO, DEMO_RETAILERS


@dataclass
class Query:
    text: str
    purpose: str


@dataclass
class Candidate:
    url: str
    title: str
    provider: str
    snippet: str = ""
    score: float = 0.0
    listing: dict | None = None  # facts the search provider itself returned for this shop's offer


class SearchProvider(Protocol):
    name: str
    per_query: bool

    async def search(self, q: str, it: Intent) -> list[Candidate]: ...


def plan_queries(it: Intent) -> list[Query]:
    """3 to 6 queries, each with its own purpose."""
    c = tx.CATEGORIES[it.category] if it.category else None
    noun = c.noun if c else it.item or "clothing"
    sea = f"{it.season} " if it.season else ""
    sty = f"{it.style} " if it.style and it.style not in noun else ""
    who = f"{it.gender} " if it.gender and noun not in ("women's suit",) else ""
    col = f"{tx.COLORS[it.color][0]} " if it.color else ""
    kw = " ".join([k for k in it.keywords if not (t := tx.tokens(k)) or not t <= tx.tokens(f"{who} {noun} {col} {sea} {sty}")][:3])
    place, name = it.city or COUNTRIES[it.country].name, COUNTRIES[it.country].name
    occ = f" for {tx.OCCASIONS[it.occasion][0]}" if it.occasion else ""
    out = [Query(f"{it.brand + ' ' if it.brand else ''}{sea}{col}{who}{sty}{kw + ' ' if kw else ''}{noun}{occ}", "exact phrase"),
           Query(f"{sea}{col}{who}{c.synonyms[0] if c else it.item or 'fashion'} {name}", "category synonym"),
           Query(f"buy {who}{noun} online {place}", "country and retailer")]
    if it.budget.max:
        out.append(Query(f"{who}{noun} price under {it.budget.currency} {it.budget.max:,.0f}", "budget"))
    if it.brand:
        out.append(Query(f"{it.brand} official store {noun} {name}", "brand"))
    if it.size:
        out.append(Query(f"{col}{noun} size {it.size} {name}", "size"))
    return [Query(re.sub(r"\s+", " ", q.text).strip(), q.purpose) for q in out[:6]]


class DemoProvider:
    name, per_query = "demo_catalog", False

    async def search(self, q: str, it: Intent) -> list[Candidate]:
        want = tx.tokens(q)
        cat = it.category
        out = []
        for d in DEMO:
            if DEMO_RETAILERS[d.r][2] != it.country or d.sponsored:
                continue
            text = f"{d.title} {d.color or ''} {d.desc}"
            if cat and tx.find_category(d.title) != cat:
                continue
            hit = len(want & tx.tokens(text))
            out.append(Candidate(d.url, d.title, self.name, d.desc[:120], hit))
        out.sort(key=lambda c: -c.score)
        if out:  # noise a real search returns too: a tracked duplicate, a listing page and a dead retailer
            out.insert(1, Candidate(out[0].url + "?utm_source=search", out[0].title, self.name))
            out.append(Candidate(f"https://{domain_of(out[0].url)}/collections/all", "All products", self.name))
            if it.country == "PK":
                noun = tx.CATEGORIES[cat].noun if cat else "clothing"
                out.append(Candidate(f"https://shoehub.example/products/{noun.replace(' ', '-')}", f"{noun} at Shoehub", self.name))
        return out


def _http_error(r: httpx.Response, name: str):
    if r.status_code == 429:
        raise ProviderError("rate_limited", name)
    if r.status_code in (401, 403):
        raise ProviderError("invalid_api_key", name)
    if r.status_code >= 400:
        raise ProviderError("provider_error", f"{name} {r.status_code}")


class TavilyProvider:
    name, per_query = "tavily", True

    def __init__(self, key: str, client: httpx.AsyncClient):
        self.key, self.client = key, client

    async def search(self, q: str, it: Intent) -> list[Candidate]:
        try:
            r = await self.client.post("https://api.tavily.com/search", headers={"Authorization": f"Bearer {self.key}"}, json={
                "query": q, "max_results": 15, "search_depth": "basic", "topic": "general",
                "country": COUNTRIES[it.country].tavily_name})
        except httpx.TimeoutException as e:
            raise ProviderError("provider_timeout", self.name) from e
        except httpx.HTTPError as e:
            raise ProviderError("connection_failed", self.name) from e
        _http_error(r, self.name)
        return [Candidate(x["url"], x.get("title") or "", self.name, (x.get("content") or "")[:300], float(x.get("score") or 0))
                for x in r.json().get("results", []) if x.get("url")]


class SerpApiProvider:
    """Google Shopping gives product groups. A second call per group returns the merchants' own links.
    Google Shopping does not cover every country (not Pakistan). There we use Google Search, limited to product pages."""
    name, per_query = "serpapi", False

    def __init__(self, key: str, client: httpx.AsyncClient):
        self.key, self.client = key, client

    async def _get(self, **params) -> dict:
        try:
            r = await self.client.get("https://serpapi.com/search", params={**params, "api_key": self.key})
        except httpx.TimeoutException as e:
            raise ProviderError("provider_timeout", self.name) from e
        except httpx.HTTPError as e:
            raise ProviderError("connection_failed", self.name) from e
        _http_error(r, self.name)
        return r.json()

    async def _web(self, q: str, it: Intent) -> list[Candidate]:
        cc = it.country.lower()
        local = f"site:{cc} inurl:products {q}"
        base = {"engine": "google", "gl": cc, "hl": "en"}
        got = await asyncio.gather(self._get(**base, q=local), self._get(**base, q=local, start=10),
                                   self._get(**base, q=f"inurl:products {q} {COUNTRIES[it.country].name} price"), return_exceptions=True)
        pages = [d for d in got if isinstance(d, dict)]
        if not pages:
            raise got[0]
        return [Candidate(x["link"], x.get("title") or "", self.name, x.get("snippet") or "", 1, self._web_listing(x, it))
                for d in pages for x in d.get("organic_results") or [] if x.get("link")]

    @staticmethod
    def _web_listing(x: dict, it: Intent) -> dict | None:
        """Price and stock that Google shows under a search result."""
        parts = [v for v in (x.get("rich_snippet") or {}).values() if isinstance(v, dict)]
        facts = {k: v for p in parts for k, v in (p.get("detected_extensions") or {}).items()}
        if not isinstance(facts.get("price"), int | float):
            return None
        price = f"{facts.get('currency') or ''} {facts['price']:,.2f}".strip()
        text = " ".join(str(e) for p in parts for e in p.get("extensions") or []).lower()
        # "Rs" is also used in India, so it counts as local money only on a local domain.
        local = domain_of(x["link"]).endswith("." + it.country.lower())
        return {"title": x.get("title"), "price": price, "currency": parse_currency(None, price, it.country) if local else None,
                "availability": "OutOfStock" if "out of stock" in text else "InStock" if "in stock" in text else None,
                "rating": facts.get("rating"), "reviews": facts.get("reviews"), "image": x.get("thumbnail"), "description": x.get("snippet") or ""}

    async def search(self, q: str, it: Intent) -> list[Candidate]:
        if not COUNTRIES[it.country].google_shopping:
            return await self._web(q, it)
        q_ = {"engine": "google_shopping", "q": q, "gl": it.country.lower(), "hl": "en"}
        if it.budget.currency == COUNTRIES[it.country].currency:
            if it.budget.max:
                q_["max_price"] = int(it.budget.max)
            if it.budget.min:
                q_["min_price"] = int(it.budget.min)
        groups = [g for g in (await self._get(**q_)).get("shopping_results", []) if g.get("immersive_product_page_token")]
        out = []
        for g in groups[: get_settings().serpapi_max_products]:
            try:
                d = await self._get(engine="google_immersive_product", page_token=g["immersive_product_page_token"])
            except ProviderError:
                continue
            p = d.get("product_results") or {}
            for s in (p.get("stores") or [])[:3]:
                if s.get("link"):
                    out.append(Candidate(s["link"], s.get("title") or g.get("title") or "", self.name, f"{s.get('name', '')} {s.get('price', '')}",
                                         listing=self._listing(s, p, g, it)))
        return out

    @staticmethod
    def _listing(s: dict, p: dict, g: dict, it: Intent) -> dict:
        # Google's symbols are for the market we asked for, so "AED" is AED. A bare "$" stays unknown.
        currency = parse_currency(None, str(s.get("price") or ""), it.country)
        stock = next((v for t in s.get("details_and_offers") or [] for k, v in
                      (("out of stock", "OutOfStock"), ("in stock", "InStock"), ("pre-order", "PreOrder")) if k in str(t).lower()), None)
        # The store's own rating, or Google's for the product. Never a rating without its review count.
        rated = next((x for x in (s, p, g) if x.get("rating") and isinstance(x.get("reviews"), int)), {})
        about = p.get("about_the_product") or {}
        desc = ". ".join([about.get("description") or "", *(f"{f.get('title')}: {f.get('value')}" for f in about.get("features") or [])]).strip(". ")
        return {"title": s.get("title") or p.get("title") or g.get("title"), "price": s.get("price"), "currency": currency, "availability": stock,
                "brand": p.get("brand"), "image": next(iter(p.get("thumbnails") or []), None) or g.get("thumbnail"),
                "rating": rated.get("rating"), "reviews": rated.get("reviews"), "description": desc}


class StorefrontProvider:
    """Searches our index of approved retailers' public product feeds (filled by the index job)."""
    name, per_query = "storefront_index", False

    def __init__(self, db: AsyncSession):
        self.db = db

    async def search(self, q: str, it: Intent) -> list[Candidate]:
        C = CatalogItem
        st = select(C).join(Retailer).where(Retailer.country == it.country, Retailer.policy_status == "approved",
                                            Retailer.is_demo.is_(False), or_(C.available.is_(None), C.available))
        if it.category:
            st = st.where(C.category == it.category)
        elif it.item:
            st = st.where(C.search_text.ilike(f"%{it.item.split()[-1].replace('%', '').rstrip('s')}%"))
        if it.gender:
            st = st.where(or_(C.gender.is_(None), C.gender == it.gender))
        rate = get_fx_sync(it.budget.currency, COUNTRIES[it.country].currency)
        if it.budget.max:
            st = st.where(C.price <= Decimal(str(it.budget.max)) * rate)
        if it.budget.min:
            st = st.where(C.price >= Decimal(str(it.budget.min)) * rate)
        near = {it.color, *tx.RELATED_COLORS.get(it.color, ())} if it.color else set()
        order = [func.coalesce(C.color == it.color, False).desc()] if it.color else []
        words = [*it.keywords, *([it.brand.lower()] if it.brand else [])]
        rank = [C.search_text.ilike(f"%{w.replace('%', '')}%").desc() for w in words[:3]]
        ready = select(C.url).join(Retailer).where(Retailer.country == it.country, Retailer.policy_status == "approved").limit(1)
        if not await self.db.scalar(ready):
            raise ProviderError("not_set_up", "no approved retailer has been indexed")
        rows = (await self.db.scalars(st.order_by(*rank, *order, C.indexed_at.desc()).limit(120))).all()
        want = tx.tokens(q)
        out = []
        for r in rows:
            s = len(want & tx.tokens(r.search_text)) + (3 if it.color and r.color == it.color else 1 if r.color in near else 0)
            if it.occasion and it.occasion in tx.find_occasions(r.search_text):
                s += 2
            out.append(Candidate(r.url, r.title, self.name, r.search_text[:200], s))
        return sorted(out, key=lambda c: -c.score)[:40]


_FX: dict[str, Decimal] = {}


def get_fx_sync(src: str, dst: str) -> Decimal:
    from app.services.fx import FALLBACK
    t = _FX or FALLBACK
    return t[dst] / t[src]


def build_providers(mode: str, db: AsyncSession, client: httpx.AsyncClient) -> list[SearchProvider]:
    if mode == "demo":
        return [DemoProvider()]
    s = get_settings()
    out: list[SearchProvider] = []
    if s.storefront_enabled:
        out.append(StorefrontProvider(db))
    if s.tavily_api_key:
        out.append(TavilyProvider(s.tavily_api_key, client))
    if s.serpapi_api_key:
        out.append(SerpApiProvider(s.serpapi_api_key, client))
    return out


PRODUCT_PATH = re.compile(r"/(?:products?|p|item|dp|pd)/|-p-?\d+|\.html$|/\d{5,}", re.I)
LISTING_PATH = re.compile(r"/(?:collections?|category|categories|c|search|blogs?|pages?|tag|shop|stores?)(?:/[^/]+)?/?$", re.I)
ARTICLE_PATH = re.compile(r"/(?:blogs?|articles?|news|guides?|wiki[^/]*)/", re.I)
NOT_SHOPS = ("medium.com", "facebook.com", "instagram.com", "youtube.com", "pinterest.", "tiktok.com", "reddit.com", "wikipedia.org",
             "quora.com", "linkedin.com", "x.com", "twitter.com", "google.")
FOREIGN_TLD = re.compile(r"\.(?:in|co\.uk|de|fr|com\.au|ca|cn|bd|us)$")


def merge_and_rank(cands: list[Candidate], it: Intent, known: dict[str, Retailer], limit: int, per_retailer: int,
                   ) -> tuple[list[Candidate], int, int]:
    """De-duplicate by canonical URL, drop pages that are not products, then pre-rank."""
    seen: dict[str, Candidate] = {}
    for c in cands:
        try:
            u = canonical_url(c.url)
        except ValueError:
            continue
        if u in seen:
            seen[u].score += .5  # found by more than one query or provider
            seen[u].listing = seen[u].listing or c.listing
        else:
            seen[u] = Candidate(u, c.title, c.provider, c.snippet, c.score, c.listing)
    want = tx.tokens(" ".join(filter(None, [
        tx.CATEGORIES[it.category].noun if it.category else it.item, tx.COLORS[it.color][0] if it.color else "",
        it.brand, it.gender, *it.keywords])))
    good, dropped = [], 0
    for c in seen.values():
        dom, path = domain_of(c.url), c.url.split("/", 3)[-1]
        r = known.get(dom)
        if any(n in dom for n in NOT_SHOPS) or ARTICLE_PATH.search("/" + path) or (LISTING_PATH.search("/" + path) and not PRODUCT_PATH.search("/" + path)) \
                or path == "" or (r and r.policy_status == "blocked") or (r and r.country and r.country != it.country):
            dropped += 1
            continue
        text = f"{c.title} {c.snippet}"
        s = len(want & tx.tokens(text)) / max(1, len(want)) * 4 + min(c.score, 6) * .3
        s += 1.5 if PRODUCT_PATH.search("/" + path) else 0
        s += 1.5 if r and r.policy_status == "approved" else .5 if r else 0
        s += 1 if dom.endswith("." + it.country.lower()) else -2 if FOREIGN_TLD.search(dom) else 0
        s += 1 if COUNTRIES[it.country].name.lower() in text.lower() else 0
        if it.category and (fc := tx.find_category(c.title)) and fc != it.category:
            s -= 2
        c.score = s
        good.append(c)
    good.sort(key=lambda c: -c.score)
    per: dict[str, int] = {}
    out = []
    for c in good:
        d = domain_of(c.url)
        if per.get(d, 0) < per_retailer and len(out) < limit:
            per[d] = per.get(d, 0) + 1
            out.append(c)
    return out, len(seen), dropped


def utcnow() -> datetime:
    return datetime.now(UTC)
