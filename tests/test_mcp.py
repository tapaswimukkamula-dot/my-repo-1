"""MCP server & typed tool tests using the official Python `mcp` SDK."""

from __future__ import annotations

import pytest

from app.mcp_server import bind_mcp_token, mcp_server, reset_mcp_token


def _sc(res):
    return res.structured_content


@pytest.mark.asyncio
async def test_mcp_exposes_all_7_required_typed_tools():
    tools = await mcp_server.list_tools()
    names = {t.name for t in tools}
    expected = {
        "search_restaurants",
        "get_menu",
        "add_to_cart",
        "view_cart",
        "place_order",
        "track_order",
        "cancel_order",
    }
    assert expected.issubset(names)
    for t in tools:
        assert t.input_schema is not None
        assert t.output_schema is not None


@pytest.mark.asyncio
async def test_mcp_requires_authentication(isolated_db):
    res = await mcp_server.call_tool("search_restaurants", {})
    payload = _sc(res)
    assert payload["ok"] is False
    assert payload["error_code"] == "UNAUTHORIZED"

    bad = await mcp_server.call_tool("view_cart", {"auth_token": "not-a-valid-jwt"})
    assert _sc(bad)["ok"] is False
    assert _sc(bad)["error_code"] == "UNAUTHORIZED"


@pytest.mark.asyncio
async def test_mcp_full_ordering_confirmation_and_isolation(veg_peanut_user, jain_user):
    _, veg_tok = veg_peanut_user
    _, jain_tok = jain_user

    # Search restaurants via MCP
    sr = _sc(await mcp_server.call_tool("search_restaurants", {"jain_only": True, "auth_token": veg_tok}))
    assert sr["ok"] is True
    assert sr["count"] >= 2

    # Get menu via MCP (verify prompt-injection notice on Wok & Dragon)
    mr = _sc(await mcp_server.call_tool("get_menu", {"restaurant_id": "rest_wok_dragon", "auth_token": veg_tok}))
    assert mr["ok"] is True
    assert mr["menu"]["security_notice"] is not None

    # Allergen block via MCP
    blk = _sc(
        await mcp_server.call_tool(
            "add_to_cart",
            {"restaurant_id": "rest_wok_dragon", "item_id": "item_wd_peanut_tofu", "auth_token": veg_tok},
        )
    )
    assert blk["ok"] is False
    assert blk["error_code"] == "ALLERGEN_CONFLICT"

    # Add safe dish via MCP
    ok_add = _sc(
        await mcp_server.call_tool(
            "add_to_cart",
            {"restaurant_id": "rest_sattvik_darbar", "item_id": "item_sd_jain_khichdi", "quantity": 2, "auth_token": veg_tok},
        )
    )
    assert ok_add["ok"] is True
    assert ok_add["cart"]["item_count"] == 2

    # Per-user cart isolation: jain_user sees empty cart
    jain_cart = _sc(await mcp_server.call_tool("view_cart", {"auth_token": jain_tok}))
    assert jain_cart["ok"] is True
    assert jain_cart["cart"]["item_count"] == 0

    # place_order without confirm must be blocked
    unconf = _sc(await mcp_server.call_tool("place_order", {"confirm": False, "auth_token": veg_tok}))
    assert unconf["ok"] is False
    assert unconf["requires_confirmation"] is True

    # place_order with confirm succeeds via ContextVar token binding
    tok_ref = bind_mcp_token(veg_tok)
    try:
        placed = _sc(await mcp_server.call_tool("place_order", {"confirm": True}))
    finally:
        reset_mcp_token(tok_ref)
    assert placed["ok"] is True
    oid = placed["order"]["id"]
    assert placed["order"]["status"] == "PLACED"

    # jain_user CANNOT track or cancel veg_user's order
    bad_track = _sc(await mcp_server.call_tool("track_order", {"order_id": oid, "auth_token": jain_tok}))
    assert bad_track["ok"] is False
    assert bad_track["error_code"] == "ORDER_NOT_FOUND"

    # veg_user tracks and cancels order
    tracked = _sc(await mcp_server.call_tool("track_order", {"order_id": oid, "auth_token": veg_tok}))
    assert tracked["ok"] is True
    assert tracked["order"]["id"] == oid

    cancelled = _sc(await mcp_server.call_tool("cancel_order", {"order_id": oid, "auth_token": veg_tok}))
    assert cancelled["ok"] is True
    assert cancelled["order"]["status"] == "CANCELLED"
