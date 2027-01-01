"""Background jobs: search pipeline, catalog indexing and try-on. Every job is safe to run twice."""
import asyncio
import hashlib
import logging
import time
from collections import defaultdict
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import cache_get, cache_set
from app.core.config import get_settings
from app.core.countries import COUNTRIES
from app.core.db import SessionLocal
from app.core.errors import ProviderError
from app.core.runtime import RuntimeConfig, load_config
from app.models import (
    CatalogItem,
    Event,
    Offer,
    ProductEvidence,
    Recommendation,
    Retailer,
    SearchQuery,
    SearchSession,
    TryonJob,
)
from app.schemas import Intent
from app.services import taxonomy as tx
from app.services.explain import summarize
from app.services.extraction.fetcher import FirecrawlFetcher, PageFetcher, RedisThrottle, SafeFetcher
from app.services.extraction.ingest import ingest, offer_out, reuse_llm_facts
from app.services.extraction.parser import Extracted, llm_fill, parse_html, parse_listing
from app.services.fx import load_rates
from app.services.llm import Usage, get_llm
from app.services.normalization import domain_of
from app.services.ranking import hard_filter
from app.services.results import ItemT, items_for, liked_brands, score_session, session_recs
from app.services.search import PRODUCT_PATH, Candidate, build_providers, merge_and_rank, plan_queries
from app.services.search.demo_data import DEMO, DEMO_RETAILERS, DemoFetcher
from app.services.search.storefront import index_retailer
from app.services.tryon import delete_private, get_tryon_provider, private_path, save_private

log = logging.getLogger("pipeline")
_fetcher: SafeFetcher | None = None  # one per process, so throttling and robots rules are shared


async def shared_fetcher(db: AsyncSession) -> SafeFetcher:
    global _fetcher
    if _fetcher is None:
        _fetcher = SafeFetcher(throttle=RedisThrottle())
    rows = (await db.scalars(select(Retailer).where(Retailer.is_demo.is_(False)))).all()
    _fetcher.blocked = {r.domain for r in rows if r.policy_status == "blocked"}
    _fetcher.groups = {r.domain: r.provider_metadata["platform"] for r in rows if r.provider_metadata.get("platform")}
    return _fetcher


class Run:
    """One search run. Commits progress as it goes, and stops if the user started a newer run."""

    def __init__(self, db: AsyncSession, s: SearchSession):
        self.db, self.s, self.run, self.lines = db, s, s.run, []

    async def say(self, stage: str, text: str, level: str = "info", commit: bool = True):
        self.lines.append({"stage": stage, "level": level, "text": text})
        if commit:
            res = await self.db.execute(update(SearchSession).where(SearchSession.id == self.s.id, SearchSession.run == self.run)
                                        .values(stage=stage, status="running", progress=list(self.lines)))
            await self.db.commit()
            if res.rowcount == 0:
                raise Superseded


class Superseded(Exception):
    pass


async def run_search(p: dict) -> None:
    async with SessionLocal() as db:
        s = await db.get(SearchSession, p["session_id"])
        if not s or s.run != p["run"] or s.status in ("completed", "failed"):
            return
        try:
            await _run_search(db, s)
        except Superseded:
            log.info("search %s run %s superseded", s.id, p["run"])


