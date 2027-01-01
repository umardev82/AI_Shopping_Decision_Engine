import io
from datetime import UTC, datetime, timedelta

from PIL import Image
from sqlalchemy import func, select, update

from app.models import Event, Job, Offer, ProductEvidence, Recommendation, SearchSession, TryonJob, User
from app.services.tryon import private_path
from app.workers.handlers import purge_expired_photos
from app.workers.queue import claim, drain, run_one

SHOES = "Navy blue formal shoes for a wedding in Lahore, size 42, under 25,000 PKR"
ADMIN = {"X-Admin-Token": "test-admin"}


async def search(c, q=SHOES, **k):
    r = await c.post("/api/search", json={"query": q, **k})
    assert r.status_code == 202, r.text
    await drain()
    return (await c.get(f"/api/search/{r.json()['session_id']}")).json()


def photo(size=(600, 800), fmt="JPEG"):
    b = io.BytesIO()
    im = Image.new("RGB", size, (180, 180, 190))
    ex = im.getexif()
    ex[0x010F] = "SecretCamera"
    im.save(b, fmt, **({"exif": ex} if fmt == "JPEG" else {}))
    return b.getvalue()


async def test_full_search(client, db):
    d = await search(client)
    assert d["status"] == "completed" and d["data_mode"] == "demo" and len(d["results"]) >= 4
    assert [r["rank"] for r in d["results"]] == list(range(1, len(d["results"]) + 1))
    top = d["results"][0]
    assert top["offer"]["title"].startswith(("Oxford cap-toe", "Classic navy derby")) and "Best Match" in {x for r in d["results"] for x in r["labels"]}
    assert isinstance(top["offer"]["price_amount"], str) and top["offer"]["price_amount"].count(".") == 1
    codes = {x["code"] for x in d["excluded"]}
    assert {"budget", "stock"} <= codes
    assert all(float(r["offer"]["price_amount"]) <= 25000 for r in d["results"])
    # one retailer timed out and the search still worked
    assert d["coverage"]["pages_failed"] >= 1 and any("provider timeout" in p["text"] for p in d["progress"])
    assert {p["stage"] for p in d["progress"]} == {"searching", "extracting", "comparing", "ranking"}


async def test_every_shown_fact_has_evidence(client, db):
    d = await search(client)
    for r in d["results"]:
        o = r["offer"]
        ev = (await client.get(f"/api/search/{d['session_id']}/evidence/{o['offer_id']}")).json()
        have = {e["field"] for e in ev["evidence"]}
        for f, k in (("price_amount", "price"), ("material", "material"), ("color", "color"), ("size_options", "sizes"), ("rating_value", "rating")):
            assert (o[f] is None) == (k not in have), (o["title"], f)
        assert all(e["source_url"].startswith("https://") and e["captured_at"] for e in ev["evidence"])


async def test_low_evidence_product_is_unknown_not_invented(client, db):
    d = await search(client)
    r = next(x for x in d["results"] if "slip-on" in x["offer"]["title"])
    assert r["offer"]["material"] is None and r["offer"]["availability_status"] == "unknown" and r["quality_score"] is None and r["confidence"] == "Low"


async def test_sponsored_never_changes_the_organic_order(client, db, monkeypatch):
    a = await search(client)
    assert a["sponsored"]["sponsored"] and a["sponsored"]["offer_id"] not in {r["offer"]["offer_id"] for r in a["results"]}
    from app.workers import handlers

    async def none(*_):
        return None
    monkeypatch.setattr(handlers, "_sponsored", none)
    b = await search(client)
    assert b["sponsored"] is None

    def key(d):
        return [(r["offer"]["offer_id"], r["total_score"]) for r in d["results"]]
    assert key(a) == key(b)


async def test_same_product_from_two_retailers_is_one_result(client, db):
    d = await search(client, "Black formal shoes for office under 25000, size 42")
    hit = [r for r in d["results"] if "Brogue oxford" in r["offer"]["title"]]
    assert len(hit) == 1 and hit[0]["offer"]["retailer_name"] == "Qadam Footwear" and hit[0]["other_offers"][0]["retailer_name"] == "Rang Bazaar"


