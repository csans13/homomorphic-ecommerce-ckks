import os
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND_DIR / ".env")

class CKKSProfileName(str, Enum):
    PROFILE_A = "A"  # Fast checkout: cart totals, basic coupons, loyalty points
    PROFILE_B = "B"  # Deep compute: tiered promos, tax/shipping formulas, batch analytics

@dataclass(frozen=True)
class CKKSProfileConfig:
    name: CKKSProfileName
    description: str
    poly_modulus_degree: int
    coeff_mod_bit_sizes: tuple[int, ...]
    global_scale_bits: int
    security_bits: int
    max_multiplicative_depth: int
    allow_galois_keys: bool
    allow_relin_keys: bool
    max_batch_items: int
    key_rotation_hours: int

    @property
    def global_scale(self) -> float:
        return float(2**self.global_scale_bits)

CKKS_PROFILES: dict[CKKSProfileName, CKKSProfileConfig] = {
    CKKSProfileName.PROFILE_A: CKKSProfileConfig(
        name=CKKSProfileName.PROFILE_A,
        description="Low-latency profile for real-time cart totals and simple discounts.",
        poly_modulus_degree=8192,
        coeff_mod_bit_sizes=(60, 40, 40, 60),
        global_scale_bits=40,
        security_bits=128,
        max_multiplicative_depth=2,
        allow_galois_keys=False,
        allow_relin_keys=True,
        max_batch_items=4096,
        key_rotation_hours=24,
    ),
    CKKSProfileName.PROFILE_B: CKKSProfileConfig(
        name=CKKSProfileName.PROFILE_B,
        description="High-depth profile for multi-step pricing rules, tax/shipping, and reporting.",
        poly_modulus_degree=16384,
        coeff_mod_bit_sizes=(60, 40, 40, 40, 40, 40, 60),
        global_scale_bits=40,
        security_bits=128,
        max_multiplicative_depth=5,
        allow_galois_keys=False,
        allow_relin_keys=True,
        max_batch_items=8192,
        key_rotation_hours=12,
    ),
}

def _parse_bool(name: str, default: bool, environ: Mapping[str, str]) -> bool:
    raw_value = environ.get(name, str(default)).strip().lower()
    if raw_value in {"true", "1", "yes", "on"}:
        return True
    if raw_value in {"false", "0", "no", "off"}:
        return False
    raise ValueError(f"{name} must be a boolean value, got {raw_value!r}")

def _parse_non_negative_int(
    name: str, default: int, environ: Mapping[str, str]
) -> int:
    raw_value = environ.get(name, str(default)).strip()
    try:
        value = int(raw_value)
    except ValueError as exc:
        raise ValueError(f"{name} must be a non-negative integer") from exc
    if value < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return value

@dataclass(frozen=True)
class TransactionCKKSSettings:
    active_profile: CKKSProfileConfig
    fallback_profile: CKKSProfileConfig
    currency_precision_decimals: int = 2
    enable_encrypted_totals: bool = True
    enable_encrypted_analytics: bool = True
    key_store_path: Path = BACKEND_DIR / "data" / "ckks_keys"

    @classmethod
    def from_env(
        cls, environ: Mapping[str, str] | None = None
    ) -> "TransactionCKKSSettings":
        source = os.environ if environ is None else environ
        raw_profile = source.get("CKKS_PROFILE", "A").strip().upper()
        try:
            selected = CKKSProfileName(raw_profile)
        except ValueError as exc:
            choices = ", ".join(profile.value for profile in CKKSProfileName)
            raise ValueError(f"CKKS_PROFILE must be one of {choices}") from exc

        fallback = (
            CKKSProfileName.PROFILE_B
            if selected == CKKSProfileName.PROFILE_A
            else CKKSProfileName.PROFILE_A
        )

        return cls(
            active_profile=CKKS_PROFILES[selected],
            fallback_profile=CKKS_PROFILES[fallback],
            currency_precision_decimals=_parse_non_negative_int(
                "CKKS_CURRENCY_DECIMALS", 2, source
            ),
            enable_encrypted_totals=_parse_bool(
                "CKKS_ENABLE_TOTALS", True, source
            ),
            enable_encrypted_analytics=_parse_bool(
                "CKKS_ENABLE_ANALYTICS", True, source
            ),
            key_store_path=_parse_key_store_path(source),
        )

def _parse_key_store_path(environ: Mapping[str, str]) -> Path:
    raw_path = environ.get("CKKS_KEY_STORE_PATH", "data/ckks_keys").strip()
    if not raw_path:
        raise ValueError("CKKS_KEY_STORE_PATH must not be empty")

    path = Path(raw_path).expanduser()
    if not path.is_absolute():
        path = (BACKEND_DIR / path).resolve()
    return path

settings = TransactionCKKSSettings.from_env()