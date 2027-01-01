"""Relational schema. Product and offer are separate: one product, many retailers."""
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    type_annotation_map = {datetime: DateTime(timezone=True), dict[str, Any]: JSONB, list[Any]: JSONB}


def pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def created() -> Mapped[datetime]:
    return mapped_column(server_default=func.now())


def user_fk(nullable=False):
    return mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=nullable)


class User(Base):
    """Anonymous visitor, identified by a signed httpOnly cookie."""
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = pk()
    created_at: Mapped[datetime] = created()
    locale: Mapped[str] = mapped_column(String(16), default="en")
    country: Mapped[str | None] = mapped_column(String(2))
    consent_flags: Mapped[dict[str, Any]] = mapped_column(default=dict)


class UserPreference(Base):
    __tablename__ = "user_preferences"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    sizes: Mapped[dict[str, Any]] = mapped_column(default=dict)
    fit: Mapped[str | None] = mapped_column(String(20))
    height_cm: Mapped[int | None] = mapped_column(Integer)
    style: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    colors: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    brands: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    budget_preferences: Mapped[dict[str, Any]] = mapped_column(default=dict)
    editable_attributes: Mapped[dict[str, Any]] = mapped_column(default=dict)
    photo_retention_hours: Mapped[int] = mapped_column(Integer, default=24)


class Retailer(Base):
    __tablename__ = "retailers"
    id: Mapped[uuid.UUID] = pk()
    name: Mapped[str] = mapped_column(String(200))
    domain: Mapped[str] = mapped_column(String(255), unique=True)
    country: Mapped[str | None] = mapped_column(String(2))
    # review = terms not reviewed yet, approved = feed may be indexed, blocked = never fetched
    policy_status: Mapped[str] = mapped_column(String(20), default="review")
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    provider_metadata: Mapped[dict[str, Any]] = mapped_column(default=dict)


class SearchSession(Base):
    __tablename__ = "search_sessions"
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = user_fk()
    raw_query: Mapped[str] = mapped_column(Text)
    parsed_intent: Mapped[dict[str, Any]] = mapped_column(default=dict)
    parser: Mapped[str] = mapped_column(String(40), default="rules")
    country: Mapped[str] = mapped_column(String(2))
    data_mode: Mapped[str] = mapped_column(String(10))
    weights: Mapped[dict[str, Any]] = mapped_column(default=dict)
    # needs_clarification | queued | running | completed | failed
    status: Mapped[str] = mapped_column(String(24), index=True)
    stage: Mapped[str | None] = mapped_column(String(20))
    clarification: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error_code: Mapped[str | None] = mapped_column(String(40))
    progress: Mapped[list[Any]] = mapped_column(default=list)
    coverage: Mapped[dict[str, Any]] = mapped_column(default=dict)
    run: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = created()
    finished_at: Mapped[datetime | None]


class SearchQuery(Base):
    __tablename__ = "search_queries"
    id: Mapped[uuid.UUID] = pk()
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("search_sessions.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(String(40))
    query_text: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(40))
    latency_ms: Mapped[int] = mapped_column(Integer)
    result_count: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = created()


class Product(Base):
    __tablename__ = "products"
    id: Mapped[uuid.UUID] = pk()
    dedupe_key: Mapped[str] = mapped_column(String(64), unique=True)
    title: Mapped[str] = mapped_column(Text)
    normalized_title: Mapped[str] = mapped_column(Text)
    brand: Mapped[str | None] = mapped_column(String(200))
    category: Mapped[str | None] = mapped_column(String(40), index=True)
    gtin: Mapped[str | None] = mapped_column(String(32), index=True)
    attributes_json: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_at: Mapped[datetime] = created()


class Offer(Base):
    __tablename__ = "offers"
    id: Mapped[uuid.UUID] = pk()
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), index=True)
    retailer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("retailers.id"), index=True)
    url: Mapped[str] = mapped_column(Text, unique=True)
    sku: Mapped[str | None] = mapped_column(String(120))
    price: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    price_raw: Mapped[str | None] = mapped_column(String(80))
    currency: Mapped[str | None] = mapped_column(String(3))
    availability: Mapped[str] = mapped_column(String(20), default="unknown")
    rating_value: Mapped[float | None] = mapped_column(Float)
    rating_scale: Mapped[float | None] = mapped_column(Float)
    review_count: Mapped[int | None] = mapped_column(Integer)
    positive_signals: Mapped[list[Any]] = mapped_column(default=list)
    complaints: Mapped[list[Any]] = mapped_column(default=list)
    images: Mapped[list[Any]] = mapped_column(default=list)
    sponsored: Mapped[bool] = mapped_column(Boolean, default=False)
    checked_at: Mapped[datetime]
    specs_checked_at: Mapped[datetime]
    product: Mapped[Product] = relationship(lazy="joined")
    retailer: Mapped[Retailer] = relationship(lazy="joined")


