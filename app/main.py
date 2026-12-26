"""Twiggly Genie FastAPI Application (India AI Open Round 2)."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPAuthorizationCredentials
from fastapi.staticfiles import StaticFiles

from app import commerce
from app.agent import run_agent_turn
from app.auth import (
    add_user_address,
    authenticate_user,
    bearer_scheme,
    create_access_token,
    create_mcp_token,
    delete_user_address,
    get_current_user,
    register_user,
    set_default_user_address,
    update_user_profile,
)
from app.config import BASE_DIR, settings
from app.db import init_db
from app.schemas import (
    AddressCreate,
    AddressOut,
    AgentMessageRequest,
    AgentMessageResponse,
    AuthResponse,
    CartAddRequest,
    CartOut,
    CartUpdateRequest,
    KNOWN_ALLERGENS,
    LoginRequest,
    MCPTokenResponse,
    OrderOut,
    PlaceOrderRequest,
    ProfileUpdateRequest,
    RestaurantMenuOut,
    RestaurantSummaryOut,
    SignupRequest,
    UserProfileOut,
)
from app.seed import ensure_demo_user, seed_catalog

FRONTEND_DIR = BASE_DIR / "frontend"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    init_db()
    seed_catalog()
    ensure_demo_user()

    stop_event = asyncio.Event()
    sim_task: asyncio.Task[None] | None = None
    if settings.order_simulator_enabled:
        sim_task = asyncio.create_task(commerce.order_simulator_loop(stop_event))
    try:
        yield
    finally:
        stop_event.set()
        if sim_task:
            sim_task.cancel()
            try:
                await sim_task
            except asyncio.CancelledError:
                pass


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description=(
        "Twiggly Genie — Safety-first Indian AI food ordering platform with "
        "per-user auth, deterministic allergy/dietary guardrails, commerce API, "
        "official MCP server, multi-turn AI agent, and bilingual voice ordering."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins) or ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(commerce.CommerceError)
async def commerce_error_handler(request: Any, exc: commerce.CommerceError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "detail": exc.message,
            "code": exc.code,
            "issues": [i.model_dump() for i in exc.issues],
        },
    )


# ---------------------------------------------------------------------------
# Health & Metadata
# ---------------------------------------------------------------------------


@app.get("/api/health")
def health_check() -> dict[str, Any]:
    return {
        "status": "ok",
        "app": settings.app_name,
        "version": settings.app_version,
        "high_value_threshold_inr": settings.high_value_order_threshold_inr,
        "order_simulator_enabled": settings.order_simulator_enabled,
        "agent_provider": settings.agent_provider,
    }


@app.get("/api/meta/config")
def meta_config() -> dict[str, Any]:
    return {
        "allergens": list(KNOWN_ALLERGENS),
        "dietary_preferences": ["Vegetarian", "Non-Vegetarian", "Jain"],
        "high_value_threshold_inr": settings.high_value_order_threshold_inr,
        "free_delivery_threshold_inr": settings.free_delivery_threshold_inr,
        "gst_rate": settings.gst_rate,
        "order_lifecycle": [
            "PLACED",
            "ACCEPTED",
            "PREPARING",
            "OUT_FOR_DELIVERY",
            "DELIVERED",
        ],
        "voice_languages": [
            {"code": "en-IN", "label": "English (India)"},
            {"code": "hi-IN", "label": "Hinglish / Hindi (India)"},
        ],
    }


# ---------------------------------------------------------------------------
# Authentication & User Profile
# ---------------------------------------------------------------------------


@app.post("/api/auth/signup", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def signup(req: SignupRequest) -> AuthResponse:
    try:
        user = register_user(req)
    except FileExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    token = create_access_token(user.id, user.email)
    return AuthResponse(
        access_token=token,
        expires_in_minutes=settings.jwt_expire_minutes,
        user=user,
    )


@app.post("/api/auth/login", response_model=AuthResponse)
def login(req: LoginRequest) -> AuthResponse:
    user = authenticate_user(req.email, req.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )
    token = create_access_token(user.id, user.email)
    return AuthResponse(
        access_token=token,
        expires_in_minutes=settings.jwt_expire_minutes,
        user=user,
    )


@app.get("/api/auth/me", response_model=UserProfileOut)
def auth_me(current_user: UserProfileOut = Depends(get_current_user)) -> UserProfileOut:
    return current_user


@app.post("/api/auth/mcp-token", response_model=MCPTokenResponse)
def issue_mcp_token(current_user: UserProfileOut = Depends(get_current_user)) -> MCPTokenResponse:
    mcp_token = create_mcp_token(current_user.id, current_user.email)
    project_path = str(BASE_DIR)
    snippet = {
        "mcpServers": {
            "twiggly-genie": {
                "command": "python",
                "args": ["-m", "app.mcp_server", "--transport", "stdio"],
                "cwd": project_path,
                "env": {
                    "MCP_AUTH_TOKEN": mcp_token,
                    "JWT_SECRET": "<same-JWT_SECRET-as-server>",
                },
            }
        }
    }
    return MCPTokenResponse(
        mcp_token=mcp_token,
        expires_in_days=settings.mcp_token_expire_days,
        user_id=current_user.id,
        email=current_user.email,
        claude_desktop_snippet=snippet,
    )


@app.put("/api/profile", response_model=UserProfileOut)
def edit_profile(
    req: ProfileUpdateRequest,
    current_user: UserProfileOut = Depends(get_current_user),
) -> UserProfileOut:
    return update_user_profile(current_user.id, req)


@app.post("/api/profile/addresses", response_model=AddressOut, status_code=status.HTTP_201_CREATED)
def create_address(
    req: AddressCreate,
    current_user: UserProfileOut = Depends(get_current_user),
) -> AddressOut:
    return add_user_address(current_user.id, req)


@app.put("/api/profile/addresses/{address_id}/default", response_model=AddressOut)
def make_default_address(
    address_id: str,
    current_user: UserProfileOut = Depends(get_current_user),
) -> AddressOut:
    try:
        return set_default_user_address(current_user.id, address_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Address not found.") from exc


@app.delete("/api/profile/addresses/{address_id}")
def remove_address(
    address_id: str,
    current_user: UserProfileOut = Depends(get_current_user),
) -> dict[str, bool]:
    deleted = delete_user_address(current_user.id, address_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Address not found.")
    return {"deleted": True}


# ---------------------------------------------------------------------------
# Commerce API: Restaurants, Menus, Cart, Orders
# ---------------------------------------------------------------------------


@app.get("/api/restaurants", response_model=list[RestaurantSummaryOut])
def api_search_restaurants(
    query: str | None = Query(default=None),
    cuisine: str | None = Query(default=None),
    vegetarian_only: bool | None = Query(default=None),
    jain_only: bool | None = Query(default=None),
    max_price: float | None = Query(default=None, gt=0),
    min_rating: float | None = Query(default=None, ge=0, le=5),
    open_only: bool = Query(default=False),
    sort_by: str = Query(default="rating", pattern="^(rating|eta|price|distance)$"),
    current_user: UserProfileOut = Depends(get_current_user),
) -> list[RestaurantSummaryOut]:
    return commerce.search_restaurants(
        current_user,
        query=query,
        cuisine=cuisine,
        vegetarian_only=vegetarian_only,
        jain_only=jain_only,
        max_price=max_price,
        min_rating=min_rating,
        open_only=open_only,
        sort_by=sort_by,
    )


@app.get("/api/restaurants/{restaurant_id}/menu", response_model=RestaurantMenuOut)
def api_get_menu(
    restaurant_id: str,
    search: str | None = Query(default=None),
    veg_only: bool = Query(default=False),
    safe_only: bool = Query(default=False),
    current_user: UserProfileOut = Depends(get_current_user),
) -> RestaurantMenuOut:
    return commerce.get_restaurant_menu(
        current_user,
        restaurant_id,
        search=search,
        veg_only=veg_only,
        safe_only=safe_only,
    )


@app.get("/api/cart", response_model=CartOut)
def api_view_cart(
    budget_override: float | None = Query(default=None, gt=0),
    current_user: UserProfileOut = Depends(get_current_user),
) -> CartOut:
    return commerce.view_cart(current_user, budget_override=budget_override)


@app.post("/api/cart/items", response_model=CartOut)
def api_add_cart_item(
    req: CartAddRequest,
    current_user: UserProfileOut = Depends(get_current_user),
) -> CartOut:
    return commerce.add_to_cart(
        current_user,
        restaurant_id=req.restaurant_id,
        item_id=req.item_id,
        quantity=req.quantity,
        special_instructions=req.special_instructions,
        acknowledge_unknown_allergens=req.acknowledge_unknown_allergens,
    )


@app.put("/api/cart/items/{item_id}", response_model=CartOut)
def api_update_cart_item(
    item_id: str,
    req: CartUpdateRequest,
    current_user: UserProfileOut = Depends(get_current_user),
) -> CartOut:
    return commerce.update_cart_item(
        current_user,
        item_id,
        quantity=req.quantity,
        special_instructions=req.special_instructions,
    )


@app.delete("/api/cart/items/{item_id}", response_model=CartOut)
def api_delete_cart_item(
    item_id: str,
    current_user: UserProfileOut = Depends(get_current_user),
) -> CartOut:
    return commerce.remove_from_cart(current_user, item_id)


@app.delete("/api/cart", response_model=CartOut)
def api_clear_cart(current_user: UserProfileOut = Depends(get_current_user)) -> CartOut:
    return commerce.clear_cart(current_user)


@app.post("/api/orders", response_model=OrderOut, status_code=status.HTTP_201_CREATED)
def api_place_order(
    req: PlaceOrderRequest,
    current_user: UserProfileOut = Depends(get_current_user),
) -> OrderOut:
    return commerce.place_order(
        current_user,
        address_id=req.address_id,
        delivery_note=req.delivery_note,
        confirm=req.confirm,
        confirm_high_value=req.confirm_high_value,
        acknowledge_unknown_allergens=req.acknowledge_unknown_allergens,
        budget_override=req.budget_override,
    )


@app.get("/api/orders", response_model=list[OrderOut])
def api_list_orders(current_user: UserProfileOut = Depends(get_current_user)) -> list[OrderOut]:
    return commerce.list_orders(current_user)


@app.get("/api/orders/{order_id}", response_model=OrderOut)
def api_track_order(
    order_id: str,
    current_user: UserProfileOut = Depends(get_current_user),
) -> OrderOut:
    return commerce.track_order(current_user, order_id)


@app.post("/api/orders/{order_id}/cancel", response_model=OrderOut)
def api_cancel_order(
    order_id: str,
    reason: str = Query(default="Cancelled by customer", max_length=200),
    current_user: UserProfileOut = Depends(get_current_user),
) -> OrderOut:
    return commerce.cancel_order(current_user, order_id, reason=reason)


@app.post("/api/orders/{order_id}/simulate-next", response_model=OrderOut)
def api_simulate_next(
    order_id: str,
    current_user: UserProfileOut = Depends(get_current_user),
) -> OrderOut:
    return commerce.advance_order_status(order_id, user_id=current_user.id)


# ---------------------------------------------------------------------------
# Multi-Turn AI Agent (uses real MCP tools)
# ---------------------------------------------------------------------------


@app.post("/api/agent/chat", response_model=AgentMessageResponse)
async def api_agent_chat(
    req: AgentMessageRequest,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    current_user: UserProfileOut = Depends(get_current_user),
) -> AgentMessageResponse:
    token = credentials.credentials if credentials else None
    return await run_agent_turn(current_user, req, access_token=token)


# ---------------------------------------------------------------------------
# Frontend Static Files & SPA Fallback
# ---------------------------------------------------------------------------

if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/", include_in_schema=False)
def serve_index() -> FileResponse:
    index_path = FRONTEND_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="Frontend build not found.")
    return FileResponse(str(index_path))
