import sqlite3
from collections import Counter
from collections.abc import Mapping
from contextlib import closing
from math import isfinite
from pathlib import Path

from .database import DEFAULT_DATABASE_PATH, connect_database
from .recognition import identify_products


def find_available_candidates(
    connection: sqlite3.Connection, weight_diff_g: float
) -> list[dict]:
    """Filter recognition candidates by stock using before minus after."""
    if not isfinite(weight_diff_g):
        raise ValueError("Weight difference must be finite")
    if weight_diff_g <= 0:
        return []

    candidates = identify_products(weight_diff_g, connection=connection)
    if not candidates:
        return []

    stock_by_product_id = {
        product_id: quantity
        for product_id, quantity in connection.execute(
            "SELECT id, stock_quantity FROM products"
        )
    }

    available_candidates = []
    for candidate in candidates:
        required_quantities = Counter(
            product["id"] for product in candidate["products"]
        )
        if all(
            stock_by_product_id.get(product_id, 0) >= quantity
            for product_id, quantity in required_quantities.items()
        ):
            available_candidates.append(candidate)
    return available_candidates


def create_restock_event(
    database_path: str | Path = DEFAULT_DATABASE_PATH,
) -> int:
    """Open a pending restock and return the event ID used for confirmation."""
    with closing(connect_database(database_path)) as connection, connection:
        event_id = connection.execute(
            "INSERT INTO events (event_type, status) "
            "VALUES ('restock', 'pending')"
        ).lastrowid
        assert event_id is not None
        return event_id


def confirm_restock(
    event_id: int,
    quantities_by_product: Mapping[int, int],
    *,
    database_path: str | Path = DEFAULT_DATABASE_PATH,
) -> None:
    """Apply a restock once and record its quantities in the transaction."""
    items = dict(quantities_by_product)
    if not items or any(
        type(product_id) is not int
        or type(quantity) is not int
        or quantity <= 0
        for product_id, quantity in items.items()
    ):
        raise ValueError(
            "Restock requires integer product IDs "
            "and positive whole quantities"
        )

    with closing(connect_database(database_path)) as connection, connection:
        event = connection.execute(
            """
            UPDATE events SET status = 'resolved'
            WHERE id = ? AND event_type = 'restock' AND status = 'pending'
            """,
            (event_id,),
        )
        if event.rowcount == 0:
            recorded_items = dict(
                connection.execute(
                    """
                    SELECT restock_items.product_id, restock_items.quantity
                    FROM restock_items
                    JOIN events ON events.id = restock_items.event_id
                    WHERE events.id = ?
                        AND events.event_type = 'restock'
                        AND events.status = 'resolved'
                    """,
                    (event_id,),
                )
            )
            if recorded_items == items:
                return
            raise ValueError(
                "Restock event is unavailable or was confirmed "
                "with different quantities"
            )

        connection.executemany(
            "INSERT INTO restock_items (event_id, product_id, quantity) "
            "VALUES (?, ?, ?)",
            (
                (event_id, product_id, quantity)
                for product_id, quantity in items.items()
            ),
        )
        connection.executemany(
            "UPDATE products SET stock_quantity = stock_quantity + ? "
            "WHERE id = ?",
            ((quantity, product_id) for product_id, quantity in items.items()),
        )
