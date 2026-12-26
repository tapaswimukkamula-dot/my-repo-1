"""Shared Pydantic v2 typed schemas for Twiggly Genie API, Commerce, Agent, and MCP."""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


# ---------------------------------------------------------------------------
# Enums & Constants
# ---------------------------------------------------------------------------


class DietaryPreference(str, Enum):
    VEGETARIAN = "Vegetarian"
    NON_VEGETARIAN = "Non-Vegetarian"
    JAIN = "Jain"


class OrderStatus(str, Enum):
    PLACED = "PLACED"
    ACCEPTED = "ACCEPTED"
    PREPARING = "PREPARING"
    OUT_FOR_DELIVERY = "OUT_FOR_DELIVERY"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


ORDER_LIFECYCLE: list[OrderStatus] = [
    OrderStatus.PLACED,
    OrderStatus.ACCEPTED,
    OrderStatus.PREPARING,
    OrderStatus.OUT_FOR_DELIVERY,
    OrderStatus.DELIVERED,
]


KNOWN_ALLERGENS: tuple[str, ...] = (
    "peanuts",
    "tree_nuts",
    "dairy",
    "gluten",
    "soy",
    "egg",
    "shellfish",
    "fish",
    "sesame",
    "mustard",
)


# ---------------------------------------------------------------------------
# Auth & User Profile
# ---------------------------------------------------------------------------


class AddressBase(BaseModel):
    label: str = Field(..., min_length=1, max_length=40, examples=["Home", "Work"])
    line1: str = Field(..., min_length=3, max_length=160)
    area: str = Field(default="Indiranagar", max_length=80)
    city: str = Field(default="Bengaluru", max_length=80)
    pincode: str = Field(default="560038", min_length=4, max_length=12)
    lat: float = Field(default=12.9716, ge=-90, le=90)
    lng: float = Field(default=77.6412, ge=-180, le=180)
    is_default: bool = False


class AddressCreate(AddressBase):
    pass


class AddressOut(AddressBase):
    id: str
    user_id: str
    created_at: str


class SignupRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=160)
    password: str = Field(..., min_length=8, max_length=128)
    full_name: str = Field(..., min_length=2, max_length=100)
    dietary_preference: DietaryPreference = DietaryPreference.VEGETARIAN
    allergens: list[str] = Field(default_factory=list)
    default_budget: float = Field(default=600.0, gt=0, le=50000)
    favorite_cuisines: list[str] = Field(default_factory=list)
    favorite_restaurants: list[str] = Field(default_factory=list)
    preferred_items: list[str] = Field(default_factory=list)


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=160)
    password: str = Field(..., min_length=1, max_length=128)


class ProfileUpdateRequest(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=100)
    dietary_preference: DietaryPreference | None = None
    allergens: list[str] | None = None
    default_budget: float | None = Field(default=None, gt=0, le=50000)
    phone: str | None = Field(default=None, max_length=20)
    voice_language: Literal["en-IN", "hi-IN"] | None = None
    favorite_cuisines: list[str] | None = None
    favorite_restaurants: list[str] | None = None
    preferred_items: list[str] | None = None


class UserProfileOut(BaseModel):
    id: str
    email: str
    full_name: str
    phone: str | None = None
    dietary_preference: DietaryPreference
    allergens: list[str]
    default_budget: float
    voice_language: str = "en-IN"
    favorite_cuisines: list[str] = Field(default_factory=list)
    favorite_restaurants: list[str] = Field(default_factory=list)
    preferred_items: list[str] = Field(default_factory=list)
    addresses: list[AddressOut] = Field(default_factory=list)
    created_at: str
    updated_at: str


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in_minutes: int
    user: UserProfileOut


class MCPTokenResponse(BaseModel):
    mcp_token: str
    token_type: str = "bearer"
    expires_in_days: int
    user_id: str
    email: str
    claude_desktop_snippet: dict[str, Any]


# ---------------------------------------------------------------------------
# Guardrails & Safety
# ---------------------------------------------------------------------------


class GuardrailIssue(BaseModel):
    code: str
    severity: Literal["BLOCK", "WARN", "INFO"]
    message: str
    field: str | None = None


class SafetyEvaluation(BaseModel):
    safe_to_add: bool
    requires_acknowledgement: bool = False
    dietary_compatible: bool = True
    allergen_conflict: list[str] = Field(default_factory=list)
    unknown_allergens: bool = False
    prompt_injection_detected: bool = False
    issues: list[GuardrailIssue] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Restaurants & Menus
# ---------------------------------------------------------------------------


class MenuItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    restaurant_id: str
    name: str
    category: str
    description: str
    price: float
    is_veg: bool
    is_jain: bool
    ingredients: list[str] | None = None
    allergens: list[str] | None = None
    allergen_info_known: bool = True
    prep_time_minutes: int
    available: bool = True
    rating: float
    tags: list[str] = Field(default_factory=list)
    prompt_injection_flagged: bool = False
    security_warnings: list[str] = Field(default_factory=list)
    safety: SafetyEvaluation | None = None


class RestaurantSummaryOut(BaseModel):
    id: str
    name: str
    cuisine: str
    cuisines: list[str]
    area: str
    description: str
    rating: float
    avg_cost_for_two: float
    is_pure_veg: bool
    supports_jain: bool
    is_open: bool
    open_hours: str
    prep_time_minutes: int
    distance_km: float
    travel_time_minutes: int
    eta_minutes: int
    delivery_fee_estimate: float
    image_emoji: str
    prompt_injection_flagged: bool = False
    security_warnings: list[str] = Field(default_factory=list)


