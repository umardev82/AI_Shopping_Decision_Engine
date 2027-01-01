from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func, select

from app.api.deps import CurrentUser, Db, client_key
from app.core.cache import rate_limit
from app.core.errors import AppError
from app.core.runtime import load_config
from app.models import Event, Offer, TryonJob, User, UserPreference
from app.schemas import TryonResponse
from app.services.extraction.ingest import TRYON_CATEGORIES
from app.services.tryon import MAX_UPLOAD, clean_photo, get_tryon_provider, private_path, save_private, sign_link, verify_link
from app.workers.queue import dispatch, enqueue

router = APIRouter(prefix="/api", tags=["try-on"])


async def _used_today(db: Db, user_id) -> int:
    day = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return await db.scalar(select(func.count()).select_from(TryonJob).where(
        TryonJob.user_id == user_id, TryonJob.created_at >= day, TryonJob.status != "failed")) or 0


async def _out(db: Db, j: TryonJob) -> TryonResponse:
    left = max(0, (await load_config(db)).tryon_daily_limit - await _used_today(db, j.user_id))
    return TryonResponse(job_id=j.id, status=j.status, provider=j.provider, is_mock=j.provider == "mock", error_code=j.error_code,
                         input_url=sign_link(j.id, "input") if j.input_path else None,
                         output_url=sign_link(j.id, "output") if j.output_path else None, expires_at=j.input_expiry, remaining_today=left)


@router.post("/try-on", response_model=TryonResponse, status_code=202)
async def create(request: Request, db: Db, user: CurrentUser, offer_id: Annotated[UUID, Form()], photo: Annotated[UploadFile, File()],
                 consent: Annotated[bool, Form()] = False):
    if not consent:
        raise AppError("invalid_input", "We need your permission before we can use a photo.")
    o = await db.get(Offer, offer_id)
    if not o:
        raise AppError("not_found", "Product not found.", 404)
    if o.product.category not in TRYON_CATEGORIES:
        raise AppError("invalid_input", "Try-on works for clothing only.")
    # Lock the visitor row, so two requests at once cannot both take the last try-on.
    await db.scalar(select(User.id).where(User.id == user.id).with_for_update())
    limit = (await load_config(db)).tryon_daily_limit
    if await _used_today(db, user.id) >= limit:
        raise AppError("quota_exceeded", f"You have used all {limit} try-ons for today.", 429)
    data = await photo.read(MAX_UPLOAD + 1)
    clean = clean_photo(data)
    # A new cookie must not reset the quota, so there is a wider cap per address too.
    p = await db.get(UserPreference, user.id)
    now = datetime.now(UTC)
    exp = now + timedelta(hours=p.photo_retention_hours if p else 24)
    j = TryonJob(id=uuid4(), user_id=user.id, offer_id=o.id, product_id=o.product_id, status="queued", provider=get_tryon_provider().name,
                 consent_at=now, input_expiry=exp, output_expiry=exp, created_at=now)
    db.add(j)
    user.consent_flags = {**user.consent_flags, "try_on": now.isoformat()}
    await db.flush()
    await rate_limit(f"tryon:{client_key(request)}", max(limit * 5, 5), timedelta(days=1))
    j.input_path = save_private(clean)
    await enqueue(db, "tryon", f"tryon:{j.id}", {"job_id": str(j.id)})
    db.add(Event(user_id=user.id, event_name="tryon_requested", payload={"product_id": str(o.product_id)}))
    await db.commit()
    await dispatch(db)
    return await _out(db, j)


async def _own(db: Db, user: User, job_id: UUID) -> TryonJob:
    j = await db.get(TryonJob, job_id)
    if not j or j.user_id != user.id:
        raise AppError("not_found", "Try-on not found.", 404)
    return j


@router.get("/try-on/{job_id}", response_model=TryonResponse)
async def status(job_id: UUID, db: Db, user: CurrentUser):
    return await _out(db, await _own(db, user, job_id))


@router.get("/try-on/{job_id}/image")
async def image(job_id: UUID, token: str, db: Db, user: CurrentUser):
    """Needs both the short-lived signed link and the owner's cookie."""
    j, kind = await _own(db, user, job_id), verify_link(token, job_id)
    name = j.input_path if kind == "input" else j.output_path
    if not name or j.input_expiry <= datetime.now(UTC) or not private_path(name).exists():
        raise AppError("not_found", "This photo was deleted.", 404)
    return FileResponse(private_path(name), media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})
