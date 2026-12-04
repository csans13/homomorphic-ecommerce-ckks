import base64
import binascii
import json
import logging
import math
import os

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


class KeyGenConfig(BaseModel):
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


class EncryptRequest(BaseModel):
    values: list[float] = Field(min_length=1)


class EncryptResponse(BaseModel):
    ciphertext_b64: str


class DecryptRequest(BaseModel):
    ciphertext_b64: str
    expected_length: int | None = Field(default=None, ge=0)


class DecryptResponse(BaseModel):
    values: list[float]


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


def _save_profile_metadata(engine: CKKSCryptoEngine) -> None:
    if engine.profile is None:
        raise RuntimeError("Cannot persist CKKS metadata without an active profile.")

    temporary_path = PROFILE_METADATA_PATH.with_suffix(".json.tmp")
    temporary_path.write_text(
        json.dumps(
            {
                "profile": engine.profile.name.value,
                "fallback_used": engine.fallback_used,
            }
        ),
        encoding="utf-8",
    )
    temporary_path.replace(PROFILE_METADATA_PATH)


def load_crypto_engine() -> CKKSCryptoEngine:
    if not SECRET_CONTEXT_PATH.exists():
        raise HTTPException(
            status_code=404,
            detail="Keys not generated yet. Call POST /keys/generate first.",
        )

    profile = settings.active_profile
    fallback_used = False
    if PROFILE_METADATA_PATH.exists():
        try:
            metadata = json.loads(PROFILE_METADATA_PATH.read_text(encoding="utf-8"))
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
    engine.load_context(SECRET_CONTEXT_PATH)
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
        engine.save_context(SECRET_CONTEXT_PATH)
        _save_profile_metadata(engine)
        return _serialize_public_context(engine)
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(
            status_code=500, detail=f"Key generation failed: {exc}"
        ) from exc


@app.get("/keys/public", response_model=PublicKeyBundle, tags=["keys"])
def get_public_keys() -> PublicKeyBundle:
    return _serialize_public_context(load_crypto_engine())


@app.post("/encrypt", response_model=EncryptResponse, tags=["crypto"])
def encrypt_transaction_data(payload: EncryptRequest) -> EncryptResponse:
    if not settings.enable_encrypted_totals:
        raise HTTPException(
            status_code=503, detail="Encrypted totals are disabled by configuration."
        )

    engine = load_crypto_engine()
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

    engine = load_crypto_engine()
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
            ]
        )
    except (binascii.Error, ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=500, detail=f"Dekripsi gagal: {exc}") from exc


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8001)