async def _run_search(db: AsyncSession, s: SearchSession) -> None:
    t0, it, cfg = time.monotonic(), Intent.model_validate(s.parsed_intent), await load_config(db)
    run, usage, demo = Run(db, s), Usage(), s.data_mode == "demo"
    await db.execute(delete(SearchQuery).where(SearchQuery.session_id == s.id))
    stats = {"providers": [], "queries": 0, "pages_checked": 0, "pages_failed": 0, "cache_hits": 0, "provider_calls": 0}

    # 1. Search
    queries = plan_queries(it)
    stats["queries"] = len(queries)
    await run.say("searching", f"Planned {len(queries)} queries: " + "; ".join(q.text for q in queries))
    async with httpx.AsyncClient(timeout=20) as client:
        providers = build_providers(s.data_mode, db, client)
        cands = await _search_all(db, run, s, it, providers, queries, cfg, stats)
    if not providers:
        await run.say("searching", "No live search source is configured. Add an API key or approve a retailer feed.", "warn")
    if not cands and all(x["status"] != "ok" for x in stats["providers"]):
        await _finish(db, run, s, "failed", stats, usage, t0,
                      # A key problem says more than an empty shop index.
                      error=next((x["status"] for x in sorted(stats["providers"], key=lambda x: x["status"] == "not_set_up")), "not_set_up"))
        return
    known = {r.domain: r for r in await db.scalars(select(Retailer))}
    top, unique, dropped = merge_and_rank(cands, it, known, cfg.max_extract, cfg.max_per_retailer)
    await run.say("searching", f"{len(cands)} links merged into {unique} unique pages; {dropped} were not product pages or not in {COUNTRIES[it.country].name}")

    # 2. Extract
    await run.say("extracting", f"Reading {len(top)} product pages")
    offers = await _extract_all(db, run, top, demo, cfg, stats, usage)
    ids = [o.id for o in offers]
    sponsored = await _sponsored(db, it, ids) if demo else None

    # 3. Compare
    items, rates = await items_for(db, offers), await load_rates(db)
    best, dup, out = {}, {}, []
    for o in offers:
        x = items[str(o.id)]
        why = None
        if o.retailer.country is None and x.currency != COUNTRIES[it.country].currency:
            why = ("country", f"Not confirmed to sell in {COUNTRIES[it.country].name}")
        why = why or hard_filter(x, it, rates)
        if why:
            out.append((o, x, *why))
        elif o.product_id in best:
            a = best[o.product_id]
            keep, other = (o, a) if rates.convert(x.price, x.currency, "USD") < rates.convert(items[str(a.id)].price, a.currency, "USD") else (a, o)
            best[o.product_id] = keep
            dup.setdefault(o.product_id, []).append(other)
        else:
            best[o.product_id] = o
    await db.execute(delete(Recommendation).where(Recommendation.session_id == s.id))
    for pid, o in best.items():
        others = [{"offer_id": str(d.id), "retailer_name": d.retailer.name, "canonical_url": d.url, "price_amount": str(d.price), "currency": d.currency}
                  for d in dup.get(pid, [])]
        db.add(_rec(s, o, items[str(o.id)], "eligible", cfg, other_offers=others))
    for o, x, code, reason in out:
        db.add(_rec(s, o, x, "excluded", cfg, code=code, reason=reason))
    if sponsored:
        x = (await items_for(db, [sponsored]))[str(sponsored.id)]
        if not hard_filter(x, it, rates):
            db.add(_rec(s, sponsored, x, "sponsored", cfg))
    await run.say("comparing", f"{len(best)} products meet your conditions, {len(out)} filtered out")
    if dup:
        await run.say("comparing", f"{sum(map(len, dup.values()))} duplicate offer(s) of the same product joined, lowest price shown first")

    # 4. Rank
    await run.say("ranking", "Scoring personal match, quality evidence and value with fixed rules")
    await db.refresh(s)
    recs = await session_recs(db, s)
    cards, _ = score_session(s, recs, rates, cfg.stale_after_min, await liked_brands(db, s.user_id))
    by = {str(r.offer_id): r for r in recs}
    llm = get_llm()
    notes = await summarize(cards, s.raw_query, llm, usage) if llm else {}
    for c in cards:
        r = by[str(c.offer.offer_id)]
        r.rank, r.match_score, r.quality_score, r.value_score, r.total_score = c.rank, c.match_score, c.quality_score, c.value_score, c.total_score
        r.explanation = {**r.explanation, "summary": notes.get(str(c.offer.offer_id)), "why": [w.text for w in c.why], "why_not": [w.text for w in c.why_not]}
    stats["retailers"] = len({o.retailer_id for o in offers})
    ok = [x for x in stats["providers"] if x["status"] == "ok"]
    n, r = len(offers), stats["retailers"]
    lvl = "High" if n >= 10 and r >= 5 and len(ok) >= 2 else "Medium" if n >= 5 and r >= 3 else "Low"
    stats["search_level"] = lvl
    stats["search_reason"] = (f"{stats['queries']} queries, {len(ok)} of {len(stats['providers'])} search source{'s' if len(stats['providers']) != 1 else ''} answered, "
                              f"{n} product pages from {r} retailer{'s' if r != 1 else ''} in {COUNTRIES[it.country].name}"
                              + (f", {stats['pages_failed']} page{'s' if stats['pages_failed'] != 1 else ''} could not be read" if stats["pages_failed"] else ""))
    await run.say("ranking", f"Done: {len(cards)} results ready", "ok")
    await _finish(db, run, s, "completed", stats, usage, t0)


