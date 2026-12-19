from collections.abc import Mapping
from contextlib import closing
from pathlib import Path

from .database import DEFAULT_DATABASE_PATH, connect_database


def record_purchase(
    request_id: str,
    user_id: int,
    quantities_by_product: Mapping[int, int],
    *,
    event_id: int | None = None,
    database_path: str | Path = DEFAULT_DATABASE_PATH,
) -> tuple[int, int]:
    """Record a purchase and return its transaction ID and total."""
    items = dict(quantities_by_product)
    if not request_id.strip():
        raise ValueError("Purchase request ID is required")
    if not items or any(
        type(product_id) is not int
        or type(quantity) is not int
        or quantity <= 0
        for product_id, quantity in items.items()
    ):
        raise ValueError(
            "Purchase requires integer product IDs "
            "and positive whole quantities"
        )

    with closing(connect_database(database_path)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        existing = connection.execute(
            "SELECT id, user_id, event_id, total_amount "
            "FROM transactions WHERE request_id = ?",
            (request_id,),
        ).fetchone()
        if existing is not None:
            recorded_items = dict(
                connection.execute(
                    "SELECT product_id, quantity FROM transaction_items "
                    "WHERE transaction_id = ?",
                    (existing["id"],),
                )
            )
            if (
                existing["user_id"] == user_id
                and existing["event_id"] == event_id
                and recorded_items == items
            ):
                return existing["id"], existing["total_amount"]
            raise ValueError(
                "Purchase request ID was already used for a different purchase"
            )

        if event_id is not None:
            event = connection.execute(
                """
                SELECT id FROM events
                WHERE id = ?
                    AND event_type IN (
                        'unauthorized_removal', 'pending_review'
                    )
                    AND status = 'pending'
                    AND COALESCE(reason, '') NOT LIKE 'return_%'
                    AND (user_id IS NULL OR user_id = ?)
                """,
                (event_id, user_id),
            ).fetchone()
            if event is None:
                raise ValueError("Event cannot be linked to this purchase")

        purchase_items = []
        for product_id, quantity in items.items():
            product = connection.execute(
                "SELECT unit_price, stock_quantity FROM products WHERE id = ?",
                (product_id,),
            ).fetchone()
            if product is None:
                raise ValueError(f"Unknown product ID: {product_id}")
            if product["stock_quantity"] < quantity:
                raise ValueError(
                    f"Insufficient stock for product ID: {product_id}"
                )
            purchase_items.append(
                (product_id, quantity, product["unit_price"])
            )

        total_amount = sum(
            quantity * price for _, quantity, price in purchase_items
        )
        transaction_id = connection.execute(
            """
            INSERT INTO transactions
                (request_id, user_id, event_id, total_amount)
            VALUES (?, ?, ?, ?)
            """,
            (request_id, user_id, event_id, total_amount),
        ).lastrowid
        assert transaction_id is not None

        connection.executemany(
            """
            INSERT INTO transaction_items
                (transaction_id, product_id, quantity, unit_price)
            VALUES (?, ?, ?, ?)
            """,
            (
                (transaction_id, product_id, quantity, price)
                for product_id, quantity, price in purchase_items
            ),
        )
        connection.executemany(
            "UPDATE products SET stock_quantity = stock_quantity - ? "
            "WHERE id = ?",
            ((quantity, product_id) for product_id, quantity in items.items()),
        )
        if event_id is not None:
            connection.execute(
                "UPDATE events SET user_id = ?, status = 'resolved', "
                "reason = NULL WHERE id = ?",
                (user_id, event_id),
            )
        return transaction_id, total_amount


def get_total_spent(
    user_id: int, *, database_path: str | Path = DEFAULT_DATABASE_PATH
) -> int:
    """Return the sum of registered purchases for a user."""
    with closing(connect_database(database_path)) as connection:
        return connection.execute(
            "SELECT (SELECT COALESCE(SUM(total_amount),0) FROM transactions WHERE user_id=?) "
            "- (SELECT COALESCE(SUM(total_refund),0) FROM returns WHERE user_id=?)",
            (user_id,user_id),
        ).fetchone()[0]
