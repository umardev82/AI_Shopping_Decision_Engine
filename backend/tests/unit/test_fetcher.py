import httpx
import pytest

from app.core.errors import ProviderError
from app.services.extraction import fetcher as F


def make(handler, **k):
    return F.SafeFetcher(client=httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=False), **k)


@pytest.fixture
def public_dns(monkeypatch):
    async def fake(host, port):
        if host.startswith("internal"):
            raise ProviderError("blocked_address", host)
        return "93.184.216.34"
    monkeypatch.setattr(F, "resolve_public", fake)


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "10.0.0.5", "192.168.1.1", "169.254.169.254", "0.0.0.0", "::1", "::ffff:127.0.0.1", "100.64.0.1"])
async def test_private_addresses_are_blocked(host):
    with pytest.raises(ProviderError) as e:
        await F.resolve_public(host, 443)
    assert e.value.code == "blocked_address"


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://a.pk/x", "http://u:p@a.pk/", "http://a.pk:8080/", "https:///x", "http://a.pk:99999/"])
def test_bad_urls(url):
    with pytest.raises(ProviderError):
        F.check_url(url)


async def test_robots_redirects_and_pinned_ip(public_dns):
    seen = []

    def h(r):
        seen.append((r.url.host, r.headers["host"], r.url.path))
        if r.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /private")
        if r.url.path == "/go":
            return httpx.Response(302, headers={"location": "http://internal.local/admin"})
        return httpx.Response(200, text="ok")
    f = make(h)
    assert (await f.fetch("https://shop.pk/products/a")).body == "ok"
    assert all(ip == "93.184.216.34" and host == "shop.pk" for ip, host, _ in seen)
    with pytest.raises(ProviderError) as e:
        await f.fetch("https://shop.pk/private/x")
    assert e.value.code == "robots_disallowed"
    with pytest.raises(ProviderError) as e:
        await f.fetch("https://shop.pk/go")
    assert e.value.code == "blocked_address"


async def test_blocked_rate_limited_and_huge(public_dns, monkeypatch):
    def h(r):
        if r.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(429, headers={"retry-after": "1"}) if r.url.path == "/429" else httpx.Response(200, content=b"x" * 50)
    f = make(h, blocked={"bad.pk"})
    with pytest.raises(ProviderError) as e:
        await f.fetch("https://www.bad.pk/x")
    assert e.value.code == "retailer_blocked"
    monkeypatch.setattr(F, "MAX_BYTES", 10)
    with pytest.raises(ProviderError) as e:
        await f.fetch("https://a.pk/x")
    assert e.value.code == "page_too_large"
    with pytest.raises(ProviderError) as e:
        await f.fetch("https://b.pk/429")
    assert e.value.code == "rate_limited"