EXTRACT_SECONDS = 45  # after this, pages still loading are given up, so a slow shop cannot hold the whole search
METERED = ("tavily", "serpapi")  # paid per call, so their results are cached


def _cache_key(prov, it: Intent, text: str) -> str:
    sig = hashlib.sha256(f"{it.model_dump_json(exclude={'detected'})}|{text}".encode()).hexdigest()[:32]
    return f"search:{prov.name}:{it.country}:{it.budget.currency}:{sig}"


async def _call_provider(prov, it: Intent, text: str) -> tuple[list[Candidate], str, int]:
    t = time.monotonic()
    try:
        found, status = await prov.search(text, it), "ok"
    except ProviderError as e:
        found, status = [], e.code
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
        log.warning("provider %s failed: %s", prov.name, type(e).__name__)
        found, status = [], "provider_error"
    return found, status, int((time.monotonic() - t) * 1000)


async def _search_all(db, run, s, it, providers, queries, cfg: RuntimeConfig, stats) -> list[Candidate]:
    cands: list[Candidate] = []
    for prov in providers:
        # Providers that search structured data need one good query. Web search benefits from all of them.
        batch = queries if prov.per_query else queries[:1]
        metered = prov.name in METERED
        done: list[tuple] = []
        todo = []
        for q in batch:
            hit = await cache_get(_cache_key(prov, it, q.text)) if metered else None
            if hit:
                done.append((q, [Candidate(**c) for c in hit["c"]], "cached", 0))
            else:
                todo.append(q)
        for q, res in zip(todo, await asyncio.gather(*(_call_provider(prov, it, q.text) for q in todo)), strict=True):
            done.append((q, *res))
            if metered:
                stats["provider_calls"] += 1
                if res[0]:
                    await cache_set(_cache_key(prov, it, q.text), {"c": [vars(c) for c in res[0]]}, timedelta(minutes=cfg.search_ttl_min))
        for q, found, st, ms in done:
            db.add(SearchQuery(session_id=s.id, provider=prov.name, query_text=q.text, status=st, latency_ms=ms, result_count=len(found)))
            cands += found
        bad = [st for _, _, st, _ in done if st not in ("ok", "cached")]
        status, total = bad[0] if len(bad) == len(done) else "ok", sum(len(d[1]) for d in done)
        stats["providers"].append({"provider": prov.name, "status": status, "results": total})
        await run.say("searching", f"{prov.name}: {total} links" if status == "ok" else f"{prov.name}: {status}, continuing without it",
                      "ok" if status == "ok" else "warn")
    return cands


