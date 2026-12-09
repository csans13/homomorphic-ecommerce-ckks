from __future__ import annotations

import base64
import binascii
import hashlib
import math
import statistics
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any

import tenseal as ts

class CryptoValidationError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message

class EvaluationError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message

@dataclass(frozen=True)
class CiphertextInspectInfo:
    slots: int
    poly_modulus_degree: int
    coeff_modulus_size: int
    ciphertext_poly_size: int
    scale: float

@dataclass(frozen=True)
class TopupEvalResult:
    new_balance_ct_bytes: bytes
    timing_ms: dict[str, float]
    balance_info: CiphertextInspectInfo

@dataclass(frozen=True)
class TransactEvalResult:
    total_bill_ct_bytes: bytes
    new_balance_ct_bytes: bytes
    timing_ms: dict[str, float]
    bill_info: CiphertextInspectInfo
    balance_info: CiphertextInspectInfo

@dataclass(frozen=True)
class MultiplyEvalResult:
    result_ct_bytes: bytes
    left_info: CiphertextInspectInfo
    right_info: CiphertextInspectInfo
    result_info: CiphertextInspectInfo
    timing_ms: float

def nearest_rank_percentile(values: list[float], percentile: float = 0.95) -> float:
    if not values:
        return 0.0
    sorted_vals = sorted(values)
    idx = max(1, math.ceil(percentile * len(sorted_vals))) - 1
    return sorted_vals[min(idx, len(sorted_vals) - 1)]

def summarize_samples_ms(samples: list[float]) -> dict[str, float | int]:
    if not samples:
        return {
            "count": 0,
            "min_ms": 0.0,
            "median_ms": 0.0,
            "p95_ms": 0.0,
            "max_ms": 0.0,
        }
    return {
        "count": len(samples),
        "min_ms": round(min(samples), 6),
        "median_ms": round(statistics.median(samples), 6),
        "p95_ms": round(nearest_rank_percentile(samples, 0.95), 6),
        "max_ms": round(max(samples), 6),
    }

@dataclass
class ServerEvalMetrics:
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    topup_samples: dict[str, list[float]] = field(
        default_factory=lambda: {
            "add_ms": [],
            "total_eval_ms": [],
        }
    )
    transact_samples: dict[str, list[float]] = field(
        default_factory=lambda: {
            "encrypt_constants_ms": [],
            "mult_price_qty_ms": [],
            "mult_discount_ms": [],
            "sub_fixed_discount_ms": [],
            "sub_balance_ms": [],
            "total_eval_ms": [],
        }
    )
    def record_topup(self, timing_ms: dict[str, float]) -> None:
        with self._lock:
            for key, bucket in self.topup_samples.items():
                if key in timing_ms:
                    bucket.append(float(timing_ms[key]))
    def record_transact(self, timing_ms: dict[str, float]) -> None:
        with self._lock:
            for key, bucket in self.transact_samples.items():
                if key in timing_ms:
                    bucket.append(float(timing_ms[key]))
    def reset(self) -> None:
        with self._lock:
            for bucket in self.topup_samples.values():
                bucket.clear()
            for bucket in self.transact_samples.values():
                bucket.clear()
    def summary(self) -> dict[str, Any]:
        with self._lock:
            return {
                "percentile_method": "nearest-rank ceil(0.95 * n)",
                "clock": "time.perf_counter_ns",
                "topup": {
                    key: summarize_samples_ms(list(vals))
                    for key, vals in self.topup_samples.items()
                },
                "transact": {
                    key: summarize_samples_ms(list(vals))
                    for key, vals in self.transact_samples.items()
                },
            }

EVAL_METRICS = ServerEvalMetrics()

_CTX_CACHE_LOCK = threading.Lock()
_CTX_CACHE: OrderedDict[bytes, ts.Context] = OrderedDict()
_CTX_CACHE_MAX = 32

def encode_base64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")

def decode_base64_strict(encoded: Any, *, field_name: str = "payload") -> bytes:
    if not isinstance(encoded, str) or not encoded:
        raise CryptoValidationError(
            "INVALID_BASE64",
            f"Field '{field_name}' must be a non-empty Base64 string.",
        )
    if any(ch.isspace() for ch in encoded):
        raise CryptoValidationError(
            "INVALID_BASE64",
            f"Field '{field_name}' must not contain whitespace characters.",
        )
    try:
        raw = base64.b64decode(encoded.encode("ascii"), validate=True)
    except (UnicodeEncodeError, binascii.Error, ValueError) as exc:
        raise CryptoValidationError(
            "INVALID_BASE64",
            f"Field '{field_name}' is not valid standard Base64: {exc}",
        ) from exc

    if not raw:
        raise CryptoValidationError(
            "INVALID_BASE64",
            f"Field '{field_name}' decoded to empty bytes.",
        )
    return raw

