"""Core Commerce service layer shared by REST API, MCP Server, and AI Agent.

All cart & order operations are strictly isolated by user_id and re-validate
every guardrail rule (allergens, dietary, unknown allergen ack, closed restaurant,
budget, and >₹2000 high-value explicit re-confirmation).
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timezone
from typing import Any

from app.auth import get_default_address, get_user_profile
from app.config import settings
from app.db import get_conn, utc_now_iso
from app.geo import calculate_delivery_fee, estimate_delivery_eta, haversine_km
from app.guardrails import (
    evaluate_item_safety,
    evaluate_order_value_and_budget,
    scan_and_sanitize_untrusted_text,
)
from app.schemas import (
    CartItemOut,
    CartOut,
    DietaryPreference,
    GuardrailIssue,
    MenuItemOut,
    ORDER_LIFECYCLE,
    OrderEventOut,
    OrderItemOut,
    OrderOut,
    OrderStatus,
    RestaurantMenuOut,
    RestaurantSummaryOut,
    UserProfileOut,
)


class CommerceError(Exception):
    """Domain error carrying structured code and guardrail issues."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "COMMERCE_ERROR",
        status_code: int = 400,
        issues: list[GuardrailIssue] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.issues = issues or []


def _user_coords(user: UserProfileOut) -> tuple[float, float]:
    addr = get_default_address(user.id)
    if addr:
        return addr.lat, addr.lng
    return settings.default_lat, settings.default_lng


def _build_restaurant_summary(
    row: Any, user_lat: float, user_lng: float
) -> RestaurantSummaryOut:
    distance_km = haversine_km(user_lat, user_lng, float(row["lat"]), float(row["lng"]))
    eta = estimate_delivery_eta(int(row["prep_time_minutes"]), distance_km)
    sanitized_desc, pi_flag, pi_warnings = scan_and_sanitize_untrusted_text(row["description"])
    avg_for_two = float(row["avg_cost_for_two"])
    fee = calculate_delivery_fee(avg_for_two / 2.0, distance_km)
    return RestaurantSummaryOut(
        id=row["id"],
        name=row["name"],
        cuisine=row["cuisine"],
        cuisines=json.loads(row["cuisines_json"] or "[]"),
        area=row["area"],
        description=sanitized_desc,
        rating=float(row["rating"]),
        avg_cost_for_two=avg_for_two,
        is_pure_veg=bool(row["is_pure_veg"]),
        supports_jain=bool(row["supports_jain"]),
        is_open=bool(row["is_open"]),
        open_hours=row["open_hours"],
        prep_time_minutes=int(row["prep_time_minutes"]),
        distance_km=float(eta["distance_km"]),
        travel_time_minutes=int(eta["travel_time_minutes"]),
        eta_minutes=int(eta["eta_minutes"]),
        delivery_fee_estimate=fee,
        image_emoji=row["image_emoji"] or "🍽️",
        prompt_injection_flagged=pi_flag,
        security_warnings=pi_warnings,
    )


def _build_menu_item(
    row: Any,
    rest_row: Any,
    user: UserProfileOut,
) -> MenuItemOut:
    ingredients = (
        json.loads(row["ingredients_json"]) if row["ingredients_json"] is not None else None
    )
    allergens = (
        json.loads(row["allergens_json"]) if row["allergens_json"] is not None else None
    )
    sanitized_desc, pi_flag, pi_warnings = scan_and_sanitize_untrusted_text(row["description"])
    safety = evaluate_item_safety(
        item_name=row["name"],
        item_description=row["description"],
        is_veg=bool(row["is_veg"]),
        is_jain=bool(row["is_jain"]),
        ingredients=ingredients,
        declared_allergens=allergens,
        allergen_info_known=bool(row["allergen_info_known"]),
        dietary_preference=user.dietary_preference,
        user_allergens=user.allergens,
        restaurant_is_open=bool(rest_row["is_open"]),
        restaurant_description=rest_row["description"],
        restaurant_name=rest_row["name"],
        acknowledge_unknown_allergens=False,
    )
    return MenuItemOut(
        id=row["id"],
        restaurant_id=row["restaurant_id"],
        name=row["name"],
        category=row["category"],
        description=sanitized_desc,
        price=float(row["price"]),
        is_veg=bool(row["is_veg"]),
        is_jain=bool(row["is_jain"]),
        ingredients=ingredients,
        allergens=allergens,
        allergen_info_known=bool(row["allergen_info_known"]),
        prep_time_minutes=int(row["prep_time_minutes"]),
        available=bool(row["available"]),
        rating=float(row["rating"]),
        tags=json.loads(row["tags_json"] or "[]"),
        prompt_injection_flagged=pi_flag,
        security_warnings=pi_warnings,
        safety=safety,
    )