async def _extract_all(db, run, top: list[Candidate], demo: bool, cfg: RuntimeConfig, stats, usage: Usage) -> list[Offer]:
    offers: dict = {}
    fresh = datetime.now(UTC) - timedelta(minutes=cfg.offer_ttl_min)
    cached = {o.url: o for o in await db.scalars(select(Offer).where(Offer.url.in_([c.url for c in top]), Offer.checked_at > fresh))}
    for c in top:
        if o := cached.get(c.url):
            offers[o.id] = o
            stats["cache_hits"] += 1
            stats["pages_checked"] += 1
    if cached:
        await run.say("extracting", f"{len(cached)} pages were checked in the last {cfg.offer_ttl_min} minutes, reusing them", "ok")
    todo = [c for c in top if c.url not in cached]
    fetcher: PageFetcher = DemoFetcher() if demo else await shared_fetcher(db)
    key = get_settings().firecrawl_api_key
    fallback = FirecrawlFetcher(key, fetcher) if key and not demo else None
    sem, end = asyncio.Semaphore(6), time.monotonic() + EXTRACT_SECONDS
    one_by_one: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
    refused: set[str] = set()  # shops that said "too many requests" during this search

    async def load(c: Candidate) -> tuple[Candidate, str, Extracted | None, str | None]:
        dom = domain_of(c.url)
        async with one_by_one[dom], sem:
            err = "rate_limited" if dom in refused else None
            for f in () if err else filter(None, (fetcher, fallback if PRODUCT_PATH.search(c.url) else None)):
                try:
                    async with asyncio.timeout(min(30 if f is fallback else 20, max(0, end - time.monotonic()))):
                        pg = await f.fetch(c.url)
                    ex = await asyncio.to_thread(parse_html, pg.body, pg.via)
                    if ex.is_product and ex.get("title"):
                        return c, pg.url, ex, None
                    err = "not_a_product_page"
                except ProviderError as e:
                    err = e.code
                    if err == "rate_limited":
                        refused.add(dom)
                    # "rate_limited" is the shop saying no. Asking again through another service would be going around it.
                    if err in ("robots_disallowed", "retailer_blocked", "rate_limited", "blocked_address", "invalid_url", "gone"):
                        break
                except TimeoutError:
                    err = "provider_timeout"
            if c.listing and c.listing.get("price") and err not in ("retailer_blocked", "blocked_address", "invalid_url", "gone"):
                return c, c.url, parse_listing(c.listing), err
            return c, c.url, None, err

    llm = get_llm() if not demo else None
    for fut in asyncio.as_completed([load(c) for c in todo]):
        c, url, ex, err = await fut
        dom = domain_of(url)
        if not ex:
            stats["pages_failed"] += 1
            await run.say("extracting", f"{dom}: {(err or 'extraction_failed').replace('_', ' ')}, skipped", "warn")
            continue
        if err:
            await run.say("extracting", f"{dom}: {err.replace('_', ' ')}, using its Google listing instead", "warn")
        cat = tx.find_category(ex.get("title"))
        miss = [f for f in ("material", "color", "sizes") if f not in ex.facts and (f != "sizes" or (cat and tx.CATEGORIES[cat].sizes))]
        if miss and llm:
            await reuse_llm_facts(db, url, ex, cfg.specs_ttl_hours)
            await llm_fill(ex, [f for f in miss if f not in ex.facts], llm, usage)
        try:
            async with db.begin_nested():
                o = await ingest(db, url, ex)
        except ProviderError as e:
            stats["pages_failed"] += 1
            await run.say("extracting", f"{dom}: {e.code.replace('_', ' ')}, skipped", "warn")
            continue
        offers[o.id] = o
        stats["pages_checked"] += 1
        got = {e.field for e in await db.scalars(select(ProductEvidence).where(ProductEvidence.offer_id == o.id))}
        gone = [f for f in ("price", "availability", "material", "color", "rating") if f not in got]
        await run.say("extracting", f"{dom}: {o.product.title[:70]}" + (f" (not found: {', '.join(gone)})" if gone else ""), "warn" if "price" in gone else "ok")
    return list(offers.values())


async def _sponsored(db, it: Intent, ids: list) -> Offer | None:
    d = next((d for d in DEMO if d.sponsored and DEMO_RETAILERS[d.r][2] == it.country and tx.find_category(d.title) == it.category), None)
    if not d:
        return None
    o = await ingest(db, d.url, parse_html((await DemoFetcher().fetch(d.url)).body), sponsored=True)
    return o if o.id not in ids else None


def _rec(s, o: Offer, x, status: str, cfg: RuntimeConfig, code=None, reason=None, other_offers=()) -> Recommendation:
    return Recommendation(session_id=s.id, offer_id=o.id, product_id=o.product_id, status=status, exclusion_code=code, explanation={
        "item": ItemT.dump_python(x, mode="json"), "offer": offer_out(o, x, cfg.stale_after_min).model_dump(mode="json"),
        "reason": reason, "other_offers": list(other_offers)})


