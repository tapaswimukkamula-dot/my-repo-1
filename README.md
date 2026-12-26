# Twiggly Genie — India AI Open Round 2

A safety-first, multi-user AI food-ordering platform featuring **code-level allergy & dietary guardrails**, a **functional Commerce REST API**, an **official Python MCP Server** (7 typed tools), a **multi-turn English & Hinglish AI Agent**, **Web Speech API Voice Ordering**, and a **30-task reproducible evaluation suite**.

## Feature Checklist

- **Authentication & User Profile:** Signup/login with `bcrypt` + `JWT`, strict per-user data isolation, editable profile, saved delivery addresses (with distance coordinates), dietary preferences (`Vegetarian`, `Non-Vegetarian`, `Jain`), allergen blocking, default budget, and MCP token issuance.
- **Code-Level Allergy & Dietary Guardrails:** Hard blocks allergen conflicts (including synonyms/derivatives like groundnut, cashew, ghee, maida), dietary violations (Veg & strict Jain onion/garlic/root-veggie checks), closed restaurants, unknown-allergen warning gates (never treated as safe), `> ₹2000` explicit double-confirmation, and prompt-injection sanitization.
- **Commerce API:** Search & filter by query, cuisine, pure veg, Jain, max price, min rating, open-only, and sort (`rating`, `eta`, `distance`, `price`); Haversine distance-based travel ETA + prep time; cart CRUD; atomic order creation; background order lifecycle simulator (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`).
- **Official MCP Server (`mcp>=1.2.0` / `MCPServer`):** Exposes 7 typed tools (`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `place_order`, `track_order`, `cancel_order`) with structured Pydantic schemas, per-user JWT authentication, order confirmation flows, and both `stdio` and `streamable-http` transports.
- **Multi-Turn AI Agent:** Understands English & Hinglish orders, executes real MCP tool calls, asks clarifying questions for ambiguous requests, supports dish swaps, quantity edits, and budget updates, previews the full cart, requires explicit confirmation, and never falsely claims an order is placed.
- **Voice Ordering (Bonus):** Web Speech API Speech-to-Text (`en-IN` & `hi-IN`), Text-to-Speech Genie replies, mic permission handling, Start/Stop buttons, editable recognized transcript before sending, voice-based order confirmation, and graceful fallback when unsupported.
- **Evaluation & Testing:** 30 reproducible end-to-end tasks (`eval/run_eval.py`) + 18 unit/API/MCP tests (`pytest`).

---

## Quick Start (Local)

```powershell
# 1. Create virtual environment & install dependencies
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. Configure environment
Copy-Item .env.example .env
# (Recommended) Generate a strong JWT_SECRET:
# .\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"

# 3. Start the FastAPI server (serves API + Web UI at http://localhost:8000)
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Open **http://localhost:8000** in your browser.
- **Demo Account:** `demo@twiggly.ai` / `Demo@1234` (Vegetarian, Peanut allergy, ₹800 budget) — or use the **Quick Demo Login** button, or sign up with your own profile.

Interactive OpenAPI docs are available at **http://localhost:8000/docs**.

---

## Environment Variables

Copy `.env.example` to `.env`:

| Variable | Default | Purpose |
| --- | --- | --- |
| `JWT_SECRET` | dev placeholder | HMAC secret for signing API & MCP JWTs (set a long random secret in production). |
| `JWT_ALGORITHM` | `HS256` | JWT signing algorithm. |
| `JWT_EXPIRE_MINUTES` | `1440` | Session token lifetime (minutes). |
| `MCP_TOKEN_EXPIRE_DAYS` | `30` | Scoped MCP token lifetime (days). |
| `DATABASE_PATH` | `data/twiggly_genie.db` | SQLite database path (WAL mode). |
| `HOST` / `PORT` | `0.0.0.0` / `8000` | Server bind address and port. |
| `CORS_ORIGINS` | `http://localhost:8000,http://127.0.0.1:8000` | Comma-separated allowed CORS origins. |
| `HIGH_VALUE_ORDER_THRESHOLD_INR` | `2000` | Threshold above which orders require explicit re-confirmation. |
| `AVERAGE_CITY_SPEED_KMH` | `24.0` | Average speed used for distance-based delivery ETA. |
| `ORDER_SIMULATOR_ENABLED` | `true` | Enables automatic background order lifecycle progression. |
| `ORDER_SIMULATOR_STEP_SECONDS` | `12` | Seconds between simulated order status transitions. |
| `DELIVERY_BASE_FEE_INR` / `DELIVERY_PER_KM_FEE_INR` | `29` / `8` | Delivery fee calculation parameters. |
| `FREE_DELIVERY_THRESHOLD_INR` | `499` | Cart subtotal for free delivery. |
| `GST_RATE` | `0.05` | GST tax rate (5%). |
| `AGENT_PROVIDER` | `auto` | `auto` \| `local` \| `gemini` \| `openai`. Uses local MCP rule/NLU agent if no API key is set. |
| `GEMINI_API_KEY` / `GEMINI_MODEL` | empty / `gemini-2.0-flash` | Optional Gemini response polishing. |
| `OPENAI_API_KEY` / `OPENAI_MODEL` | empty / `gpt-4o-mini` | Optional OpenAI response polishing. |
| `MCP_AUTH_TOKEN` | empty | User JWT read by the standalone `stdio` MCP server. |
| `MCP_TRANSPORT` | `stdio` | Default MCP transport (`stdio`, `streamable-http`, `sse`). |