class ProductEvidence(Base):
    __tablename__ = "product_evidence"
    id: Mapped[uuid.UUID] = pk()
    offer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("offers.id", ondelete="CASCADE"), index=True)
    field: Mapped[str] = mapped_column(String(40))
    raw_value: Mapped[str] = mapped_column(Text)
    normalized_value: Mapped[str | None] = mapped_column(Text)
    source_type: Mapped[str] = mapped_column(String(20))  # jsonld | og | dom | provider | llm
    source_url: Mapped[str] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(Float)
    captured_at: Mapped[datetime]
    __table_args__ = (UniqueConstraint("offer_id", "field"),)


class Recommendation(Base):
    __tablename__ = "recommendations"
    id: Mapped[uuid.UUID] = pk()
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("search_sessions.id", ondelete="CASCADE"), index=True)
    offer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("offers.id", ondelete="CASCADE"))
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(12))  # eligible | excluded | sponsored
    exclusion_code: Mapped[str | None] = mapped_column(String(20))
    rank: Mapped[int | None] = mapped_column(Integer)
    match_score: Mapped[int | None] = mapped_column(Integer)
    quality_score: Mapped[int | None] = mapped_column(Integer)
    value_score: Mapped[int | None] = mapped_column(Integer)
    total_score: Mapped[int | None] = mapped_column(Integer)
    explanation: Mapped[dict[str, Any]] = mapped_column(default=dict)
    __table_args__ = (UniqueConstraint("session_id", "offer_id"),)


class TryonJob(Base):
    __tablename__ = "tryon_jobs"
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = user_fk()
    offer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("offers.id", ondelete="CASCADE"))
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(20))  # queued | running | completed | failed | deleted
    provider: Mapped[str] = mapped_column(String(40))
    error_code: Mapped[str | None] = mapped_column(String(40))
    input_path: Mapped[str | None] = mapped_column(Text)
    output_path: Mapped[str | None] = mapped_column(Text)
    consent_at: Mapped[datetime]
    input_expiry: Mapped[datetime]
    output_expiry: Mapped[datetime]
    created_at: Mapped[datetime] = created()


class Event(Base):
    __tablename__ = "events"
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID | None] = user_fk(nullable=True)
    event_name: Mapped[str] = mapped_column(String(60), index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(default=dict)
    timestamp: Mapped[datetime] = mapped_column(server_default=func.now(), index=True)


class Job(Base):
    """Record of every background job. Celery delivers them; see app/workers/queue.py."""
    __tablename__ = "jobs"
    id: Mapped[uuid.UUID] = pk()
    kind: Mapped[str] = mapped_column(String(40))
    dedupe_key: Mapped[str] = mapped_column(String(200), unique=True)
    payload: Mapped[dict[str, Any]] = mapped_column(default=dict)
    status: Mapped[str] = mapped_column(String(12), default="queued")  # queued | running | done | failed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    run_after: Mapped[datetime] = mapped_column(server_default=func.now())
    locked_at: Mapped[datetime | None]
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created()
    __table_args__ = (Index("ix_jobs_claim", "status", "run_after"),)


class CatalogItem(Base):
    """Search index over approved retailers' public product feeds. Candidates only, never final facts."""
    __tablename__ = "catalog_items"
    url: Mapped[str] = mapped_column(Text, primary_key=True)
    retailer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("retailers.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(String(40), index=True)
    gender: Mapped[str | None] = mapped_column(String(10))
    color: Mapped[str | None] = mapped_column(String(20))
    price: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    available: Mapped[bool | None]
    search_text: Mapped[str] = mapped_column(Text)
    indexed_at: Mapped[datetime]


class AppConfig(Base):
    """Admin overrides for runtime configuration."""
    __tablename__ = "app_config"
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[dict[str, Any]]