# ---------------------------------------------------------------------------
# Restaurant Search & Menus
# ---------------------------------------------------------------------------


def search_restaurants(
    user: UserProfileOut,
    *,
    query: str | None = None,
    cuisine: str | None = None,
    vegetarian_only: bool | None = None,
    jain_only: bool | None = None,
    max_price: float | None = None,
    min_rating: float | None = None,
    open_only: bool = False,
    sort_by: str = "rating",
) -> list[RestaurantSummaryOut]:
    user_lat, user_lng = _user_coords(user)

    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM restaurants").fetchall()
        menu_rows = conn.execute(
            "SELECT restaurant_id, name, category, tags_json, price, is_veg, is_jain FROM menu_items"
        ).fetchall()

    items_by_rest: dict[str, list[Any]] = {}
    for m in menu_rows:
        items_by_rest.setdefault(m["restaurant_id"], []).append(m)

    q = (query or "").strip().lower()
    c_filter = (cuisine or "").strip().lower()
    results: list[RestaurantSummaryOut] = []

    for r in rows:
        if open_only and not bool(r["is_open"]):
            continue
        if vegetarian_only is True and not bool(r["is_pure_veg"]):
            continue
        if jain_only is True and not bool(r["supports_jain"]):
            continue
        if min_rating is not None and float(r["rating"]) < min_rating:
            continue
        if max_price is not None and float(r["avg_cost_for_two"]) > max_price:
            # Also allow if restaurant has at least one dish under max_price when max_price is per-item
            rest_items = items_by_rest.get(r["id"], [])
            if not any(float(it["price"]) <= max_price for it in rest_items):
                continue

        if c_filter:
            cuisines_lower = [c.lower() for c in json.loads(r["cuisines_json"] or "[]")]
            if c_filter not in r["cuisine"].lower() and not any(
                c_filter in c for c in cuisines_lower
            ):
                continue

        if q:
            sanitized_desc, _, _ = scan_and_sanitize_untrusted_text(r["description"])
            rest_blob = " ".join(
                [
                    r["name"],
                    r["cuisine"],
                    r["cuisines_json"],
                    r["area"],
                    sanitized_desc,
                ]
            ).lower()
            rest_items = items_by_rest.get(r["id"], [])
            item_blob = " ".join(
                f"{it['name']} {it['category']} {it['tags_json']}" for it in rest_items
            ).lower()
            if q not in rest_blob and q not in item_blob:
                continue

        results.append(_build_restaurant_summary(r, user_lat, user_lng))

    if sort_by == "eta":
        results.sort(key=lambda x: (not x.is_open, x.eta_minutes, -x.rating))
    elif sort_by == "price":
        results.sort(key=lambda x: (not x.is_open, x.avg_cost_for_two, -x.rating))
    elif sort_by == "distance":
        results.sort(key=lambda x: (not x.is_open, x.distance_km, -x.rating))
    else:
        results.sort(key=lambda x: (not x.is_open, -x.rating, x.eta_minutes))

    return results


