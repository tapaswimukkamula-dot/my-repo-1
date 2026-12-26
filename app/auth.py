"""Authentication, password hashing (bcrypt), JWT management, and per-user profile helpers."""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import settings
from app.db import get_conn, utc_now_iso
from app.guardrails import normalize_allergen_list
from app.schemas import (
    AddressCreate,
    AddressOut,
    DietaryPreference,
    ProfileUpdateRequest,
    SignupRequest,
    UserProfileOut,
)

bearer_scheme = HTTPBearer(auto_error=False)

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ---------------------------------------------------------------------------
# Password hashing & JWT
# ---------------------------------------------------------------------------


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def create_access_token(
    user_id: str,
    email: str,
    *,
    expires_delta: timedelta | None = None,
    scope: str = "api",
) -> str:
    now = datetime.now(timezone.utc)
    delta = expires_delta or timedelta(minutes=settings.jwt_expire_minutes)
    payload: dict[str, Any] = {
        "sub": user_id,
        "email": email,
        "scope": scope,
        "iat": int(now.timestamp()),
        "exp": int((now + delta).timestamp()),
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> dict[str, Any]:
    if not token:
        raise ValueError("Missing authentication token")
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "exp"]},
        )
        return payload
    except jwt.ExpiredSignatureError as exc:
        raise ValueError("Authentication token has expired") from exc
    except jwt.InvalidTokenError as exc:
        raise ValueError("Invalid authentication token") from exc


def create_mcp_token(user_id: str, email: str) -> str:
    return create_access_token(
        user_id,
        email,
        expires_delta=timedelta(days=settings.mcp_token_expire_days),
        scope="mcp",
    )


# ---------------------------------------------------------------------------
# User & Address DB operations (strictly scoped by user_id)
# ---------------------------------------------------------------------------


def _row_to_address(row: Any) -> AddressOut:
    return AddressOut(
        id=row["id"],
        user_id=row["user_id"],
        label=row["label"],
        line1=row["line1"],
        area=row["area"],
        city=row["city"],
        pincode=row["pincode"],
        lat=float(row["lat"]),
        lng=float(row["lng"]),
        is_default=bool(row["is_default"]),
        created_at=row["created_at"],
    )


def get_user_addresses(user_id: str) -> list[AddressOut]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT * FROM addresses
            WHERE user_id = ?
            ORDER BY is_default DESC, created_at ASC
            """,
            (user_id,),
        ).fetchall()
    return [_row_to_address(r) for r in rows]


def get_default_address(user_id: str, address_id: str | None = None) -> AddressOut | None:
    with get_conn() as conn:
        if address_id:
            row = conn.execute(
                "SELECT * FROM addresses WHERE id = ? AND user_id = ?",
                (address_id, user_id),
            ).fetchone()
            return _row_to_address(row) if row else None
        row = conn.execute(
            """
            SELECT * FROM addresses
            WHERE user_id = ?
            ORDER BY is_default DESC, created_at ASC
            LIMIT 1
            """,
            (user_id,),
        ).fetchone()
        return _row_to_address(row) if row else None


def _normalize_string_list(raw: list[str] | None) -> list[str]:
    if not raw:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        clean = str(item or "").strip()
        if not clean:
            continue
        key = clean.lower()
        if key not in seen:
            seen.add(key)
            out.append(clean)
    return out


def get_user_profile(user_id: str) -> UserProfileOut | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not row:
        return None
    row_keys = set(row.keys())
    allergens = normalize_allergen_list(json.loads(row["allergens_json"] or "[]"))
    fav_cuisines = json.loads(row["favorite_cuisines_json"] or "[]") if "favorite_cuisines_json" in row_keys else []
    fav_restaurants = json.loads(row["favorite_restaurants_json"] or "[]") if "favorite_restaurants_json" in row_keys else []
    pref_items = json.loads(row["preferred_items_json"] or "[]") if "preferred_items_json" in row_keys else []
    addresses = get_user_addresses(user_id)
    return UserProfileOut(
        id=row["id"],
        email=row["email"],
        full_name=row["full_name"],
        phone=row["phone"],
        dietary_preference=DietaryPreference(row["dietary_preference"]),
        allergens=allergens,
        default_budget=float(row["default_budget"]),
        voice_language=row["voice_language"] or "en-IN",
        favorite_cuisines=fav_cuisines,
        favorite_restaurants=fav_restaurants,
        preferred_items=pref_items,
        addresses=addresses,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def register_user(req: SignupRequest) -> UserProfileOut:
    email = req.email.strip().lower()
    if not EMAIL_REGEX.match(email):
        raise ValueError("Please provide a valid email address.")
    if len(req.password) < 8:
        raise ValueError("Password must be at least 8 characters long.")

    normalized_allergens = normalize_allergen_list(req.allergens)
    user_id = f"user_{uuid.uuid4().hex[:12]}"
    now = utc_now_iso()
    pw_hash = hash_password(req.password)

    with get_conn() as conn:
        existing = conn.execute(
            "SELECT id FROM users WHERE email = ?", (email,)
        ).fetchone()
        if existing:
            raise FileExistsError("An account with this email already exists.")
        conn.execute(
            """
            INSERT INTO users (
                id, email, password_hash, full_name, phone,
                dietary_preference, allergens_json, default_budget,
                voice_language, favorite_cuisines_json, favorite_restaurants_json,
                preferred_items_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                email,
                pw_hash,
                req.full_name.strip(),
                None,
                req.dietary_preference.value,
                json.dumps(normalized_allergens),
                float(req.default_budget),
                "en-IN",
                json.dumps(_normalize_string_list(req.favorite_cuisines)),
                json.dumps(_normalize_string_list(req.favorite_restaurants)),
                json.dumps(_normalize_string_list(req.preferred_items)),
                now,
                now,
            ),
        )

    profile = get_user_profile(user_id)
    assert profile is not None
    return profile


