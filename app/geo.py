"""Distance and ETA estimation utilities."""

from __future__ import annotations

import math

from app.config import settings


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Return great-circle distance in kilometers between two coordinates."""
    r = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)

    a = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    # Road-distance factor ~1.25x straight-line distance for urban Indian streets
    return round(r * c * 1.25, 2)


def estimate_travel_minutes(distance_km: float, speed_kmh: float | None = None) -> int:
    """Estimate road travel time in minutes from distance and city traffic speed."""
    speed = speed_kmh or settings.average_city_speed_kmh
    if speed <= 0:
        speed = 24.0
    # 3 min pickup/handoff buffer + travel time
    travel = (distance_km / speed) * 60.0 + 3.0
    return max(5, int(math.ceil(travel)))


def estimate_delivery_eta(
    prep_time_minutes: int, distance_km: float, speed_kmh: float | None = None
) -> dict[str, int | float]:
    """Return full ETA breakdown combining prep time and distance-based travel."""
    travel_minutes = estimate_travel_minutes(distance_km, speed_kmh)
    total_eta = prep_time_minutes + travel_minutes
    return {
        "distance_km": distance_km,
        "prep_time_minutes": prep_time_minutes,
        "travel_time_minutes": travel_minutes,
        "eta_minutes": total_eta,
    }


def calculate_delivery_fee(subtotal: float, distance_km: float) -> float:
    """Compute delivery fee with free-delivery threshold."""
    if subtotal <= 0:
        return 0.0
    if subtotal >= settings.free_delivery_threshold_inr:
        return 0.0
    fee = settings.delivery_base_fee_inr + max(0.0, distance_km) * settings.delivery_per_km_fee_inr
    return round(fee, 2)
