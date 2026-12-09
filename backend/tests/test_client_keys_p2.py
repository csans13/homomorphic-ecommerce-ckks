"""U02/U03 evidence at the client-service level: per-user key slots and secret-key export/import.

These tests run the client crypto service in-process against a temporary key
directory, so they never touch `backend/data/ckks_keys`.
"""

from __future__ import annotations

import base64
import math
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.client.main as client_main


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> TestClient:
    key_dir = tmp_path / "ckks_keys"
    user_dir = key_dir / "users"
    job_dir = key_dir / "keygen-jobs"
    user_dir.mkdir(parents=True)
    job_dir.mkdir(parents=True)
    monkeypatch.setattr(client_main, "KEY_DIR", key_dir)
    monkeypatch.setattr(client_main, "SECRET_CONTEXT_PATH", key_dir / "secret_context.tenseal")
    monkeypatch.setattr(client_main, "PROFILE_METADATA_PATH", key_dir / "secret_context.json")
    monkeypatch.setattr(client_main, "USER_KEY_DIR", user_dir)
    monkeypatch.setattr(client_main, "KEYGEN_JOB_DIR", job_dir)
    return TestClient(client_main.app)

def _generate(client: TestClient, user_id: str | None) -> dict:
    body: dict[str, object] = {"profile": "A"}
    if user_id is not None:
        body["user_id"] = user_id
    response = client.post("/keys/generate", json=body)
    assert response.status_code == 200, response.text
    return response.json()

def _encrypt(client: TestClient, user_id: str | None, values: list[float]) -> str:
    response = client.post("/encrypt", json={"values": values, "user_id": user_id})
    assert response.status_code == 200, response.text
    return response.json()["ciphertext_b64"]

def _decrypt(client: TestClient, user_id: str | None, ct: str) -> list[float]:
    response = client.post(
        "/decrypt",
        json={"ciphertext_b64": ct, "expected_length": 1, "user_id": user_id},
    )
    assert response.status_code == 200, response.text
    return response.json()["values"]

def test_u03_each_user_has_distinct_keys(client: TestClient) -> None:
    alice = _generate(client, "alice")
    bob = _generate(client, "bob")
    assert alice["public_context_b64"] != bob["public_context_b64"]

    ct = _encrypt(client, "alice", [12345.0])
    assert math.isclose(_decrypt(client, "alice", ct)[0], 12345.0, rel_tol=1e-9)

    # Decrypting Alice's ciphertext with Bob's secret key must not recover the value.
    leak = _decrypt(client, "bob", ct)[0]
    assert not math.isclose(leak, 12345.0, rel_tol=1e-6, abs_tol=1.0)

    slots = {slot["user_id"] for slot in client.get("/keys/list").json()}
    assert {"alice", "bob"} <= slots

def test_u02_export_then_import_restores_the_same_secret_key(client: TestClient) -> None:
    _generate(client, "alice")
    ct = _encrypt(client, "alice", [777.5])

    exported = client.post("/keys/export", json={"user_id": "alice"}).json()
    assert exported["user_id"] == "alice"
    raw = base64.b64decode(exported["secret_context_b64"], validate=True)
    assert raw, "exported secret context must not be empty"

    imported = client.post(
        "/keys/import",
        json={"user_id": "laptop-2", "secret_context_b64": exported["secret_context_b64"]},
    )
    assert imported.status_code == 200, imported.text
    assert imported.json()["profile"] == "A"

    # The restored slot must decrypt ciphertexts produced by the original key.
    assert math.isclose(_decrypt(client, "laptop-2", ct)[0], 777.5, rel_tol=1e-9)

def test_u02_import_rejects_non_secret_context(client: TestClient) -> None:
    public = _generate(client, "alice")["public_context_b64"]
    response = client.post(
        "/keys/import",
        json={"user_id": "bob", "secret_context_b64": public},
    )
    # A public context carries no secret key, so it cannot restore a decryptable slot.
    assert response.status_code == 422
    assert "secret key" in response.json()["detail"].lower()

def test_legacy_single_slot_still_works_without_user_id(client: TestClient) -> None:
    bundle = _generate(client, None)
    assert bundle["profile"] == "A"
    ct = _encrypt(client, None, [42.0])
    assert math.isclose(_decrypt(client, None, ct)[0], 42.0, rel_tol=1e-9)
    assert client.get("/keys/public").status_code == 200

def test_profile_b_keygen_job_keeps_client_api_responsive(client: TestClient) -> None:
    response = client.post(
        "/keys/generate/jobs",
        json={"user_id": "slow-profile-b", "profile": "B"},
    )
    assert response.status_code == 202, response.text
    job_id = response.json()["job_id"]
    process = client_main._KEYGEN_PROCESSES[job_id]

    try:
        started = time.monotonic()
        assert client.get("/keys/list").status_code == 200
        assert time.monotonic() - started < 3
    finally:
        if process.is_alive():
            process.terminate()
        process.join(timeout=10)

    status = client.get(f"/keys/generate/jobs/{job_id}")
    assert status.status_code == 200, status.text
    assert status.json()["status"] == "failed"

def test_keygen_job_returns_bundle_after_worker_completes(client: TestClient) -> None:
    response = client.post(
        "/keys/generate/jobs",
        json={"user_id": "async-profile-a", "profile": "A"},
    )
    assert response.status_code == 202, response.text
    job_id = response.json()["job_id"]
    deadline = time.monotonic() + 120

    while time.monotonic() < deadline:
        status = client.get(f"/keys/generate/jobs/{job_id}")
        assert status.status_code == 200, status.text
        job = status.json()
        if job["status"] == "failed":
            pytest.fail(job["detail"])
        if job["status"] == "completed":
            break
        time.sleep(0.1)
    else:
        pytest.fail("Key generation job did not finish within 120 seconds.")

    assert job["bundle"]["profile"] == "A"
    assert job["bundle"]["public_context_b64"]
    assert client.get("/keys/list").json()[0]["user_id"] == "async-profile-a"