async def test_clarification_then_edit(client, db):
    r = (await client.post("/api/search", json={"query": "I need something for Eid"})).json()
    assert r["status"] == "needs_clarification" and r["clarification"]["key"] == "category"
    url = f"/api/search/{r['session_id']}"
    assert (await client.post(url + "/clarify", json={"key": "budget", "answer": "1-2"})).status_code == 409
    r = (await client.post(url + "/clarify", json={"key": "category", "answer": "kurta"})).json()
    assert r["clarification"]["key"] == "budget"
    r = (await client.post(url + "/clarify", json={"key": "budget", "answer": ""})).json()
    assert r["status"] == "queued"
    await drain()
    d = (await client.get(url)).json()
    assert d["status"] == "completed" and d["results"]
    it = {**d["intent"], "budget": {"min": None, "max": 100, "currency": "PKR"}}
    await client.post(url + "/clarify", json={"intent": it})
    await drain()
    d = (await client.get(url)).json()
    assert d["results"] == [] and {x["code"] for x in d["excluded"]} >= {"budget"} and "Raise maximum" in d["relaxations"][0]["label"]
    await client.post(url + "/clarify", json={"intent": d["relaxations"][0]["intent"]})
    await drain()
    assert (await client.get(url)).json()["results"]


async def test_rerank_refine_compare(client, db):
    d = await search(client)
    sid = d["session_id"]
    v = (await client.post(f"/api/search/{sid}/rerank", json={"priority": "value"})).json()
    assert v["weights"]["value"] == 45 and [r["offer"]["offer_id"] for r in v["results"]] != [] and v["results"][0]["total_score"] >= v["results"][-1]["total_score"]
    assert (await client.post(f"/api/search/{sid}/rerank", json={"weights": {"match": 0, "quality": 0, "value": 0}})).status_code == 422
    base = d["results"][0]["offer"]
    c = (await client.post("/api/refine", json={"session_id": sid, "text": "cheaper please", "offer_id": base["offer_id"]})).json()
    assert c["mode"] == "cheaper" and c["results"] and all(float(r["offer"]["price_amount"]) < float(base["price_amount"]) for r in c["results"])
    b = (await client.post("/api/refine", json={"session_id": sid, "mode": "better", "offer_id": d["results"][-1]["offer"]["offer_id"]})).json()
    assert b["results"]
    ids = [r["offer"]["offer_id"] for r in d["results"][:3]]
    cmp = (await client.post("/api/compare", json={"session_id": sid, "offer_ids": ids})).json()
    assert [i["offer"]["offer_id"] for i in cmp["items"]] == ids and cmp["best"]["price"]
    assert (await client.post("/api/compare", json={"session_id": sid, "offer_ids": ids[:1]})).status_code == 422


async def test_uae_market_and_currency(client, db):
    d = await search(client, "Navy leather oxford shoes in Dubai size 42, up to 300 AED")
    assert d["intent"]["country"] == "AE" and d["results"] and all(r["offer"]["currency"] == "AED" for r in d["results"])
    d = await search(client, "formal shoes in Dubai size 42 under 80 usd")
    assert d["results"][0]["converted_currency"] == "USD" and d["results"][0]["offer"]["currency"] == "AED" and d["fx_note"]


async def test_visitors_cannot_see_each_other(client, other_client, db):
    d = await search(client)
    assert (await other_client.get(f"/api/search/{d['session_id']}")).status_code == 404
    assert (await other_client.post("/api/refine", json={"session_id": d["session_id"], "mode": "cheaper"})).status_code == 404


async def test_jobs_are_idempotent(client, db):
    d = await search(client)
    s = await db.get(SearchSession, d["session_id"])
    n = await db.scalar(select(func.count()).select_from(Recommendation))
    offers = await db.scalar(select(func.count()).select_from(Offer))
    await db.execute(update(SearchSession).where(SearchSession.id == s.id).values(status="running"))
    await db.execute(update(Job).values(status="queued"))
    await db.commit()
    await drain()
    assert await db.scalar(select(func.count()).select_from(Recommendation)) == n
    assert await db.scalar(select(func.count()).select_from(Offer)) == offers
    assert await claim() is None


