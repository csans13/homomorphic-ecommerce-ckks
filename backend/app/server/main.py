# Store server (secret key tidak publik).
# Placeholder sementara (agar http://localhost:8000/docs bisa render)

# Layanan:
# - Activate: POST /activate
# - CheckBalance: GET /balance/{user_id}
# - Topup: POST /topup
# - Transact: POST /transact
# - GetTransact: GET /transactions/{user_id}
# - GetCatalog: GET /catalog

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any
from app.db import get_connection, init_db
from scripts.seed import seed_catalog

def _build_cors_origins() -> list[str]:
    default_origins = ["http://localhost:5173", "http://127.0.0.1:5173"]
    extra = os.getenv("CORS_ORIGINS", "")
    for item in extra.split(","):
        origin = item.strip()
        if origin and origin not in default_origins:
            default_origins.append(origin)
    return default_origins

@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
    init_db()
    if os.getenv("AUTO_SEED", "1") != "0":
        conn = get_connection()
        try:
            count = conn.execute("SELECT COUNT(*) FROM products").fetchone()[0]
        finally:
            conn.close()
        if count == 0:
            seed_catalog()
    yield

app = FastAPI(
    title="CKKS Store Server",
    version="0.1.0",
    description="Homomorphic E-Commerce REST API powered by TenSEAL CKKS.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_build_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Skema Pydantic

class DiscountCodeOut(BaseModel):
    code: str
    numeric_id: int
    percent: float
    amount: int


class CatalogProductOut(BaseModel):
    product_id: str
    numeric_id: int
    name: str
    unit_price: int
    discount_codes: list[DiscountCodeOut]

# Endpoints

@app.post("/activate", status_code=201, tags=["store"])
def activate(payload: dict):
    """Register `user_id`, store params/pk/rk, store encrypted zero balance."""
    # TODO: validasi payload -> insert user, user_crypto, balance (1 transaksi)
    return None

@app.get("/balance/{user_id}", tags=["store"])
def check_balance(user_id: str):
    """Return `user_id`, `balance_ct`."""
    # TODO: 404 kalau user unknown, else return ciphertext user (Base64)
    return None

@app.post("/topup", tags=["store"])
def topup(payload: dict):
    """Menambahkan ciphertext nominal pengisian ke ciphertext saldo."""
    # TODO: load balance + params, homomorphic add, save new ciphertext
    return None

@app.post("/transact", tags=["store"])
def transact(payload: dict):
    """Hitung tagihan pada ciphertexts, kurangi saldo, catat history transaksi."""
    # TODO: evaluate.py (Algoritma 1) -> atomic UPDATE balances + INSERT transactions
    return None

@app.get("/transactions/{user_id}", tags=["store"])
def get_transact(user_id: str):
    """Return daftar history transaksi (`transaction_id`, `metadata_ct`, `total_bill_ct`)."""
    # TODO: 404 if user unknown; else select transactions ordered by user_seq
    return None

@app.get("/catalog", response_model=list[CatalogProductOut], tags=["catalog"])
def get_catalog() -> list[dict[str, Any]]:
    """Return active catalog products with active discount codes (`seed.py` source of truth)."""
    conn = get_connection()
    try:
        product_rows = conn.execute(
            """
            SELECT product_id, numeric_id, name, unit_price
            FROM products
            WHERE active = 1
            ORDER BY numeric_id ASC
            """
        ).fetchall()
        discount_rows = conn.execute(
            """
            SELECT code, numeric_id, percent, amount
            FROM discounts
            WHERE active = 1
            ORDER BY numeric_id ASC
            """
        ).fetchall()
    finally:
        conn.close()

    discounts_list = [
        {
            "code": d["code"],
            "numeric_id": int(d["numeric_id"]),
            "percent": float(d["percent"]),
            "amount": int(d["amount"]),
        }
        for d in discount_rows
    ]

    return [
        {
            "product_id": p["product_id"],
            "numeric_id": int(p["numeric_id"]),
            "name": p["name"],
            "unit_price": int(p["unit_price"]),
            "discount_codes": discounts_list,
        }
        for p in product_rows
    ]