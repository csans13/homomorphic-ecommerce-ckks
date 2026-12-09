import base64
import binascii
import hashlib
import json
import logging
import math
import multiprocessing
import os
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Literal, Protocol
from uuid import UUID, uuid4

import tenseal as ts
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from app.config import CKKSProfileConfig, CKKSProfileName, CKKS_PROFILES, settings
from app.crypto import CKKSCryptoEngine

def _build_cors_origins() -> list[str]:
    default_origins = ["http://localhost:5173", "http://127.0.0.1:5173"]
    extra = os.getenv("CORS_ORIGINS", "")
    for item in extra.split(","):
        origin = item.strip()
        if origin and origin not in default_origins:
            default_origins.append(origin)
    return default_origins

app = FastAPI(
    title="CKKS Store Client",
    version="0.1.0",
    description=(
        "Layanan kriptografi sisi client: pembuatan kunci, enkripsi, dan dekripsi CKKS. "
        "Secret key hanya disimpan di proses ini."
    ),
    openapi_tags=[
        {"name": "keys", "description": "Pembuatan, ekspor, impor, dan daftar slot kunci."},
        {"name": "crypto", "description": "Enkripsi dan dekripsi nilai CKKS."},
    ],
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_build_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

logger = logging.getLogger(__name__)

class _ProcessLock(Protocol):
    def acquire(self) -> bool: ...
    def release(self) -> None: ...

KEY_DIR = settings.key_store_path
KEY_DIR.mkdir(parents=True, exist_ok=True)
SECRET_CONTEXT_PATH = KEY_DIR / "secret_context.tenseal"
PROFILE_METADATA_PATH = KEY_DIR / "secret_context.json"
# One secret context per user id. Requests without `user_id` keep using the
# legacy single-slot files above, so existing scripts and tests still work.
USER_KEY_DIR = KEY_DIR / "users"
USER_KEY_DIR.mkdir(parents=True, exist_ok=True)
KEYGEN_JOB_DIR = KEY_DIR / "keygen-jobs"
KEYGEN_JOB_DIR.mkdir(parents=True, exist_ok=True)
_KEYGEN_LOCK = threading.Lock()
_KEYGEN_PROCESSES: dict[str, multiprocessing.Process] = {}
_KEYGEN_JOB_LOCKS: dict[str, _ProcessLock] = {}

class KeyGenConfig(BaseModel):
    user_id: str | None = None
    profile: CKKSProfileName | None = None
    poly_modulus_degree: int | None = Field(default=None, gt=0)
    coeff_mod_bit_sizes: list[int] | None = None
    global_scale: float | None = Field(default=None, gt=0)

class PublicKeyBundle(BaseModel):
    profile: CKKSProfileName
    poly_modulus_degree: int
    coeff_mod_bit_sizes: list[int]
    global_scale: float
    fallback_used: bool
    public_context_b64: str

class KeyGenerationJob(BaseModel):
    job_id: str
    status: Literal["queued", "running", "completed", "failed"]
    stage: str
    detail: str | None = None
    bundle: PublicKeyBundle | None = None


class ExportRequest(BaseModel):
    user_id: str | None = None

class ExportResponse(PublicKeyBundle):
    """Secret context for backup/transfer. Only the client service ever sees it."""

    user_id: str | None = None
    secret_context_b64: str

class ImportRequest(BaseModel):
    user_id: str | None = None
    profile: CKKSProfileName | None = None
    secret_context_b64: str

class KeySlotInfo(BaseModel):
    user_id: str
    profile: CKKSProfileName
    poly_modulus_degree: int

class EncryptRequest(BaseModel):
    values: list[float] = Field(min_length=1)
    user_id: str | None = None

class EncryptResponse(BaseModel):
    ciphertext_b64: str

class DecryptRequest(BaseModel):
    ciphertext_b64: str
    expected_length: int | None = Field(default=None, ge=0)
    user_id: str | None = None

class DecryptResponse(BaseModel):
    values: list[float]
    # Nilai sebelum pembulatan, dipakai untuk menghitung e_abs/e_rel di laporan.
    raw_values: list[float]

def _fallback_for(profile: CKKSProfileName) -> CKKSProfileConfig:
    fallback_name = (
        CKKSProfileName.PROFILE_B
        if profile == CKKSProfileName.PROFILE_A
        else CKKSProfileName.PROFILE_A
    )
    return CKKS_PROFILES[fallback_name]

def _serialize_public_context(engine: CKKSCryptoEngine) -> PublicKeyBundle:
    if engine.context is None or engine.profile is None:
        raise HTTPException(status_code=500, detail="CKKS context is unavailable.")

    profile = engine.profile
    public_bytes = engine.context.serialize(
        save_public_key=True,
        save_secret_key=False,
        save_relin_keys=profile.allow_relin_keys,
        save_galois_keys=profile.allow_galois_keys,
    )
    return PublicKeyBundle(
        profile=profile.name,
        poly_modulus_degree=profile.poly_modulus_degree,
        coeff_mod_bit_sizes=list(profile.coeff_mod_bit_sizes),
        global_scale=profile.global_scale,
        fallback_used=engine.fallback_used,
        public_context_b64=base64.b64encode(public_bytes).decode("ascii"),
    )

def _slot_paths(user_id: str | None) -> tuple[Path, Path]:
    """Resolve the secret context and metadata paths for one user slot."""
    if user_id is None:
        return SECRET_CONTEXT_PATH, PROFILE_METADATA_PATH
    uid = user_id.strip()
    if not uid:
        raise HTTPException(status_code=422, detail="user_id must not be blank.")
    token = hashlib.sha256(uid.encode("utf-8")).hexdigest()[:16]
    return USER_KEY_DIR / f"{token}.tenseal", USER_KEY_DIR / f"{token}.json"

def _list_key_slots() -> list[KeySlotInfo]:
    slots: list[KeySlotInfo] = []
    for meta_path in sorted(USER_KEY_DIR.glob("*.json")):
        try:
            metadata = json.loads(meta_path.read_text(encoding="utf-8"))
            slots.append(
                KeySlotInfo(
                    user_id=metadata["user_id"],
                    profile=CKKSProfileName(metadata["profile"]),
                    poly_modulus_degree=int(metadata["poly_modulus_degree"]),
                )
            )
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            logger.warning("Ignoring unreadable key-slot metadata: %s", meta_path.name)
    return slots

def _save_profile_metadata(
    engine: CKKSCryptoEngine,
    user_id: str | None = None,
    metadata_path: Path | None = None,
) -> None:
    if engine.profile is None:
        raise RuntimeError("Cannot persist CKKS metadata without an active profile.")

    if metadata_path is None:
        _, metadata_path = _slot_paths(user_id)
    payload: dict[str, object] = {
        "profile": engine.profile.name.value,
        "poly_modulus_degree": engine.profile.poly_modulus_degree,
        "fallback_used": engine.fallback_used,
    }
    if user_id is not None:
        payload["user_id"] = user_id.strip()
    temporary_path = metadata_path.with_suffix(".json.tmp")
    temporary_path.write_text(json.dumps(payload), encoding="utf-8")
    temporary_path.replace(metadata_path)


def _resolve_keygen_profiles(
    config: KeyGenConfig,
) -> tuple[CKKSProfileConfig, CKKSProfileConfig]:
    profile = (
        CKKS_PROFILES[config.profile]
        if config.profile is not None
        else settings.active_profile
    )
    requested_parameters = (
        ("poly_modulus_degree", config.poly_modulus_degree, profile.poly_modulus_degree),
        ("coeff_mod_bit_sizes", config.coeff_mod_bit_sizes, list(profile.coeff_mod_bit_sizes)),
    )
    for parameter, requested, configured in requested_parameters:
        if requested is not None and requested != configured:
            raise HTTPException(
                status_code=422,
                detail=f"{parameter} must match CKKS profile {profile.name.value}.",
            )
    if config.global_scale is not None and not math.isclose(
        config.global_scale, profile.global_scale, rel_tol=1e-9
    ):
        raise HTTPException(
            status_code=422,
            detail=f"global_scale must match CKKS profile {profile.name.value}.",
        )

    fallback_profile = (
        settings.fallback_profile
        if profile == settings.active_profile
        else _fallback_for(profile.name)
    )
    return profile, fallback_profile

def _generate_key_bundle(
    config: KeyGenConfig,
    profile: CKKSProfileConfig,
    fallback_profile: CKKSProfileConfig,
    secret_path: Path,
    metadata_path: Path,
    update_stage: Callable[[str], None] | None = None,
) -> PublicKeyBundle:
    engine = CKKSCryptoEngine(
        profile=profile,
        fallback_profile=fallback_profile,
    )
    if update_stage is not None:
        update_stage("generating_keys")
    engine.generate_keys()
    if engine.fallback_used and engine.profile is not None:
        logger.warning(
            "CKKS profile %s failed; using fallback profile %s: %s",
            profile.name.value,
            engine.profile.name.value,
            engine.fallback_error,
        )
    if update_stage is not None:
        update_stage("saving_secret_context")
    engine.save_context(secret_path)
    _save_profile_metadata(engine, config.user_id, metadata_path)
    if update_stage is not None:
        update_stage("serializing_public_context")
    return _serialize_public_context(engine)

def _write_keygen_job(
    path: Path,
    payload: dict[str, object],
    process_lock: _ProcessLock | None = None,
) -> None:
    if process_lock is not None:
        process_lock.acquire()
    try:
        temporary_path = path.with_suffix(".json.tmp")
        temporary_path.write_text(json.dumps(payload), encoding="utf-8")
        temporary_path.replace(path)
    finally:
        if process_lock is not None:
            process_lock.release()

def _reap_finished_keygen_processes() -> None:
    for job_id, process in list(_KEYGEN_PROCESSES.items()):
        if process.is_alive():
            continue
        process.join(timeout=0)
        job_path = KEYGEN_JOB_DIR / f"{job_id}.json"
        try:
            payload = json.loads(job_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            payload = {}
        if payload.get("status") in {"queued", "running"}:
            _write_keygen_job(
                job_path,
                {
                    "job_id": job_id,
                    "status": "failed",
                    "stage": "failed",
                    "detail": f"Key generation worker exited with code {process.exitcode}.",
                },
                _KEYGEN_JOB_LOCKS.get(job_id),
            )
        _KEYGEN_PROCESSES.pop(job_id, None)
        _KEYGEN_JOB_LOCKS.pop(job_id, None)

def _run_keygen_job(
    job_id: str,
    config_data: dict[str, object],
    profile_name: str,
    fallback_profile_name: str,
    secret_path: str,
    metadata_path: str,
    job_path: str,
    process_lock: _ProcessLock,
) -> None:
    state_path = Path(job_path)

    def update_stage(stage: str) -> None:
        _write_keygen_job(
            state_path,
            {"job_id": job_id, "status": "running", "stage": stage},
            process_lock,
        )

    try:
        config = KeyGenConfig.model_validate(config_data)
        profile = CKKS_PROFILES[CKKSProfileName(profile_name)]
        fallback_profile = CKKS_PROFILES[CKKSProfileName(fallback_profile_name)]
        bundle = _generate_key_bundle(
            config,
            profile,
            fallback_profile,
            Path(secret_path),
            Path(metadata_path),
            update_stage,
        )
        _write_keygen_job(
            state_path,
            {
                "job_id": job_id,
                "status": "completed",
                "stage": "completed",
                "bundle": bundle.model_dump(mode="json"),
            },
            process_lock,
        )
    except (HTTPException, OSError, RuntimeError, ValueError) as exc:
        detail = str(exc.detail) if isinstance(exc, HTTPException) else str(exc)
        logger.exception("Asynchronous CKKS key generation failed for job %s", job_id)
        _write_keygen_job(
            state_path,
            {
                "job_id": job_id,
                "status": "failed",
                "stage": "failed",
                "detail": detail,
            },
            process_lock,
        )

def load_crypto_engine(user_id: str | None = None) -> CKKSCryptoEngine:
    secret_path, metadata_path = _slot_paths(user_id)
    if not secret_path.exists():
        owner = f" for user '{user_id.strip()}'" if user_id else ""
        raise HTTPException(
            status_code=404,
            detail=f"Keys not generated yet{owner}. Call POST /keys/generate first.",
        )

    profile = settings.active_profile
    fallback_used = False
    if metadata_path.exists():
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            profile_name = CKKSProfileName(metadata["profile"])
            profile = CKKS_PROFILES[profile_name]
            fallback_used = metadata.get("fallback_used") is True
        except (KeyError, json.JSONDecodeError, ValueError) as exc:
            raise HTTPException(
                status_code=500, detail="Stored CKKS profile metadata is invalid."
            ) from exc

    engine = CKKSCryptoEngine(
        profile=profile,
        fallback_profile=_fallback_for(profile.name),
    )
    engine.load_context(secret_path)
    engine.fallback_used = fallback_used
    return engine


@app.post(
    "/keys/generate",
    response_model=PublicKeyBundle,
    tags=["keys"],
    summary="Generate kunci CKKS",
    description="Buat konteks CKKS baru untuk `user_id` (opsional) dan simpan secret key di slot tersebut.",
)
def generate_keys(config: KeyGenConfig = KeyGenConfig()) -> PublicKeyBundle:
    try:
        profile, fallback_profile = _resolve_keygen_profiles(config)
        secret_path, metadata_path = _slot_paths(config.user_id)
        return _generate_key_bundle(
            config, profile, fallback_profile, secret_path, metadata_path
        )
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(
            status_code=500, detail=f"Key generation failed: {exc}"
        ) from exc

@app.post(
    "/keys/generate/jobs",
    response_model=KeyGenerationJob,
    status_code=202,
    tags=["keys"],
    summary="Mulai job generate kunci",
    description=(
        "Jalankan pembuatan kunci di proses terpisah agar API tetap responsif, "
        "lalu cek status secara berkala lewat `GET /keys/generate/jobs/{job_id}`."
    ),
)
def start_key_generation_job(config: KeyGenConfig) -> KeyGenerationJob:
    profile, fallback_profile = _resolve_keygen_profiles(config)
    secret_path, metadata_path = _slot_paths(config.user_id)

    with _KEYGEN_LOCK:
        _reap_finished_keygen_processes()
        for process in _KEYGEN_PROCESSES.values():
            if process.is_alive():
                raise HTTPException(
                    status_code=409,
                    detail="A CKKS key generation job is already running.",
                )

        job_id = str(uuid4())
        job_path = KEYGEN_JOB_DIR / f"{job_id}.json"
        _write_keygen_job(
            job_path,
            {"job_id": job_id, "status": "queued", "stage": "starting"},
        )
        process_lock = multiprocessing.get_context("spawn").Lock()
        process = multiprocessing.get_context("spawn").Process(
            target=_run_keygen_job,
            args=(
                job_id,
                config.model_dump(mode="json"),
                profile.name.value,
                fallback_profile.name.value,
                str(secret_path),
                str(metadata_path),
                str(job_path),
                process_lock,
            ),
        )
        try:
            process.start()
        except (OSError, RuntimeError, ValueError) as exc:
            job_path.unlink(missing_ok=True)
            raise HTTPException(
                status_code=500, detail=f"Could not start key generation: {exc}"
            ) from exc
        _KEYGEN_PROCESSES[job_id] = process
        _KEYGEN_JOB_LOCKS[job_id] = process_lock

    return KeyGenerationJob(job_id=job_id, status="queued", stage="starting")


@app.get(
    "/keys/generate/jobs/{job_id}",
    response_model=KeyGenerationJob,
    tags=["keys"],
    summary="Cek status job generate kunci",
    description="Ambil status, tahap, dan hasil job pembuatan kunci berdasarkan `job_id`.",
)
def get_key_generation_job(job_id: UUID) -> KeyGenerationJob:
    normalized_id = str(job_id)
    job_path = KEYGEN_JOB_DIR / f"{normalized_id}.json"
    process = _KEYGEN_PROCESSES.get(normalized_id)
    if process is None and not job_path.exists():
        raise HTTPException(status_code=404, detail="Key generation job not found.")

    if process is not None and not process.is_alive():
        process.join(timeout=0)

    process_lock = _KEYGEN_JOB_LOCKS.get(normalized_id)
    try:
        if process_lock is None:
            payload = json.loads(job_path.read_text(encoding="utf-8"))
        else:
            process_lock.acquire()
            try:
                payload = json.loads(job_path.read_text(encoding="utf-8"))
            finally:
                process_lock.release()
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status_code=500, detail="Key generation job status is unavailable."
        ) from exc

    if process is not None and process.exitcode not in (None, 0) and payload["status"] in {
        "queued",
        "running",
    }:
        payload = {
            "job_id": normalized_id,
            "status": "failed",
            "stage": "failed",
            "detail": f"Key generation worker exited with code {process.exitcode}.",
        }
        _write_keygen_job(job_path, payload, process_lock)

    if process is not None and not process.is_alive():
        with _KEYGEN_LOCK:
            _KEYGEN_PROCESSES.pop(normalized_id, None)
            _KEYGEN_JOB_LOCKS.pop(normalized_id, None)

    return KeyGenerationJob.model_validate(payload)

@app.get(
    "/keys/public",
    response_model=PublicKeyBundle,
    tags=["keys"],
    summary="Konteks publik",
    description="Ambil konteks publik (tanpa secret key) untuk slot `user_id` yang aktif.",
)
def get_public_keys(user_id: str | None = None) -> PublicKeyBundle:
    return _serialize_public_context(load_crypto_engine(user_id))

@app.get(
    "/keys/list",
    response_model=list[KeySlotInfo],
    tags=["keys"],
    summary="Daftar slot kunci",
    description="Daftar `user_id` yang konteks rahasianya sedang disimpan oleh client service ini.",
)
def list_key_slots() -> list[KeySlotInfo]:
    """Users whose secret context this client service currently stores."""
    return _list_key_slots()

def _secret_context_bytes(engine: CKKSCryptoEngine) -> bytes:
    if engine.context is None or engine.profile is None:
        raise HTTPException(status_code=500, detail="CKKS context is unavailable.")
    profile = engine.profile
    return engine.context.serialize(
        save_public_key=True,
        save_secret_key=True,
        save_relin_keys=profile.allow_relin_keys,
        save_galois_keys=profile.allow_galois_keys,
    )

@app.post(
    "/keys/export",
    response_model=ExportResponse,
    tags=["keys"],
    summary="Export secret bundle",
    description="Download konteks lengkap, termasuk secret key (untuk backup atau pindah perangkat).",
)
def export_keys(payload: ExportRequest = ExportRequest()) -> ExportResponse:
    """Export the full context (including the secret key) for backup or transfer."""
    engine = load_crypto_engine(payload.user_id)
    bundle = _serialize_public_context(engine)
    return ExportResponse(
        **bundle.model_dump(),
        user_id=payload.user_id.strip() if payload.user_id else None,
        secret_context_b64=base64.b64encode(_secret_context_bytes(engine)).decode("ascii"),
    )

def _infer_profile(context: ts.Context) -> CKKSProfileConfig:
    try:
        vector = ts.ckks_vector(context, [0.0])
        degree = int(vector.ciphertext()[0].poly_modulus_degree())
    except Exception as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Imported context cannot encrypt a probe vector: {exc}",
        ) from exc
    for candidate in CKKS_PROFILES.values():
        if candidate.poly_modulus_degree == degree:
            return candidate
    raise HTTPException(
        status_code=422,
        detail=f"Imported context poly_modulus_degree {degree} matches no CKKS profile.",
    )

