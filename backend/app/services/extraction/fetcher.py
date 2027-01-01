"""Safe page fetching: SSRF guard, robots.txt, per-platform throttling and size limits."""
import asyncio
import ipaddress
import logging
import socket
import time
from collections import defaultdict
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from app.core.config import get_settings
from app.core.errors import ProviderError
from app.core.redis import PREFIX, RedisError, redis

log = logging.getLogger("fetcher")
MAX_BYTES = 6_000_000
MAX_REDIRECTS = 4


@dataclass
class Page:
    url: str
    status: int
    body: str
    via: str = "direct"  # direct | provider


class PageFetcher(Protocol):
    async def fetch(self, url: str) -> Page: ...


async def resolve_public(host: str, port: int) -> str:
    """Resolve once and return a public IP. Any private address blocks the whole host."""
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as e:
        raise ProviderError("dns_failed", host) from e
    ips = [ipaddress.ip_address(i[4][0].split("%")[0]) for i in infos]
    if not ips or any(not ip.is_global or ip.is_multicast for ip in ips):
        raise ProviderError("blocked_address", host)
    return str(next((ip for ip in ips if ip.version == 4), ips[0]))


def check_url(url: str) -> tuple[str, str, int]:
    try:
        p = urlsplit(url)
        port = p.port or (443 if p.scheme == "https" else 80)
    except ValueError as e:
        raise ProviderError("invalid_url", url) from e
    if p.scheme not in ("http", "https") or not p.hostname or p.username or p.password or port not in (80, 443):
        raise ProviderError("invalid_url", url)
    return p.scheme, p.hostname.lower(), port


class LocalThrottle:
    """Keeps a gap between requests to one group of shops, inside one process."""
    def __init__(self):
        self._next: dict[str, float] = {}

    async def reserve(self, group: str, interval: float) -> float:
        now = time.monotonic()
        at = max(now, self._next.get(group, 0))
        self._next[group] = at + interval
        return at - now

    async def back_off(self, group: str, delay: float) -> None:
        self._next[group] = max(self._next.get(group, 0), time.monotonic() + delay)


class RedisThrottle:
    """The same, shared by all worker processes. Uses the Redis clock, so servers need not agree on the time."""
    _RESERVE = """
        local t = redis.call('TIME') local now = t[1] * 1000 + math.floor(t[2] / 1000)
        local at = math.max(now, tonumber(redis.call('GET', KEYS[1]) or 0))
        local nxt = at + tonumber(ARGV[1])
        if ARGV[2] == 'back_off' then nxt = math.max(at, now + tonumber(ARGV[1])) end
        redis.call('SET', KEYS[1], string.format('%.0f', nxt), 'PX', math.max(1, math.ceil(nxt - now)))
        return math.floor(at - now)"""

    async def _call(self, group: str, seconds: float, mode: str) -> float:
        try:
            return int(await redis.eval(self._RESERVE, 1, f"{PREFIX}throttle:{group}", int(seconds * 1000), mode)) / 1000
        except RedisError as e:  # without a shared clock we could flood a shop, so do not fetch
            raise ProviderError("throttle_unavailable", group) from e

    async def reserve(self, group: str, interval: float) -> float:
        return await self._call(group, interval, "reserve")

    async def back_off(self, group: str, delay: float) -> None:
        await self._call(group, delay, "back_off")


