"""Customer facts that stay true on a later call."""

DURABLE_PROFILE_KEYS = (
    "room_area_m2",
    "has_children",
    "size",
    "color",
    "address",
    "blocker",
    "budget_vnd",
    "competitor_price_vnd",
    "objection",
    "variant_sku",
)

NUMERIC_PROFILE_KEYS = frozenset({
    "room_area_m2",
    "budget_vnd",
    "competitor_price_vnd",
    "price_quoted_vnd",
})
TEXT_PROFILE_KEYS = frozenset({
    "size",
    "color",
    "address",
    "blocker",
    "objection",
    "variant_sku",
})


def profile_value_type_ok(key: str, value: object) -> bool:
    """True when a stored value matches the key the brief knows how to carry."""
    if key in NUMERIC_PROFILE_KEYS:
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if key == "has_children":
        return isinstance(value, bool)
    if key in TEXT_PROFILE_KEYS:
        return isinstance(value, str) and bool(value.strip())
    return False
