"""Request/response models của HTTP API (JSON snake_case)."""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.memory.working.postgres_store import DEFAULT_CALL_DATE

Channel = Literal["hotline", "chat_fanpage", "zalo_oa", "web_chat", "telegram"]
InputMode = Literal["clean", "asr_transcript", "chat_teencode"]
IdentityStatus = Literal["resolved", "ambiguous", "not_found", "needs_input"]
MemoryLayer = Literal["working", "profile", "episodic", "system"]


# -- shared -------------------------------------------------------------------

class ErrorDetail(BaseModel):
    code: str
    message: str
    details: Dict[str, Any] = Field(default_factory=dict)


class ErrorResponse(BaseModel):
    error: ErrorDetail


class Latency(BaseModel):
    ttft_ms: Optional[int] = None
    total_ms: Optional[int] = None


class RecentSession(BaseModel):
    date: str
    summary: str
    outcome: str


class AdvisedProduct(BaseModel):
    sku: str
    promo_code: Optional[str] = None
    promo_still_active: Optional[bool] = None


class PublicCallBrief(BaseModel):
    status: Literal["loading", "loaded", "empty", "partial", "error"]
    has_history: bool
    is_returning: bool = False
    customer_name: Optional[str] = None
    honorific: Optional[str] = None
    current_need: str = ""
    recent_sessions: List[RecentSession] = Field(default_factory=list)
    products_advised: List[AdvisedProduct] = Field(default_factory=list)
    open_blockers: List[str] = Field(default_factory=list)
    open_questions: List[str] = Field(default_factory=list)
    stale_warnings: List[str] = Field(default_factory=list)
    suggested_next_action: str = ""
    latency_ms: Optional[int] = None


class CustomerSummary(BaseModel):
    customer_id: str
    name: Optional[str] = None
    honorific: Optional[str] = None
    phone_masked: Optional[str] = None


# -- sessions -----------------------------------------------------------------

class Identity(BaseModel):
    phone: Optional[str] = Field(default=None, max_length=20)
    zalo_id: Optional[str] = Field(default=None, max_length=100)
    fb_id: Optional[str] = Field(default=None, max_length=100)


class SessionCreateRequest(BaseModel):
    channel: Channel = "web_chat"
    call_date: date = date.fromisoformat(DEFAULT_CALL_DATE)
    identity: Optional[Identity] = None


class SessionResponse(BaseModel):
    session_id: str
    status: Optional[str] = None
    channel: Optional[str] = None
    call_date: Optional[str] = None
    started_at: Optional[str] = None
    ended_at: Optional[str] = None
    outcome: Optional[str] = None
    identity_status: Optional[IdentityStatus] = None
    customer: Optional[CustomerSummary] = None
    call_brief: Optional[PublicCallBrief] = None


class TurnItem(BaseModel):
    turn_id: str
    turn_number: int
    created_at: Optional[str] = None
    customer_text: Optional[str] = None
    agent_text: Optional[str] = None
    is_handoff: bool = False
    latency: Latency


class TurnsPage(BaseModel):
    data: List[TurnItem]
    next_cursor: Optional[str] = None


class SessionListItem(BaseModel):
    session_id: str
    channel: Optional[str] = None
    status: Optional[str] = None
    outcome: Optional[str] = None
    call_date: Optional[str] = None
    started_at: Optional[str] = None
    ended_at: Optional[str] = None
    customer: Optional[CustomerSummary] = None
    turn_count: int = 0
    last_turn_at: Optional[str] = None
    last_message_preview: Optional[str] = None
    has_handoff: bool = False


class SessionsPage(BaseModel):
    data: List[SessionListItem]
    next_cursor: Optional[str] = None


class OutcomeCounts(BaseModel):
    chot_don: int = 0
    hen_goi_lai: int = 0
    chuyen_may: int = 0
    tu_choi: int = 0
    other: int = 0


class CallsToClose(BaseModel):
    """Trung bình số phiên tới lần chốt đơn đầu. ``customers`` là số khách đã có ``chot_don``."""

    customers: int = 0
    average: Optional[float] = None


class LatencyStats(BaseModel):
    """Phân vị độ trễ lượt đã lưu. Không phải ngưỡng nghiệm thu."""

    samples: int = 0
    p50_ms: Optional[int] = None
    p95_ms: Optional[int] = None
    ttft_samples: int = 0
    ttft_p50_ms: Optional[int] = None
    ttft_p95_ms: Optional[int] = None


class SessionStats(BaseModel):
    active: int
    ended: int
    by_outcome: OutcomeCounts
    handoff: int
    calls_to_close: CallsToClose = Field(default_factory=CallsToClose)
    latency: LatencyStats = Field(default_factory=LatencyStats)


# -- turns --------------------------------------------------------------------

class TurnCreateRequest(BaseModel):
    """``turn_id`` là idempotency key do client sinh một lần và dùng lại khi retry."""

    turn_id: str = Field(min_length=1, max_length=128)
    message: str = Field(min_length=1, max_length=4000)
    input_mode: Optional[InputMode] = None
    customer_id: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None


class TurnResult(BaseModel):
    session_id: str
    turn_id: str
    turn_number: Optional[int] = None
    reply: str
    is_handoff: bool = False
    handoff_reason: Optional[str] = None
    call_brief: Optional[PublicCallBrief] = None
    latency: Latency


class SessionEndRequest(BaseModel):
    customer_id: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None


class SessionEndResult(BaseModel):
    session_id: str
    status: Literal["finalized", "already_finalized", "empty_session", "failed"]
    outcome: Optional[str] = None
    episode_written: bool
    working_events: int
    profile_facts_written: List[str] = Field(default_factory=list)
    persistence_warning: Optional[str] = None