class SafeFetcher:
    def __init__(self, groups: dict[str, str] | None = None, blocked: set[str] | None = None,
                 client: httpx.AsyncClient | None = None, throttle: LocalThrottle | RedisThrottle | None = None):
        s = get_settings()
        self.ua, self.interval = s.user_agent, s.fetch_interval_s
        self.groups, self.blocked = groups or {}, blocked or set()
        self.client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(15, connect=8), follow_redirects=False, trust_env=False,
            headers={"User-Agent": self.ua, "Accept": "text/html,application/json;q=0.9", "Accept-Language": "en"})
        self._robots: dict[str, RobotFileParser] = {}
        self._robots_lock: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self.throttle = throttle or LocalThrottle()

    async def close(self):
        await self.client.aclose()

    def group(self, host: str) -> str:
        return self.groups.get(host.removeprefix("www."), host)

    async def _throttle(self, host: str):
        if (wait := await self.throttle.reserve(self.group(host), self.interval)) > 0:
            await asyncio.sleep(wait)

    async def _get(self, url: str) -> httpx.Response:
        """One hop. Connects to the IP that was checked, so DNS cannot change in between."""
        _, host, port = check_url(url)
        if any(host == b or host.endswith("." + b) for b in self.blocked):
            raise ProviderError("retailer_blocked", host)
        ip = await resolve_public(host, port)
        await self._throttle(host)
        u = httpx.URL(url)
        req = self.client.build_request("GET", u.copy_with(host=ip), headers={"Host": host}, extensions={"sni_hostname": host})
        try:
            r = await self.client.send(req, stream=True)
            try:
                buf = bytearray()
                async for chunk in r.aiter_bytes():
                    buf += chunk
                    if len(buf) > MAX_BYTES:
                        raise ProviderError("page_too_large", host)
            finally:
                await r.aclose()
        except httpx.TimeoutException as e:
            raise ProviderError("provider_timeout", host) from e
        except httpx.HTTPError as e:
            raise ProviderError("connection_failed", host) from e
        r._content = bytes(buf)
        if r.status_code == 429:
            try:
                delay = min(60.0, float(r.headers.get("retry-after", "20")))
            except ValueError:
                delay = 20.0
            await self.throttle.back_off(self.group(host), delay)
            raise ProviderError("rate_limited", host)
        return r

    async def _follow(self, url: str, robots: bool = True) -> tuple[str, httpx.Response]:
        for _ in range(MAX_REDIRECTS + 1):
            if robots and not await self.allowed(url):
                raise ProviderError("robots_disallowed", url)
            r = await self._get(url)
            if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                url = urljoin(url, r.headers["location"])
                continue
            return url, r
        raise ProviderError("too_many_redirects", url)

    async def allowed(self, url: str) -> bool:
        scheme, host, _ = check_url(url)
        async with self._robots_lock[host]:
            if host not in self._robots:
                rp = RobotFileParser()
                _, r = await self._follow(f"{scheme}://{host}/robots.txt", robots=False)
                if r.status_code in (401, 403) or r.status_code >= 500:
                    rp.disallow_all = True
                elif r.status_code >= 400:
                    rp.allow_all = True
                else:
                    rp.parse(r.text.splitlines())
                self._robots[host] = rp
        return self._robots[host].can_fetch(self.ua, url)

    async def fetch(self, url: str) -> Page:
        final, r = await self._follow(url)
        if r.status_code >= 400:
            raise ProviderError("gone" if r.status_code in (404, 410) else "http_error", f"{r.status_code}")
        return Page(final, r.status_code, r.text)

    async def fetch_bytes(self, url: str) -> bytes:
        _, r = await self._follow(url)
        if r.status_code >= 400:
            raise ProviderError("http_error", f"{r.status_code}")
        return r.content


class FirecrawlFetcher:
    """Managed browser for pages that need JavaScript. Used only after a direct fetch found no product."""

    def __init__(self, api_key: str, guard: SafeFetcher):
        self.key, self.guard = api_key, guard

    async def fetch(self, url: str) -> Page:
        _, host, port = check_url(url)
        await resolve_public(host, port)
        if not await self.guard.allowed(url):
            raise ProviderError("robots_disallowed", url)
        try:
            async with httpx.AsyncClient(timeout=45) as c:
                r = await c.post("https://api.firecrawl.dev/v2/scrape", headers={"Authorization": f"Bearer {self.key}"},
                                 json={"url": url, "formats": ["rawHtml"], "onlyMainContent": False, "timeout": 40000})
        except httpx.TimeoutException as e:
            raise ProviderError("provider_timeout", "firecrawl") from e
        except httpx.HTTPError as e:
            raise ProviderError("connection_failed", "firecrawl") from e
        d = r.json().get("data") if r.status_code == 200 else None
        if not d or not d.get("rawHtml"):
            raise ProviderError("extraction_failed", f"firecrawl {r.status_code}")
        final = (d.get("metadata") or {}).get("url") or url
        check_url(final)
        return Page(final, 200, d["rawHtml"], via="provider")