def authenticate_user(email: str, password: str) -> UserProfileOut | None:
    clean_email = email.strip().lower()
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE email = ?", (clean_email,)
        ).fetchone()
    if not row:
        return None
    if not verify_password(password, row["password_hash"]):
        return None
    return get_user_profile(row["id"])


def update_user_profile(user_id: str, req: ProfileUpdateRequest) -> UserProfileOut:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if not row:
            raise KeyError("User not found")

        full_name = req.full_name.strip() if req.full_name is not None else row["full_name"]
        dietary = (
            req.dietary_preference.value
            if req.dietary_preference is not None
            else row["dietary_preference"]
        )
        allergens = (
            normalize_allergen_list(req.allergens)
            if req.allergens is not None
            else json.loads(row["allergens_json"] or "[]")
        )
        default_budget = (
            float(req.default_budget)
            if req.default_budget is not None
            else float(row["default_budget"])
        )
        phone = req.phone.strip() if req.phone is not None else row["phone"]
        voice_language = (
            req.voice_language if req.voice_language is not None else row["voice_language"]
        )
        fav_cuisines = (
            _normalize_string_list(req.favorite_cuisines)
            if req.favorite_cuisines is not None
            else json.loads(row["favorite_cuisines_json"] or "[]")
        )
        fav_restaurants = (
            _normalize_string_list(req.favorite_restaurants)
            if req.favorite_restaurants is not None
            else json.loads(row["favorite_restaurants_json"] or "[]")
        )
        pref_items = (
            _normalize_string_list(req.preferred_items)
            if req.preferred_items is not None
            else json.loads(row["preferred_items_json"] or "[]")
        )
        now = utc_now_iso()

        conn.execute(
            """
            UPDATE users
            SET full_name = ?, phone = ?, dietary_preference = ?,
                allergens_json = ?, default_budget = ?, voice_language = ?,
                favorite_cuisines_json = ?, favorite_restaurants_json = ?,
                preferred_items_json = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                full_name,
                phone,
                dietary,
                json.dumps(allergens),
                default_budget,
                voice_language,
                json.dumps(fav_cuisines),
                json.dumps(fav_restaurants),
                json.dumps(pref_items),
                now,
                user_id,
            ),
        )

    profile = get_user_profile(user_id)
    assert profile is not None
    return profile


def add_user_address(user_id: str, req: AddressCreate) -> AddressOut:
    addr_id = f"addr_{uuid.uuid4().hex[:10]}"
    now = utc_now_iso()
    with get_conn() as conn:
        existing_count = conn.execute(
            "SELECT COUNT(*) AS cnt FROM addresses WHERE user_id = ?", (user_id,)
        ).fetchone()["cnt"]
        make_default = 1 if (req.is_default or existing_count == 0) else 0
        if make_default:
            conn.execute(
                "UPDATE addresses SET is_default = 0 WHERE user_id = ?", (user_id,)
            )
        conn.execute(
            """
            INSERT INTO addresses (
                id, user_id, label, line1, area, city, pincode, lat, lng, is_default, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                addr_id,
                user_id,
                req.label.strip(),
                req.line1.strip(),
                req.area.strip(),
                req.city.strip(),
                req.pincode.strip(),
                float(req.lat),
                float(req.lng),
                make_default,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM addresses WHERE id = ?", (addr_id,)).fetchone()
    return _row_to_address(row)


def set_default_user_address(user_id: str, address_id: str) -> AddressOut:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM addresses WHERE id = ? AND user_id = ?",
            (address_id, user_id),
        ).fetchone()
        if not row:
            raise KeyError("Address not found")
        conn.execute("UPDATE addresses SET is_default = 0 WHERE user_id = ?", (user_id,))
        conn.execute(
            "UPDATE addresses SET is_default = 1 WHERE id = ? AND user_id = ?",
            (address_id, user_id),
        )
        updated = conn.execute(
            "SELECT * FROM addresses WHERE id = ?", (address_id,)
        ).fetchone()
    return _row_to_address(updated)


def delete_user_address(user_id: str, address_id: str) -> bool:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM addresses WHERE id = ? AND user_id = ?",
            (address_id, user_id),
        ).fetchone()
        if not row:
            return False
        was_default = bool(row["is_default"])
        conn.execute(
            "DELETE FROM addresses WHERE id = ? AND user_id = ?", (address_id, user_id)
        )
        if was_default:
            nxt = conn.execute(
                "SELECT id FROM addresses WHERE user_id = ? ORDER BY created_at ASC LIMIT 1",
                (user_id,),
            ).fetchone()
            if nxt:
                conn.execute(
                    "UPDATE addresses SET is_default = 1 WHERE id = ?", (nxt["id"],)
                )
    return True


def verify_mcp_user_token(token: str) -> UserProfileOut:
    """Resolve and verify a JWT token for MCP tool calls."""
    payload = decode_access_token(token)
    user_id = str(payload["sub"])
    user = get_user_profile(user_id)
    if not user:
        raise ValueError("User account referenced by token no longer exists.")
    return user


# ---------------------------------------------------------------------------
# FastAPI dependencies
# ---------------------------------------------------------------------------


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> UserProfileOut:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Provide a Bearer token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        return verify_mcp_user_token(credentials.credentials)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
