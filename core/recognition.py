from itertools import combinations_with_replacement

PRODUCTS = [
    {"id": 1, "name": "測試物品", "weight": 18.16, "price": 10},
    {"id": 2, "name": "乖乖", "weight": 50, "price": 20},
    {"id": 3, "name": "洋芋片", "weight": 70, "price": 30},
    {"id": 4, "name": "巧克力", "weight": 30, "price": 15},
]

TOLERANCE = 0.10
MAX_ITEMS = 3


# 保留原本的單一商品辨識功能
def identify_product(weight_diff):
    weight_diff = abs(weight_diff)

    candidates = [
        product for product in PRODUCTS
        if abs(weight_diff - product["weight"])
        / product["weight"] <= TOLERANCE
    ]

    if len(candidates) == 1:
        return candidates[0]

    return None


# 多包商品組合辨識
def identify_products(weight_diff):
    weight_diff = abs(weight_diff)
    candidates = []

    for quantity in range(1, MAX_ITEMS + 1):

        for combo in combinations_with_replacement(
            PRODUCTS, quantity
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