def inspect_vector(vec: ts.CKKSVector) -> CiphertextInspectInfo:
    cts = vec.ciphertext()
    if not cts:
        raise CryptoValidationError(
            "INVALID_CRYPTO_ARTIFACT",
            "CKKSVector contains no underlying SEAL ciphertexts.",
        )
    ct0 = cts[0]
    return CiphertextInspectInfo(
        slots=int(vec.size()),
        poly_modulus_degree=int(ct0.poly_modulus_degree()),
        coeff_modulus_size=int(ct0.coeff_modulus_size()),
        ciphertext_poly_size=int(ct0.size()),
        scale=float(ct0.scale),
    )

def load_and_validate_public_context(
    context_bytes: bytes,
    *,
    use_cache: bool = True,
) -> ts.Context:
    if not context_bytes:
        raise CryptoValidationError(
            "INVALID_CRYPTO_ARTIFACT",
            "Public context bytes cannot be empty.",
        )
    digest = hashlib.sha256(context_bytes).digest() if use_cache else b""
    if use_cache:
        with _CTX_CACHE_LOCK:
            cached = _CTX_CACHE.get(digest)
            if cached is not None:
                _CTX_CACHE.move_to_end(digest)
                return cached
    try:
        ctx = ts.context_from(context_bytes)
    except Exception as exc:
        raise CryptoValidationError(
            "INVALID_CRYPTO_ARTIFACT",
            f"Failed to deserialize TenSEAL context: {exc}",
        ) from exc
    if ctx.is_private() or ctx.has_secret_key():
        raise CryptoValidationError(
            "SECRET_KEY_FORBIDDEN",
            "Secret key detected inside context; server must never receive secret keys.",
        )
    if not ctx.has_public_key() or not ctx.has_relin_keys():
        raise CryptoValidationError(
            "MISSING_PUBLIC_KEYS",
            "Public context must contain both public_key and relin_keys.",
        )

    ctx.auto_relin = True
    ctx.auto_rescale = True
    ctx.auto_mod_switch = True

    if use_cache:
        with _CTX_CACHE_LOCK:
            _CTX_CACHE[digest] = ctx
            _CTX_CACHE.move_to_end(digest)
            while len(_CTX_CACHE) > _CTX_CACHE_MAX:
                _CTX_CACHE.popitem(last=False)
    return ctx

def serialize_server_public_context(pub_ctx: ts.Context) -> bytes:
    if pub_ctx.is_private() or pub_ctx.has_secret_key():
        raise CryptoValidationError(
            "SECRET_KEY_FORBIDDEN",
            "Refusing to serialize a context containing a secret key.",
        )
    raw = pub_ctx.serialize(
        save_public_key=True,
        save_secret_key=False,
        save_galois_keys=False,
        save_relin_keys=True,
    )
    digest = hashlib.sha256(raw).digest()
    with _CTX_CACHE_LOCK:
        _CTX_CACHE[digest] = pub_ctx
        _CTX_CACHE.move_to_end(digest)
        while len(_CTX_CACHE) > _CTX_CACHE_MAX:
            _CTX_CACHE.popitem(last=False)
    return raw

def load_and_validate_vector(
    pub_ctx: ts.Context,
    ct_bytes: bytes,
    *,
    field_name: str,
    min_slots: int = 1,
    expected_poly_modulus_degree: int | None = None,
) -> tuple[ts.CKKSVector, CiphertextInspectInfo]:
    if not ct_bytes:
        raise CryptoValidationError(
            "INVALID_CRYPTO_ARTIFACT",
            f"Ciphertext '{field_name}' bytes cannot be empty.",
        )
    try:
        vec = ts.ckks_vector_from(pub_ctx, ct_bytes)
    except Exception as exc:
        raise CryptoValidationError(
            "INVALID_CRYPTO_ARTIFACT",
            f"Failed to deserialize ciphertext '{field_name}': {exc}",
        ) from exc

    cts = vec.ciphertext()
    if not cts:
        raise CryptoValidationError(
            "INVALID_CRYPTO_ARTIFACT",
            f"Ciphertext '{field_name}' has no SEAL ciphertext blocks.",
        )
    for ct in cts:
        if ct.is_transparent():
            raise CryptoValidationError(
                "INVALID_CRYPTO_ARTIFACT",
                f"Ciphertext '{field_name}' is transparent (unencrypted).",
            )

    info = inspect_vector(vec)
    if info.slots < min_slots:
        raise CryptoValidationError(
            "INVALID_CRYPTO_ARTIFACT",
            f"Ciphertext '{field_name}' requires at least {min_slots} slot(s), got {info.slots}.",
        )
    if (
        expected_poly_modulus_degree is not None
        and info.poly_modulus_degree != expected_poly_modulus_degree
    ):
        raise CryptoValidationError(
            "INVALID_CRYPTO_ARTIFACT",
            (
                f"Ciphertext '{field_name}' poly_modulus_degree ({info.poly_modulus_degree}) "
                f"does not match account context ({expected_poly_modulus_degree})."
            ),
        )
    return vec, info

