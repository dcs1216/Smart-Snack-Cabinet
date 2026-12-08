import sqlite3
from contextlib import closing
from pathlib import Path

from .recognition import PRODUCTS


DATABASE_DIR = Path(__file__).resolve().parents[1] / "database"
DEFAULT_DATABASE_PATH = DATABASE_DIR / "snack.db"
SCHEMA_PATH = DATABASE_DIR / "schema.sql"


def connect_database(
    database_path: str | Path = DEFAULT_DATABASE_PATH,
) -> sqlite3.Connection:
    """Open a connection with named columns and foreign-key enforcement."""
    connection = sqlite3.connect(database_path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def _allow_users_without_credentials(connection: sqlite3.Connection) -> None:
    definition = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'users'"
    ).fetchone()[0]
    old_constraint = "rfid_uid is not null or button_id is not null"
    normalized_definition = " ".join(definition.lower().split())
    if old_constraint not in normalized_definition:
        return

    objects = connection.execute(
        "SELECT sql FROM sqlite_master WHERE tbl_name = 'users' "
        "AND type IN ('index', 'trigger') AND sql IS NOT NULL"
    ).fetchall()
    connection.execute(
        """
        CREATE TABLE users_new (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL CHECK (length(trim(name)) > 0),
            rfid_uid TEXT UNIQUE CHECK (length(trim(rfid_uid)) > 0),
            button_id TEXT UNIQUE CHECK (length(trim(button_id)) > 0)
        )
        """
    )
    connection.execute(
        "INSERT INTO users_new (id, name, rfid_uid, button_id) "
        "SELECT id, name, rfid_uid, button_id FROM users"
    )
    connection.execute("DROP TABLE users")
    connection.execute("ALTER TABLE users_new RENAME TO users")
    for row in objects:
        connection.execute(row["sql"])


def initialize_database(
    database_path: str | Path = DEFAULT_DATABASE_PATH,
) -> None:
    """Create tables and seed products from the recognition catalog."""
    schema = SCHEMA_PATH.read_text(encoding="utf-8")
    product_rows = [
        (product["id"], product["name"], product["weight"], product["price"])
        for product in PRODUCTS
    ]

    with closing(connect_database(database_path)) as connection, connection:
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.executescript(f"BEGIN IMMEDIATE;\n{schema}")
        _allow_users_without_credentials(connection)
        connection.executemany(
            """
            INSERT INTO products (id, name, unit_weight_g, unit_price)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(id) DO NOTHING
            """,
            product_rows,
        )
        if connection.execute("PRAGMA foreign_key_check").fetchone():
            raise sqlite3.IntegrityError("Database foreign key check failed")


if __name__ == "__main__":
    initialize_database()
    print(f"SQLite 資料庫已初始化：{DEFAULT_DATABASE_PATH}")