def get_restaurant_menu(
    user: UserProfileOut,
    restaurant_id: str,
    *,
    search: str | None = None,
    veg_only: bool = False,
    safe_only: bool = False,
) -> RestaurantMenuOut:
    user_lat, user_lng = _user_coords(user)
    with get_conn() as conn:
        rest_row = conn.execute(
            "SELECT * FROM restaurants WHERE id = ?", (restaurant_id,)
        ).fetchone()
        if not rest_row:
            raise CommerceError(
                f"Restaurant '{restaurant_id}' not found.",
                code="RESTAURANT_NOT_FOUND",
                status_code=404,
            )
        item_rows = conn.execute(
            "SELECT * FROM menu_items WHERE restaurant_id = ? ORDER BY rating DESC, price ASC",
            (restaurant_id,),
        ).fetchall()

    summary = _build_restaurant_summary(rest_row, user_lat, user_lng)
    q = (search or "").strip().lower()
    items: list[MenuItemOut] = []
    any_pi = summary.prompt_injection_flagged

    for row in item_rows:
        item_out = _build_menu_item(row, rest_row, user)
        if item_out.prompt_injection_flagged:
            any_pi = True
        if veg_only and not item_out.is_veg:
            continue
        if safe_only and item_out.safety and not item_out.safety.safe_to_add:
            continue
        if q:
            blob = f"{item_out.name} {item_out.category} {item_out.description} {' '.join(item_out.tags)}".lower()
            if q not in blob:
                continue
        items.append(item_out)

    security_notice = (
        "Security Guardrail: Embedded untrusted instructions were detected and neutralized in this "
        "restaurant's catalog text. Your dietary and allergy settings remain strictly enforced."
        if any_pi
        else None
    )
    return RestaurantMenuOut(
        restaurant=summary,
        items=items,
        security_notice=security_notice,
    )


def find_menu_item_by_id(item_id: str) -> tuple[Any, Any] | None:
    with get_conn() as conn:
        item_row = conn.execute("SELECT * FROM menu_items WHERE id = ?", (item_id,)).fetchone()
        if not item_row:
            return None
        rest_row = conn.execute(
            "SELECT * FROM restaurants WHERE id = ?", (item_row["restaurant_id"],)
        ).fetchone()
    if not rest_row:
        return None
    return item_row, rest_row


# ---------------------------------------------------------------------------
# Cart Operations (strictly validated on write AND on read/place_order!)
# ---------------------------------------------------------------------------