def _align_vector_scale_if_close(target: ts.CKKSVector, reference_scale: float) -> None:
    for ct in target.ciphertext():
        current = float(ct.scale)
        if current > 0 and abs(current - reference_scale) / reference_scale < 0.01:
            ct.scale = reference_scale

def evaluate_topup(
    pub_ctx: ts.Context,
    balance_ct_bytes: bytes,
    amount_ct_bytes: bytes,
    *,
    expected_poly_modulus_degree: int | None = None,
    record_metrics: bool = True,
) -> TopupEvalResult:
    c_b, _ = load_and_validate_vector(
        pub_ctx,
        balance_ct_bytes,
        field_name="balance_ct",
        min_slots=1,
        expected_poly_modulus_degree=expected_poly_modulus_degree,
    )
    c_amount, _ = load_and_validate_vector(
        pub_ctx,
        amount_ct_bytes,
        field_name="amount_ct",
        min_slots=1,
        expected_poly_modulus_degree=expected_poly_modulus_degree,
    )

    try:
        t0 = time.perf_counter_ns()
        _align_vector_scale_if_close(c_b, pub_ctx.global_scale)
        _align_vector_scale_if_close(c_amount, pub_ctx.global_scale)
        c_b_new = c_b + c_amount
        t1 = time.perf_counter_ns()
    except Exception as exc:
        raise EvaluationError(
            "EVALUATION_FAILED",
            f"Homomorphic topup addition failed: {exc}",
        ) from exc

    add_ms = (t1 - t0) / 1_000_000.0
    timing_ms = {
        "add_ms": round(add_ms, 6),
        "total_eval_ms": round(add_ms, 6),
    }
    if record_metrics:
        EVAL_METRICS.record_topup(timing_ms)

    new_info = inspect_vector(c_b_new)
    return TopupEvalResult(
        new_balance_ct_bytes=c_b_new.serialize(),
        timing_ms=timing_ms,
        balance_info=new_info,
    )

def evaluate_multiplication(
    pub_ctx: ts.Context,
    left_ct_bytes: bytes,
    right_ct_bytes: bytes,
    *,
    expected_poly_modulus_degree: int | None = None,
) -> MultiplyEvalResult:
    left, left_info = load_and_validate_vector(
        pub_ctx,
        left_ct_bytes,
        field_name="left_ct",
        expected_poly_modulus_degree=expected_poly_modulus_degree,
    )
    right, right_info = load_and_validate_vector(
        pub_ctx,
        right_ct_bytes,
        field_name="right_ct",
        expected_poly_modulus_degree=expected_poly_modulus_degree,
    )
    if left_info.slots != right_info.slots:
        raise CryptoValidationError(
            "INVALID_CRYPTO_ARTIFACT",
            "Ciphertexts must contain the same number of slots.",
        )
    try:
        _align_vector_scale_if_close(left, pub_ctx.global_scale)
        _align_vector_scale_if_close(right, pub_ctx.global_scale)
        started = time.perf_counter_ns()
        result = left * right
        timing_ms = (time.perf_counter_ns() - started) / 1_000_000.0
    except Exception as exc:
        raise EvaluationError(
            "EVALUATION_FAILED",
            f"Homomorphic multiplication failed: {exc}",
        ) from exc
    return MultiplyEvalResult(
        result_ct_bytes=result.serialize(),
        left_info=left_info,
        right_info=right_info,
        result_info=inspect_vector(result),
        timing_ms=round(timing_ms, 6),
    )

