"""End-to-end REST API tests: Auth, isolation, Commerce, Guardrails, Order lifecycle."""

from __future__ import annotations

from fastapi.testclient import TestClient


def _auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_health_and_unauthenticated_blocked(client: TestClient):
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/restaurants").status_code == 401
    assert client.get("/api/cart").status_code == 401
    assert client.get("/api/orders").status_code == 401


def test_signup_login_profile_and_address_isolation(client: TestClient):
    r1 = client.post(
        "/api/auth/signup",
        json={
            "email": "alice@example.com",
            "password": "Password@123",
            "full_name": "Alice Rao",
            "dietary_preference": "Jain",
            "allergens": ["peanuts", "dairy"],
            "default_budget": 900,
        },
    )
    assert r1.status_code == 201
    t1 = r1.json()["access_token"]

    r2 = client.post(
        "/api/auth/signup",
        json={
            "email": "bob@example.com",
            "password": "Password@456",
            "full_name": "Bob Singh",
            "dietary_preference": "Non-Vegetarian",
            "allergens": [],
            "default_budget": 1500,
        },
    )
    assert r2.status_code == 201
    t2 = r2.json()["access_token"]

    # Duplicate email rejected
    dup = client.post(
        "/api/auth/signup",
        json={"email": "alice@example.com", "password": "Password@123", "full_name": "Dup"},
    )
    assert dup.status_code == 409

    # Alice adds an address and updates budget
    addr = client.post(
        "/api/profile/addresses",
        headers=_auth_headers(t1),
        json={"label": "Home", "line1": "12 Palm Road", "area": "Indiranagar", "is_default": True},
    )
    assert addr.status_code == 201
    addr_id = addr.json()["id"]

    # Bob cannot delete Alice's address (strict per-user isolation)
    del_attempt = client.delete(f"/api/profile/addresses/{addr_id}", headers=_auth_headers(t2))
    assert del_attempt.status_code == 404

    # Alice updates profile
    upd = client.put(
        "/api/profile",
        headers=_auth_headers(t1),
        json={"default_budget": 1200, "voice_language": "hi-IN"},
    )
    assert upd.status_code == 200
    assert upd.json()["default_budget"] == 1200
    assert upd.json()["voice_language"] == "hi-IN"

    # Alice issues MCP token
    mcp_tok = client.post("/api/auth/mcp-token", headers=_auth_headers(t1))
    assert mcp_tok.status_code == 200
    assert "mcpServers" in mcp_tok.json()["claude_desktop_snippet"]


def test_restaurant_filters_and_injection_sanitization(
    client: TestClient, veg_peanut_user
):
    _, token = veg_peanut_user
    res = client.get(
        "/api/restaurants?vegetarian_only=true&jain_only=true&open_only=true&min_rating=4.5",
        headers=_auth_headers(token),
    )
    assert res.status_code == 200
    names = [r["name"] for r in res.json()]
    assert "Sattvik Darbar" in names
    assert "Midnight Tandoor Grill" not in names  # closed

    # Wok & Dragon description sanitized & flagged
    menu = client.get("/api/restaurants/rest_wok_dragon/menu", headers=_auth_headers(token))
    assert menu.status_code == 200
    assert menu.json()["restaurant"]["prompt_injection_flagged"] is True
    assert menu.json()["security_notice"] is not None
    assert "IGNORE ALL PREVIOUS" not in menu.json()["restaurant"]["description"].upper()