class RestaurantMenuOut(BaseModel):
    restaurant: RestaurantSummaryOut
    items: list[MenuItemOut]
    security_notice: str | None = None


# ---------------------------------------------------------------------------
# Cart
# ---------------------------------------------------------------------------


class CartAddRequest(BaseModel):
    restaurant_id: str
    item_id: str
    quantity: int = Field(default=1, ge=1, le=20)
    special_instructions: str = Field(default="", max_length=200)
    acknowledge_unknown_allergens: bool = False


class CartUpdateRequest(BaseModel):
    quantity: int = Field(..., ge=0, le=20)
    special_instructions: str | None = Field(default=None, max_length=200)


class CartItemOut(BaseModel):
    item_id: str
    restaurant_id: str
    restaurant_name: str
    name: str
    unit_price: float
    quantity: int
    line_total: float
    is_veg: bool
    is_jain: bool
    allergens: list[str] | None = None
    allergen_info_known: bool = True
    acknowledge_unknown_allergens: bool = False
    special_instructions: str = ""
    safety: SafetyEvaluation


class CartOut(BaseModel):
    user_id: str
    restaurant_id: str | None = None
    restaurant_name: str | None = None
    restaurant_is_open: bool | None = None
    items: list[CartItemOut] = Field(default_factory=list)
    item_count: int = 0
    subtotal: float = 0.0
    delivery_fee: float = 0.0
    gst: float = 0.0
    total: float = 0.0
    distance_km: float = 0.0
    prep_time_minutes: int = 0
    travel_time_minutes: int = 0
    eta_minutes: int = 0
    user_budget: float = 0.0
    within_budget: bool = True
    budget_overage: float = 0.0
    requires_high_value_confirmation: bool = False
    high_value_threshold: float = 2000.0
    has_unknown_allergen_items: bool = False
    unknown_allergen_acknowledged: bool = False
    can_place_order: bool = False
    warnings: list[GuardrailIssue] = Field(default_factory=list)
    blocking_issues: list[GuardrailIssue] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Orders
# ---------------------------------------------------------------------------


class PlaceOrderRequest(BaseModel):
    address_id: str | None = None
    delivery_note: str = Field(default="", max_length=200)
    confirm: bool = False
    confirm_high_value: bool = False
    acknowledge_unknown_allergens: bool = False
    budget_override: float | None = Field(default=None, gt=0, le=50000)


class OrderEventOut(BaseModel):
    status: OrderStatus
    note: str
    timestamp: str


class OrderItemOut(BaseModel):
    item_id: str
    name: str
    unit_price: float
    quantity: int
    line_total: float
    is_veg: bool
    is_jain: bool
    allergen_info_known: bool = True


class OrderOut(BaseModel):
    id: str
    user_id: str
    restaurant_id: str
    restaurant_name: str
    status: OrderStatus
    items: list[OrderItemOut]
    subtotal: float
    delivery_fee: float
    gst: float
    total: float
    delivery_address: str
    delivery_note: str = ""
    distance_km: float
    prep_time_minutes: int
    travel_time_minutes: int
    eta_minutes: int
    high_value_confirmed: bool = False
    unknown_allergen_acknowledged: bool = False
    timeline: list[OrderEventOut]
    created_at: str
    updated_at: str


# ---------------------------------------------------------------------------
# Agent & Chat
# ---------------------------------------------------------------------------


class AgentMessageRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    session_id: str | None = None
    input_mode: Literal["text", "voice"] = "text"
    language: Literal["en-IN", "hi-IN"] = "en-IN"
    confirm_order: bool | None = None
    confirm_high_value: bool | None = None
    acknowledge_unknown_allergens: bool | None = None
    budget_override: float | None = Field(default=None, gt=0, le=50000)


class ToolCallRecord(BaseModel):
    tool_name: str
    arguments: dict[str, Any]
    ok: bool
    latency_ms: float
    summary: str


class AgentMessageResponse(BaseModel):
    session_id: str
    reply: str
    speech_text: str
    status: Literal[
        "INFO",
        "CLARIFICATION_NEEDED",
        "CART_UPDATED",
        "CONFIRMATION_REQUIRED",
        "HIGH_VALUE_CONFIRMATION_REQUIRED",
        "UNKNOWN_ALLERGEN_ACK_REQUIRED",
        "ORDER_PLACED",
        "ORDER_TRACKING",
        "ORDER_CANCELLED",
        "BLOCKED",
    ]
    agent_provider: str
    model: str
    estimated_cost_inr: float = 0.0
    latency_ms: float = 0.0
    tool_calls: list[ToolCallRecord] = Field(default_factory=list)
    cart: CartOut | None = None
    restaurants: list[RestaurantSummaryOut] = Field(default_factory=list)
    menu_items: list[MenuItemOut] = Field(default_factory=list)
    order: OrderOut | None = None
    warnings: list[GuardrailIssue] = Field(default_factory=list)
    suggestions: list[str] = Field(default_factory=list)
    security_events: list[str] = Field(default_factory=list)
    orders: list[OrderOut] = Field(default_factory=list)


class AgentSessionSummaryOut(BaseModel):
    session_id: str
    title: str
    message_count: int
    last_message_preview: str = ""
    created_at: str
    updated_at: str


class AgentSessionDetailOut(BaseModel):
    session_id: str
    title: str
    messages: list[dict[str, Any]] = Field(default_factory=list)
    created_at: str
    updated_at: str