@app.post(
    "/keys/import",
    response_model=PublicKeyBundle,
    tags=["keys"],
    summary="Import secret bundle",
    description="Ganti konteks rahasia slot `user_id` dengan bundle hasil export.",
)
def import_keys(payload: ImportRequest) -> PublicKeyBundle:
    """Replace the secret context of a user slot with an exported one."""
    if not payload.secret_context_b64.strip():
        raise HTTPException(status_code=422, detail="secret_context_b64 must not be empty.")
    try:
        raw = base64.b64decode(payload.secret_context_b64.encode("ascii"), validate=True)
    except (UnicodeEncodeError, binascii.Error, ValueError) as exc:
        raise HTTPException(
            status_code=422, detail=f"secret_context_b64 is not valid Base64: {exc}"
        ) from exc
    try:
        context = ts.context_from(raw)
    except Exception as exc:
        raise HTTPException(
            status_code=422, detail=f"Cannot deserialize secret context: {exc}"
        ) from exc

    if not context.has_secret_key():
        raise HTTPException(
            status_code=422, detail="Imported context has no secret key; nothing to restore."
        )
    if not context.has_public_key() or not context.has_relin_keys():
        raise HTTPException(
            status_code=422,
            detail="Imported context must contain public and relin keys to encrypt and evaluate.",
        )

    profile = CKKS_PROFILES[payload.profile] if payload.profile is not None else _infer_profile(context)

    secret_path, _ = _slot_paths(payload.user_id)
    try:
        temporary_path = secret_path.with_suffix(".tenseal.tmp")
        temporary_path.write_bytes(raw)
        temporary_path.replace(secret_path)
        engine = load_crypto_engine(payload.user_id)
        engine.fallback_used = profile != settings.active_profile
        _save_profile_metadata(engine, payload.user_id)
        return _serialize_public_context(engine)
    except OSError as exc:
        raise HTTPException(
            status_code=500, detail=f"Could not store imported context: {exc}"
        ) from exc


