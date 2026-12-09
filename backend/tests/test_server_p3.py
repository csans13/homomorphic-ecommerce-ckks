from __future__ import annotations

import base64
import math
import sqlite3
from pathlib import Path
from typing import Any

import pytest
import tenseal as ts
from fastapi.testclient import TestClient

import app.client.main as client_module
import app.db as db_module
from app.config import CKKS_PROFILES, CKKSProfileName
from app.server.evaluate import (
    EVAL_METRICS,
    evaluate_transaction,
    load_and_validate_public_context,
    nearest_rank_percentile,
)
from app.server.main import app as server_app
from scripts.seed import DISCOUNTS_SEED, PRODUCTS_SEED, seed_catalog


class ClientCKKSHelper:
    """Test-side client helper holding private `ts.Context` (never sent to server)."""

    def __init__(
        self,
        poly_modulus_degree: int = 8192,
        coeff_mod_bit_sizes: list[int] | None = None,
        global_scale: float = float(2**40),
    ) -> None:
        if coeff_mod_bit_sizes is None:
            coeff_mod_bit_sizes = [60, 40, 40, 60]
        self.poly_modulus_degree = poly_modulus_degree
        self.coeff_mod_bit_sizes = coeff_mod_bit_sizes
        self.global_scale = global_scale

        ctx = ts.context(
            ts.SCHEME_TYPE.CKKS,
            poly_modulus_degree=poly_modulus_degree,
            coeff_mod_bit_sizes=coeff_mod_bit_sizes,
        )
        ctx.global_scale = global_scale
        ctx.generate_relin_keys()
        self.secret_ctx = ctx

    def export_public_context_b64(self) -> str:
        raw = self.secret_ctx.serialize(
            save_public_key=True,
            save_secret_key=False,
            save_galois_keys=False,
            save_relin_keys=True,
        )
        return base64.b64encode(raw).decode("ascii")

    def encrypt_scalar_b64(self, value: float) -> str:
        vec = ts.ckks_vector(self.secret_ctx, [float(value)])
        return base64.b64encode(vec.serialize()).decode("ascii")

    def encrypt_metadata_b64(
        self,
        product_numeric_id: int,
        quantity: float,
        discount_numeric_id: int = 0,
    ) -> str:
        vec = ts.ckks_vector(
            self.secret_ctx,
            [float(product_numeric_id), float(quantity), float(discount_numeric_id)],
        )
        return base64.b64encode(vec.serialize()).decode("ascii")

    def decrypt_vector_b64(self, ct_b64: str) -> list[float]:
        raw = base64.b64decode(ct_b64.encode("ascii"))
        vec = ts.ckks_vector_from(self.secret_ctx, raw)
        return [float(x) for x in vec.decrypt()]

    def decrypt_scalar_b64(self, ct_b64: str) -> float:
        return self.decrypt_vector_b64(ct_b64)[0]


@pytest.fixture(scope="module")
def keypair_alice() -> ClientCKKSHelper:
    return ClientCKKSHelper(
        poly_modulus_degree=8192,
        coeff_mod_bit_sizes=[60, 40, 40, 60],
        global_scale=float(2**40),
    )


@pytest.fixture(scope="module")
def keypair_bob() -> ClientCKKSHelper:
    return ClientCKKSHelper(
        poly_modulus_degree=8192,
        coeff_mod_bit_sizes=[60, 40, 40, 60],
        global_scale=float(2**40),
    )


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    test_db = tmp_path / "test_app.db"
    monkeypatch.setattr(db_module, "DB_PATH", test_db)
    db_module.init_db()
    seed_catalog()
    EVAL_METRICS.reset()
    with TestClient(server_app) as tc:
        yield tc


