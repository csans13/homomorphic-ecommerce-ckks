from __future__ import annotations

import sqlite3
import sys
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.db import DB_PATH, get_connection, init_db  # noqa: E402

PRODUCTS_SEED: list[dict[str, Any]] = [
    {
        "product_id": "PRD-001",
        "numeric_id": 1,
        "name": "USB-C Hub Adapter (Acuan Spek)",
        "unit_price": 12500,
        "active": 1,
    },
    {
        "product_id": "PRD-002",
        "numeric_id": 2,
        "name": "Wireless Optical Mouse",
        "unit_price": 85000,
        "active": 1,
    },
    {
        "product_id": "PRD-003",
        "numeric_id": 3,
        "name": "Mechanical Keyboard Switch Pack",
        "unit_price": 45000,
        "active": 1,
    },
    {
        "product_id": "PRD-004",
        "numeric_id": 4,
        "name": "Braided NVMe Enclosure Cable",
        "unit_price": 25000,
        "active": 1,
    },
    {
        "product_id": "PRD-005",
        "numeric_id": 5,
        "name": "Desk Mat XL Waterproof",
        "unit_price": 120000,
        "active": 1,
    },
]

DISCOUNTS_SEED: list[dict[str, Any]] = [
    {
        "code": "ACUAN10K500",
        "numeric_id": 1,
        "percent": 0.10,
        "amount": 500,
        "active": 1,
    },
    {
        "code": "HEMAT10",
        "numeric_id": 2,
        "percent": 0.10,
        "amount": 0,
        "active": 1,
    },
    {
        "code": "POTONG500",
        "numeric_id": 3,
        "percent": 0.0,
        "amount": 500,
        "active": 1,
    },
    {
        "code": "HEMAT20",
        "numeric_id": 4,
        "percent": 0.20,
        "amount": 0,
        "active": 1,
    },
    {
        "code": "POTONG2000",
        "numeric_id": 5,
        "percent": 0.0,
        "amount": 2000,
        "active": 1,
    },
    {
        "code": "KOMBO15K1000",
        "numeric_id": 6,
        "percent": 0.15,
        "amount": 1000,
        "active": 1,
    },
]


def seed_catalog(conn: sqlite3.Connection | None = None) -> tuple[int, int]:
    """Upsert products and discounts atomically. Returns `(num_products, num_discounts)`."""
    owns_conn = conn is None
    if owns_conn:
        init_db()
        conn = get_connection()
        conn.isolation_level = None

    assert conn is not None
    try:
        if owns_conn:
            conn.execute("BEGIN IMMEDIATE;")

        conn.executemany(
            """
            INSERT INTO products (product_id, numeric_id, name, unit_price, active)
            VALUES (:product_id, :numeric_id, :name, :unit_price, :active)
            ON CONFLICT(product_id) DO UPDATE SET
                numeric_id = excluded.numeric_id,
                name = excluded.name,
                unit_price = excluded.unit_price,
                active = excluded.active
            """,
            PRODUCTS_SEED,
        )

        conn.executemany(
            """
            INSERT INTO discounts (code, numeric_id, percent, amount, active)
            VALUES (:code, :numeric_id, :percent, :amount, :active)
            ON CONFLICT(code) DO UPDATE SET
                numeric_id = excluded.numeric_id,
                percent = excluded.percent,
                amount = excluded.amount,
                active = excluded.active
            """,
            DISCOUNTS_SEED,
        )

        if owns_conn:
            conn.execute("COMMIT;")
    except Exception:
        if owns_conn and conn.in_transaction:
            conn.execute("ROLLBACK;")
        raise
    finally:
        if owns_conn:
            conn.close()

    return len(PRODUCTS_SEED), len(DISCOUNTS_SEED)


if __name__ == "__main__":
    n_prod, n_disc = seed_catalog()
    print(f"Seeded {n_prod} products and {n_disc} discount codes into {DB_PATH}")
