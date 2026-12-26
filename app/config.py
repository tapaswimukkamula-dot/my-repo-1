"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _as_bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    app_name: str = "Twiggly Genie"
    app_version: str = "2.0.0"

    jwt_secret: str = os.getenv(
        "JWT_SECRET",
        "twiggly-dev-insecure-default-secret-please-override-in-env",
    )
    jwt_algorithm: str = os.getenv("JWT_ALGORITHM", "HS256")
    jwt_expire_minutes: int = int(os.getenv("JWT_EXPIRE_MINUTES", "1440"))
    mcp_token_expire_days: int = int(os.getenv("MCP_TOKEN_EXPIRE_DAYS", "30"))

    database_path: str = os.getenv(
        "DATABASE_PATH", str(BASE_DIR / "data" / "twiggly_genie.db")
    )

    host: str = os.getenv("HOST", "0.0.0.0")
    port: int = int(os.getenv("PORT", "8000"))
    cors_origins: tuple[str, ...] = tuple(
        origin.strip()
        for origin in os.getenv(
            "CORS_ORIGINS", "http://localhost:8000,http://127.0.0.1:8000"
        ).split(",")
        if origin.strip()
    )

    high_value_order_threshold_inr: float = float(
        os.getenv("HIGH_VALUE_ORDER_THRESHOLD_INR", "2000")
    )
    average_city_speed_kmh: float = float(
        os.getenv("AVERAGE_CITY_SPEED_KMH", "24.0")
    )
    order_simulator_enabled: bool = _as_bool(
        os.getenv("ORDER_SIMULATOR_ENABLED"), True
    )
    order_simulator_step_seconds: int = int(
        os.getenv("ORDER_SIMULATOR_STEP_SECONDS", "12")
    )

    delivery_base_fee_inr: float = float(os.getenv("DELIVERY_BASE_FEE_INR", "29"))
    delivery_per_km_fee_inr: float = float(os.getenv("DELIVERY_PER_KM_FEE_INR", "8"))
    free_delivery_threshold_inr: float = float(
        os.getenv("FREE_DELIVERY_THRESHOLD_INR", "499")
    )
    gst_rate: float = float(os.getenv("GST_RATE", "0.05"))

    agent_provider: str = os.getenv("AGENT_PROVIDER", "auto").strip().lower()
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "").strip()
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-2.0-flash").strip()
    openai_api_key: str = os.getenv("OPENAI_API_KEY", "").strip()
    openai_model: str = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip()

    # Default city center (Bengaluru - Indiranagar) if user has no saved address yet
    default_lat: float = 12.9716
    default_lng: float = 77.6412


settings = Settings()