# -- memory timeline ------------------------------------------------------------

class MemoryEvent(BaseModel):
    event_id: str
    occurred_at: Optional[str] = None
    layer: MemoryLayer
    kind: Literal[
        "turn_saved", "fact_set", "fact_superseded", "fact_deleted",
        "episode_written", "order_created", "callback_scheduled", "handoff_created",
    ]
    session_id: Optional[str] = None
    turn_number: Optional[int] = None
    key: Optional[str] = None
    value: Any = None
    previous_value: Any = None
    conflict: bool = False
    source_kind: Optional[str] = None
    summary: str = ""


class MemoryEventsPage(BaseModel):
    data: List[MemoryEvent]
    next_cursor: Optional[str] = None


# -- customers ----------------------------------------------------------------

class ProfileFactItem(BaseModel):
    key: str
    value: Any = None
    status: Optional[str] = None
    valid_until: Optional[str] = None
    updated_at: Optional[str] = None


class StaffContact(BaseModel):
    """Liên hệ đầy đủ chỉ cho view nhân viên (``/customers``); phiên/cổng khách chỉ dùng ``CustomerSummary``."""

    phone: Optional[str] = None
    zalo_id: Optional[str] = None
    fb_id: Optional[str] = None


class CustomerResponse(CustomerSummary, StaffContact):
    region: Optional[str] = None
    linked_channels: List[Channel] = Field(default_factory=list)
    profile_facts: List[ProfileFactItem] = Field(default_factory=list)


class CustomerListItem(CustomerSummary, StaffContact):
    region: Optional[str] = None
    status: Optional[str] = None
    linked_channels: List[Channel] = Field(default_factory=list)
    session_count: int = 0
    last_session_at: Optional[str] = None


class CustomersPage(BaseModel):
    data: List[CustomerListItem]
    next_cursor: Optional[str] = None


class OrderLine(BaseModel):
    sku: str
    variant_sku: Optional[str] = None
    quantity: int
    unit_price_vnd: int
    line_total_vnd: int
    name: Optional[str] = None


class OrderPromotion(BaseModel):
    promo_code: str
    discount_vnd: int


class Order(BaseModel):
    order_id: str
    order_date: Optional[str] = None
    status: Optional[str] = None
    total_vnd: int
    items: List[OrderLine] = Field(default_factory=list)
    promotions: List[OrderPromotion] = Field(default_factory=list)


class OrdersPage(BaseModel):
    data: List[Order]
    next_cursor: Optional[str] = None


class Callback(BaseModel):
    callback_id: str
    source_session_id: Optional[str] = None
    requested_at: Optional[str] = None
    scheduled_at: Optional[str] = None
    status: Optional[str] = None


class CallbacksPage(BaseModel):
    data: List[Callback]
    next_cursor: Optional[str] = None


# -- products -----------------------------------------------------------------

class ProductVariant(BaseModel):
    variant_sku: str
    size: Optional[str] = None
    color: Optional[str] = None
    price_delta_vnd: int = 0
    stock: int = 0


class Product(BaseModel):
    sku: str
    name: str
    category: Optional[str] = None
    brand: Optional[str] = None
    list_price_vnd: Optional[int] = None
    stock: int
    in_stock: bool
    discontinued: bool = False
    successor_sku: Optional[str] = None
    warranty_months: Optional[int] = None
    variants: List[ProductVariant] = Field(default_factory=list)


class InventorySummary(BaseModel):
    total_skus: int
    low_stock: int
    out_of_stock: int
    low_stock_threshold: int


class ProductsPage(BaseModel):
    data: List[Product]
    next_cursor: Optional[str] = None
    inventory_summary: InventorySummary


PromotionStatus = Literal["active", "upcoming", "expired"]


class PromotionTarget(BaseModel):
    target_type: Literal["sku", "category", "all"]
    target_value: str


class Promotion(BaseModel):
    promo_code: str
    name: str
    type: str
    discount_vnd: Optional[int] = None
    discount_percent: Optional[float] = None
    min_order_vnd: Optional[int] = None
    stackable: bool = False
    gift_sku: Optional[str] = None
    starts_on: Optional[str] = None
    ends_on: Optional[str] = None
    status: PromotionStatus
    targets: List[PromotionTarget] = Field(default_factory=list)


class PromotionsPage(BaseModel):
    data: List[Promotion]
    next_cursor: Optional[str] = None


# -- policies -----------------------------------------------------------------

PolicyStatus = Literal["current", "expired"]


class PolicyItem(BaseModel):
    policy_id: str
    title: str
    visibility: Literal["agent", "customer", "expired"]
    status: PolicyStatus
    effective_from: Optional[str] = None
    effective_to: Optional[str] = None


class PoliciesPage(BaseModel):
    data: List[PolicyItem]
    next_cursor: Optional[str] = None


class PolicyVersion(BaseModel):
    effective_from: str
    effective_to: Optional[str] = None


class PolicyDetail(PolicyItem):
    content: str
    versions: List[PolicyVersion] = Field(default_factory=list)


# -- transcriptions -------------------------------------------------------------

class TranscriptionSegment(BaseModel):
    start_ms: int
    end_ms: int
    text: str
    speaker: str | None = None
    speaker_id: int | None = None
    role_source: str | None = None


class TranscriptionResponse(BaseModel):
    transcription_id: str
    text: str
    segments: List[TranscriptionSegment]
    duration_ms: int
    model: str
    processing_ms: int
    diarization_method: str = "none"
