# Profil B: 2 perkalian ciphertext berturut-turut tetap ter-decode ke total referensi.
# Dipisah dari `test_server_p3.py` supaya profil B (N=16384, depth 5) agar lebih jelas,
# Nominal mengikuti contoh pada spesifikasi (harga satuan 12500, kuantitas 2, diskon 10% + 500)

from __future__ import annotations

import base64
import math
from pathlib import Path

import pytest
import tenseal as ts
from fastapi.testclient import TestClient

import app.db as db_module
from app.config import CKKS_PROFILES, CKKSProfileName
from app.server.main import app
from scripts.seed import seed_catalog

PROFILE = CKKS_PROFILES[CKKSProfileName.PROFILE_B]


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> TestClient:
    monkeypatch.setattr(db_module, "DB_PATH", tmp_path / "profile_b.db")
    db_module.init_db()
    seed_catalog()
    with TestClient(app) as test_client:
        yield test_client


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _decrypt(context: ts.Context, ciphertext_b64: str) -> float:
    raw = base64.b64decode(ciphertext_b64.encode("ascii"), validate=True)
    return ts.ckks_vector_from(context, raw).decrypt()[0]


def test_profile_b_reference_transaction(client: TestClient) -> None:
    context = ts.context(
        ts.SCHEME_TYPE.CKKS,
        poly_modulus_degree=PROFILE.poly_modulus_degree,
        coeff_mod_bit_sizes=list(PROFILE.coeff_mod_bit_sizes),
    )
    context.global_scale = PROFILE.global_scale
    context.generate_relin_keys()

    public_b64 = _b64(
        context.serialize(
            save_public_key=True,
            save_secret_key=False,
            save_relin_keys=PROFILE.allow_relin_keys,
            save_galois_keys=PROFILE.allow_galois_keys,
        )
    )
    zero_b64 = _b64(ts.ckks_vector(context, [0.0]).serialize())

    activated = client.post(
        "/activate",
        json={
            "user_id": "profile-b-user",
            "profile": PROFILE.name.value,
            "poly_modulus_degree": PROFILE.poly_modulus_degree,
            "coeff_mod_bit_sizes": list(PROFILE.coeff_mod_bit_sizes),
            "global_scale": PROFILE.global_scale,
            "public_context_b64": public_b64,
            "balance_ct": zero_b64,
        },
    )
    assert activated.status_code == 201, activated.text

    topup = client.post(
        "/topup",
        json={
            "user_id": "profile-b-user",
            "amount_ct": _b64(ts.ckks_vector(context, [100_000.0]).serialize()),
        },
    )
    assert topup.status_code == 200, topup.text

    transaction = client.post(
        "/transact",
        json={
            "user_id": "profile-b-user",
            "product_id": "PRD-001",
            "discount_code": "ACUAN10K500",
            "quantity_ct": _b64(ts.ckks_vector(context, [2.0]).serialize()),
            "meta_ct": _b64(ts.ckks_vector(context, [1.0, 2.0, 1.0]).serialize()),
        },
    )
    assert transaction.status_code == 200, transaction.text
    body = transaction.json()

    total = _decrypt(context, body["total_ct"])
    balance = _decrypt(context, body["balance_ct"])
    assert math.isclose(total, 22_000.0, rel_tol=0, abs_tol=0.5), total
    assert math.isclose(balance, 78_000.0, rel_tol=0, abs_tol=0.5), balance

    # Dua perkalian + rescale terekam oleh metrik evaluasi server.
    timing = body["eval_timing_ms"]
    assert timing["mult_price_qty_ms"] > 0
    assert timing["mult_discount_ms"] > 0
    assert timing["total_eval_ms"] >= timing["mult_price_qty_ms"]
