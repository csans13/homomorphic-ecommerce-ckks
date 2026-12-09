# CKKS Homomorphic Store Server (secret key tidak pernah dikirim atau disimpan di server).

# Layanan:
# - Activate:     POST /activate
# - CheckBalance: GET  /balance/{user_id}
# - Topup:        POST /topup
# - Multiply:     POST /multiply
# - Transact:     POST /transact
# - GetTransact:  GET  /transactions/{user_id}
# - GetCatalog:   GET  /catalog
# - EvalMetrics:  GET  /metrics/eval

import json
import os
import sqlite3
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any
from uuid import uuid4

import tenseal as ts
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, StrictInt, StrictStr

from app.db import get_connection, immediate_transaction, init_db
from app.server.evaluate import (
    EVAL_METRICS,
    CiphertextInspectInfo,
    CryptoValidationError,
    EvaluationError,
    decode_base64_strict,
    encode_base64,
    evaluate_multiplication,
    evaluate_topup,
    evaluate_transaction,
    load_and_validate_public_context,
    load_and_validate_vector,
    serialize_server_public_context,
)
from scripts.seed import seed_catalog

class StoreAPIError(Exception):
    """Structured HTTP error matching `backend/CONTRACT.md`."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message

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
    description=(
        "API toko e-commerce homomorfik dengan TenSEAL CKKS. "
        "Server hanya menerima ciphertext, tidak menyimpan secret key."
    ),
    openapi_tags=[
        {"name": "store", "description": "Akun, saldo, topup, dan transaksi toko."},
        {"name": "crypto", "description": "Operasi ciphertext tanpa mengubah state toko."},
        {"name": "catalog", "description": "Katalog produk dan kode diskon aktif."},
        {"name": "metrics", "description": "Statistik latensi evaluasi homomorfik."},
    ],
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_build_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Ganti error 422 FastAPI jadi error 400 (karena handler return INVALID_PAYLOAD)
def _openapi_schema() -> dict[str, Any]:
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(
        title=app.title,
        version=app.version,
        description=app.description,
        routes=app.routes,
        tags=app.openapi_tags,
    )
    for path_item in schema.get("paths", {}).values():
        for operation in path_item.values():
            if not isinstance(operation, dict) or "responses" not in operation:
                continue
            responses = operation["responses"]
            if "422" in responses:
                responses.pop("422")
                responses.setdefault(
                    "400", {"description": "Payload tidak valid (INVALID_PAYLOAD)."}
                )
    app.openapi_schema = schema
    return schema

app.openapi = _openapi_schema

def _error_response(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "code": code,
                "message": message,
            },
            "detail": message,
        },
    )

@app.exception_handler(StoreAPIError)
async def handle_store_api_error(_: Request, exc: StoreAPIError) -> JSONResponse:
    return _error_response(exc.status_code, exc.code, exc.message)

@app.exception_handler(CryptoValidationError)
async def handle_crypto_validation_error(_: Request, exc: CryptoValidationError) -> JSONResponse:
    return _error_response(400, exc.code, exc.message)

@app.exception_handler(EvaluationError)
async def handle_evaluation_error(_: Request, exc: EvaluationError) -> JSONResponse:
    return _error_response(400, exc.code, exc.message)

@app.exception_handler(RequestValidationError)
async def handle_request_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
    """Override FastAPI default 422 -> HTTP 400 per `spek.pdf` §2.4 & U08."""
    summaries: list[str] = []
    for err in exc.errors():
        loc = ".".join(str(part) for part in err.get("loc", ()))
        msg = err.get("msg", "invalid value")
        summaries.append(f"{loc}: {msg}" if loc else msg)
    detail_msg = "; ".join(summaries) if summaries else "Invalid request payload."
    return _error_response(400, "INVALID_PAYLOAD", detail_msg)

# ---------------------------------------------------------------------------
# Skema Pydantic (disesuaikan dengan `frontend/src/api/types.ts`)
# ---------------------------------------------------------------------------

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

class ActivateRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    user_id: StrictStr
    username: StrictStr | None = None
    profile: StrictStr = "A"
    poly_modulus_degree: StrictInt | None = None
    coeff_mod_bit_sizes: list[StrictInt] | None = None
    global_scale: int | float | None = None
    public_context_b64: StrictStr = Field(
        validation_alias=AliasChoices("public_context_b64", "params_b64")
    )
    balance_ct: StrictStr = Field(
        validation_alias=AliasChoices("balance_ct", "initial_balance_ct")
    )

class ActivateResponse(BaseModel):
    user_id: str
    status: str
    profile: str
    balance_ct: str
    activated_at: str

class BalanceResponse(BaseModel):
    user_id: str
    balance_ct: str
    version: int
    updated_at: str

class TopupRequest(BaseModel):
    user_id: StrictStr
    amount_ct: StrictStr

class TopupResponse(BaseModel):
    user_id: str
    balance_ct: str
    version: int
    eval_timing_ms: dict[str, float]

class MultiplyRequest(BaseModel):
    user_id: StrictStr
    left_ct: StrictStr
    right_ct: StrictStr

class CiphertextInfoResponse(BaseModel):
    slots: int
    poly_modulus_degree: int
    coeff_modulus_size: int
    ciphertext_poly_size: int
    scale: float

class MultiplyResponse(BaseModel):
    user_id: str
    result_ct: str
    left_info: CiphertextInfoResponse
    right_info: CiphertextInfoResponse
    result_info: CiphertextInfoResponse
    eval_timing_ms: float

class TransactRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    user_id: StrictStr
    product_id: StrictStr
    discount_code: StrictStr | None = None
    quantity_ct: StrictStr
    meta_ct: StrictStr = Field(
        validation_alias=AliasChoices("meta_ct", "metadata_ct")
    )

class TransactResponse(BaseModel):
    tx_id: str
    user_id: str
    user_seq: int
    total_ct: str
    balance_ct: str
    eval_timing_ms: dict[str, float]

class TransactionHistoryItem(BaseModel):
    tx_id: str
    user_seq: int
    meta_ct: str
    total_ct: str
    created_at: str

class TransactionHistoryResponse(BaseModel):
    user_id: str
    transactions: list[TransactionHistoryItem]

class ErrorDetail(BaseModel):
    code: str
    message: str

class ErrorResponse(BaseModel):
    error: ErrorDetail
    detail: str

_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    400: {
        "model": ErrorResponse,
        "description": "Payload, Base64, atau ciphertext tidak valid.",
    },
}

_ERROR_RESPONSES_WITH_NOT_FOUND: dict[int | str, dict[str, Any]] = {
    **_ERROR_RESPONSES,
    404: {
        "model": ErrorResponse,
        "description": "Akun tidak ditemukan atau belum diaktifkan.",
    },
}

# ---------------------------------------------------------------------------
# Internal Helpers
# ---------------------------------------------------------------------------

def _require_non_blank(value: str, field_name: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise StoreAPIError(400, "INVALID_PAYLOAD", f"Field '{field_name}' must not be blank.")
    if cleaned != value:
        raise StoreAPIError(
            400,
            "INVALID_PAYLOAD",
            f"Field '{field_name}' must not contain leading or trailing whitespace.",
        )
    return cleaned

def _fetch_active_user_bundle(conn: sqlite3.Connection, user_id: str) -> sqlite3.Row:
    row = conn.execute(
        """
        SELECT
            u.user_id,
            u.status,
            uc.profile,
            uc.poly_modulus_degree,
            uc.coeff_mod_bit_sizes,
            uc.global_scale,
            uc.params_blob,
            b.balance_ct,
            b.version,
            b.updated_at
        FROM users u
        JOIN user_crypto uc ON uc.user_id = u.user_id
        JOIN balances b ON b.user_id = u.user_id
        WHERE u.user_id = ?
        """,
        (user_id,),
    ).fetchone()
    if row is None or row["status"] != "active":
        raise StoreAPIError(404, "USER_NOT_FOUND", f"User '{user_id}' is not activated.")
    return row

# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@app.post(
    "/activate",
    response_model=ActivateResponse,
    status_code=201,
    tags=["store"],
    summary="Aktivasi akun",
    description=(
        "Daftarkan/aktivasi ulang `user_id`: simpan konteks publik CKKS dan saldo awal terenkripsi. "
        "Aktivasi ulang mereset saldo dan riwayat akun."
    ),
    responses=_ERROR_RESPONSES,
)
def activate(payload: ActivateRequest) -> dict[str, Any]:
    """Daftarkan/aktivasi ulang `user_id`: simpan konteks publik CKKS dan saldo awal terenkripsi."""
    """"Aktivasi ulang mereset saldo dan riwayat akun."""
    user_id = _require_non_blank(payload.user_id, "user_id")
    profile = _require_non_blank(payload.profile, "profile")

    if isinstance(payload.global_scale, bool):
        raise StoreAPIError(400, "INVALID_PAYLOAD", "Field 'global_scale' must be numeric.")

    ctx_bytes = decode_base64_strict(payload.public_context_b64, field_name="public_context_b64")
    balance_bytes = decode_base64_strict(payload.balance_ct, field_name="balance_ct")

    pub_ctx = load_and_validate_public_context(ctx_bytes)
    _, balance_info = load_and_validate_vector(
        pub_ctx,
        balance_bytes,
        field_name="balance_ct",
        min_slots=1,
    )
    actual_poly_degree = balance_info.poly_modulus_degree
    if payload.poly_modulus_degree is not None and payload.poly_modulus_degree != actual_poly_degree:
        raise CryptoValidationError(
            "INVALID_CRYPTO_ARTIFACT",
            (
                f"Declared poly_modulus_degree ({payload.poly_modulus_degree}) does not match "
                f"serialized context/ciphertext ({actual_poly_degree})."
            ),
        )
    coeff_bits = payload.coeff_mod_bit_sizes
    if coeff_bits is not None:
        if len(coeff_bits) < 3 or any(b <= 0 for b in coeff_bits):
            raise StoreAPIError(
                400,
                "INVALID_PAYLOAD",
                "coeff_mod_bit_sizes must contain at least 3 positive bit sizes.",
            )
        if balance_info.coeff_modulus_size > len(coeff_bits):
            raise CryptoValidationError(
                "INVALID_CRYPTO_ARTIFACT",
                "Ciphertext coeff_modulus_size exceeds declared coeff_mod_bit_sizes length.",
            )
    else:
        coeff_bits = [60] + [40] * max(1, balance_info.coeff_modulus_size - 1) + [60]

    resolved_scale = (
        float(payload.global_scale)
        if payload.global_scale is not None
        else float(pub_ctx.global_scale)
    )
    if resolved_scale <= 0:
        raise StoreAPIError(400, "INVALID_PAYLOAD", "global_scale must be positive.")

    stored_ctx_bytes = serialize_server_public_context(pub_ctx)

    with immediate_transaction() as conn:
        conn.execute(
            """
            INSERT INTO users (user_id, username, status)
            VALUES (?, ?, 'active')
            ON CONFLICT(user_id) DO UPDATE SET
                username = COALESCE(excluded.username, users.username),
                status = 'active',
                activated_at = strftime('%FT%R:%fZ', 'now')
            """,
            (user_id, payload.username),
        )
        conn.execute(
            """
            INSERT INTO user_crypto (
                user_id,
                profile,
                poly_modulus_degree,
                coeff_mod_bit_sizes,
                global_scale,
                params_blob,
                lib_name,
                lib_version,
                format_version
            ) VALUES (?, ?, ?, ?, ?, ?, 'tenseal', ?, 1)
            ON CONFLICT(user_id) DO UPDATE SET
                profile = excluded.profile,
                poly_modulus_degree = excluded.poly_modulus_degree,
                coeff_mod_bit_sizes = excluded.coeff_mod_bit_sizes,
                global_scale = excluded.global_scale,
                params_blob = excluded.params_blob,
                lib_name = excluded.lib_name,
                lib_version = excluded.lib_version,
                format_version = excluded.format_version,
                updated_at = strftime('%FT%R:%fZ', 'now')
            """,
            (
                user_id,
                profile,
                actual_poly_degree,
                json.dumps(coeff_bits),
                resolved_scale,
                stored_ctx_bytes,
                ts.__version__,
            ),
        )
        conn.execute("DELETE FROM transactions WHERE user_id = ?", (user_id,))
        conn.execute(
            """
            INSERT INTO balances (user_id, balance_ct, version, updated_transaction_id)
            VALUES (?, ?, 0, NULL)
            ON CONFLICT(user_id) DO UPDATE SET
                balance_ct = excluded.balance_ct,
                version = 0,
                updated_transaction_id = NULL,
                updated_at = strftime('%FT%R:%fZ', 'now')
            """,
            (user_id, balance_bytes),
        )
        activated_row = conn.execute(
            "SELECT status, activated_at FROM users WHERE user_id = ?",
            (user_id,),
        ).fetchone()

    return {
        "user_id": user_id,
        "status": activated_row["status"],
        "profile": profile,
        "balance_ct": encode_base64(balance_bytes),
        "activated_at": activated_row["activated_at"],
    }

