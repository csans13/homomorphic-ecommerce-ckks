from __future__ import annotations

import base64
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import tenseal as ts

from app.config import (
    CKKSProfileConfig,
    CKKSProfileName,
    CKKS_PROFILES,
    settings,
)


@dataclass
class CKKSConfig:
    # Konfigurasi utama skema homomorphic encryption CKKS.
    polynomial_degree: int = 8192
    modulus_chain: list[int] = field(default_factory=lambda: [60, 40, 40, 60])
    scaling_factor: float = float(2**40)

    @classmethod
    def from_profile(cls, profile: CKKSProfileConfig) -> CKKSConfig:
        return cls(
            polynomial_degree=profile.poly_modulus_degree,
            modulus_chain=list(profile.coeff_mod_bit_sizes),
            scaling_factor=profile.global_scale,
        )


@dataclass
class TransactionMetadataVector:
    # Representasi vektor transaksi terenkripsi untuk satu item/transaksi.
    # Urutan slot vektor: [balance, quantity, charge] (bertipe float).
    record_id: str
    user_id: str
    product_id: str
    fields: tuple[str, ...] = ("balance", "quantity", "charge")
    encrypted_vector_b64: str = ""
    extra_metadata: dict[str, Any] = field(default_factory=dict)

class IDMapper:
    # Pemetaan ID domain transaksi ke indeks slot/penyimpanan.
    def __init__(self) -> None:
        self._id_to_index: dict[str, int] = {}
        self._index_to_id: dict[int, str] = {}
        self._records: dict[str, TransactionMetadataVector] = {}

    def register(self, record: TransactionMetadataVector) -> int:
        if record.record_id in self._id_to_index:
            idx = self._id_to_index[record.record_id]
        else:
            idx = len(self._id_to_index)
            self._id_to_index[record.record_id] = idx
            self._index_to_id[idx] = record.record_id
        self._records[record.record_id] = record
        return idx

    def get_index(self, record_id: str) -> int:
        return self._id_to_index[record_id]

    def get_id_by_index(self, index: int) -> str:
        return self._index_to_id[index]

    def get_record(self, record_id: str) -> TransactionMetadataVector:
        return self._records[record_id]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id_to_index": self._id_to_index,
            "records": {
                rid: {
                    "record_id": rec.record_id,
                    "user_id": rec.user_id,
                    "product_id": rec.product_id,
                    "fields": list(rec.fields),
                    "encrypted_vector_b64": rec.encrypted_vector_b64,
                    "extra_metadata": rec.extra_metadata,
                }
                for rid, rec in self._records.items()
            },
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> IDMapper:
        mapper = cls()
        id_to_index = {str(k): int(v) for k, v in payload.get("id_to_index", {}).items()}
        mapper._id_to_index = id_to_index
        mapper._index_to_id = {v: k for k, v in id_to_index.items()}
        for rid, item in payload.get("records", {}).items():
            mapper._records[rid] = TransactionMetadataVector(
                record_id=item["record_id"],
                user_id=item["user_id"],
                product_id=item["product_id"],
                fields=tuple(item.get("fields", ("balance", "quantity", "charge"))),
                encrypted_vector_b64=item["encrypted_vector_b64"],
                extra_metadata=item.get("extra_metadata", {}),
            )
        return mapper