async def _finish(db, run: Run, s: SearchSession, status: str, stats: dict, usage: Usage, t0: float, error: str | None = None):
    secs = round(time.monotonic() - t0, 2)
    cov = {**stats, "seconds": secs, "llm": vars(usage)}
    done = await db.execute(update(SearchSession).where(SearchSession.id == s.id, SearchSession.run == run.run).values(
        status=status, error_code=error, coverage=cov, progress=list(run.lines), finished_at=datetime.now(UTC)))
    if done.rowcount == 0:
        await db.rollback()
        raise Superseded
    n = len([r for r in await session_recs(db, s) if r.status == "eligible"])
    db.add(Event(user_id=s.user_id, event_name="search_completed" if status == "completed" else "search_failed", payload={
        "session_id": str(s.id), "results": n, "seconds": secs, "error": error, "pages_checked": stats["pages_checked"],
        "pages_failed": stats["pages_failed"], "cache_hits": stats["cache_hits"], "provider_calls": stats["provider_calls"], **vars(usage)}))
    await db.commit()


async def run_index(p: dict) -> None:
    async with SessionLocal() as db:
        r = await db.get(Retailer, p["retailer_id"])
        if not r or r.policy_status != "approved" or r.is_demo:
            return
        n = await index_retailer(db, r, await shared_fetcher(db))
        log.info("indexed %s: %d items, error=%s", r.domain, n, r.provider_metadata.get("last_error"))


async def run_tryon(p: dict) -> None:
    async with SessionLocal() as db:
        j = await db.get(TryonJob, p["job_id"])
        if not j or j.status not in ("queued", "running") or not j.input_path:
            return
        j.status = "running"
        await db.commit()
        o = await db.get(Offer, j.offer_id)
        x = (await items_for(db, [o]))[str(o.id)]
        prov = get_tryon_provider()
        out = None
        try:
            product = None
            if not prov.is_mock and o.images:
                product = await (await shared_fetcher(db)).fetch_bytes(o.images[0]["url"])
            out = await prov.render(private_path(j.input_path).read_bytes(), product, x.category or "", x.color_family)
            status, err = "completed", None
        except ProviderError as e:
            status, err = "failed", e.code
        except FileNotFoundError:
            status, err = "deleted", None
        name = save_private(out) if out else None
        # The user may have deleted the photo while the provider was working.
        done = await db.execute(update(TryonJob).where(TryonJob.id == j.id, TryonJob.status == "running").values(
            status=status, error_code=err, output_path=name))
        if done.rowcount == 0:
            delete_private(name)
        db.add(Event(user_id=j.user_id, event_name=f"tryon_{status}", payload={"product_id": str(j.product_id), "error": err, "provider": prov.name}))
        await db.commit()


async def purge_expired_photos(db: AsyncSession) -> int:
    now = datetime.now(UTC)
    rows = (await db.scalars(select(TryonJob).where(TryonJob.status != "deleted", TryonJob.input_expiry <= now))).all()
    for j in rows:
        delete_private(j.input_path)
        delete_private(j.output_path)
        j.status, j.input_path, j.output_path = "deleted", None, None
    await db.commit()
    return len(rows)


async def on_final_failure(kind: str, p: dict) -> None:
    async with SessionLocal() as db, db.begin():
        if kind == "search":
            await db.execute(update(SearchSession).where(SearchSession.id == p["session_id"], SearchSession.run == p["run"])
                             .values(status="failed", error_code="internal_error", finished_at=datetime.now(UTC)))
        elif kind == "tryon":
            await db.execute(update(TryonJob).where(TryonJob.id == p["job_id"], TryonJob.status != "deleted")
                             .values(status="failed", error_code="internal_error"))


HANDLERS = {"search": run_search, "index": run_index, "tryon": run_tryon}
__all__ = ["HANDLERS", "CatalogItem", "on_final_failure", "purge_expired_photos"]
