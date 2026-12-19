"""Smart snack cabinet: weight-based product recognition (SCALE = 200.0)."""
from itertools import product
from math import isfinite

# weight: measured gross weight (g); price: replace 0 with actual selling price.
PRODUCTS = [
    {"id": 1, "name": "科學麵", "weight": 42.83, "price": 0, "max_quantity": 2},
    {"id": 2, "name": "Hi-Chew", "weight": 38.29, "price": 0, "max_quantity": 3},
    {"id": 3, "name": "品客", "weight": 152.48, "price": 0, "max_quantity": 1},
]
MAX_ITEMS = 3
WEIGHT_TOLERANCE = 2.0  # grams, total weight difference


def identify_products(weight):
    """Return all matching product combinations, sorted by weight error.

    Empty list = unknown, one candidate = confirmed, multiple = ambiguous.
    Each products list contains one product record per physical item.
    """
    measured = abs(float(weight))
    if not isfinite(measured) or measured == 0:
        return []

    candidates = []
    ranges = [range(p["max_quantity"] + 1) for p in PRODUCTS]
    for quantities in product(*ranges):
        if not 1 <= sum(quantities) <= MAX_ITEMS:
            continue
        expected = round(
            sum(p["weight"] * q for p, q in zip(PRODUCTS, quantities)), 2)
        difference = abs(measured - expected)
        if difference > WEIGHT_TOLERANCE + 1e-9:
            continue
        combo = [p.copy() for p, q in zip(PRODUCTS, quantities)
                 for _ in range(q)]
        items = [
            {"product_id": p["id"], "name": p["name"],
                "quantity": q, "unit_price": p["price"]}
            for p, q in zip(PRODUCTS, quantities) if q
        ]
        error_percent = difference / expected * 100
        candidates.append({
            "products": combo,
            "weight": expected,
            "price": sum(p["price"] for p in combo),
            "error": error_percent / 100,
            "error_percent": round(error_percent, 2),
            "expected_weight": expected,
            "items": items,
        })
    candidates.sort(key=lambda c: abs(c["weight"] - measured))
    return candidates


if __name__ == "__main__":
    for weight in (42.83, 38.29, 152.48, 85.66, 76.58, 114.87, 81.12, 195.31, 20.0):
        matches = identify_products(weight)
        status = "unknown" if not matches else "confirmed" if len(
            matches) == 1 else "ambiguous"
        print(f"{weight:7.2f} g | {status} | {[c['items'] for c in matches]}")
