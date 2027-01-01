"""API contracts. The frontend's TypeScript types are generated from these."""
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, model_validator

from app.core.runtime import Priority, RuntimeConfig, Weights

API_VERSION = "v1"
Money = Annotated[Decimal, PlainSerializer(lambda v: f"{v:.2f}", return_type=str)]
CategoryKey = Literal["sneakers", "sandals", "formal_shoes", "womens_suit", "kurta", "bag", "watch",
                      "jacket", "tshirt", "shirt", "trousers", "dress"]
ColorKey = Literal["navy", "offwhite", "white", "black", "tan", "beige", "brown", "maroon", "red", "pink",
                   "purple", "green", "grey", "silver", "gold", "yellow", "blue"]
OccasionKey = Literal["wedding", "eid", "office", "party", "sport", "winter", "casual"]
SeasonKey = Literal["summer", "winter", "spring", "autumn"]
StyleKey = Literal["formal", "classic", "casual", "minimal", "traditional", "sporty"]
Gender = Literal["men", "women"]
CountryCode = Literal["PK", "AE"]
Currency = Literal["PKR", "AED", "USD"]
RefineMode = Literal["cheaper", "better", "similar", "match", "value"]
Level = Literal["High", "Medium", "Low"]
SourceType = Literal["jsonld", "og", "dom", "provider", "shopping", "llm"]


class Versioned(BaseModel):
    api_version: Literal["v1"] = API_VERSION


class Budget(BaseModel):
    min: float | None = Field(None, ge=0, le=100_000_000)
    max: float | None = Field(None, gt=0, le=100_000_000)
    currency: Currency = "PKR"

    @model_validator(mode="after")
    def _order(self):
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError("budget min cannot be above budget max")
        return self


class Intent(BaseModel):
    """The structured form of a shopping request (intent.v1)."""
    model_config = ConfigDict(extra="forbid")
    category: CategoryKey | None = None
    item: str | None = Field(None, max_length=40)  # the shopper's own kind of product, when no category covers it
    season: SeasonKey | None = None
    keywords: list[Annotated[str, Field(max_length=40)]] = Field(default_factory=list, max_length=12)
    color: ColorKey | None = None
    occasion: OccasionKey | None = None
    style: StyleKey | None = None
    gender: Gender | None = None
    size: str | None = Field(None, max_length=10)
    size_required: bool = True
    budget: Budget = Field(default_factory=Budget)
    country: CountryCode = "PK"
    city: str | None = Field(None, max_length=60)
    brand: str | None = Field(None, max_length=80)
    match_mode: Literal["exact", "similar"] = "similar"
    # Where each value came from: detected | assumed | profile | chosen | answered
    detected: dict[str, str] = Field(default_factory=dict)


class Filters(BaseModel):
    """Choices on the search screen. The custom_ fields hold values the shopper typed instead of picking."""
    category: CategoryKey | None = None
    custom_item: str | None = Field(None, max_length=40)
    custom_color: str | None = Field(None, max_length=30)
    custom_style: str | None = Field(None, max_length=30)
    season: SeasonKey | None = None
    color: ColorKey | None = None
    occasion: OccasionKey | None = None
    style: StyleKey | None = None
    gender: Gender | None = None
    size: str | None = Field(None, max_length=10)
    brand: str | None = Field(None, max_length=80)
    budget_min: float | None = Field(None, ge=0)
    budget_max: float | None = Field(None, gt=0)
    country: CountryCode | None = None


class SearchRequest(BaseModel):
    query: str = Field(min_length=2, max_length=500)
    filters: Filters = Field(default_factory=Filters)
    priority: Priority = "balanced"


class Option(BaseModel):
    value: str
    label: str


class CategoryOption(Option):
    group: Literal["shoe", "clothing", "bag", "watch"]
    sizes: list[str]


class BrandOption(Option):
    groups: list[str]


