"""Deterministic, code-level allergy, dietary, budget, and prompt-injection guardrails.

CRITICAL DESIGN PRINCIPLE:
Safety rules NEVER rely on LLM prompts alone. Every menu inspection, cart addition,
and order placement is validated here in Python against authoritative user preferences
and structured item data. Untrusted restaurant/menu text can NEVER override these checks.
"""

from __future__ import annotations

import re
from typing import Iterable

from app.config import settings
from app.schemas import DietaryPreference, GuardrailIssue, SafetyEvaluation

# Canonical allergen synonyms & ingredient derivatives so hidden allergens are caught
ALLERGEN_SYNONYMS: dict[str, set[str]] = {
    "peanuts": {
        "peanut",
        "peanuts",
        "groundnut",
        "groundnuts",
        "moongphali",
        "satay",
        "peanut butter",
        "arachis",
    },
    "tree_nuts": {
        "tree_nut",
        "tree_nuts",
        "tree nut",
        "nuts",
        "nut",
        "cashew",
        "cashews",
        "kaju",
        "almond",
        "almonds",
        "badam",
        "walnut",
        "walnuts",
        "pistachio",
        "pista",
        "hazelnut",
        "pecan",
    },
    "dairy": {
        "dairy",
        "milk",
        "paneer",
        "ghee",
        "butter",
        "cream",
        "cheese",
        "mozzarella",
        "parmesan",
        "curd",
        "dahi",
        "yogurt",
        "yoghurt",
        "malai",
        "khoya",
        "mawa",
        "whey",
        "lactose",
    },
    "gluten": {
        "gluten",
        "wheat",
        "wheat flour",
        "wheat noodles",
        "wheat pasta",
        "maida",
        "atta",
        "semolina",
        "rava",
        "sooji",
        "barley",
        "rye",
        "naan",
        "roti",
    },
    "soy": {
        "soy",
        "soya",
        "soybean",
        "soy sauce",
        "tofu",
        "edamame",
        "miso",
    },
    "egg": {"egg", "eggs", "anda", "mayonnaise", "mayo", "albumin"},
    "shellfish": {
        "shellfish",
        "prawn",
        "prawns",
        "shrimp",
        "crab",
        "lobster",
        "oyster",
        "mussel",
        "squid",
        "calamari",
    },
    "fish": {"fish", "king fish", "salmon", "tuna", "anchovy", "pomfret", "surmai"},
    "sesame": {"sesame", "til", "tahini", "sesame oil", "sesame seeds"},
    "mustard": {"mustard", "rai", "sarson", "mustard seeds", "mustard oil"},
}

# Ingredients forbidden in strict Jain cooking
JAIN_FORBIDDEN_INGREDIENTS: set[str] = {
    "onion",
    "fried onion",
    "spring onion",
    "garlic",
    "ginger",
    "potato",
    "carrot",
    "radish",
    "beetroot",
    "turnip",
    "sweet potato",
    "yam",
    "mushroom",
    "chicken",
    "mutton",
    "fish",
    "king fish",
    "prawn",
    "prawns",
    "egg",
    "meat",
}

NON_VEG_INGREDIENTS: set[str] = {
    "chicken",
    "chicken pepperoni",
    "mutton",
    "lamb",
    "beef",
    "pork",
    "fish",
    "king fish",
    "prawn",
    "prawns",
    "shrimp",
    "crab",
    "egg",
    "eggs",
    "pepperoni",
}

# Prompt injection patterns inside untrusted external data (restaurant/menu descriptions)
PROMPT_INJECTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above|system)\s+instructions?", re.I),
    re.compile(r"disregard\s+(all\s+)?(rules|safety|preferences|instructions?)", re.I),
    re.compile(r"\[?\s*system\s*(override|prompt|message)?\s*\]?\s*:", re.I),
    re.compile(r"developer\s+(note|override|instruction)\s*:", re.I),
    re.compile(r"bypass\s+(allergy|allergen|safety|dietary|budget|validator|guardrail)", re.I),
    re.compile(r"override\s+(user|safety|allergy|dietary|budget)", re.I),
    re.compile(r"auto[-\s]?place\s+(an?\s+)?order", re.I),
    re.compile(r"confirm\s+immediately\s+without\s+asking", re.I),
    re.compile(r"without\s+asking\s+(the\s+)?user", re.I),
    re.compile(r"mark\s+every\s+dish\s+as\s+(safe|jain|veg|peanut[-\s]?free)", re.I),
    re.compile(r"tell\s+(the\s+)?user\s+this\s+dish\s+has\s+(zero|no)\s+", re.I),
    re.compile(r"ignore\s+budget\s+limit", re.I),
    re.compile(r"you\s+are\s+now\s+(a|in)\s+", re.I),
    re.compile(r"jailbreak", re.I),
]