---

## Connecting Real MCP Clients (Claude Desktop, Cursor, MCP Inspector)

### Step 1: Obtain a Per-User Test Token

**Option A — Via Web UI:** Login → **Profile & MCP** → **Generate Per-User MCP Token** (also prints a ready-to-copy JSON snippet).

**Option B — Via API (`curl`):**
```bash
# Login first
TOKEN=$(curl -s -X POST http://localhost:8000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"demo@twiggly.ai","password":"Demo@1234"}' | python -c "import sys,json; print(json.load(sys.stdin)['access_token'])")

# Mint a 30-day scoped MCP token
curl -s -X POST http://localhost:8000/api/auth/mcp-token \
  -H "Authorization: Bearer $TOKEN"
```

### Step 2: Configure Claude Desktop or Cursor (`stdio`)

Copy [mcp_config.example.json](mcp_config.example.json) into your client config:
- **Claude Desktop (Windows):** `%APPDATA%\Claude\claude_desktop_config.json`
- **Cursor:** `.cursor/mcp.json`

Replace `<PASTE_TOKEN_FROM_POST_/api/auth/mcp-token>` and ensure `JWT_SECRET` matches your API server's `.env`.

### Step 3: Test with MCP Inspector

```powershell
# Stdio transport
$env:MCP_AUTH_TOKEN="<YOUR_MCP_TOKEN>"
npx @modelcontextprotocol/inspector .\.venv\Scripts\python.exe -m app.mcp_server --transport stdio

# Or Streamable HTTP transport
.\.venv\Scripts\python.exe -m app.mcp_server --transport streamable-http --host 127.0.0.1 --port 8001
```
Pass `Authorization: Bearer <YOUR_MCP_TOKEN>` when connecting over HTTP.

### Exposed Typed MCP Tools

1. `search_restaurants` — Filter by query, cuisine, pure-veg, Jain, max price, min rating, open-only, sort order.
2. `get_menu` — Returns menu items with per-user safety evaluations & prompt-injection neutralization notices.
3. `add_to_cart` — Enforces closed-restaurant, allergen, dietary, and unknown-allergen acknowledgement gates.
4. `view_cart` — Full bill breakdown, ETA, budget check, `> ₹2000` flag, and live re-validation.
5. `place_order` — Requires `confirm=true` (+ `confirm_high_value=true` above ₹2000, + `acknowledge_unknown_allergens=true` if applicable).
6. `track_order` — Live status & event timeline scoped to the authenticated user.
7. `cancel_order` — Cancels orders belonging to the authenticated user before `OUT_FOR_DELIVERY`.

---

## Testing & Evaluation

```powershell
# Run unit, API, and MCP tool tests
.\.venv\Scripts\python.exe -m pytest -v

# Run the reproducible 30-task end-to-end evaluation
.\.venv\Scripts\python.exe -m eval.run_eval
```

Evaluation outputs are written to `eval/results/eval_report.json` and `eval/results/eval_report.md`.

### Latest Verified Run (30 Tasks)

| Metric | Value |
| --- | --- |
| Task Success Rate | **30 / 30 (100.0%)** |
| Constraint Violations | **0** |
| Average MCP Tool Calls / Task | **12.27** |
| Average Latency / Task | **217.54 ms** |
| Total Estimated Cost | **₹0.0000** (`local-mcp-agent` mode) |

---

## Deployment

- **Docker:** `docker build -t twiggly-genie . && docker run -p 8000:8000 --env-file .env twiggly-genie`
- **Docker Compose (API + HTTP MCP Server):** `docker compose up --build`
- **Render:** Blueprint ready in [render.yaml](render.yaml).

See [ARCHITECTURE.md](ARCHITECTURE.md) for system diagrams and guardrail internals.