async def test_crashing_job_ends_as_failed_not_success(client, db, monkeypatch):
    from app.workers import handlers

    async def boom(*_):
        raise RuntimeError("boom")
    monkeypatch.setattr(handlers, "_extract_all", boom)
    r = (await client.post("/api/search", json={"query": SHOES})).json()
    for _ in range(3):
        await db.execute(update(Job).values(run_after=datetime.now(UTC) - timedelta(seconds=1)))
        await db.commit()
        await run_one(await claim())
    d = (await client.get(f"/api/search/{r['session_id']}")).json()
    assert d["status"] == "failed" and d["error_code"] == "internal_error" and d["results"] == []


async def test_live_mode_without_sources_says_so(client, db, monkeypatch):
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "data_mode", "live")
    from app.services import fx

    async def rates(_):
        return fx.DEFAULT
    monkeypatch.setattr("app.workers.handlers.load_rates", rates)
    d = await search(client)
    assert d["status"] == "failed" and d["error_code"] == "not_set_up" and d["results"] == [] and d["data_mode"] == "live"


async def kurta(c):
    d = await search(c, "Cotton kurta for Eid under 8000")
    return d["results"][0]["offer"]["offer_id"]


async def post_photo(c, oid, data=None, consent="true"):
    return await c.post("/api/try-on", data={"offer_id": oid, "consent": consent}, files={"photo": ("me.jpg", data or photo(), "image/jpeg")})


async def test_tryon_consent_quota_and_deletion(client, other_client, db):
    oid = await kurta(client)
    assert (await post_photo(client, oid, consent="false")).json()["error"]["code"] == "invalid_input"
    assert (await post_photo(client, oid, b"<svg onload=alert(1)>")).status_code == 415
    assert await db.scalar(select(func.count()).select_from(TryonJob)) == 0
    j = (await post_photo(client, oid)).json()
    await drain()
    j = (await client.get(f"/api/try-on/{j['job_id']}")).json()
    assert j["status"] == "completed" and j["is_mock"] and j["remaining_today"] == 2
    img = await client.get(j["output_url"])
    assert img.status_code == 200 and "no-store" in img.headers["cache-control"]
    raw = (await client.get(j["input_url"])).content
    assert b"SecretCamera" not in raw  # EXIF is gone
    assert (await other_client.get(j["output_url"])).status_code == 404
    assert (await client.get(j["output_url"][:-3] + "xxx")).status_code == 403
    for _ in range(2):
        assert (await post_photo(client, oid)).status_code == 202
    assert (await post_photo(client, oid)).json()["error"]["code"] == "quota_exceeded"
    files = [p for t in await db.scalars(select(TryonJob)) for p in (t.input_path, t.output_path) if p]
    assert files and (await client.delete("/api/profile/photo")).status_code == 204
    assert not any(private_path(p).exists() for p in files)
    assert (await client.get(j["output_url"])).status_code == 404
    await drain()
    db.expire_all()
    assert {t.status for t in await db.scalars(select(TryonJob))} == {"deleted"}


async def test_expired_photos_are_purged(client, db):
    j = (await post_photo(client, await kurta(client))).json()
    await drain()
    t = await db.get(TryonJob, j["job_id"])
    path = private_path(t.input_path)
    assert path.exists()
    t.input_expiry = datetime.now(UTC) - timedelta(seconds=1)
    await db.commit()
    assert (await client.get(j["input_url"])).status_code == 404
    assert await purge_expired_photos(db) == 1 and not path.exists()


async def test_tryon_is_for_clothing_only(client, db):
    d = await search(client)
    assert (await post_photo(client, d["results"][0]["offer"]["offer_id"])).json()["error"]["code"] == "invalid_input"


async def test_profile_export_and_delete(client, db):
    p = {"country": "PK", "shoe_size": "42", "styles": ["formal"], "brands": ["Qadam"], "photo_retention_hours": 1}
    assert (await client.put("/api/profile", json=p)).json()["preferences"]["shoe_size"] == "42"
    d = await search(client, "formal shoes under 25000")
    assert d["intent"]["size"] == "42" and d["intent"]["size_required"] is False
    ex = (await client.get("/api/profile/export")).json()
    assert ex["searches"] and ex["events"]
    assert (await client.delete("/api/profile")).status_code == 204
    for m in (User, SearchSession, Event):
        assert await db.scalar(select(func.count()).select_from(m)) == 0