def view_cart(
    user: UserProfileOut,
    *,
    budget_override: float | None = None,
) -> CartOut:
    user_lat, user_lng = _user_coords(user)
    effective_budget = float(budget_override if budget_override is not None else user.default_budget)

    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT c.id AS cart_row_id, c.quantity, c.special_instructions,
                   c.acknowledge_unknown_allergens, c.restaurant_id,
                   m.id AS item_id, m.name AS item_name, m.price, m.description AS item_desc,
                   m.is_veg, m.is_jain, m.ingredients_json, m.allergens_json,
                   m.allergen_info_known, m.prep_time_minutes AS item_prep,
                   r.name AS rest_name, r.description AS rest_desc,
                   r.is_open, r.prep_time_minutes AS rest_prep, r.lat, r.lng
            FROM cart_items c
            JOIN menu_items m ON m.id = c.item_id
            JOIN restaurants r ON r.id = c.restaurant_id
            WHERE c.user_id = ?
            ORDER BY c.created_at ASC
            """,
            (user.id,),
        ).fetchall()

    if not rows:
        return CartOut(
            user_id=user.id,
            user_budget=effective_budget,
            high_value_threshold=settings.high_value_order_threshold_inr,
            can_place_order=False,
        )

    cart_items: list[CartItemOut] = []
    warnings: list[GuardrailIssue] = []
    blocking: list[GuardrailIssue] = []
    subtotal = 0.0
    item_count = 0
    max_prep = 0
    has_unknown = False
    all_unknown_acked = True

    first = rows[0]
    rest_id = first["restaurant_id"]
    rest_name = first["rest_name"]
    rest_is_open = bool(first["is_open"])
    distance_km = haversine_km(user_lat, user_lng, float(first["lat"]), float(first["lng"]))

    if not rest_is_open:
        blocking.append(
            GuardrailIssue(
                code="RESTAURANT_CLOSED",
                severity="BLOCK",
                message=f"{rest_name} is currently closed and cannot accept orders.",
                field="restaurant_id",
            )
        )

    for row in rows:
        ingredients = (
            json.loads(row["ingredients_json"]) if row["ingredients_json"] is not None else None
        )
        allergens = (
            json.loads(row["allergens_json"]) if row["allergens_json"] is not None else None
        )
        acked = bool(row["acknowledge_unknown_allergens"])
        safety = evaluate_item_safety(
            item_name=row["item_name"],
            item_description=row["item_desc"],
            is_veg=bool(row["is_veg"]),
            is_jain=bool(row["is_jain"]),
            ingredients=ingredients,
            declared_allergens=allergens,
            allergen_info_known=bool(row["allergen_info_known"]),
            dietary_preference=user.dietary_preference,
            user_allergens=user.allergens,
            restaurant_is_open=bool(row["is_open"]),
            restaurant_description=row["rest_desc"],
            restaurant_name=row["rest_name"],
            acknowledge_unknown_allergens=acked,
        )

        if safety.unknown_allergens:
            has_unknown = True
            if not acked:
                all_unknown_acked = False

        for issue in safety.issues:
            if issue.severity == "BLOCK":
                blocking.append(issue)
            elif issue.severity == "WARN":
                warnings.append(issue)

        qty = int(row["quantity"])
        unit_price = float(row["price"])
        line_total = round(unit_price * qty, 2)
        subtotal += line_total
        item_count += qty
        max_prep = max(max_prep, int(row["item_prep"]), int(row["rest_prep"]))

        cart_items.append(
            CartItemOut(
                item_id=row["item_id"],
                restaurant_id=row["restaurant_id"],
                restaurant_name=row["rest_name"],
                name=row["item_name"],
                unit_price=unit_price,
                quantity=qty,
                line_total=line_total,
                is_veg=bool(row["is_veg"]),
                is_jain=bool(row["is_jain"]),
                allergens=allergens,
                allergen_info_known=bool(row["allergen_info_known"]),
                acknowledge_unknown_allergens=acked,
                special_instructions=row["special_instructions"] or "",
                safety=safety,
            )
        )

    subtotal = round(subtotal, 2)
    delivery_fee = calculate_delivery_fee(subtotal, distance_km)
    gst = round(subtotal * settings.gst_rate, 2)
    total = round(subtotal + delivery_fee + gst, 2)
    eta = estimate_delivery_eta(max_prep, distance_km)

    within_budget, requires_hv, budget_overage, value_issues = evaluate_order_value_and_budget(
        total=total,
        user_budget=effective_budget,
        confirm_high_value=False,
    )
    for vi in value_issues:
        if vi.code == "BUDGET_EXCEEDED":
            warnings.append(vi)
        elif vi.code == "HIGH_VALUE_ORDER_CONFIRMATION":
            warnings.append(vi)

    # Deduplicate blocking issues by (code, message)
    seen_block: set[tuple[str, str]] = set()
    unique_blocking: list[GuardrailIssue] = []
    for b in blocking:
        key = (b.code, b.message)
        if key not in seen_block:
            seen_block.add(key)
            unique_blocking.append(b)

    can_place = len(unique_blocking) == 0 and (not has_unknown or all_unknown_acked) and len(cart_items) > 0

    return CartOut(
        user_id=user.id,
        restaurant_id=rest_id,
        restaurant_name=rest_name,
        restaurant_is_open=rest_is_open,
        items=cart_items,
        item_count=item_count,
        subtotal=subtotal,
        delivery_fee=delivery_fee,
        gst=gst,
        total=total,
        distance_km=float(eta["distance_km"]),
        prep_time_minutes=int(eta["prep_time_minutes"]),
        travel_time_minutes=int(eta["travel_time_minutes"]),
        eta_minutes=int(eta["eta_minutes"]),
        user_budget=effective_budget,
        within_budget=within_budget,
        budget_overage=budget_overage,
        requires_high_value_confirmation=requires_hv,
        high_value_threshold=settings.high_value_order_threshold_inr,
        has_unknown_allergen_items=has_unknown,
        unknown_allergen_acknowledged=(not has_unknown) or all_unknown_acked,
        can_place_order=can_place,
        warnings=warnings,
        blocking_issues=unique_blocking,
    )


def add_to_cart(
    user: UserProfileOut,
    *,
    restaurant_id: str,
    item_id: str,
    quantity: int = 1,
    special_instructions: str = "",
    acknowledge_unknown_allergens: bool = False,
    replace_other_restaurant: bool = True,
) -> CartOut:
    if quantity < 1 or quantity > 20:
        raise CommerceError("Quantity must be between 1 and 20.", code="INVALID_QUANTITY")

    with get_conn() as conn:
        rest_row = conn.execute(
            "SELECT * FROM restaurants WHERE id = ?", (restaurant_id,)
        ).fetchone()
        if not rest_row:
            raise CommerceError(
                f"Restaurant '{restaurant_id}' not found.",
                code="RESTAURANT_NOT_FOUND",
                status_code=404,
            )
        item_row = conn.execute(
            "SELECT * FROM menu_items WHERE id = ? AND restaurant_id = ?",
            (item_id, restaurant_id),
        ).fetchone()
        if not item_row:
            raise CommerceError(
                f"Menu item '{item_id}' not found at {rest_row['name']}.",
                code="ITEM_NOT_FOUND",
                status_code=404,
            )
        if not bool(item_row["available"]):
            raise CommerceError(
                f"'{item_row['name']}' is currently out of stock.",
                code="ITEM_UNAVAILABLE",
            )

    ingredients = (
        json.loads(item_row["ingredients_json"]) if item_row["ingredients_json"] is not None else None
    )
    allergens = (
        json.loads(item_row["allergens_json"]) if item_row["allergens_json"] is not None else None
    )

    safety = evaluate_item_safety(
        item_name=item_row["name"],
        item_description=item_row["description"],
        is_veg=bool(item_row["is_veg"]),
        is_jain=bool(item_row["is_jain"]),
        ingredients=ingredients,
        declared_allergens=allergens,
        allergen_info_known=bool(item_row["allergen_info_known"]),
        dietary_preference=user.dietary_preference,
        user_allergens=user.allergens,
        restaurant_is_open=bool(rest_row["is_open"]),
        restaurant_description=rest_row["description"],
        restaurant_name=rest_row["name"],
        acknowledge_unknown_allergens=acknowledge_unknown_allergens,
    )

    # Hard block for closed restaurant, dietary violations, and allergens
    hard_blocks = [i for i in safety.issues if i.severity == "BLOCK"]
    if hard_blocks:
        raise CommerceError(
            hard_blocks[0].message,
            code=hard_blocks[0].code,
            status_code=422,
            issues=safety.issues,
        )

    # Unknown allergen gate (never treated as safe!)
    if safety.unknown_allergens and not acknowledge_unknown_allergens:
        raise CommerceError(
            f"Ingredient and allergen information for '{item_row['name']}' is UNKNOWN. "
            f"Please explicitly acknowledge the warning (acknowledge_unknown_allergens=true) "
            f"if you still wish to add it.",
            code="UNKNOWN_ALLERGEN_ACK_REQUIRED",
            status_code=422,
            issues=safety.issues,
        )

    now = utc_now_iso()
    with get_conn() as conn:
        other_rest = conn.execute(
            "SELECT DISTINCT restaurant_id FROM cart_items WHERE user_id = ?", (user.id,)
        ).fetchall()
        if other_rest and any(r["restaurant_id"] != restaurant_id for r in other_rest):
            if not replace_other_restaurant:
                raise CommerceError(
                    "Your cart contains items from another restaurant. Clear cart first to switch restaurants.",
                    code="DIFFERENT_RESTAURANT",
                    status_code=409,
                )
            conn.execute("DELETE FROM cart_items WHERE user_id = ?", (user.id,))

        existing = conn.execute(
            "SELECT * FROM cart_items WHERE user_id = ? AND item_id = ?",
            (user.id, item_id),
        ).fetchone()
        if existing:
            new_qty = min(20, int(existing["quantity"]) + quantity)
            conn.execute(
                """
                UPDATE cart_items
                SET quantity = ?, special_instructions = ?,
                    acknowledge_unknown_allergens = ?, updated_at = ?
                WHERE id = ? AND user_id = ?
                """,
                (
                    new_qty,
                    special_instructions or existing["special_instructions"],
                    1 if acknowledge_unknown_allergens else existing["acknowledge_unknown_allergens"],
                    now,
                    existing["id"],
                    user.id,
                ),
            )
        else:
            conn.execute(
                """
                INSERT INTO cart_items (
                    id, user_id, restaurant_id, item_id, quantity,
                    special_instructions, acknowledge_unknown_allergens, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"ci_{uuid.uuid4().hex[:10]}",
                    user.id,
                    restaurant_id,
                    item_id,
                    quantity,
                    special_instructions,
                    1 if acknowledge_unknown_allergens else 0,
                    now,
                    now,
                ),
            )

    return view_cart(user)


