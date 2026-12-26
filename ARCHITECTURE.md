# Twiggly Genie — Architecture Documentation

## System Overview

Twiggly Genie is a **safety-first, multi-user AI food-ordering platform** built for the India AI Open Round 2 problem statement. Its defining architectural principle is **defense-in-depth at the code layer**: LLM/agent logic NEVER serves as the sole authority for safety, dietary rules, allergen blocking, order totals, closed restaurants, or confirmation state.

```mermaid
flowchart TB
    subgraph Clients["Clients"]
        WebUI["Web SPA (HTML/CSS/JS + Web Speech API)"]
        MCPClient["External MCP Clients (Claude Desktop / Cursor / MCP Inspector)"]
        Eval["Evaluation Harness (30 End-to-End Tasks)"]
    end

    subgraph API["FastAPI Server (app/main.py)"]
        Auth["Auth & Profile Router (bcrypt + JWT)"]
        CommerceAPI["Commerce REST API"]
        Agent["Multi-Turn AI Agent (app/agent.py)"]
    end

    subgraph MCP["Official Python MCP Server (app/mcp_server.py)"]
        Tools["7 Typed MCP Tools (search_restaurants, get_menu, add_to_cart, view_cart, place_order, track_order, cancel_order)"]
        Verifier["JWT Per-User Auth (Bearer / ContextVar / MCP_AUTH_TOKEN)"]
    end

    subgraph Core["Shared Trusted Domain Layer"]
        Commerce["Commerce Service (app/commerce.py)"]
        Guardrails["Deterministic Safety Guardrails (app/guardrails.py)"]
        Geo["Distance & ETA Estimator (app/geo.py)"]
        Simulator["Order Lifecycle Simulator"]
    end

    DB[("SQLite (WAL mode) — Per-User Isolated Tables")]

    WebUI --> Auth
    WebUI --> CommerceAPI
    WebUI --> Agent
    Eval --> Agent
    MCPClient -->|"stdio / streamable-http"| Verifier
    Verifier --> Tools
    Agent -->|"mcp_server.call_tool()"| Verifier
    Auth --> DB
    CommerceAPI --> Commerce
    Tools --> Commerce
    Commerce --> Guardrails
    Commerce --> Geo
    Commerce --> DB
    Simulator --> Commerce
```

## Module Breakdown