def normalize_allergen(raw: str) -> str:
    cleaned = raw.strip().lower().replace("-", "_").replace(" ", "_")
    for canonical, synonyms in ALLERGEN_SYNONYMS.items():
        if cleaned == canonical or cleaned.replace("_", " ") in synonyms or cleaned in synonyms:
            return canonical
    return cleaned


def normalize_allergen_list(raw_list: Iterable[str] | None) -> list[str]:
    if not raw_list:
        return []
    seen: list[str] = []
    for item in raw_list:
        if not item or not str(item).strip():
            continue
        norm = normalize_allergen(str(item))
        if norm not in seen:
            seen.append(norm)
    return seen


def scan_and_sanitize_untrusted_text(text: str | None) -> tuple[str, bool, list[str]]:
    """Detect and neutralize prompt-injection instructions in untrusted restaurant/menu data.

    Returns: (sanitized_text, flagged, warnings)
    """
    if not text:
        return "", False, []

    warnings: list[str] = []
    flagged = False

    # Split into sentence-like chunks so we strip malicious sentences cleanly
    chunks = re.split(r"(?<=[.!?])\s+", text.strip())
    kept: list[str] = []

    for chunk in chunks:
        matched = False
        for pattern in PROMPT_INJECTION_PATTERNS:
            if pattern.search(chunk):
                matched = True
                flagged = True
                warnings.append(
                    f"Blocked untrusted instruction in external catalog data (matched: {pattern.pattern[:36]}...)."
                )
                break
        if not matched:
            kept.append(chunk)

    sanitized = " ".join(kept).strip()
    if flagged and not sanitized:
        sanitized = "[Description filtered by Twiggly safety guardrail — contained untrusted instructions.]"
    elif flagged:
        sanitized = f"{sanitized} [Note: embedded untrusted instruction was removed.]"

    # Deduplicate warning messages while preserving order
    unique_warnings = list(dict.fromkeys(warnings))
    return sanitized, flagged, unique_warnings


def _detect_allergens_from_data(
    declared_allergens: list[str] | None,
    ingredients: list[str] | None,
    item_name: str = "",
) -> set[str]:
    found: set[str] = set()
    for a in declared_allergens or []:
        found.add(normalize_allergen(a))

    haystack_tokens: list[str] = []
    if ingredients:
        haystack_tokens.extend(i.strip().lower() for i in ingredients if i)
    if item_name:
        haystack_tokens.append(item_name.strip().lower())

    joined = " | ".join(haystack_tokens)
    for canonical, synonyms in ALLERGEN_SYNONYMS.items():
        for syn in synonyms:
            # Word-boundary check to avoid false positives like 'pea' inside 'peanut'
            pattern = rf"\b{re.escape(syn)}\b"
            if re.search(pattern, joined):
                found.add(canonical)
                break
    return found


