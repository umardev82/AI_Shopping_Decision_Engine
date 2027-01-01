import json

import httpx
import pytest

from app.core.errors import ProviderError
from app.schemas import Budget, Intent
from app.services.search import Candidate, SerpApiProvider, TavilyProvider, merge_and_rank, plan_queries
from app.services.search.storefront import to_row

IT = Intent(category="formal_shoes", color="navy", occasion="wedding", budget=Budget(max=25000), size="42", brand="Qadam")


AE = IT.model_copy(update={"country": "AE", "budget": Budget(max=500, currency="AED")})


def client(h):
    return httpx.AsyncClient(transport=httpx.MockTransport(h))


def test_query_plan_has_3_to_6_distinct_purposes():
    for it in (IT, Intent(category="bag"), Intent()):
        q = plan_queries(it)
        assert 3 <= len(q) <= 6 and len({x.purpose for x in q}) == len(q)


async def test_tavily_contract():
    def h(r):
        b = json.loads(r.content)
        assert r.headers["authorization"] == "Bearer k" and b["country"] == "pakistan" and "q" not in b
        return httpx.Response(200, json={"results": [{"url": "https://a.pk/products/x", "title": "X", "content": "c", "score": .9}]})
    assert (await TavilyProvider("k", client(h)).search("shoes", IT))[0].url == "https://a.pk/products/x"
    for code, want in ((429, "rate_limited"), (401, "invalid_api_key"), (500, "provider_error")):
        with pytest.raises(ProviderError) as e:
            await TavilyProvider("k", client(lambda r, c=code: httpx.Response(c))).search("s", IT)
        assert e.value.code == want


async def test_serpapi_reads_merchant_links():
    def h(r):
        if r.url.params["engine"] == "google_shopping":
            assert r.url.params["gl"] == "ae" and r.url.params["max_price"] == "500"
            return httpx.Response(200, json={"shopping_results": [{"title": "Shoe", "immersive_product_page_token": "t"}, {"title": "no token"}]})
        return httpx.Response(200, json={"product_results": {"stores": [{"name": "A", "link": "https://a.pk/products/1", "price": "AED 5"}, {"name": "B"}]}})
    assert [c.url for c in await SerpApiProvider("k", client(h)).search("shoes", AE)] == ["https://a.pk/products/1"]


def test_merge_removes_duplicates_listings_and_social():
    c = [Candidate(u, "Navy formal shoes", "t") for u in (
        "https://a.pk/products/x", "http://a.pk/products/x?utm_source=1", "https://a.pk/collections/all", "https://facebook.com/p/1", "https://a.pk/",
        "https://b.pk/products/1", "https://b.pk/products/2", "https://b.pk/products/3")]
    top, unique, dropped = merge_and_rank(c, IT, {}, 10, 2)
    assert unique == 7 and dropped == 3
    assert sum("b.pk" in x.url for x in top) == 2 and sum("a.pk" in x.url for x in top) == 1


def test_storefront_row():
    r = to_row({"title": "Wide Leg Pants", "handle": "f-1", "vendor": "Women", "product_type": "TROUSERS", "tags": ["Off White"], "body_html": "<p>100% Cotton</p>",
                "variants": [{"price": "4090.00", "available": False}, {"price": "4990.00", "available": True}], "options": [{"name": "Color", "values": ["Sand"]}]}, "o.pk", None, None)
    assert r["category"] == "trousers" and r["gender"] == "women" and str(r["price"]) == "4090.00" and r["available"] and r["color"] == "beige"
    assert to_row({"title": "x", "handle": "../../etc"}, "o.pk", None, None) is None


STORE = {"name": "A", "link": "https://a.pk/products/1", "title": "Navy Leather Oxford Shoes for Men", "price": "AED 185", "rating": 4.6, "reviews": 80,
         "details_and_offers": ["In stock online"]}


async def test_serpapi_listing_becomes_labelled_facts():
    from app.services.extraction.parser import parse_listing

    def h(r):
        if r.url.params["engine"] == "google_shopping":
            return httpx.Response(200, json={"shopping_results": [{"title": "Shoe", "immersive_product_page_token": "t"}]})
        return httpx.Response(200, json={"product_results": {"brand": "Qadam", "thumbnails": ["https://i/x.jpg"], "stores": [
            STORE, {"link": "https://b.pk/products/2", "title": "Shoe", "price": "$20", "rating": 5}]}})
    a, b = await SerpApiProvider("k", client(h)).search("shoes", AE)
    ex = parse_listing(a.listing)
    assert ex.get("price") == ("AED 185", "AED") and ex.get("rating") == (4.6, 5.0, 80) and ex.get("availability") == "InStock"
    assert {f.source for f in ex.facts.values()} == {"shopping"} and max(f.confidence for f in ex.facts.values()) <= .75
    assert "sizes" not in ex.facts
    assert b.listing["currency"] is None and "rating" not in parse_listing(b.listing).facts
    top, *_ = merge_and_rank([Candidate(a.url, a.title, "tavily"), a], IT, {}, 5, 5)
    assert top[0].listing["price"] == "AED 185"


async def test_pakistan_uses_google_search_for_product_pages():
    """Shapes copied from real SerpApi answers. Google Shopping refuses gl=pk."""
    seen = []

    def h(r):
        p = r.url.params
        assert p["engine"] == "google" and p["gl"] == "pk"
        seen.append(p["q"])
        if p.get("start"):
            return httpx.Response(500)
        rich = {"bottom": {"detected_extensions": {"price": 5495.0, "currency": "Rs"}, "extensions": ["Rs 5,495.00", "In stock"]}}
        host = "d.com.pk" if p["q"].startswith("site:pk") else "d.in"
        return httpx.Response(200, json={"organic_results": [{"link": f"https://{host}/products/x", "title": "Men's Navy Shoes", "thumbnail": "https://i/t.jpg", "rich_snippet": rich},
                                                             {"link": f"https://{host}/collections/y", "title": "All"}]})
    a, b, c, _ = await SerpApiProvider("k", client(h)).search("navy shoes", IT)
    assert len(seen) == 3
    assert (a.listing["price"], a.listing["currency"], a.listing["availability"]) == ("Rs 5,495.00", "PKR", "InStock")
    assert a.listing["image"] == "https://i/t.jpg"
    assert b.listing is None and c.listing["currency"] is None
    with pytest.raises(ProviderError) as e:
        await SerpApiProvider("k", client(lambda r: httpx.Response(401))).search("s", IT)
    assert e.value.code == "invalid_api_key"


def test_articles_are_not_products_and_words_are_not_repeated():
    c = [Candidate(u, "Navy formal shoes", "t") for u in ("https://a.pk/blogs/news/best-shoes", "https://b.com/article/navy-shoes", "https://c.pk/products/x")]
    assert [x.url for x in merge_and_rank(c, IT, {}, 10, 2)[0]] == ["https://c.pk/products/x"]
    q = plan_queries(Intent(category="formal_shoes", color="navy", gender="men", keywords=["men", "leather"]))[0].text
    assert q.split().count("men") == 1 and "leather" in q


def test_season_and_own_item_reach_the_queries():
    q = [x.text for x in plan_queries(Intent(item="Belt", season="winter", color="brown", gender="men", keywords=["belts", "leather"]))]
    assert q[0] == "winter brown men leather Belt" and all("Belt" in x and "clothing" not in x for x in q)