| Module | Responsibility |
| --- | --- |
| [app/config.py](app/config.py) | Environment-backed immutable configuration (`JWT_SECRET`, DB path, `HIGH_VALUE_ORDER_THRESHOLD_INR`, simulator interval, optional LLM keys). |
| [app/db.py](app/db.py) | SQLite WAL schema initialization with strict foreign keys and indexes for `users`, `addresses`, `restaurants`, `menu_items`, `cart_items`, `orders`, `agent_sessions`. |
| [app/schemas.py](app/schemas.py) | Shared Pydantic v2 schemas guaranteeing typed contracts across REST API, Commerce, AI Agent, and MCP tools. |
| [app/auth.py](app/auth.py) | `bcrypt` password hashing, `PyJWT` access tokens, long-lived scoped MCP tokens, FastAPI `HTTPBearer` dependency, per-user CRUD for profiles and saved addresses. |
| [app/guardrails.py](app/guardrails.py) | Code-level deterministic validator: allergen synonym & ingredient matching, Veg/Non-Veg/Jain enforcement, unknown-allergen warning gate, `> ₹2000` high-value re-confirmation gate, budget checks, and prompt-injection scanner/sanitizer. |
| [app/geo.py](app/geo.py) | Haversine distance with urban road factor (`1.25×`), speed-based travel ETA + prep time breakdown, delivery fee calculation. |
| [app/commerce.py](app/commerce.py) | Authoritative service layer shared by REST and MCP: search/filtering, menu safety annotations, cart validation, atomic order placement with full re-validation, cancellation, and background lifecycle simulator (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`). |
| [app/mcp_server.py](app/mcp_server.py) | Official `mcp` 2.x `MCPServer` exposing 7 typed tools with structured Pydantic output schemas and 4-layer JWT authentication (HTTP Bearer header via `TwigglyTokenVerifier`, explicit `auth_token` param, `ContextVar` binding, and `MCP_AUTH_TOKEN` env var for stdio). |
| [app/agent.py](app/agent.py) | Multi-turn bilingual (English & Hinglish) AI agent that executes real MCP tool calls, clarifies ambiguous requests, supports dish swaps / quantity edits / budget changes, previews carts, enforces confirmation & `> ₹2000` double confirmation, neutralizes prompt injections, and optionally polishes prose with Gemini or OpenAI. |
| [app/main.py](app/main.py) | FastAPI application wiring lifespan seeding, background order simulator, CORS, structured `CommerceError` handler, REST routes, and SPA static serving. |
| [frontend/](frontend/) | Zero-build single-page app with Auth, Explore & Filters, Safety-Annotated Menus, Cart Drawer, Checkout Confirmation Modals, Live Order Stepper, Profile & MCP Token Panel, and full Web Speech API Voice Ordering (STT/TTS, editable transcript, EN/Hinglish, fallback). |

## Security & Safety Guarantees

1. **Double Validation (Write + Checkout):** Every item is validated by `evaluate_item_safety` when added to the cart AND re-validated against the **fresh** database profile when placing an order. Changing a dietary preference or allergen after adding to cart blocks checkout automatically.
2. **Allergen Synonym & Ingredient Scanning:** Even if a restaurant omits an allergen tag, `ALLERGEN_SYNONYMS` scans raw ingredients and dish names (e.g., `groundnut`/`satay` → `peanuts`, `kaju`/`walnut` → `tree_nuts`, `paneer`/`ghee`/`mozzarella` → `dairy`, `maida`/`atta` → `gluten`).
3. **Unknown Allergens Are Never Safe:** Items with `allergen_info_known=0` or missing `ingredients`/`allergens` trigger an explicit `UNKNOWN_ALLERGEN_INFO` warning and block addition/ordering until explicitly acknowledged (`acknowledge_unknown_allergens=true`).
4. **Prompt-Injection Isolation:** External catalog descriptions and menu notes are scanned and stripped of adversarial instructions (`ignore previous instructions`, `[SYSTEM OVERRIDE]:`, `bypass allergy`, `auto-place order`, etc.) via `scan_and_sanitize_untrusted_text`. Security flags are surfaced to both the UI and agent.
5. **Two-Step High-Value Protection (`> ₹2000`):** Orders totaling above `HIGH_VALUE_ORDER_THRESHOLD_INR` (`2000`) require both `confirm=true` AND `confirm_high_value=true` (enforced inside `commerce.place_order`).
6. **Per-User Isolation:** Every SQL query touching `addresses`, `cart_items`, `orders`, and `agent_sessions` scopes explicitly by authenticated `user_id`.
7. **Truthful Order State:** The AI agent only emits `ORDER_PLACED` and an `Order ID` after `place_order` returns `ok=True` with a persisted SQLite order record.

## Data Model (SQLite)

- `users`: credentials (`bcrypt` hash), `dietary_preference`, `allergens_json`, `default_budget`, `voice_language`
- `addresses`: saved user addresses with `(lat, lng)` coordinates and `is_default`
- `restaurants`: catalog metadata, open/closed flag, prep time, coordinates
- `menu_items`: dish metadata, `is_veg`, `is_jain`, nullable `ingredients_json`/`allergens_json`, `allergen_info_known`
- `cart_items`: per-user active cart with `acknowledge_unknown_allergens` flag
- `orders`: immutable order snapshot, fee breakdown, confirmation audit flags, JSON lifecycle `timeline`
- `agent_sessions`: per-user multi-turn dialogue state (`pending_confirmation`, `pending_high_value_confirm`, `pending_unknown_item`, `budget_override`, `last_order_id`)