@app.get(
    "/balance/{user_id}",
    response_model=BalanceResponse,
    tags=["store"],
    summary="Cek saldo",
    description="Return `user_id` dan ciphertext saldo terbaru (Base64), dengan versi dan waktu update.",
    responses=_ERROR_RESPONSES_WITH_NOT_FOUND,
)
def check_balance(user_id: str) -> dict[str, Any]:
    """Return `user_id` dan ciphertext saldo terbaru `balance_ct` (Base64)."""
    cleaned_user_id = _require_non_blank(user_id, "user_id")
    conn = get_connection()
    try:
        row = _fetch_active_user_bundle(conn, cleaned_user_id)
    finally:
        conn.close()

    return {
        "user_id": row["user_id"],
        "balance_ct": encode_base64(bytes(row["balance_ct"])),
        "version": int(row["version"]),
        "updated_at": row["updated_at"],
    }

@app.post(
    "/topup",
    response_model=TopupResponse,
    tags=["store"],
    summary="Topup saldo",
    description=(
        "Jumlahkan ciphertext nominal topup ke ciphertext saldo secara homomorfik, "
        "lalu simpan saldo baru."
    ),
    responses=_ERROR_RESPONSES_WITH_NOT_FOUND,
)
def topup(payload: TopupRequest) -> dict[str, Any]:
    """Jumlahkan ciphertext nominal topup ke ciphertext saldo secara homomorfik, lalu simpan saldo baru."""
    user_id = _require_non_blank(payload.user_id, "user_id")
    amount_bytes = decode_base64_strict(payload.amount_ct, field_name="amount_ct")

    with immediate_transaction() as conn:
        user_row = _fetch_active_user_bundle(conn, user_id)
        pub_ctx = load_and_validate_public_context(bytes(user_row["params_blob"]))
        eval_res = evaluate_topup(
            pub_ctx,
            bytes(user_row["balance_ct"]),
            amount_bytes,
            expected_poly_modulus_degree=int(user_row["poly_modulus_degree"]),
        )
        new_version = int(user_row["version"]) + 1
        conn.execute(
            """
            UPDATE balances
            SET balance_ct = ?,
                version = ?,
                updated_at = strftime('%FT%R:%fZ', 'now')
            WHERE user_id = ?
            """,
            (eval_res.new_balance_ct_bytes, new_version, user_id),
        )
    return {
        "user_id": user_id,
        "balance_ct": encode_base64(eval_res.new_balance_ct_bytes),
        "version": new_version,
        "eval_timing_ms": eval_res.timing_ms,
    }