def evaluate_transaction(
    pub_ctx: ts.Context,
    balance_ct_bytes: bytes,
    quantity_ct_bytes: bytes,
    metadata_ct_bytes: bytes,
    *,
    unit_price: int | float,
    discount_percent: float = 0.0,
    discount_amount: int | float = 0,
    expected_poly_modulus_degree: int | None = None,
    record_metrics: bool = True,
) -> TransactEvalResult:
    if unit_price < 0:
        raise CryptoValidationError("INVALID_PAYLOAD", "unit_price must be non-negative.")
    if not (0.0 <= discount_percent <= 1.0):
        raise CryptoValidationError(
            "INVALID_PAYLOAD",
            "discount_percent must be within [0.0, 1.0].",
        )
    if discount_amount < 0:
        raise CryptoValidationError("INVALID_PAYLOAD", "discount_amount must be non-negative.")

    # Step 1: Validate account ciphertexts and metadata ciphertext under the account public context
    c_b, _ = load_and_validate_vector(
        pub_ctx,
        balance_ct_bytes,
        field_name="balance_ct",
        min_slots=1,
        expected_poly_modulus_degree=expected_poly_modulus_degree,
    )
    c_q, q_info = load_and_validate_vector(
        pub_ctx,
        quantity_ct_bytes,
        field_name="quantity_ct",
        min_slots=1,
        expected_poly_modulus_degree=expected_poly_modulus_degree,
    )
    load_and_validate_vector(
        pub_ctx,
        metadata_ct_bytes,
        field_name="meta_ct",
        min_slots=3,
        expected_poly_modulus_degree=expected_poly_modulus_degree,
    )

    if q_info.coeff_modulus_size < 3:
        raise EvaluationError(
            "EVALUATION_FAILED",
            (
                f"quantity_ct has insufficient multiplicative depth "
                f"(coeff_modulus_size={q_info.coeff_modulus_size}, need >= 3 for 2 multiplications)."
            ),
        )
    try:
        t_start = time.perf_counter_ns()

        # Steps 2-4: Encrypt catalog constants p, (1 - d), and k using user's public key
        t0 = time.perf_counter_ns()
        c_p = ts.ckks_vector(pub_ctx, [float(unit_price)])
        c_d = ts.ckks_vector(pub_ctx, [float(1.0 - discount_percent)])
        c_k = ts.ckks_vector(pub_ctx, [float(discount_amount)])
        t1 = time.perf_counter_ns()

        # Step 5: c_u <- c_p ⊗ c_q (ct-ct mult + automatic relinearization & rescaling)
        _align_vector_scale_if_close(c_q, pub_ctx.global_scale)
        c_u = c_p * c_q
        t2 = time.perf_counter_ns()

        # Step 6: c_v <- c_u ⊗ c_d (mod-switch c_d + ct-ct mult + relinearization & rescaling)
        _align_vector_scale_if_close(c_u, pub_ctx.global_scale)
        c_v = c_u * c_d
        t3 = time.perf_counter_ns()

        # Step 7: c_t <- c_v ⊖ c_k (mod-switch c_k + scale alignment + subtraction)
        _align_vector_scale_if_close(c_v, pub_ctx.global_scale)
        c_t = c_v - c_k
        t4 = time.perf_counter_ns()

        # Step 8: c_b' <- c_b ⊖ c_t (mod-switch c_b if higher level + subtraction; depth preserved)
        _align_vector_scale_if_close(c_b, pub_ctx.global_scale)
        _align_vector_scale_if_close(c_t, pub_ctx.global_scale)
        c_b_new = c_b - c_t
        t5 = time.perf_counter_ns()
    except (CryptoValidationError, EvaluationError):
        raise
    except Exception as exc:
        raise EvaluationError(
            "EVALUATION_FAILED",
            f"Homomorphic transaction evaluation failed: {exc}",
        ) from exc

    bill_info = inspect_vector(c_t)
    balance_info = inspect_vector(c_b_new)
    if bill_info.ciphertext_poly_size != 2 or balance_info.ciphertext_poly_size != 2:
        raise EvaluationError(
            "EVALUATION_FAILED",
            "Relinearization invariant violated: output ciphertext polynomial size != 2.",
        )

    timing_ms = {
        "encrypt_constants_ms": round((t1 - t0) / 1_000_000.0, 6),
        "mult_price_qty_ms": round((t2 - t1) / 1_000_000.0, 6),
        "mult_discount_ms": round((t3 - t2) / 1_000_000.0, 6),
        "sub_fixed_discount_ms": round((t4 - t3) / 1_000_000.0, 6),
        "sub_balance_ms": round((t5 - t4) / 1_000_000.0, 6),
        "total_eval_ms": round((t5 - t_start) / 1_000_000.0, 6),
    }
    if record_metrics:
        EVAL_METRICS.record_transact(timing_ms)

    return TransactEvalResult(
        total_bill_ct_bytes=c_t.serialize(),
        new_balance_ct_bytes=c_b_new.serialize(),
        timing_ms=timing_ms,
        bill_info=bill_info,
        balance_info=balance_info,
    )
