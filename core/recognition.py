import sqlite3
from contextlib import closing
from itertools import combinations_with_replacement

if __package__:
    from .database import connect_database, initialize_database
else:
    from database import connect_database, initialize_database

TOLERANCE = 0.10
MAX_ITEMS = 3


def _load_products(connection: sqlite3.Connection | None) -> list[dict]:
    if connection is None:
        with closing(connect_database()) as default_connection:
            return _load_products(default_connection)

    return [
        {"id": product_id, "name": name, "weight": weight, "price": price}
        for product_id, name, weight, price in connection.execute(
            "SELECT id, name, unit_weight_g, unit_price FROM products ORDER BY id"
        )
    ]


# 保留原本的單一商品辨識功能
def identify_product(weight_diff, *, connection: sqlite3.Connection | None = None):
    weight_diff = abs(weight_diff)

    candidates = [
        product for product in _load_products(connection)
        if abs(weight_diff - product["weight"])
        / product["weight"] <= TOLERANCE
    ]

    if len(candidates) == 1:
        return candidates[0]

    return None


# 多包商品組合辨識
def identify_products(weight_diff, *, connection: sqlite3.Connection | None = None):
    weight_diff = abs(weight_diff)
    products = _load_products(connection)
    candidates = []

    for quantity in range(1, MAX_ITEMS + 1):

        for combo in combinations_with_replacement(
            products, quantity
        ):

            total_weight = sum(
                p["weight"] for p in combo
            )

            total_price = sum(
                p["price"] for p in combo
            )

            error = (
                abs(weight_diff - total_weight)
                / total_weight
            )

            if error <= TOLERANCE:
                candidates.append({
                    "products": combo,
                    "weight": total_weight,
                    "price": total_price,
                    "error": error
                })

    candidates.sort(key=lambda x: x["error"])

    return candidates


if __name__ == "__main__":
    initialize_database()
    while True:
        weight = float(input("請輸入重量差(g)："))

        candidates = identify_products(weight)

        if not candidates:
            print("無法確認商品")

        elif len(candidates) > 1:
            print("存在多種可能組合")

        for result in candidates:

            print("----------------")

            for product in result["products"]:
                print("商品：", product["name"])

            print("總重量：", result["weight"], "g")
            print("總金額：", result["price"], "元")
            print(f"誤差：{result['error'] * 100:.2f}%")