class Clarification(BaseModel):
    key: Literal["category", "budget", "size", "match_mode"]
    question: str
    hint: str
    options: list[Option]


class ClarifyRequest(BaseModel):
    """Answer the question, or send a corrected intent. An empty answer means skip."""
    key: Literal["category", "budget", "size", "match_mode"] | None = None
    answer: str | None = Field(None, max_length=60)
    intent: Intent | None = None

    @model_validator(mode="after")
    def _one(self):
        if (self.key is None) == (self.intent is None):
            raise ValueError("send either key and answer, or intent")
        return self


class RerankRequest(BaseModel):
    weights: Weights | None = None
    priority: Priority | None = None


class Reason(BaseModel):
    text: str
    field: str | None = None
    source_url: str | None = None


class ScorePart(BaseModel):
    label: str
    weight: int
    score: int


class Evidence(BaseModel):
    field: str
    raw_value: str
    normalized_value: str | None
    source_type: SourceType
    source_url: str
    confidence: float
    captured_at: datetime


class OfferOut(BaseModel):
    offer_id: UUID
    product_id: UUID
    title: str
    brand: str | None
    category: str | None
    retailer_name: str
    retailer_domain: str
    canonical_url: str
    price_amount: Money | None
    currency: str | None
    price_raw: str | None
    availability_status: Literal["in_stock", "out_of_stock", "preorder", "unknown"]
    availability_checked_at: datetime
    from_google: bool = False  # price or stock came from a Google listing, not from the shop's page
    is_stale: bool
    material: str | None
    color: str | None
    color_family: str | None
    size_options: list[str] | None
    rating_value: float | None
    rating_scale: float | None
    review_count: int | None
    positive_signals: list[str]
    complaints: list[str]
    image_url: str | None
    sponsored: bool
    is_demo: bool
    tryon_supported: bool


class OtherOffer(BaseModel):
    offer_id: UUID
    retailer_name: str
    canonical_url: str
    price_amount: Money
    currency: str


class ResultCard(BaseModel):
    offer: OfferOut
    rank: int | None
    labels: list[str]
    match_score: int
    quality_score: int | None = Field(description="null means not enough reliable information")
    value_score: int | None
    total_score: int
    price_converted: Money
    converted_currency: str
    confidence: Level
    confidence_reason: str
    why: list[Reason]
    why_not: list[Reason]
    trade_off: str | None
    summary: str | None = None
    match_parts: list[ScorePart]
    quality_parts: list[ScorePart]
    other_offers: list[OtherOffer] = []


class Excluded(BaseModel):
    title: str
    retailer_name: str
    code: str
    reason: str


class ProviderStatus(BaseModel):
    provider: str
    status: str
    results: int


class Coverage(BaseModel):
    search_level: Level = "Low"
    search_reason: str = ""
    recommendation_level: Level = "Low"
    recommendation_reason: str = ""
    providers: list[ProviderStatus] = []
    pages_checked: int = 0
    pages_failed: int = 0
    retailers: int = 0
    queries: int = 0


class Relaxation(BaseModel):
    label: str
    intent: Intent


class ProgressLine(BaseModel):
    stage: Literal["searching", "extracting", "comparing", "ranking"]
    level: Literal["info", "ok", "warn"]
    text: str


class SearchResponse(Versioned):
    session_id: UUID
    status: Literal["needs_clarification", "queued", "running", "completed", "failed"]
    stage: str | None
    query: str
    intent: Intent
    parser: str
    data_mode: Literal["demo", "live"]
    created_at: datetime
    clarification: Clarification | None
    error_code: str | None
    progress: list[ProgressLine]
    weights: Weights
    coverage: Coverage
    results: list[ResultCard]
    sponsored: OfferOut | None
    excluded: list[Excluded]
    relaxations: list[Relaxation]
    fx_note: str | None