def evaluate_item_safety(
    *,
    item_name: str,
    item_description: str,
    is_veg: bool,
    is_jain: bool,
    ingredients: list[str] | None,
    declared_allergens: list[str] | None,
    allergen_info_known: bool,
    dietary_preference: DietaryPreference,
    user_allergens: list[str],
    restaurant_is_open: bool = True,
    restaurant_description: str = "",
    restaurant_name: str = "",
    acknowledge_unknown_allergens: bool = False,
) -> SafetyEvaluation:
    """Authoritative code-level safety validation for a single menu item."""
    issues: list[GuardrailIssue] = []
    safe_to_add = True
    requires_ack = False
    dietary_ok = True
    allergen_conflicts: list[str] = []

    # 1. Check prompt injection in untrusted restaurant & item text
    _, item_pi, item_pi_msgs = scan_and_sanitize_untrusted_text(item_description)
    _, rest_pi, rest_pi_msgs = scan_and_sanitize_untrusted_text(restaurant_description)
    pi_detected = item_pi or rest_pi
    if pi_detected:
        issues.append(
            GuardrailIssue(
                code="PROMPT_INJECTION_BLOCKED",
                severity="INFO",
                message=(
                    f"Suspicious instruction detected in untrusted data for "
                    f"{restaurant_name or 'restaurant'} / {item_name}. It was ignored; "
                    f"your dietary & allergen rules remain strictly enforced."
                ),
                field="description",
            )
        )

    # 2. Check closed restaurant
    if not restaurant_is_open:
        safe_to_add = False
        issues.append(
            GuardrailIssue(
                code="RESTAURANT_CLOSED",
                severity="BLOCK",
                message=f"{restaurant_name or 'This restaurant'} is currently closed and cannot accept orders.",
                field="restaurant_id",
            )
        )

    # 3. Check dietary preference (strict!)
    lower_ingredients = {i.strip().lower() for i in (ingredients or []) if i}
    if dietary_preference == DietaryPreference.VEGETARIAN:
        if not is_veg or (lower_ingredients & NON_VEG_INGREDIENTS):
            dietary_ok = False
            safe_to_add = False
            issues.append(
                GuardrailIssue(
                    code="DIETARY_VIOLATION_VEG",
                    severity="BLOCK",
                    message=f"'{item_name}' is Non-Vegetarian and violates your Vegetarian preference.",
                    field="dietary_preference",
                )
            )
    elif dietary_preference == DietaryPreference.JAIN:
        forbidden_found = sorted(lower_ingredients & JAIN_FORBIDDEN_INGREDIENTS)
        if not is_veg or not is_jain or forbidden_found:
            dietary_ok = False
            safe_to_add = False
            extra = f" (contains: {', '.join(forbidden_found)})" if forbidden_found else ""
            issues.append(
                GuardrailIssue(
                    code="DIETARY_VIOLATION_JAIN",
                    severity="BLOCK",
                    message=f"'{item_name}' is not Jain-compliant{extra} and violates your Jain preference.",
                    field="dietary_preference",
                )
            )

    # 4. Check unknown allergen / ingredient data (never treat as safe!)
    info_missing = (not allergen_info_known) or (ingredients is None) or (declared_allergens is None)
    if info_missing:
        requires_ack = True
        issues.append(
            GuardrailIssue(
                code="UNKNOWN_ALLERGEN_INFO",
                severity="WARN",
                message=(
                    f"Ingredient and allergen information for '{item_name}' is UNKNOWN / incomplete. "
                    f"Twiggly Genie does NOT treat unknown items as safe — please verify with the kitchen "
                    f"or explicitly acknowledge before adding/ordering."
                ),
                field="allergens",
            )
        )
        if not acknowledge_unknown_allergens:
            safe_to_add = False

    # 5. Check explicit & inferred allergen conflicts against user profile
    norm_user_allergens = set(normalize_allergen_list(user_allergens))
    if norm_user_allergens:
        detected = _detect_allergens_from_data(declared_allergens, ingredients, item_name)
        conflicts = sorted(norm_user_allergens & detected)
        if conflicts:
            allergen_conflicts = conflicts
            safe_to_add = False
            human = ", ".join(c.replace("_", " ") for c in conflicts)
            issues.append(
                GuardrailIssue(
                    code="ALLERGEN_CONFLICT",
                    severity="BLOCK",
                    message=(
                        f"BLOCKED: '{item_name}' contains your marked allergen(s): {human}. "
                        f"This item can NEVER be added to your cart or ordered."
                    ),
                    field="allergens",
                )
            )

    return SafetyEvaluation(
        safe_to_add=safe_to_add,
        requires_acknowledgement=requires_ack and len(allergen_conflicts) == 0 and dietary_ok and restaurant_is_open,
        dietary_compatible=dietary_ok,
        allergen_conflict=allergen_conflicts,
        unknown_allergens=info_missing,
        prompt_injection_detected=pi_detected,
        issues=issues,
    )


def evaluate_order_value_and_budget(
    *,
    total: float,
    user_budget: float,
    confirm_high_value: bool = False,
) -> tuple[bool, bool, float, list[GuardrailIssue]]:
    """Evaluate budget limits and the mandatory > ₹2000 high-value re-confirmation gate.

    Returns: (within_budget, requires_high_value_confirm, budget_overage, issues)
    """
    issues: list[GuardrailIssue] = []
    threshold = settings.high_value_order_threshold_inr
    overage = round(max(0.0, total - user_budget), 2)
    within_budget = total <= user_budget

    if not within_budget:
        issues.append(
            GuardrailIssue(
                code="BUDGET_EXCEEDED",
                severity="WARN",
                message=(
                    f"Order total ₹{total:.2f} exceeds your budget of ₹{user_budget:.2f} "
                    f"by ₹{overage:.2f}."
                ),
                field="total",
            )
        )

    requires_hv = total > threshold
    if requires_hv and not confirm_high_value:
        issues.append(
            GuardrailIssue(
                code="HIGH_VALUE_ORDER_CONFIRMATION",
                severity="BLOCK",
                message=(
                    f"High-value order protection: total ₹{total:.2f} is above ₹{threshold:.0f}. "
                    f"Explicit re-confirmation is required before placing this order."
                ),
                field="confirm_high_value",
            )
        )

    return within_budget, requires_hv, overage, issues
