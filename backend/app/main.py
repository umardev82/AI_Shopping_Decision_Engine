import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, text

from app.api import admin, profile, search, tryon
from app.api.deps import Db
from app.api.search import brand_options
from app.core.cache import cache_get
from app.core.config import get_settings
from app.core.countries import COUNTRIES, CURRENCIES
from app.core.db import SessionLocal, engine
from app.core.errors import AppError
from app.core.redis import RedisError, redis
from app.core.runtime import PRESETS, load_config
from app.core.seed import seed
from app.models import Job
from app.schemas import API_VERSION, CategoryOption, Health, Option, OptionsResponse
from app.services import taxonomy as tx
from app.workers.housekeeping import HEARTBEAT

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # its INFO lines would log API keys in query strings
log = logging.getLogger("api")


@asynccontextmanager
async def lifespan(_: FastAPI):
    async with SessionLocal() as db:
        await seed(db)
    yield
    await redis.aclose()
    await engine.dispose()


app = FastAPI(title="AI Shopping Decision Engine", version="1.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in get_settings().cors_origins.split(",") if o.strip()],
                   allow_credentials=True, allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"], allow_headers=["Content-Type", "X-Admin-Token"])
for r in (search.router, profile.router, tryon.router, admin.router):
    app.include_router(r)


def _error(code: str, message: str, status: int, details=None) -> JSONResponse:
    return JSONResponse({"api_version": API_VERSION, "error": {"code": code, "message": message, "details": details}}, status)


@app.exception_handler(AppError)
async def app_error(_: Request, e: AppError):
    return _error(e.code, e.message, e.status)


@app.exception_handler(RequestValidationError)
async def bad_input(_: Request, e: RequestValidationError):
    d = [{"field": ".".join(str(x) for x in i["loc"][1:]), "problem": i["msg"]} for i in e.errors()]
    return _error("invalid_input", "Some values are not valid.", 422, d)


@app.exception_handler(Exception)
async def crash(req: Request, e: Exception):
    log.exception("unhandled error on %s %s", req.method, req.url.path, exc_info=e)
    return _error("internal_error", "Something went wrong on our side. Please try again.", 500)


@app.middleware("http")
async def headers(req: Request, call_next):
    res = await call_next(req)
    res.headers["X-Content-Type-Options"] = "nosniff"
    res.headers["Referrer-Policy"] = "no-referrer"
    res.headers["X-Frame-Options"] = "DENY"
    return res


@app.get("/api/health", response_model=Health, tags=["system"])
async def health(db: Db):
    ok = worker = cache = False
    try:
        cache = bool(await redis.ping())
        worker = await cache_get(HEARTBEAT) is not None
    except RedisError:
        log.error("redis is not reachable")
    depth = 0
    try:
        await db.execute(text("select 1"))
        ok = True
        depth = await db.scalar(select(func.count()).select_from(Job).where(Job.status == "queued")) or 0
    except Exception:
        log.exception("health check failed")
    h = Health(status="ok" if ok and worker else "degraded", database=ok, redis=cache, worker=worker, queue_depth=depth,
               data_mode=get_settings().data_mode, providers=admin.provider_flags())
    return h if ok else JSONResponse(h.model_dump(), 503)


@app.get("/api/options", response_model=OptionsResponse, tags=["system"])
async def options(db: Db):
    s = get_settings()
    return OptionsResponse(
        data_mode=s.data_mode, ai_parser=bool(s.openai_api_key), tryon_provider=s.tryon_provider,
        tryon_daily_limit=(await load_config(db)).tryon_daily_limit,
        categories=[CategoryOption(value=c.key, label=c.label, group=tx.group_of(c.key), sizes=tx.SIZES.get(c.sizes, [])) for c in tx.CATEGORIES.values()],
        seasons=[Option(value=k, label=v[0]) for k, v in tx.SEASONS.items()], brands=brand_options(),
        colors=[Option(value=k, label=v[0].capitalize()) for k, v in tx.COLORS.items()],
        occasions=[Option(value=k, label=v[0][0].upper() + v[0][1:]) for k, v in tx.OCCASIONS.items() if k not in tx.SEASONS],
        styles=[Option(value=k, label=k.capitalize()) for k in tx.STYLES],
        countries=[{"code": c.code, "name": c.name, "currency": c.currency} for c in COUNTRIES.values()],
        currencies=CURRENCIES, presets=PRESETS, markets=[c.name for c in COUNTRIES.values()])
