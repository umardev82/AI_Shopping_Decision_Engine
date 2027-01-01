from uuid import UUID

from fastapi import APIRouter, Response
from sqlalchemy import select

from app.api.deps import COOKIE, CurrentUser, Db
from app.models import Event, SearchSession, TryonJob, User, UserPreference
from app.schemas import EventIn, Preferences, ProfileResponse
from app.services.tryon import delete_private

router = APIRouter(prefix="/api", tags=["profile"])


def prefs_out(u: User, p: UserPreference | None) -> Preferences:
    if not p:
        return Preferences(country=u.country)
    return Preferences(country=u.country, shoe_size=p.sizes.get("shoe"), clothing_size=p.sizes.get("clothing"), fit=p.fit,
                       height_cm=p.height_cm, styles=p.style, colors=p.colors, brands=p.brands,
                       photo_retention_hours=p.photo_retention_hours)


async def _profile(db: Db, user: User) -> ProfileResponse:
    from app.api.search import known_brands
    jobs = (await db.scalars(select(TryonJob).where(TryonJob.user_id == user.id, TryonJob.input_path.is_not(None)))).all()
    p = await db.get(UserPreference, user.id)
    return ProfileResponse(preferences=prefs_out(user, p), known_brands=(await known_brands(db))[:60], photos_stored=len(jobs),
                           photo_expires_at=max((j.input_expiry for j in jobs), default=None))


@router.get("/profile", response_model=ProfileResponse)
async def get_profile(db: Db, user: CurrentUser):
    return await _profile(db, user)


@router.put("/profile", response_model=ProfileResponse)
async def put_profile(body: Preferences, db: Db, user: CurrentUser):
    p = await db.get(UserPreference, user.id)
    if not p:
        p = UserPreference(user_id=user.id, budget_preferences={}, editable_attributes={})
        db.add(p)
    user.country = body.country
    p.sizes = {k: v.upper() for k, v in (("shoe", body.shoe_size), ("clothing", body.clothing_size)) if v}
    p.fit, p.height_cm, p.style, p.colors, p.brands = body.fit, body.height_cm, list(body.styles), list(body.colors), body.brands
    p.photo_retention_hours = body.photo_retention_hours
    await db.commit()
    return await _profile(db, user)


async def _delete_photos(db: Db, user_id: UUID) -> int:
    jobs = (await db.scalars(select(TryonJob).where(TryonJob.user_id == user_id, TryonJob.status != "deleted").with_for_update())).all()
    for j in jobs:
        delete_private(j.input_path)
        delete_private(j.output_path)
        j.status, j.input_path, j.output_path = "deleted", None, None
    return len(jobs)


@router.delete("/profile/photo", status_code=204)
async def delete_photo(db: Db, user: CurrentUser):
    n = await _delete_photos(db, user.id)
    db.add(Event(user_id=user.id, event_name="photo_deleted", payload={"count": n}))
    await db.commit()


@router.get("/profile/export")
async def export(db: Db, user: CurrentUser) -> dict:
    """Everything stored about this visitor."""
    ss = await db.scalars(select(SearchSession).where(SearchSession.user_id == user.id).order_by(SearchSession.created_at.desc()))
    ev = await db.scalars(select(Event).where(Event.user_id == user.id).order_by(Event.timestamp.desc()))
    tj = await db.scalars(select(TryonJob).where(TryonJob.user_id == user.id))
    return {"visitor_id": str(user.id), "created_at": user.created_at.isoformat(), "consent": user.consent_flags,
            "preferences": prefs_out(user, await db.get(UserPreference, user.id)).model_dump(),
            "searches": [{"query": s.raw_query, "intent": s.parsed_intent, "at": s.created_at.isoformat()} for s in ss],
            "try_ons": [{"status": j.status, "at": j.created_at.isoformat(), "expires": j.input_expiry.isoformat()} for j in tj],
            "events": [{"name": e.event_name, "payload": e.payload, "at": e.timestamp.isoformat()} for e in ev]}


@router.delete("/profile", status_code=204)
async def delete_everything(response: Response, db: Db, user: CurrentUser):
    await _delete_photos(db, user.id)
    await db.flush()
    await db.delete(user)  # preferences, searches, try-ons and events go with it
    await db.commit()
    response.delete_cookie(COOKIE, path="/")


@router.post("/events", status_code=204)
async def track(body: EventIn, db: Db, user: CurrentUser):
    db.add(Event(user_id=user.id, event_name=body.name, payload={"offer_id": str(body.offer_id) if body.offer_id else None}))
    await db.commit()