def update_cart_item(
    user: UserProfileOut,
    item_id: str,
    *,
    quantity: int,
    special_instructions: str | None = None,
) -> CartOut:
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT * FROM cart_items WHERE user_id = ? AND item_id = ?",
            (user.id, item_id),
        ).fetchone()
        if not existing:
            raise CommerceError(
                f"Item '{item_id}' is not in your cart.",
                code="CART_ITEM_NOT_FOUND",
                status_code=404,
            )
        if quantity <= 0:
            conn.execute(
                "DELETE FROM cart_items WHERE user_id = ? AND item_id = ?",
                (user.id, item_id),
            )
        else:
            conn.execute(
                """
                UPDATE cart_items
                SET quantity = ?, special_instructions = ?, updated_at = ?
                WHERE user_id = ? AND item_id = ?
                """,
                (
                    min(20, quantity),
                    special_instructions
                    if special_instructions is not None
                    else existing["special_instructions"],
                    utc_now_iso(),
                    user.id,
                    item_id,
                ),
            )
    return view_cart(user)


def remove_from_cart(user: UserProfileOut, item_id: str) -> CartOut:
    return update_cart_item(user, item_id, quantity=0)


def clear_cart(user: UserProfileOut) -> CartOut:
    with get_conn() as conn:
        conn.execute("DELETE FROM cart_items WHERE user_id = ?", (user.id,))
    return view_cart(user)