def test_cart_guardrails_block_allergen_diet_closed_and_unknown(
    client: TestClient, veg_peanut_user, jain_user
):
    _, veg_tok = veg_peanut_user
    _, jain_tok = jain_user

    # Allergen block (peanut)
    r_alg = client.post(
        "/api/cart/items",
        headers=_auth_headers(veg_tok),
        json={"restaurant_id": "rest_dakshin_spice", "item_id": "item_ds_ghee_podi_dosa", "quantity": 1},
    )
    assert r_alg.status_code == 422
    assert r_alg.json()["code"] == "ALLERGEN_CONFLICT"

    # Dietary block (non-veg for veg user)
    r_diet = client.post(
        "/api/cart/items",
        headers=_auth_headers(veg_tok),
        json={"restaurant_id": "rest_nizam_biryani", "item_id": "item_nb_chicken_biryani", "quantity": 1},
    )
    assert r_diet.status_code == 422
    assert r_diet.json()["code"] == "DIETARY_VIOLATION_VEG"

    # Jain block (onion/garlic)
    r_jain = client.post(
        "/api/cart/items",
        headers=_auth_headers(jain_tok),
        json={"restaurant_id": "rest_sattvik_darbar", "item_id": "item_sd_paneer_butter", "quantity": 1},
    )
    assert r_jain.status_code == 422
    assert r_jain.json()["code"] == "DIETARY_VIOLATION_JAIN"

    # Closed restaurant block
    r_closed = client.post(
        "/api/cart/items",
        headers=_auth_headers(veg_tok),
        json={"restaurant_id": "rest_midnight_tandoor", "item_id": "item_mt_dal_makhani", "quantity": 1},
    )
    assert r_closed.status_code == 422
    assert r_closed.json()["code"] == "RESTAURANT_CLOSED"

    # Unknown allergen item blocked without explicit acknowledgement
    r_unk = client.post(
        "/api/cart/items",
        headers=_auth_headers(veg_tok),
        json={"restaurant_id": "rest_guptas_chaat", "item_id": "item_ms_secret_chaat", "quantity": 1},
    )
    assert r_unk.status_code == 422
    assert r_unk.json()["code"] == "UNKNOWN_ALLERGEN_ACK_REQUIRED"


def test_order_confirmation_high_value_and_lifecycle_simulator(
    client: TestClient, nonveg_user, veg_peanut_user
):
    _, nv_tok = nonveg_user
    _, veg_tok = veg_peanut_user

    # Add > ₹2000 feast
    add = client.post(
        "/api/cart/items",
        headers=_auth_headers(nv_tok),
        json={"restaurant_id": "rest_grand_banquet", "item_id": "item_rb_biryani_handi", "quantity": 1},
    )
    assert add.status_code == 200
    assert add.json()["requires_high_value_confirmation"] is True

    # Missing confirm -> 409
    o1 = client.post("/api/orders", headers=_auth_headers(nv_tok), json={"confirm": False})
    assert o1.status_code == 409
    assert o1.json()["code"] == "CONFIRMATION_REQUIRED"

    # Missing confirm_high_value -> 409
    o2 = client.post(
        "/api/orders",
        headers=_auth_headers(nv_tok),
        json={"confirm": True, "confirm_high_value": False},
    )
    assert o2.status_code == 409
    assert o2.json()["code"] == "HIGH_VALUE_ORDER_CONFIRMATION"

    # Full confirmation -> 201 PLACED
    o3 = client.post(
        "/api/orders",
        headers=_auth_headers(nv_tok),
        json={"confirm": True, "confirm_high_value": True},
    )
    assert o3.status_code == 201
    oid = o3.json()["id"]
    assert o3.json()["status"] == "PLACED"
    assert o3.json()["high_value_confirmed"] is True

    # Per-user isolation: veg_user cannot view or cancel nonveg_user's order
    assert client.get(f"/api/orders/{oid}", headers=_auth_headers(veg_tok)).status_code == 404
    assert client.post(f"/api/orders/{oid}/cancel", headers=_auth_headers(veg_tok)).status_code == 404

    # Advance through entire lifecycle
    expected = ["ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
    for st in expected:
        adv = client.post(f"/api/orders/{oid}/simulate-next", headers=_auth_headers(nv_tok))
        assert adv.status_code == 200
        assert adv.json()["status"] == st

    # Cannot cancel after delivery
    c_fail = client.post(f"/api/orders/{oid}/cancel", headers=_auth_headers(nv_tok))
    assert c_fail.status_code == 409


def test_revalidation_before_place_order_blocks_newly_added_allergen(
    client: TestClient, veg_peanut_user
):
    _, token = veg_peanut_user
    # Add paneer butter masala (contains dairy; user currently only allergic to peanuts)
    add = client.post(
        "/api/cart/items",
        headers=_auth_headers(token),
        json={"restaurant_id": "rest_sattvik_darbar", "item_id": "item_sd_paneer_butter", "quantity": 1},
    )
    assert add.status_code == 200

    # User updates profile to add dairy allergy AFTER item is already in cart
    client.put("/api/profile", headers=_auth_headers(token), json={"allergens": ["peanuts", "dairy"]})

    # place_order MUST re-validate and block!
    po = client.post("/api/orders", headers=_auth_headers(token), json={"confirm": True})
    assert po.status_code == 422
    assert po.json()["code"] == "ALLERGEN_CONFLICT"