@app.post(
    "/multiply",
    response_model=MultiplyResponse,
    tags=["crypto"],
    summary="Perkalian dua ciphertext",
    description=(
        "Kalikan dua ciphertext milik akun aktif dan kembalikan hasilnya tanpa "
        "mengubah saldo atau riwayat."
    ),
    responses=_ERROR_RESPONSES_WITH_NOT_FOUND,
)
def multiply(payload: MultiplyRequest) -> dict[str, Any]:
    """Multiply two ciphertexts for an active account without persisting the result."""
    user_id = _require_non_blank(payload.user_id, "user_id")
    left_bytes = decode_base64_strict(payload.left_ct, field_name="left_ct")
    right_bytes = decode_base64_strict(payload.right_ct, field_name="right_ct")

    conn = get_connection()
    try:
        user_row = _fetch_active_user_bundle(conn, user_id)
    finally:
        conn.close()

    pub_ctx = load_and_validate_public_context(bytes(user_row["params_blob"]))
    result = evaluate_multiplication(
        pub_ctx,
        left_bytes,
        right_bytes,
        expected_poly_modulus_degree=int(user_row["poly_modulus_degree"]),
    )
    def info_payload(info: CiphertextInspectInfo) -> dict[str, int | float]:
        return {
            "slots": info.slots,
            "poly_modulus_degree": info.poly_modulus_degree,
            "coeff_modulus_size": info.coeff_modulus_size,
            "ciphertext_poly_size": info.ciphertext_poly_size,
            "scale": info.scale,
        }
    return {
        "user_id": user_id,
        "result_ct": encode_base64(result.result_ct_bytes),
        "left_info": info_payload(result.left_info),
        "right_info": info_payload(result.right_info),
        "result_info": info_payload(result.result_info),
        "eval_timing_ms": result.timing_ms,
    }

