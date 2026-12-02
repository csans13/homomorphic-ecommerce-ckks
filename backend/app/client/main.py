import base64
from pathlib import Path

import tenseal as ts
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from app.crypto import CKKSConfig, CKKSCryptoEngine

app = FastAPI(
    title="CKKS Store Client",
    version="0.1.0",
    description="Client-side key management, encryption, and decryption for CKKS.",
)

KEY_DIR = Path("./client_keys")
KEY_DIR.mkdir(parents=True, exist_ok=True)
SECRET_CONTEXT_PATH = KEY_DIR / "secret_context.tenseal"

class KeyGenConfig(BaseModel):
    poly_modulus_degree: int = 8192
    coeff_mod_bit_sizes: list[int] = Field(default_factory=lambda: [60, 40, 40, 60])
    global_scale: float = 2**40

class PublicKeyBundle(BaseModel):
    public_context_b64: str

class EncryptRequest(BaseModel):
    values: list[float]

class EncryptResponse(BaseModel):
    ciphertext_b64: str

class DecryptRequest(BaseModel):
    ciphertext_b64: str
    expected_length: int | None = None

class DecryptResponse(BaseModel):
    values: list[float]

def load_crypto_engine() -> CKKSCryptoEngine:
    if not SECRET_CONTEXT_PATH.exists():
        raise HTTPException(
            status_code=404,
            detail="Keys not generated yet. Call POST /keys/generate first.",
        )

    engine = CKKSCryptoEngine()
    engine.load_context(SECRET_CONTEXT_PATH)
    return engine

@app.post("/keys/generate", response_model=PublicKeyBundle, tags=["keys"])
def generate_keys(config: KeyGenConfig = KeyGenConfig()) -> PublicKeyBundle:
    try:
        engine = CKKSCryptoEngine(
            CKKSConfig(
                polynomial_degree=config.poly_modulus_degree,
                modulus_chain=config.coeff_mod_bit_sizes,
                scaling_factor=config.global_scale,
            )
        )
        context = engine.generate_keys(enable_galois=False)
        engine.save_context(SECRET_CONTEXT_PATH)

        public_bytes = context.serialize(
            save_public_key=True,
            save_secret_key=False,
            save_relin_keys=True,
            save_galois_keys=False,
        )
        return PublicKeyBundle(
            public_context_b64=base64.b64encode(public_bytes).decode("ascii")
        )
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail=f"Key generation failed: {exc}"
        ) from exc

@app.get("/keys/public", response_model=PublicKeyBundle, tags=["keys"])
def get_public_keys() -> PublicKeyBundle:
    engine = load_crypto_engine()
    context = engine.context
    if context is None:
        raise HTTPException(status_code=500, detail="Konteks tidak ditemukan.")

    public_bytes = context.serialize(
        save_public_key=True,
        save_secret_key=False,
        save_relin_keys=True,
        save_galois_keys=False,
    )
    return PublicKeyBundle(
        public_context_b64=base64.b64encode(public_bytes).decode("ascii")
    )

@app.post("/encrypt", response_model=EncryptResponse, tags=["crypto"])
def encrypt_transaction_data(payload: EncryptRequest) -> EncryptResponse:
    engine = load_crypto_engine()
    try:
        encrypted_vector = engine.encrypt_vector(payload.values)
        ciphertext = base64.b64encode(encrypted_vector.serialize()).decode("ascii")
        return EncryptResponse(ciphertext_b64=ciphertext)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Enkripsi gagal: {exc}") from exc

@app.post("/decrypt", response_model=DecryptResponse, tags=["crypto"])
def decrypt_transaction_result(payload: DecryptRequest) -> DecryptResponse:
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
        return DecryptResponse(values=[round(value, 6) for value in values])
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Dekripsi gagal: {exc}") from exc

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8001)