class CKKSCryptoEngine:
    # Engine kriptografi CKKS berbasis TenSEAL untuk transaksi.
    def __init__(
        self,
        config: CKKSConfig | None = None,
        *,
        profile: CKKSProfileConfig | None = None,
        fallback_profile: CKKSProfileConfig | None = None,
    ) -> None:
        if config is not None and profile is not None:
            raise ValueError("Provide either config or profile, not both.")

        if config is None:
            self.profile = profile or settings.active_profile
            self.fallback_profile = fallback_profile or (
                settings.fallback_profile
                if self.profile == settings.active_profile
                else CKKS_PROFILES[
                    CKKSProfileName.PROFILE_B
                    if self.profile.name == CKKSProfileName.PROFILE_A
                    else CKKSProfileName.PROFILE_A
                ]
            )
            self.config = CKKSConfig.from_profile(self.profile)
        else:
            self.profile = None
            self.fallback_profile = None
            self.config = config
        self.context: ts.Context | None = None
        self.id_mapper = IDMapper()
        self.fallback_used = False
        self.fallback_error: str | None = None

    def _generate_context(
        self,
        config: CKKSConfig,
        enable_galois: bool,
        enable_relin: bool,
    ) -> ts.Context:
        context = ts.context(
            ts.SCHEME_TYPE.CKKS,
            poly_modulus_degree=config.polynomial_degree,
            coeff_mod_bit_sizes=config.modulus_chain,
        )
        context.global_scale = config.scaling_factor
        if enable_galois:
            context.generate_galois_keys()
        if enable_relin:
            context.generate_relin_keys()
        return context

    def generate_keys(
        self,
        enable_galois: bool | None = None,
        enable_relin: bool | None = None,
    ) -> ts.Context:
        self.context = None
        self.fallback_used = False
        self.fallback_error = None

        if self.profile is None:
            context = self._generate_context(
                self.config,
                enable_galois=True if enable_galois is None else enable_galois,
                enable_relin=True if enable_relin is None else enable_relin,
            )
            self.context = context
            return context

        active_profile = self.profile
        profiles = [active_profile]
        if self.fallback_profile is not None and self.fallback_profile != active_profile:
            profiles.append(self.fallback_profile)

        errors: list[ValueError | RuntimeError] = []
        for index, profile in enumerate(profiles):
            profile_config = CKKSConfig.from_profile(profile)
            try:
                context = self._generate_context(
                    profile_config,
                    enable_galois=(
                        profile.allow_galois_keys
                        if enable_galois is None
                        else enable_galois
                    ),
                    enable_relin=(
                        profile.allow_relin_keys
                        if enable_relin is None
                        else enable_relin
                    ),
                )
            except (ValueError, RuntimeError) as exc:
                errors.append(exc)
                continue

            self.context = context
            self.config = profile_config
            self.profile = profile
            self.fallback_used = index > 0
            self.fallback_error = str(errors[0]) if errors else None
            return context

        active_error = errors[0]
        if len(errors) == 1:
            raise RuntimeError(
                f"CKKS profile {active_profile.name.value} failed: {active_error}"
            ) from active_error

        raise RuntimeError(
            f"CKKS profile {active_profile.name.value} and fallback "
            f"{profiles[1].name.value} both failed: {errors[0]}; {errors[1]}"
        ) from errors[1]

    def save_context(self, path: str | Path, include_secret_key: bool = True) -> None:
        if self.context is None:
            raise RuntimeError("Context belum diinisialisasi. Jalankan generate_keys() atau load_context().")
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        serialized = self.context.serialize(save_secret_key=include_secret_key)
        path.write_bytes(serialized)

    def load_context(self, path: str | Path) -> ts.Context:
        path = Path(path)
        context = ts.context_from(path.read_bytes())
        self.context = context
        return context

    def encrypt_vector(self, values: list[float]) -> ts.CKKSVector:
        # Mengenkripsi list float menjadi CKKSVector.
        if self.context is None:
            raise RuntimeError("Context belum tersedia.")
        float_values = [float(v) for v in values]
        return ts.ckks_vector(self.context, float_values)

    def decrypt_vector(self, enc_vector: ts.CKKSVector, expected_len: int | None = None) -> list[float]:
        # Mendekripsi CKKSVector menjadi list float.
        decrypted = enc_vector.decrypt()
        if expected_len is not None:
            return [float(x) for x in decrypted[:expected_len]]
        return [float(x) for x in decrypted]

    def encrypt_transaction(
        self,
        record_id: str,
        user_id: str,
        product_id: str,
        balance: float,
        quantity: float,
        charge: float,
        extra_metadata: dict[str, Any] | None = None,
    ) -> TransactionMetadataVector:
        # Mengenkripsi data transaksi [balance, quantity, charge] sebagai metadata vector dan mendaftarkannya ke IDMapper.
        enc_vec = self.encrypt_vector([balance, quantity, charge])
        encoded_b64 = base64.b64encode(enc_vec.serialize()).decode("ascii")
        meta = TransactionMetadataVector(
            record_id=record_id,
            user_id=user_id,
            product_id=product_id,
            fields=("balance", "quantity", "charge"),
            encrypted_vector_b64=encoded_b64,
            extra_metadata=extra_metadata or {},
        )
        self.id_mapper.register(meta)
        return meta

    def decrypt_transaction_by_id(self, record_id: str) -> dict[str, float]:
        # Mengambil vektor terenkripsi berdasarkan record_id dan mendekripsinya per field.
        if self.context is None:
            raise RuntimeError("Context belum tersedia.")
        meta = self.id_mapper.get_record(record_id)
        raw_bytes = base64.b64decode(meta.encrypted_vector_b64.encode("ascii"))
        enc_vec = ts.ckks_vector_from(self.context, raw_bytes)
        values = self.decrypt_vector(enc_vec, expected_len=len(meta.fields))
        return dict(zip(meta.fields, values))

    def compute_encrypted_charge_total(self, record_id: str) -> ts.CKKSVector:
        # Contoh operasi homomorfik pada vektor transaksi:
        # mengambil slot quantity dan charge, lalu mengalikan keduanya secara terenkripsi.
        if self.context is None:
            raise RuntimeError("Context belum tersedia.")
        meta = self.id_mapper.get_record(record_id)
        raw_bytes = base64.b64decode(meta.encrypted_vector_b64.encode("ascii"))
        enc_vec = ts.ckks_vector_from(self.context, raw_bytes)
        qty_vec = ts.ckks_vector(self.context, [1.0 if f == "quantity" else 0.0 for f in meta.fields])
        charge_vec = ts.ckks_vector(self.context, [1.0 if f == "charge" else 0.0 for f in meta.fields])
        only_qty = enc_vec * qty_vec
        only_charge = enc_vec * charge_vec
        return only_qty * only_charge

    def save_id_mapping(self, path: str | Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.id_mapper.to_dict(), indent=2), encoding="utf-8")

    def load_id_mapping(self, path: str | Path) -> IDMapper:
        path = Path(path)
        payload = json.loads(path.read_text(encoding="utf-8"))
        self.id_mapper = IDMapper.from_dict(payload)
        return self.id_mapper