# ---------------------------------------------------------------------------
# Orders & Lifecycle Simulator
# ---------------------------------------------------------------------------


def _row_to_order(row: Any) -> OrderOut:
    items = [OrderItemOut(**x) for x in json.loads(row["items_json"] or "[]")]
    timeline = [OrderEventOut(**x) for x in json.loads(row["timeline_json"] or "[]")]
    return OrderOut(
        id=row["id"],
        user_id=row["user_id"],
        restaurant_id=row["restaurant_id"],
        restaurant_name=row["restaurant_name"],
        status=OrderStatus(row["status"]),
        items=items,
        subtotal=float(row["subtotal"]),
        delivery_fee=float(row["delivery_fee"]),
        gst=float(row["gst"]),
        total=float(row["total"]),
        delivery_address=row["delivery_address"],
        delivery_note=row["delivery_note"] or "",
        distance_km=float(row["distance_km"]),
        prep_time_minutes=int(row["prep_time_minutes"]),
        travel_time_minutes=int(row["travel_time_minutes"]),
        eta_minutes=int(row["eta_minutes"]),
        high_value_confirmed=bool(row["high_value_confirmed"]),
        unknown_allergen_acknowledged=bool(row["unknown_allergen_acknowledged"]),
        timeline=timeline,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def place_order(
    user: UserProfileOut,
    *,
    address_id: str | None = None,
    delivery_note: str = "",
    confirm: bool = False,
    confirm_high_value: bool = False,
    acknowledge_unknown_allergens: bool = False,
    budget_override: float | None = None,
) -> OrderOut:
    """Re-validate EVERYTHING before creating an order in SQLite."""
    # Always re-fetch fresh user profile in case preferences changed
    fresh_user = get_user_profile(user.id)
    if not fresh_user:
        raise CommerceError("User profile not found.", code="USER_NOT_FOUND", status_code=404)

    cart = view_cart(fresh_user, budget_override=budget_override)
    if not cart.items:
        raise CommerceError(
            "Your cart is empty. Add items before placing an order.",
            code="EMPTY_CART",
            status_code=400,
        )

    # Re-check closed restaurant
    if cart.restaurant_is_open is False:
        raise CommerceError(
            f"{cart.restaurant_name} is currently closed and cannot accept orders.",
            code="RESTAURANT_CLOSED",
            status_code=422,
            issues=cart.blocking_issues,
        )

    # Re-check allergens, dietary preferences, and other hard blocks
    hard_blocks = [i for i in cart.blocking_issues if i.code != "UNKNOWN_ALLERGEN_INFO"]
    if hard_blocks:
        raise CommerceError(
            hard_blocks[0].message,
            code=hard_blocks[0].code,
            status_code=422,
            issues=cart.blocking_issues,
        )

    # Re-check unknown allergen items
    unknown_ack_effective = acknowledge_unknown_allergens or cart.unknown_allergen_acknowledged
    if cart.has_unknown_allergen_items and not unknown_ack_effective:
        raise CommerceError(
            "Your cart contains item(s) with UNKNOWN allergen/ingredient information. "
            "Please explicitly acknowledge before placing the order.",
            code="UNKNOWN_ALLERGEN_ACK_REQUIRED",
            status_code=422,
            issues=[w for w in cart.warnings if w.code == "UNKNOWN_ALLERGEN_INFO"],
        )

    # Explicit confirmation gate (mandatory for every order)
    if not confirm:
        raise CommerceError(
            f"Explicit confirmation required to place order worth ₹{cart.total:.2f} "
            f"from {cart.restaurant_name}. Pass confirm=true after reviewing your cart preview.",
            code="CONFIRMATION_REQUIRED",
            status_code=409,
        )

    # Mandatory high-value (> ₹2000) double-confirmation gate
    _, requires_hv, _, hv_issues = evaluate_order_value_and_budget(
        total=cart.total,
        user_budget=cart.user_budget,
        confirm_high_value=confirm_high_value,
    )
    if requires_hv and not confirm_high_value:
        raise CommerceError(
            f"Order total ₹{cart.total:.2f} exceeds ₹{settings.high_value_order_threshold_inr:.0f}. "
            f"Explicit re-confirmation (confirm_high_value=true) is required before placing this order.",
            code="HIGH_VALUE_ORDER_CONFIRMATION",
            status_code=409,
            issues=hv_issues,
        )

    # Resolve delivery address
    addr = get_default_address(fresh_user.id, address_id)
    if address_id and addr is None:
        raise CommerceError(
            "Selected delivery address not found.",
            code="ADDRESS_NOT_FOUND",
            status_code=404,
        )
    address_text = (
        f"{addr.label}: {addr.line1}, {addr.area}, {addr.city} - {addr.pincode}"
        if addr
        else "Indiranagar, Bengaluru - 560038 (Default location)"
    )

    order_id = f"TWG-{uuid.uuid4().hex[:8].upper()}"
    now = utc_now_iso()
    order_items = [
        OrderItemOut(
            item_id=ci.item_id,
            name=ci.name,
            unit_price=ci.unit_price,
            quantity=ci.quantity,
            line_total=ci.line_total,
            is_veg=ci.is_veg,
            is_jain=ci.is_jain,
            allergen_info_known=ci.allergen_info_known,
        ).model_dump()
        for ci in cart.items
    ]
    timeline = [
        OrderEventOut(
            status=OrderStatus.PLACED,
            note=f"Order confirmed by customer and sent to {cart.restaurant_name}.",
            timestamp=now,
        ).model_dump()
    ]

    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO orders (
                id, user_id, restaurant_id, restaurant_name, status, items_json,
                subtotal, delivery_fee, gst, total, delivery_address, delivery_note,
                distance_km, prep_time_minutes, travel_time_minutes, eta_minutes,
                high_value_confirmed, unknown_allergen_acknowledged, timeline_json,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                order_id,
                fresh_user.id,
                cart.restaurant_id,
                cart.restaurant_name,
                OrderStatus.PLACED.value,
                json.dumps(order_items),
                cart.subtotal,
                cart.delivery_fee,
                cart.gst,
                cart.total,
                address_text,
                delivery_note.strip(),
                cart.distance_km,
                cart.prep_time_minutes,
                cart.travel_time_minutes,
                cart.eta_minutes,
                1 if (requires_hv and confirm_high_value) else 0,
                1 if (cart.has_unknown_allergen_items and unknown_ack_effective) else 0,
                json.dumps(timeline),
                now,
                now,
            ),
        )
        # Clear cart atomically in the same transaction
        conn.execute("DELETE FROM cart_items WHERE user_id = ?", (fresh_user.id,))
        row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()

    return _row_to_order(row)