class RefineRequest(BaseModel):
    session_id: UUID
    offer_id: UUID | None = None
    mode: RefineMode | None = None
    text: str | None = Field(None, max_length=200)

    @model_validator(mode="after")
    def _one(self):
        if not self.mode and not self.text:
            raise ValueError("send mode or text")
        return self


class RefineResponse(Versioned):
    mode: RefineMode
    base: OfferOut
    note: str
    results: list[ResultCard]


class CompareRequest(BaseModel):
    session_id: UUID
    offer_ids: list[UUID] = Field(min_length=2, max_length=5)


class CompareResponse(Versioned):
    items: list[ResultCard]
    best: dict[str, list[UUID]]


class EvidenceResponse(Versioned):
    offer: OfferOut
    evidence: list[Evidence]
    missing_fields: list[str]
    card: ResultCard | None


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    country: CountryCode | None = None
    shoe_size: str | None = Field(None, max_length=6)
    clothing_size: str | None = Field(None, max_length=6)
    fit: Literal["slim", "regular", "relaxed"] | None = None
    height_cm: int | None = Field(None, ge=100, le=250)
    styles: list[StyleKey] = Field(default_factory=list, max_length=6)
    colors: list[ColorKey] = Field(default_factory=list, max_length=17)
    brands: list[Annotated[str, Field(max_length=80)]] = Field(default_factory=list, max_length=30)
    photo_retention_hours: Literal[1, 24, 168] = 24


class ProfileResponse(Versioned):
    preferences: Preferences
    known_brands: list[str]
    photos_stored: int
    photo_expires_at: datetime | None


class TryonResponse(Versioned):
    job_id: UUID
    status: Literal["queued", "running", "completed", "failed", "deleted"]
    provider: str
    is_mock: bool
    error_code: str | None
    input_url: str | None
    output_url: str | None
    expires_at: datetime
    remaining_today: int


class EventIn(BaseModel):
    name: Literal["product_click", "evidence_opened", "compare_opened", "tryon_opened"]
    offer_id: UUID | None = None


class OptionsResponse(Versioned):
    """Everything the UI needs to build its forms."""
    data_mode: Literal["demo", "live"]
    ai_parser: bool
    tryon_provider: str
    tryon_daily_limit: int
    categories: list[CategoryOption]
    seasons: list[Option]
    brands: list[BrandOption]
    colors: list[Option]
    occasions: list[Option]
    styles: list[Option]
    countries: list[dict[str, Any]]
    currencies: list[str]
    presets: dict[str, Weights]
    markets: list[str]


class RetailerOut(BaseModel):
    id: UUID
    name: str
    domain: str
    country: str | None
    policy_status: Literal["review", "approved", "blocked"]
    is_demo: bool
    indexed_items: int
    last_indexed_at: datetime | None
    last_error: str | None


class RetailerIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    domain: str = Field(min_length=4, max_length=253, pattern=r"^([a-z0-9-]+\.)+[a-z]{2,}$")
    country: CountryCode
    policy_status: Literal["review", "approved", "blocked"] = "review"


class RetailerPatch(BaseModel):
    policy_status: Literal["review", "approved", "blocked"]


class Metrics(Versioned):
    days: int
    searches: int
    search_success_rate: float | None
    zero_result_rate: float | None
    extraction_success_rate: float | None
    extraction_completeness: float | None
    click_through_rate: float | None
    repeat_user_rate: float | None
    compare_uses: int
    refine_uses: int
    tryon_requests: int
    median_search_seconds: float | None
    cache_hit_rate: float | None
    llm_input_tokens: int
    llm_output_tokens: int
    provider_calls: int
    evidence_sources: dict[str, int]
    recent_events: list[dict[str, Any]]


class AdminConfig(Versioned):
    config: RuntimeConfig
    providers: dict[str, bool]
    models: dict[str, str]


class Health(BaseModel):
    status: Literal["ok", "degraded"]
    database: bool
    redis: bool
    worker: bool
    queue_depth: int
    data_mode: str
    providers: dict[str, bool]
