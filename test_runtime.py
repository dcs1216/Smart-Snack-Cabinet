from pathlib import Path
from tempfile import mkdtemp
from contextlib import closing

from core.database import (
    initialize_database,
    connect_database
)

from hardware.pi_runtime import run

Path("simulation").mkdir(exist_ok=True)

folder = Path(mkdtemp(
    prefix="hardware-test-",
    dir="simulation"
))

db = folder / "snack.db"

initialize_database(db)

with closing(connect_database(db)) as conn:
    with conn:
        conn.execute(
            """
            INSERT INTO users
                (id, name, rfid_uid)
            VALUES (?, ?, ?)
            """,
            (1, "User 1", "935431702273")
        )

        conn.execute(
            """
            INSERT INTO products
                (id, name, unit_weight_g,
                 unit_price, stock_quantity)
            VALUES (?, ?, ?, ?, ?)
            """,
            (3, "品客", 152.48, 50, 1)
        )

print("測試資料庫：", db)

try:
    run(database_path=db, photo_dir=db.parent / "photos")

finally:
    with closing(connect_database(db)) as conn:

        print("\n===== 消費紀錄 =====")

        for row in conn.execute(
            "SELECT * FROM transactions"
        ):
            print(dict(row))

        print("\n===== 剩餘庫存 =====")

        for row in conn.execute(
            "SELECT * FROM products"
        ):
            print(dict(row))

        print("\n===== 異常事件 =====")

        for row in conn.execute(
            "SELECT * FROM events"
        ):
            print(dict(row))