@app.post(
    "/transact",
    response_model=TransactResponse,
    tags=["store"],
    summary="Transaksi pembelian",
    description=(
        "Hitung tagihan `(p x q x (1 - d)) - k` pada ciphertext, kurangi saldo, dan "
        "catat riwayat transaksi dalam satu transaksi database."
    ),
    responses=_ERROR_RESPONSES_WITH_NOT_FOUND,
)
def transact(payload: TransactRequest) -> dict[str, Any]:
    """Hitung tagihan pada ciphertext (Algoritma 1), kurangi saldo, dan catat riwayat transaksi dalam satu transaksi database."""
    user_id = _require_non_blank(payload.user_id, "user_id")
    product_id = _require_non_blank(payload.product_id, "product_id")
    quantity_bytes = decode_base64_strict(payload.quantity_ct, field_name="quantity_ct")
    metadata_bytes = decode_base64_strict(payload.meta_ct, field_name="meta_ct")

    discount_code: str | None = None
    if payload.discount_code is not None and payload.discount_code != "":
        discount_code = _require_non_blank(payload.discount_code, "discount_code")

    with immediate_transaction() as conn:
        user_row = _fetch_active_user_bundle(conn, user_id)

        product_row = conn.execute(
            "SELECT product_id, unit_price FROM products WHERE product_id = ? AND active = 1",
            (product_id,),
        ).fetchone()
        if product_row is None:
            raise StoreAPIError(
                400,
                "PRODUCT_NOT_FOUND",
                f"Product '{product_id}' does not exist or is inactive.",
            )

        discount_percent = 0.0
        discount_amount = 0
        if discount_code is not None:
            discount_row = conn.execute(
                "SELECT code, percent, amount FROM discounts WHERE code = ? AND active = 1",
                (discount_code,),
            ).fetchone()
            if discount_row is None:
                raise StoreAPIError(
                    400,
                    "DISCOUNT_NOT_FOUND",
                    f"Discount code '{discount_code}' does not exist or is inactive.",
                )
            discount_percent = float(discount_row["percent"])
            discount_amount = int(discount_row["amount"])

        pub_ctx = load_and_validate_public_context(bytes(user_row["params_blob"]))
        eval_res = evaluate_transaction(
            pub_ctx,
            bytes(user_row["balance_ct"]),
            quantity_bytes,
            metadata_bytes,
            unit_price=int(product_row["unit_price"]),
            discount_percent=discount_percent,
            discount_amount=discount_amount,
            expected_poly_modulus_degree=int(user_row["poly_modulus_degree"]),
        )

        seq_row = conn.execute(
            "SELECT COALESCE(MAX(user_seq), 0) + 1 AS next_seq FROM transactions WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        user_seq = int(seq_row["next_seq"])
        tx_id = f"tx-{user_id}-{user_seq:04d}-{uuid4().hex[:8]}"
        new_version = int(user_row["version"]) + 1

        conn.execute(
            """
            INSERT INTO transactions (
                transaction_id,
                user_id,
                user_seq,
                metadata_ct,
                total_bill_ct,
                balance_after_ct
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                tx_id,
                user_id,
                user_seq,
                metadata_bytes,
                eval_res.total_bill_ct_bytes,
                eval_res.new_balance_ct_bytes,
            ),
        )
        conn.execute(
            """
            UPDATE balances
            SET balance_ct = ?,
                version = ?,
                updated_transaction_id = ?,
                updated_at = strftime('%FT%R:%fZ', 'now')
            WHERE user_id = ?
            """,
            (eval_res.new_balance_ct_bytes, new_version, tx_id, user_id),
        )

    return {
        "tx_id": tx_id,
        "user_id": user_id,
        "user_seq": user_seq,
        "total_ct": encode_base64(eval_res.total_bill_ct_bytes),
        "balance_ct": encode_base64(eval_res.new_balance_ct_bytes),
        "eval_timing_ms": eval_res.timing_ms,
    }

@app.get(
    "/transactions/{user_id}",
    response_model=TransactionHistoryResponse,
    tags=["store"],
    summary="Riwayat transaksi",
    description="Return daftar transaksi terenkripsi akun, terurut berdasarkan `user_seq`.",
    responses=_ERROR_RESPONSES_WITH_NOT_FOUND,
)
def get_transact(user_id: str) -> dict[str, Any]:
    """Return daftar riwayat transaksi (`tx_id`, `meta_ct`, `total_ct`), terurut berdasarkan `user_seq`."""
    cleaned_user_id = _require_non_blank(user_id, "user_id")
    conn = get_connection()
    try:
        _fetch_active_user_bundle(conn, cleaned_user_id)
        tx_rows = conn.execute(
            """
            SELECT
                transaction_id,
                user_seq,
                metadata_ct,
                total_bill_ct,
                created_at
            FROM transactions
            WHERE user_id = ?
            ORDER BY user_seq ASC
            """,
            (cleaned_user_id,),
        ).fetchall()
    finally:
        conn.close()
    return {
        "user_id": cleaned_user_id,
        "transactions": [
            {
                "tx_id": row["transaction_id"],
                "user_seq": int(row["user_seq"]),
                "meta_ct": encode_base64(bytes(row["metadata_ct"])),
                "total_ct": encode_base64(bytes(row["total_bill_ct"])),
                "created_at": row["created_at"],
            }
            for row in tx_rows
        ],
    }

@app.get(
    "/catalog",
    response_model=list[CatalogProductOut],
    tags=["catalog"],
    summary="Katalog produk",
    description="Return daftar produk aktif dan kode diskon aktif dari seed katalog.",
)
def get_catalog() -> list[dict[str, Any]]:
    """Return daftar produk aktif dan kode diskon aktif dari seed katalog."""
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

@app.get(
    "/metrics/eval",
    tags=["metrics"],
    summary="Statistik latensi evaluasi",
    description="Return statistik Add/Sub/Mult server-side: jumlah sampel, median, dan P95 nearest-rank.",
)
def get_eval_metrics() -> dict[str, Any]:
    """Return statistik Add/Sub/Mult server-side: jumlah sampel, median, dan P95 nearest-rank."""
    return EVAL_METRICS.summary()

@app.post(
    "/metrics/eval/reset",
    tags=["metrics"],
    summary="Reset statistik latensi",
    description="Reset evaluation timing samples sebelum menjalankan benchmark.",
)
def reset_eval_metrics() -> dict[str, str]:
    """Reset evaluation timing samples sebelum menjalankan benchmark."""
    EVAL_METRICS.reset()
    return {"status": "reset"}
