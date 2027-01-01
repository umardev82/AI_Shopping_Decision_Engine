"""Admin commands: python -m app.cli retailers | approve <domain> | block <domain> | index <domain> | check | openapi"""
import asyncio
import json
import logging
import sys

import httpx
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal, engine
from app.core.seed import seed
from app.models import Retailer
from app.services.search.storefront import index_retailer
from app.workers.handlers import shared_fetcher


async def main(cmd: str, arg: str | None) -> int:
    async with SessionLocal() as db:
        await seed(db)
        if cmd == "retailers":
            for r in await db.scalars(select(Retailer).order_by(Retailer.is_demo, Retailer.domain)):
                print(f"{r.domain:32} {r.country or '-':3} {r.policy_status:9} {'demo' if r.is_demo else ''}")
            return 0
        r = await db.scalar(select(Retailer).where(Retailer.domain == (arg or "")))
        if not r or cmd not in ("approve", "block", "index"):
            print(__doc__ if not arg else f"Unknown retailer or command: {cmd} {arg}")
            return 1
        if cmd != "index":
            r.policy_status = {"approve": "approved", "block": "blocked"}[cmd]
            await db.commit()
            print(f"{r.domain}: {r.policy_status}")
        elif r.policy_status != "approved" or r.is_demo:
            print("Approve this retailer first")
            return 1
        else:
            n = await index_retailer(db, r, await shared_fetcher(db))
            print(f"{r.domain}: {n} products indexed, error: {r.provider_metadata.get('last_error')}")
    await engine.dispose()
    return 0


async def check() -> int:
    """Test each key with a free account call. Never prints a key."""
    s, bad = get_settings(), 0
    print(f"Data mode: {s.data_mode}")
    async with httpx.AsyncClient(timeout=15) as c:
        def bearer(k):
            return {"Authorization": f"Bearer {k}"}
        def openai_info(d):
            have = {m.get("id") for m in d.get("data") or []}
            lost = {s.model_intent, s.model_extract, s.model_explain} - have
            return f"key accepted, but it cannot use: {', '.join(sorted(lost))}" if lost else "key and models accepted (this does not check your credit)"
        tests = [
            ("Tavily", s.tavily_api_key, lambda k: c.get("https://api.tavily.com/usage", headers=bearer(k)),
             lambda d: f"{(d.get('account') or {}).get('plan_usage')} of {(d.get('account') or {}).get('plan_limit')} credits used this month"),
            ("SerpApi", s.serpapi_api_key, lambda k: c.get("https://serpapi.com/account.json", params={"api_key": k}),
             lambda d: f"{d.get('total_searches_left')} searches left"),
            ("Firecrawl", s.firecrawl_api_key, lambda k: c.get("https://api.firecrawl.dev/v2/team/credit-usage", headers=bearer(k)),
             lambda d: f"{(d.get('data') or {}).get('remainingCredits')} credits left"),
            ("OpenAI", s.openai_api_key, lambda k: c.get("https://api.openai.com/v1/models", headers=bearer(k)), openai_info)]
        for name, key, call, info in tests:
            if not key:
                print(f"{name:10} not set")
                continue
            try:
                r = await call(key)
                ok = r.status_code == 200
                msg = info(r.json()) if ok else "the key was refused" if r.status_code in (401, 403) else f"error {r.status_code}"
            except (httpx.HTTPError, ValueError) as e:
                ok, msg = False, f"could not connect ({type(e).__name__})"
            bad += not ok
            print(f"{name:10} {'OK' if ok else 'PROBLEM'}: {msg}")
    if s.data_mode == "live" and not (s.tavily_api_key or s.serpapi_api_key):
        print("Live mode needs a Tavily or SerpApi key, or an approved retailer.")
        bad += 1
    return int(bad > 0)


if __name__ == "__main__":
    if sys.argv[1:2] == ["check"]:
        logging.getLogger("httpx").setLevel(logging.WARNING)
        sys.exit(asyncio.run(check()))
    if sys.argv[1:2] == ["openapi"]:
        from app.main import app
        print(json.dumps(app.openapi()))
        sys.exit(0)
    sys.exit(asyncio.run(main(*(sys.argv[1:3] + [None, None])[:2])))