async def test_admin_is_protected_and_config_applies(client, db):
    assert (await client.get("/api/admin/metrics")).status_code == 403
    cfg = (await client.get("/api/admin/config", headers=ADMIN)).json()["config"]
    assert (await client.put("/api/admin/config", headers=ADMIN, json={**cfg, "tryon_daily_limit": 0})).status_code == 200
    assert (await post_photo(client, await kurta(client))).json()["error"]["code"] == "quota_exceeded"
    m = (await client.get("/api/admin/metrics", headers=ADMIN)).json()
    assert m["searches"] == 1 and m["search_success_rate"] == 1 and m["evidence_sources"]["jsonld"] > 0
    rs = (await client.get("/api/admin/retailers", headers=ADMIN)).json()
    assert {r["policy_status"] for r in rs if not r["is_demo"]} == {"review"}
    assert (await client.post("/api/admin/retailers", headers=ADMIN, json={"name": "X", "domain": "http://x", "country": "PK"})).status_code == 422


async def test_rate_limit_and_errors(client, db):
    assert (await client.post("/api/search", json={"query": "x"})).json()["error"]["code"] == "invalid_input"
    codes = [(await client.post("/api/search", json={"query": "something"})).status_code for _ in range(31)]
    assert codes[29] == 202 and codes[30] == 429
    h = (await client.get("/api/health")).json()
    assert h["database"] and h["redis"] and not h["worker"] and h["status"] == "degraded"  # no worker is running in tests


async def test_page_changes_replace_old_evidence(client, db):
    d = await search(client)
    oid = d["results"][0]["offer"]["offer_id"]
    n = await db.scalar(select(func.count()).select_from(ProductEvidence).where(ProductEvidence.offer_id == oid))
    await db.execute(update(Offer).values(checked_at=datetime.now(UTC) - timedelta(days=1)))
    await db.commit()
    await search(client)
    assert await db.scalar(select(func.count()).select_from(ProductEvidence).where(ProductEvidence.offer_id == oid)) == n


async def test_live_search_with_unreadable_shops(client, db, monkeypatch):
    """A shop that refuses us is not asked again. Its Google listing is used and labelled."""
    from app.core.config import get_settings
    from app.core.errors import ProviderError
    from app.services import fx
    from app.services.search import Candidate
    from app.workers import handlers
    monkeypatch.setattr(get_settings(), "data_mode", "live")
    monkeypatch.setattr(get_settings(), "firecrawl_api_key", "k")

    async def rates(_):
        return fx.DEFAULT

    async def shop(_):
        return Shop()

    class Shop:
        async def fetch(self, url):
            raise ProviderError("rate_limited", url)

    class Never:
        def __init__(self, *_): ...

        async def fetch(self, url):
            raise AssertionError("must not go around a rate limit")

    class Google:
        name, per_query = "serpapi", False

        async def search(self, q, it):
            def one(i, **k):
                return Candidate(f"https://shop{i}.pk/products/x", "Navy formal shoes for men", self.name, listing={
                    "title": "Navy formal shoes for men", "price": "Rs 9,500", "currency": "PKR", "availability": "InStock", "rating": 4.5, "reviews": 40, **k})
            return [one(1), one(2, price=None), one(3, price="$20", currency=None)]
    monkeypatch.setattr(handlers, "load_rates", rates)
    monkeypatch.setattr(handlers, "shared_fetcher", shop)
    monkeypatch.setattr(handlers, "FirecrawlFetcher", Never)
    monkeypatch.setattr(handlers, "build_providers", lambda *_: [Google()])
    d = await search(client, "Navy formal shoes under 25000 PKR size 42")
    assert d["status"] == "completed" and d["data_mode"] == "live" and len(d["results"]) == 1 and d["sponsored"] is None
    r = d["results"][0]
    assert r["offer"]["price_amount"] == "9500.00" and r["confidence"] != "High" and "Google listing" in r["confidence_reason"] and not r["offer"]["is_demo"] and r["offer"]["from_google"]
    ev = (await client.get(f"/api/search/{d['session_id']}/evidence/{r['offer']['offer_id']}")).json()["evidence"]
    assert {e["source_type"] for e in ev} == {"shopping"}
    assert "price_unknown" in {x["code"] for x in d["excluded"]}