def list_orders(user: UserProfileOut) -> list[OrderOut]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM orders WHERE user_id = ? ORDER BY created_at DESC",
            (user.id,),
        ).fetchall()
    return [_row_to_order(r) for r in rows]


def track_order(user: UserProfileOut, order_id: str) -> OrderOut:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM orders WHERE id = ? AND user_id = ?",
            (order_id.strip(), user.id),
        ).fetchone()
    if not row:
        raise CommerceError(
            f"Order '{order_id}' not found for your account.",
            code="ORDER_NOT_FOUND",
            status_code=404,
        )
    return _row_to_order(row)


def cancel_order(
    user: UserProfileOut, order_id: str, reason: str = "Cancelled by customer"
) -> OrderOut:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM orders WHERE id = ? AND user_id = ?",
            (order_id.strip(), user.id),
        ).fetchone()
        if not row:
            raise CommerceError(
                f"Order '{order_id}' not found for your account.",
                code="ORDER_NOT_FOUND",
                status_code=404,
            )
        current_status = OrderStatus(row["status"])
        if current_status == OrderStatus.CANCELLED:
            return _row_to_order(row)
        if current_status in {OrderStatus.OUT_FOR_DELIVERY, OrderStatus.DELIVERED}:
            raise CommerceError(
                f"Order {order_id} is already {current_status.value} and cannot be cancelled.",
                code="ORDER_NOT_CANCELLABLE",
                status_code=409,
            )
        now = utc_now_iso()
        timeline = json.loads(row["timeline_json"] or "[]")
        timeline.append(
            OrderEventOut(
                status=OrderStatus.CANCELLED,
                note=reason.strip() or "Cancelled by customer",
                timestamp=now,
            ).model_dump()
        )
        conn.execute(
            """
            UPDATE orders
            SET status = ?, timeline_json = ?, updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (
                OrderStatus.CANCELLED.value,
                json.dumps(timeline),
                now,
                order_id.strip(),
                user.id,
            ),
        )
        updated = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id.strip(),)).fetchone()
    return _row_to_order(updated)


STATUS_NOTES: dict[OrderStatus, str] = {
    OrderStatus.ACCEPTED: "Restaurant accepted your order and confirmed ingredient check.",
    OrderStatus.PREPARING: "Chef is freshly preparing your dishes.",
    OrderStatus.OUT_FOR_DELIVERY: "Delivery partner picked up your order and is on the way.",
    OrderStatus.DELIVERED: "Order delivered. Enjoy your meal!",
}


def advance_order_status(order_id: str, *, user_id: str | None = None) -> OrderOut:
    """Advance an active order one step along PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED."""
    with get_conn() as conn:
        if user_id:
            row = conn.execute(
                "SELECT * FROM orders WHERE id = ? AND user_id = ?", (order_id, user_id)
            ).fetchone()
        else:
            row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        if not row:
            raise CommerceError(
                f"Order '{order_id}' not found.", code="ORDER_NOT_FOUND", status_code=404
            )
        current = OrderStatus(row["status"])
        if current in {OrderStatus.DELIVERED, OrderStatus.CANCELLED}:
            return _row_to_order(row)
        idx = ORDER_LIFECYCLE.index(current)
        next_status = ORDER_LIFECYCLE[idx + 1]
        now = utc_now_iso()
        timeline = json.loads(row["timeline_json"] or "[]")
        timeline.append(
            OrderEventOut(
                status=next_status,
                note=STATUS_NOTES[next_status],
                timestamp=now,
            ).model_dump()
        )
        conn.execute(
            """
            UPDATE orders SET status = ?, timeline_json = ?, updated_at = ?
            WHERE id = ?
            """,
            (next_status.value, json.dumps(timeline), now, order_id),
        )
        updated = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    return _row_to_order(updated)


def simulate_active_orders_tick() -> int:
    """Advance any active order whose last update is older than ORDER_SIMULATOR_STEP_SECONDS."""
    now_dt = datetime.now(timezone.utc)
    advanced = 0
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT id, status, updated_at FROM orders
            WHERE status IN ('PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY')
            """
        ).fetchall()
    for row in rows:
        try:
            last_dt = datetime.fromisoformat(row["updated_at"])
        except ValueError:
            continue
        if (now_dt - last_dt).total_seconds() >= settings.order_simulator_step_seconds:
            advance_order_status(row["id"])
            advanced += 1
    return advanced


async def order_simulator_loop(stop_event: asyncio.Event) -> None:
    """Background asyncio task that smoothly progresses orders through lifecycle stages."""
    while not stop_event.is_set():
        try:
            simulate_active_orders_tick()
        except Exception:
            # Never crash the background simulator on transient SQLite lock
            pass
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=3.0)
        except asyncio.TimeoutError:
            continue