@app.post(
    "/encrypt",
    response_model=EncryptResponse,
    tags=["crypto"],
    summary="Enkripsi nilai",
    description="Enkripsi daftar angka menjadi satu ciphertext CKKS (Base64) memakai slot `user_id`.",
)
def encrypt_transaction_data(payload: EncryptRequest) -> EncryptResponse:
    if not settings.enable_encrypted_totals:
        raise HTTPException(
            status_code=503, detail="Encrypted totals are disabled by configuration."
        )

    engine = load_crypto_engine(payload.user_id)
    if engine.profile is None or len(payload.values) > engine.profile.max_batch_items:
        raise HTTPException(
            status_code=422, detail="Input exceeds the selected profile batch limit."
        )

    try:
        encrypted_vector = engine.encrypt_vector(payload.values)
        ciphertext = base64.b64encode(encrypted_vector.serialize()).decode("ascii")
        return EncryptResponse(ciphertext_b64=ciphertext)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=500, detail=f"Enkripsi gagal: {exc}") from exc


@app.post(
    "/decrypt",
    response_model=DecryptResponse,
    tags=["crypto"],
    summary="Dekripsi ciphertext",
    description="Dekripsi ciphertext CKKS menjadi daftar angka dengan secret key slot `user_id`.",
)
def decrypt_transaction_result(payload: DecryptRequest) -> DecryptResponse:
    if not settings.enable_encrypted_totals:
        raise HTTPException(
            status_code=503, detail="Encrypted totals are disabled by configuration."
        )

    engine = load_crypto_engine(payload.user_id)
    context = engine.context
    if context is None or not context.has_secret_key():
        raise HTTPException(status_code=500, detail="Konteks tidak memiliki kunci rahasia.")

    try:
        ciphertext = base64.b64decode(payload.ciphertext_b64, validate=True)
        encrypted_vector = ts.ckks_vector_from(context, ciphertext)
        values = engine.decrypt_vector(
            encrypted_vector, expected_len=payload.expected_length
        )
        return DecryptResponse(
            values=[
                round(value, settings.currency_precision_decimals) for value in values
            ],
            raw_values=[float(value) for value in values],
        )
    except (binascii.Error, ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=500, detail=f"Dekripsi gagal: {exc}") from exc

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8001)
