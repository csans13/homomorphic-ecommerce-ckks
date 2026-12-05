import base64
import binascii
import hashlib
import json
import logging
import math
import os
from pathlib import Path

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
    description="Client-side key management, encryption, and decryption for CKKS.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_build_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

logger = logging.getLogger(__name__)

KEY_DIR = settings.key_store_path
KEY_DIR.mkdir(parents=True, exist_ok=True)
SECRET_CONTEXT_PATH = KEY_DIR / "secret_context.tenseal"
PROFILE_METADATA_PATH = KEY_DIR / "secret_context.json"
# One secret context per user id. Requests without `user_id` keep using the
# legacy single-slot files above, so existing scripts and tests still work.
USER_KEY_DIR = KEY_DIR / "users"
USER_KEY_DIR.mkdir(parents=True, exist_ok=True)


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


def _save_profile_metadata(engine: CKKSCryptoEngine, user_id: str | None = None) -> None:
    if engine.profile is None:
        raise RuntimeError("Cannot persist CKKS metadata without an active profile.")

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


@app.post("/keys/generate", response_model=PublicKeyBundle, tags=["keys"])
def generate_keys(config: KeyGenConfig = KeyGenConfig()) -> PublicKeyBundle:
    profile = (
        CKKS_PROFILES[config.profile]
        if config.profile is not None
        else settings.active_profile
    )
    requested_parameters = (
        (
            "poly_modulus_degree",
            config.poly_modulus_degree,
            profile.poly_modulus_degree,
        ),
        (
            "coeff_mod_bit_sizes",
            config.coeff_mod_bit_sizes,
            list(profile.coeff_mod_bit_sizes),
        ),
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

    try:
        engine = CKKSCryptoEngine(
            profile=profile,
            fallback_profile=fallback_profile,
        )
        engine.generate_keys()
        if engine.fallback_used and engine.profile is not None:
            logger.warning(
                "CKKS profile %s failed; using fallback profile %s: %s",
                profile.name.value,
                engine.profile.name.value,
                engine.fallback_error,
            )
        engine.save_context(_slot_paths(config.user_id)[0])
        _save_profile_metadata(engine, config.user_id)
        return _serialize_public_context(engine)
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(
            status_code=500, detail=f"Key generation failed: {exc}"
        ) from exc


@app.get("/keys/public", response_model=PublicKeyBundle, tags=["keys"])
def get_public_keys(user_id: str | None = None) -> PublicKeyBundle:
    return _serialize_public_context(load_crypto_engine(user_id))


@app.get("/keys/list", response_model=list[KeySlotInfo], tags=["keys"])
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


@app.post("/keys/export", response_model=ExportResponse, tags=["keys"])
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


@app.post("/keys/import", response_model=PublicKeyBundle, tags=["keys"])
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


@app.post("/encrypt", response_model=EncryptResponse, tags=["crypto"])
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


@app.post("/decrypt", response_model=DecryptResponse, tags=["crypto"])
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