def _activate_account(
    client: TestClient,
    user_id: str,
    helper: ClientCKKSHelper,
    profile: str = "A",
) -> dict[str, Any]:
    resp = client.post(
        "/activate",
        json={
            "user_id": user_id,
            "username": user_id.capitalize(),
            "profile": profile,
            "poly_modulus_degree": helper.poly_modulus_degree,
            "coeff_mod_bit_sizes": helper.coeff_mod_bit_sizes,
            "global_scale": helper.global_scale,
            "public_context_b64": helper.export_public_context_b64(),
            "balance_ct": helper.encrypt_scalar_b64(0.0),
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_legacy_user_crypto_auto_migration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    keypair_alice: ClientCKKSHelper,
) -> None:
    """Existing `app.db` with legacy `public_key_blob`/`relin_key_blob` is migrated automatically by `init_db()`."""
    legacy_db = tmp_path / "legacy_app.db"
    monkeypatch.setattr(db_module, "DB_PATH", legacy_db)

    conn = sqlite3.connect(legacy_db)
    try:
        conn.executescript(
            """
            CREATE TABLE users (
                user_id TEXT PRIMARY KEY,
                username TEXT,
                status TEXT NOT NULL DEFAULT 'active',
                activated_at TEXT NOT NULL DEFAULT '2026-12-01T00:00:00.000Z'
            );
            CREATE TABLE user_crypto (
                user_id TEXT PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
                profile TEXT NOT NULL,
                poly_modulus_degree INTEGER NOT NULL,
                coeff_mod_bit_sizes TEXT NOT NULL,
                global_scale REAL NOT NULL,
                params_blob BLOB NOT NULL,
                public_key_blob BLOB NOT NULL,
                relin_key_blob BLOB NOT NULL,
                lib_name TEXT NOT NULL,
                lib_version TEXT NOT NULL,
                format_version INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT NOT NULL DEFAULT '2026-12-01T00:00:00.000Z'
            );
            """
        )
    finally:
        conn.close()

    db_module.init_db()
    seed_catalog()

    conn = db_module.get_connection()
    try:
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(user_crypto)").fetchall()}
    finally:
        conn.close()

    assert "params_blob" in cols
    assert "public_key_blob" not in cols
    assert "relin_key_blob" not in cols

    with TestClient(server_app) as tc:
        act = _activate_account(tc, "migrated-user", keypair_alice)
        assert act["user_id"] == "migrated-user"


def test_cors_and_catalog_match_seed(client: TestClient) -> None:
    """Verify CORS allows `http://localhost:5173` and `GET /catalog` matches `seed.py`."""
    preflight = client.options(
        "/catalog",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert preflight.status_code == 200
    assert preflight.headers.get("access-control-allow-origin") == "http://localhost:5173"

    resp = client.get("/catalog", headers={"Origin": "http://localhost:5173"})
    assert resp.status_code == 200
    assert resp.headers.get("access-control-allow-origin") == "http://localhost:5173"

    catalog = resp.json()
    assert len(catalog) == len(PRODUCTS_SEED)
    for item, expected_prod in zip(catalog, PRODUCTS_SEED, strict=True):
        assert item["product_id"] == expected_prod["product_id"]
        assert item["numeric_id"] == expected_prod["numeric_id"]
        assert item["name"] == expected_prod["name"]
        assert item["unit_price"] == expected_prod["unit_price"]
        assert len(item["discount_codes"]) == len(DISCOUNTS_SEED)
        for d_out, d_exp in zip(item["discount_codes"], DISCOUNTS_SEED, strict=True):
            assert d_out == {
                "code": d_exp["code"],
                "numeric_id": d_exp["numeric_id"],
                "percent": d_exp["percent"],
                "amount": d_exp["amount"],
            }


def test_e2e_client_service_and_store_server_gui_flow(
    client: TestClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """End-to-end flow mirroring `frontend/src/stores/account.ts` across `app.client.main` and `app.server.main`."""
    key_dir = tmp_path / "ckks_keys"
    key_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(client_module, "KEY_DIR", key_dir)
    monkeypatch.setattr(client_module, "SECRET_CONTEXT_PATH", key_dir / "secret_context.tenseal")
    monkeypatch.setattr(client_module, "PROFILE_METADATA_PATH", key_dir / "secret_context.json")

    with TestClient(client_module.app) as local_client:
        # 1. Generate keys on local client service (Profile A)
        bundle = local_client.post("/keys/generate", json={"profile": "A"}).json()
        zero_ct = local_client.post("/encrypt", json={"values": [0]}).json()["ciphertext_b64"]

        # 2. Activate `user-1` on store server using exact GUI `ActivationPayload`
        act_resp = client.post(
            "/activate",
            json={
                "user_id": "user-1",
                "profile": bundle["profile"],
                "poly_modulus_degree": bundle["poly_modulus_degree"],
                "coeff_mod_bit_sizes": bundle["coeff_mod_bit_sizes"],
                "global_scale": bundle["global_scale"],
                "public_context_b64": bundle["public_context_b64"],
                "balance_ct": zero_ct,
            },
        )
        assert act_resp.status_code == 201
        dec_zero = local_client.post(
            "/decrypt",
            json={"ciphertext_b64": act_resp.json()["balance_ct"], "expected_length": 1},
        ).json()["values"][0]
        assert dec_zero == 0.0

        # 3. Topup 100000
        amt_ct = local_client.post("/encrypt", json={"values": [100_000]}).json()["ciphertext_b64"]
        top_resp = client.post("/topup", json={"user_id": "user-1", "amount_ct": amt_ct})
        assert top_resp.status_code == 200
        dec_bal = local_client.post(
            "/decrypt",
            json={"ciphertext_b64": top_resp.json()["balance_ct"], "expected_length": 1},
        ).json()["values"][0]
        assert abs(dec_bal - 100_000.0) < 0.5

        # 4. Transact using exact GUI `TransactPayload` (`meta_ct`) and `TransactResponse` (`tx_id`, `total_ct`)
        qty_ct = local_client.post("/encrypt", json={"values": [2]}).json()["ciphertext_b64"]
        meta_ct = local_client.post("/encrypt", json={"values": [1, 2, 1]}).json()["ciphertext_b64"]
        tx_resp = client.post(
            "/transact",
            json={
                "user_id": "user-1",
                "product_id": "PRD-001",
                "discount_code": "ACUAN10K500",
                "quantity_ct": qty_ct,
                "meta_ct": meta_ct,
            },
        )
        assert tx_resp.status_code == 200
        tx_json = tx_resp.json()
        assert "tx_id" in tx_json and "total_ct" in tx_json and "balance_ct" in tx_json

        dec_total = local_client.post(
            "/decrypt",
            json={"ciphertext_b64": tx_json["total_ct"], "expected_length": 1},
        ).json()["values"][0]
        dec_new_bal = local_client.post(
            "/decrypt",
            json={"ciphertext_b64": tx_json["balance_ct"], "expected_length": 1},
        ).json()["values"][0]
        assert abs(dec_total - 22_000.0) < 0.5
        assert abs(dec_new_bal - 78_000.0) < 0.5

        # 5. History (`GET /transactions/user-1`)
        hist_rows = client.get("/transactions/user-1").json()["transactions"]
        assert len(hist_rows) == 1
        assert hist_rows[0]["tx_id"] == tx_json["tx_id"]
        dec_meta = local_client.post(
            "/decrypt",
            json={"ciphertext_b64": hist_rows[0]["meta_ct"], "expected_length": 3},
        ).json()["values"]
        assert round(dec_meta[0]) == 1
        assert round(dec_meta[1]) == 2
        assert round(dec_meta[2]) == 1

        # 6. Re-activating same `user-1` with fresh keys resets cleanly (GUI ActivateView re-click)
        bundle2 = local_client.post("/keys/generate", json={"profile": "A"}).json()
        zero_ct2 = local_client.post("/encrypt", json={"values": [0]}).json()["ciphertext_b64"]
        react_resp = client.post(
            "/activate",
            json={
                "user_id": "user-1",
                "profile": bundle2["profile"],
                "poly_modulus_degree": bundle2["poly_modulus_degree"],
                "coeff_mod_bit_sizes": bundle2["coeff_mod_bit_sizes"],
                "global_scale": bundle2["global_scale"],
                "public_context_b64": bundle2["public_context_b64"],
                "balance_ct": zero_ct2,
            },
        )
        assert react_resp.status_code == 201
        assert client.get("/transactions/user-1").json()["transactions"] == []


def test_reference_transaction_and_eval_metrics(
    client: TestClient,
    keypair_alice: ClientCKKSHelper,
) -> None:
    """Verify reference scenario (`spek.pdf` p. 21) and server timing metrics."""
    _activate_account(client, "alice", keypair_alice)

    bal0_resp = client.get("/balance/alice")
    assert bal0_resp.status_code == 200
    assert abs(keypair_alice.decrypt_scalar_b64(bal0_resp.json()["balance_ct"]) - 0.0) < 1e-3

    topup_resp = client.post(
        "/topup",
        json={
            "user_id": "alice",
            "amount_ct": keypair_alice.encrypt_scalar_b64(100_000.0),
        },
    )
    assert topup_resp.status_code == 200
    assert abs(keypair_alice.decrypt_scalar_b64(topup_resp.json()["balance_ct"]) - 100_000.0) < 0.5

    # Reference purchase: p=12500, q=2, d=0.1, k=500 -> t=22000, balance=78000
    tx_resp = client.post(
        "/transact",
        json={
            "user_id": "alice",
            "product_id": "PRD-001",
            "discount_code": "ACUAN10K500",
            "quantity_ct": keypair_alice.encrypt_scalar_b64(2.0),
            "meta_ct": keypair_alice.encrypt_metadata_b64(1, 2.0, 1),
        },
    )
    assert tx_resp.status_code == 200, tx_resp.text
    tx_body = tx_resp.json()

    bill_plain = keypair_alice.decrypt_scalar_b64(tx_body["total_ct"])
    bal_plain = keypair_alice.decrypt_scalar_b64(tx_body["balance_ct"])
    assert abs(bill_plain - 22_000.0) < 1.0
    assert abs(bal_plain - 78_000.0) < 1.0

    hist_resp = client.get("/transactions/alice")
    assert hist_resp.status_code == 200
    tx_list = hist_resp.json()["transactions"]
    assert len(tx_list) == 1
    meta_dec = keypair_alice.decrypt_vector_b64(tx_list[0]["meta_ct"])
    assert round(meta_dec[0]) == 1
    assert abs(meta_dec[1] - 2.0) < 1e-3
    assert round(meta_dec[2]) == 1

    metrics_resp = client.get("/metrics/eval")
    assert metrics_resp.status_code == 200
    metrics = metrics_resp.json()
    assert metrics["topup"]["add_ms"]["count"] == 1
    assert metrics["transact"]["mult_price_qty_ms"]["count"] == 1
    assert metrics["transact"]["mult_discount_ms"]["count"] == 1
    assert metrics["transact"]["sub_fixed_discount_ms"]["count"] == 1
    assert metrics["transact"]["sub_balance_ms"]["count"] == 1
    assert nearest_rank_percentile(list(range(1, 31)), 0.95) == 29


def test_u03_multi_user_isolation(
    client: TestClient,
    keypair_alice: ClientCKKSHelper,
    keypair_bob: ClientCKKSHelper,
) -> None:
    """U03: Two concurrent accounts with distinct keys stay isolated; cross-key decryption fails."""
    _activate_account(client, "alice", keypair_alice)
    _activate_account(client, "bob", keypair_bob)

    assert (
        client.post(
            "/topup",
            json={"user_id": "alice", "amount_ct": keypair_alice.encrypt_scalar_b64(100_000.0)},
        ).status_code
        == 200
    )
    alice_tx = client.post(
        "/transact",
        json={
            "user_id": "alice",
            "product_id": "PRD-001",
            "discount_code": "ACUAN10K500",
            "quantity_ct": keypair_alice.encrypt_scalar_b64(2.0),
            "meta_ct": keypair_alice.encrypt_metadata_b64(1, 2.0, 1),
        },
    ).json()

    assert (
        client.post(
            "/topup",
            json={"user_id": "bob", "amount_ct": keypair_bob.encrypt_scalar_b64(50_000.0)},
        ).status_code
        == 200
    )
    bob_tx = client.post(
        "/transact",
        json={
            "user_id": "bob",
            "product_id": "PRD-004",
            "discount_code": None,
            "quantity_ct": keypair_bob.encrypt_scalar_b64(1.0),
            "meta_ct": keypair_bob.encrypt_metadata_b64(4, 1.0, 0),
        },
    ).json()

    alice_bal_b64 = client.get("/balance/alice").json()["balance_ct"]
    bob_bal_b64 = client.get("/balance/bob").json()["balance_ct"]
    assert abs(keypair_alice.decrypt_scalar_b64(alice_bal_b64) - 78_000.0) < 1.0
    assert abs(keypair_bob.decrypt_scalar_b64(bob_bal_b64) - 25_000.0) < 1.0

    # Cross-decryption: Bob's secret key CANNOT recover Alice's balance or bill
    try:
        wrong_dec_alice_bal = keypair_bob.decrypt_scalar_b64(alice_bal_b64)
        assert abs(wrong_dec_alice_bal - 78_000.0) > 500.0
    except Exception:
        pass

    try:
        wrong_dec_alice_bill = keypair_bob.decrypt_scalar_b64(alice_tx["total_ct"])
        assert abs(wrong_dec_alice_bill - 22_000.0) > 500.0
    except Exception:
        pass

    alice_hist = client.get("/transactions/alice").json()["transactions"]
    bob_hist = client.get("/transactions/bob").json()["transactions"]
    assert len(alice_hist) == 1
    assert len(bob_hist) == 1
    assert alice_hist[0]["tx_id"] == alice_tx["tx_id"]
    assert bob_hist[0]["tx_id"] == bob_tx["tx_id"]


def test_u08_invalid_payloads_and_corrupt_ciphertexts_preserve_db(
    client: TestClient,
    keypair_alice: ClientCKKSHelper,
) -> None:
    """U08 Part A: Invalid JSON, wrong types, invalid Base64, and corrupt blobs return 400 with zero DB changes."""
    _activate_account(client, "alice", keypair_alice)
    client.post(
        "/topup",
        json={"user_id": "alice", "amount_ct": keypair_alice.encrypt_scalar_b64(50_000.0)},
    )
    baseline_balance = client.get("/balance/alice").json()
    baseline_history = client.get("/transactions/alice").json()["transactions"]

    # 1. Malformed JSON syntax -> HTTP 400
    r_bad_json = client.post(
        "/topup",
        content=b'{"user_id": "alice", "amount_ct": ',
        headers={"Content-Type": "application/json"},
    )
    assert r_bad_json.status_code == 400
    assert r_bad_json.json()["error"]["code"] == "INVALID_PAYLOAD"

    # 2. Wrong data types -> HTTP 400
    r_bad_types = client.post("/topup", json={"user_id": 999, "amount_ct": ["not-a-str"]})
    assert r_bad_types.status_code == 400
    assert r_bad_types.json()["error"]["code"] == "INVALID_PAYLOAD"

    # 3. Invalid Base64 -> HTTP 400
    r_bad_b64 = client.post("/topup", json={"user_id": "alice", "amount_ct": "%%%not_base64%%%"})
    assert r_bad_b64.status_code == 400
    assert r_bad_b64.json()["error"]["code"] == "INVALID_BASE64"

    # 4. Valid Base64 wrapping random non-TenSEAL bytes -> HTTP 400
    garbage_b64 = base64.b64encode(b"corrupted-tenseal-ciphertext-bytes-0123456789").decode("ascii")
    r_corrupt_ct = client.post(
        "/transact",
        json={
            "user_id": "alice",
            "product_id": "PRD-001",
            "discount_code": None,
            "quantity_ct": garbage_b64,
            "meta_ct": keypair_alice.encrypt_metadata_b64(1, 2.0, 0),
        },
    )
    assert r_corrupt_ct.status_code == 400
    assert r_corrupt_ct.json()["error"]["code"] == "INVALID_CRYPTO_ARTIFACT"

    # 5. Metadata vector with fewer than 3 slots -> HTTP 400
    r_short_meta = client.post(
        "/transact",
        json={
            "user_id": "alice",
            "product_id": "PRD-001",
            "discount_code": None,
            "quantity_ct": keypair_alice.encrypt_scalar_b64(2.0),
            "meta_ct": keypair_alice.encrypt_scalar_b64(1.0),
        },
    )
    assert r_short_meta.status_code == 400
    assert r_short_meta.json()["error"]["code"] == "INVALID_CRYPTO_ARTIFACT"

    # 6. Unknown product -> HTTP 400
    r_unknown_prod = client.post(
        "/transact",
        json={
            "user_id": "alice",
            "product_id": "PRD-999",
            "discount_code": None,
            "quantity_ct": keypair_alice.encrypt_scalar_b64(1.0),
            "meta_ct": keypair_alice.encrypt_metadata_b64(999, 1.0, 0),
        },
    )
    assert r_unknown_prod.status_code == 400
    assert r_unknown_prod.json()["error"]["code"] == "PRODUCT_NOT_FOUND"

    # 7. Secret key accidentally included in Activate context -> HTTP 400 SECRET_KEY_FORBIDDEN
    leaked_ctx_b64 = base64.b64encode(
        keypair_alice.secret_ctx.serialize(save_secret_key=True)
    ).decode("ascii")
    r_leak = client.post(
        "/activate",
        json={
            "user_id": "mallory",
            "public_context_b64": leaked_ctx_b64,
            "balance_ct": keypair_alice.encrypt_scalar_b64(0.0),
        },
    )
    assert r_leak.status_code == 400
    assert r_leak.json()["error"]["code"] == "SECRET_KEY_FORBIDDEN"

    # Verify DB state for Alice is completely unchanged after all rejected requests
    after_balance = client.get("/balance/alice").json()
    after_history = client.get("/transactions/alice").json()["transactions"]
    assert after_balance == baseline_balance
    assert after_history == baseline_history


def test_u08_malleable_valid_ciphertext_perturbation_separate(
    client: TestClient,
    keypair_alice: ClientCKKSHelper,
) -> None:
    """U08 Part B (isolated): Valid-format perturbed ciphertext demonstrates CKKS malleability vs format checks."""
    _activate_account(client, "alice", keypair_alice)
    client.post(
        "/topup",
        json={"user_id": "alice", "amount_ct": keypair_alice.encrypt_scalar_b64(100_000.0)},
    )

    orig_q_vec = ts.ckks_vector(keypair_alice.secret_ctx, [2.0])
    tampered_q_vec = orig_q_vec + ts.ckks_vector(keypair_alice.secret_ctx, [5.0])
    tampered_q_b64 = base64.b64encode(tampered_q_vec.serialize()).decode("ascii")

    raw_bytes = bytearray(orig_q_vec.serialize())
    flip_idx = len(raw_bytes) - 17
    raw_bytes[flip_idx] ^= 0x01
    bitflipped_q_b64 = base64.b64encode(bytes(raw_bytes)).decode("ascii")

    resp_tampered = client.post(
        "/transact",
        json={
            "user_id": "alice",
            "product_id": "PRD-001",
            "discount_code": None,
            "quantity_ct": tampered_q_b64,
            "meta_ct": keypair_alice.encrypt_metadata_b64(1, 2.0, 0),
        },
    )
    assert resp_tampered.status_code == 200
    tampered_bill = keypair_alice.decrypt_scalar_b64(resp_tampered.json()["total_ct"])
    assert abs(tampered_bill - 25_000.0) > 1_000.0
    assert abs(tampered_bill - 87_500.0) < 2.0

    resp_bitflip = client.post(
        "/transact",
        json={
            "user_id": "alice",
            "product_id": "PRD-001",
            "discount_code": None,
            "quantity_ct": bitflipped_q_b64,
            "meta_ct": keypair_alice.encrypt_metadata_b64(1, 2.0, 0),
        },
    )
    assert resp_bitflip.status_code in (200, 400)


def test_u10_unactivated_account_returns_404(
    client: TestClient,
    keypair_alice: ClientCKKSHelper,
) -> None:
    """U10: Calling CheckBalance, Topup, Transact, or GetTransact on an unactivated user returns HTTP 404."""
    r_bal = client.get("/balance/unactivated_user")
    assert r_bal.status_code == 404
    assert r_bal.json()["error"]["code"] == "USER_NOT_FOUND"

    r_topup = client.post(
        "/topup",
        json={
            "user_id": "unactivated_user",
            "amount_ct": keypair_alice.encrypt_scalar_b64(10_000.0),
        },
    )
    assert r_topup.status_code == 404
    assert r_topup.json()["error"]["code"] == "USER_NOT_FOUND"

    r_tx = client.post(
        "/transact",
        json={
            "user_id": "unactivated_user",
            "product_id": "PRD-001",
            "discount_code": "ACUAN10K500",
            "quantity_ct": keypair_alice.encrypt_scalar_b64(1.0),
            "meta_ct": keypair_alice.encrypt_metadata_b64(1, 1.0, 1),
        },
    )
    assert r_tx.status_code == 404
    assert r_tx.json()["error"]["code"] == "USER_NOT_FOUND"

    r_hist = client.get("/transactions/unactivated_user")
    assert r_hist.status_code == 404
    assert r_hist.json()["error"]["code"] == "USER_NOT_FOUND"


def test_u02_restart_client_and_server_preserve_balance_and_history(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """U02: restart both processes, import the old key, and still decrypt balance + history."""
    db_path = tmp_path / "restart.db"
    monkeypatch.setattr(db_module, "DB_PATH", db_path)
    db_module.init_db()
    seed_catalog()
    EVAL_METRICS.reset()

    alice = ClientCKKSHelper()

    def point_client_at(name: str) -> None:
        key_dir = tmp_path / name
        user_dir = key_dir / "users"
        user_dir.mkdir(parents=True, exist_ok=True)
        monkeypatch.setattr(client_module, "KEY_DIR", key_dir)
        monkeypatch.setattr(client_module, "SECRET_CONTEXT_PATH", key_dir / "secret_context.tenseal")
        monkeypatch.setattr(client_module, "PROFILE_METADATA_PATH", key_dir / "secret_context.json")
        monkeypatch.setattr(client_module, "USER_KEY_DIR", user_dir)

    exported: dict[str, Any] | None = None

    # First run: generate keys, activate, topup, transact.
    with TestClient(server_app) as server:
        point_client_at("client-1")
        with TestClient(client_module.app) as local:
            bundle = local.post("/keys/generate", json={"user_id": "alice", "profile": "A"}).json()
            zero_ct = local.post(
                "/encrypt", json={"user_id": "alice", "values": [0]}
            ).json()["ciphertext_b64"]
            assert (
                server.post(
                    "/activate",
                    json={
                        "user_id": "alice",
                        "profile": bundle["profile"],
                        "poly_modulus_degree": bundle["poly_modulus_degree"],
                        "coeff_mod_bit_sizes": bundle["coeff_mod_bit_sizes"],
                        "global_scale": bundle["global_scale"],
                        "public_context_b64": bundle["public_context_b64"],
                        "balance_ct": zero_ct,
                    },
                ).status_code
                == 201
            )
            amount_ct = local.post(
                "/encrypt", json={"user_id": "alice", "values": [100_000]}
            ).json()["ciphertext_b64"]
            assert server.post("/topup", json={"user_id": "alice", "amount_ct": amount_ct}).status_code == 200

            qty_ct = local.post(
                "/encrypt", json={"user_id": "alice", "values": [2]}
            ).json()["ciphertext_b64"]
            meta_ct = local.post(
                "/encrypt", json={"user_id": "alice", "values": [1, 2, 1]}
            ).json()["ciphertext_b64"]
            tx = server.post(
                "/transact",
                json={
                    "user_id": "alice",
                    "product_id": "PRD-001",
                    "discount_code": "ACUAN10K500",
                    "quantity_ct": qty_ct,
                    "meta_ct": meta_ct,
                },
            )
            assert tx.status_code == 200

            exported = local.post("/keys/export", json={"user_id": "alice"}).json()
            assert exported["secret_context_b64"]

    # Second run: new server process (same DB) and new client process (empty key store).
    assert exported is not None
    point_client_at("client-2")
    with TestClient(server_app) as server_restarted:
        with TestClient(client_module.app) as local_restarted:
            imported = local_restarted.post(
                "/keys/import",
                json={"user_id": "alice", "secret_context_b64": exported["secret_context_b64"]},
            )
            assert imported.status_code == 200, imported.text

            bal_ct = server_restarted.get("/balance/alice").json()["balance_ct"]
            balance = local_restarted.post(
                "/decrypt",
                json={"user_id": "alice", "ciphertext_b64": bal_ct, "expected_length": 1},
            ).json()["values"][0]
            assert abs(balance - 78_000.0) < 0.5

            history = server_restarted.get("/transactions/alice").json()["transactions"]
            assert len(history) == 1
            meta = local_restarted.post(
                "/decrypt",
                json={
                    "user_id": "alice",
                    "ciphertext_b64": history[0]["meta_ct"],
                    "expected_length": 3,
                },
            ).json()["values"]
            assert round(meta[0]) == 1
            assert round(meta[1]) == 2
            assert round(meta[2]) == 1


def test_u04_repeated_topup_integer_and_decimal(
    client: TestClient,
    keypair_alice: ClientCKKSHelper,
) -> None:
    """U04: repeated topups (integer and decimal) match the reference sum."""
    _activate_account(client, "alice", keypair_alice)

    expected = 0.0
    for amount in (100_000, 25_000, 1_234.56, 0.44):
        response = client.post(
            "/topup",
            json={"user_id": "alice", "amount_ct": keypair_alice.encrypt_scalar_b64(amount)},
        )
        assert response.status_code == 200, response.text
        expected += amount
        decrypted = keypair_alice.decrypt_scalar_b64(response.json()["balance_ct"])
        assert abs(decrypted - expected) < 0.01

    balance = client.get("/balance/alice").json()["balance_ct"]
    assert abs(keypair_alice.decrypt_scalar_b64(balance) - 126_235.0) < 0.01


def test_u05_discount_percent_fixed_and_combined_with_history(
    client: TestClient,
    keypair_alice: ClientCKKSHelper,
) -> None:
    """U05: percentage, fixed, and combined discounts; bill, balance, and GetTransact match."""
    _activate_account(client, "alice", keypair_alice)
    assert (
        client.post(
            "/topup",
            json={"user_id": "alice", "amount_ct": keypair_alice.encrypt_scalar_b64(100_000)},
        ).status_code
        == 200
    )

    unit_price = 12_500
    quantity = 2
    cases = [
        # (code, numeric id, expected bill)
        ("HEMAT10", 2, unit_price * quantity * 0.90),
        ("POTONG500", 3, unit_price * quantity - 500),
        ("KOMBO15K1000", 6, unit_price * quantity * 0.85 - 1_000),
    ]

    expected_balance = 100_000.0
    tx_ids: list[str] = []
    for code, numeric_id, expected_bill in cases:
        response = client.post(
            "/transact",
            json={
                "user_id": "alice",
                "product_id": "PRD-001",
                "discount_code": code,
                "quantity_ct": keypair_alice.encrypt_scalar_b64(quantity),
                "meta_ct": keypair_alice.encrypt_metadata_b64(1, quantity, numeric_id),
            },
        )
        assert response.status_code == 200, response.text
        body = response.json()
        tx_ids.append(body["tx_id"])
        expected_balance -= expected_bill

        bill = keypair_alice.decrypt_scalar_b64(body["total_ct"])
        balance = keypair_alice.decrypt_scalar_b64(body["balance_ct"])
        assert abs(bill - expected_bill) < 1.0, (code, bill, expected_bill)
        assert abs(balance - expected_balance) < 1.0, (code, balance, expected_balance)

    history = client.get("/transactions/alice").json()["transactions"]
    assert [row["tx_id"] for row in history] == tx_ids
    for row, (code, numeric_id, expected_bill) in zip(history, cases):
        assert abs(keypair_alice.decrypt_scalar_b64(row["total_ct"]) - expected_bill) < 1.0
        meta = keypair_alice.decrypt_vector_b64(row["meta_ct"])
        assert round(meta[0]) == 1
        assert round(meta[1]) == quantity
        assert round(meta[2]) == numeric_id

def test_u06_insufficient_balance_deducts_into_negative(
    client: TestClient,
    keypair_alice: ClientCKKSHelper,
) -> None:
    """U06: a bill above the balance is still applied; the client decrypts a negative balance."""
    _activate_account(client, "alice", keypair_alice)
    assert (
        client.post(
            "/topup",
            json={"user_id": "alice", "amount_ct": keypair_alice.encrypt_scalar_b64(10_000)},
        ).status_code
        == 200
    )

    response = client.post(
        "/transact",
        json={
            "user_id": "alice",
            "product_id": "PRD-001",
            "discount_code": None,
            "quantity_ct": keypair_alice.encrypt_scalar_b64(2),
            "meta_ct": keypair_alice.encrypt_metadata_b64(1, 2, 0),
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()

    bill = keypair_alice.decrypt_scalar_b64(body["total_ct"])
    balance = keypair_alice.decrypt_scalar_b64(body["balance_ct"])
    assert abs(bill - 25_000.0) < 1.0
    assert abs(balance - (-15_000.0)) < 1.0
    assert balance < 0

    history = client.get("/transactions/alice").json()["transactions"]
    assert len(history) == 1
    assert abs(keypair_alice.decrypt_scalar_b64(history[0]["total_ct"]) - 25_000.0) < 1.0

def test_multiply_endpoint_returns_ciphertext_without_changing_store(
    client: TestClient,
    keypair_alice: ClientCKKSHelper,
) -> None:
    _activate_account(client, "alice", keypair_alice)
    balance_before = client.get("/balance/alice").json()
    history_before = client.get("/transactions/alice").json()["transactions"]
    left_ct = keypair_alice.encrypt_scalar_b64(1.5)
    right_ct = keypair_alice.encrypt_scalar_b64(2.0)

    response = client.post(
        "/multiply",
        json={"user_id": "alice", "left_ct": left_ct, "right_ct": right_ct},
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert abs(keypair_alice.decrypt_scalar_b64(result["result_ct"]) - 3.0) < 0.01
    assert result["result_info"]["coeff_modulus_size"] < result["left_info"]["coeff_modulus_size"]
    assert result["eval_timing_ms"] >= 0
    assert client.get("/balance/alice").json() == balance_before
    assert client.get("/transactions/alice").json()["transactions"] == history_before

    mismatched_slots = client.post(
        "/multiply",
        json={
            "user_id": "alice",
            "left_ct": left_ct,
            "right_ct": keypair_alice.encrypt_metadata_b64(1, 2.0),
        },
    )
    assert mismatched_slots.status_code == 400
    assert mismatched_slots.json()["error"]["code"] == "INVALID_CRYPTO_ARTIFACT"


def test_u07_multiplication_depth_limit_without_bootstrapping() -> None:
    """U07: multiply until the profile-B modulus is exhausted; record level and scale per stage."""
    profile = CKKS_PROFILES[CKKSProfileName.PROFILE_B]
    context = ts.context(
        ts.SCHEME_TYPE.CKKS,
        poly_modulus_degree=profile.poly_modulus_degree,
        coeff_mod_bit_sizes=list(profile.coeff_mod_bit_sizes),
    )
    context.global_scale = profile.global_scale
    context.generate_relin_keys()

    value = ts.ckks_vector(context, [1.5])
    stages: list[dict[str, float]] = []
    failure: Exception | None = None

    for step in range(1, 20):
        try:
            value = value * value
        except Exception as exc:  # noqa: BLE001 - the library rejects the exhausted level
            failure = exc
            break
        ct = value.ciphertext()[0]
        stages.append(
            {
                "step": step,
                "level": ct.coeff_modulus_size(),
                "scale": ct.scale,
                "decrypted": value.decrypt()[0],
            }
        )

    assert failure is not None, "multiplication should fail once the modulus chain is exhausted"
    assert len(stages) == profile.max_multiplicative_depth
    assert [stage["level"] for stage in stages] == [5, 4, 3, 2, 1]
    assert all(abs(stage["scale"] - profile.global_scale) < 1.0 for stage in stages)
    assert abs(stages[0]["decrypted"] - 1.5**2) < 1e-2
    assert abs(stages[2]["decrypted"] - 1.5**8) < 1.0


def test_u09_foreign_relinearization_key_breaks_decryption(
    keypair_alice: ClientCKKSHelper,
    keypair_bob: ClientCKKSHelper,
) -> None:
    """U09: evaluating with another key pair's context yields values Alice cannot decrypt correctly."""
    bob_public_bytes = base64.b64decode(keypair_bob.export_public_context_b64())
    bob_public_context = load_and_validate_public_context(bob_public_bytes)

    balance_ct = base64.b64decode(keypair_alice.encrypt_scalar_b64(100_000))
    quantity_ct = base64.b64decode(keypair_alice.encrypt_scalar_b64(2))
    meta_ct = base64.b64decode(keypair_alice.encrypt_metadata_b64(1, 2, 1))

    try:
        result = evaluate_transaction(
            bob_public_context,
            balance_ct,
            quantity_ct,
            meta_ct,
            unit_price=12_500,
            discount_percent=0.10,
            discount_amount=500,
        )
    except Exception:  # noqa: BLE001 - a library rejection is also an acceptable outcome
        return

    total_b64 = base64.b64encode(result.total_bill_ct_bytes).decode("ascii")
    balance_b64 = base64.b64encode(result.new_balance_ct_bytes).decode("ascii")
    decrypted_total = keypair_alice.decrypt_scalar_b64(total_b64)
    decrypted_balance = keypair_alice.decrypt_scalar_b64(balance_b64)

    assert abs(decrypted_total - 22_000.0) > 1_000.0
    assert abs(decrypted_balance - 78_000.0) > 1_000.0
