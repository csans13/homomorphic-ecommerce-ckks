from __future__ import annotations

import base64
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

import tenseal as ts

@dataclass
class IDMapper:
    # pemetaan ID record eksternal ke ID slot vektor/ciphertext internal
    id_to_slot: Dict[str, int] = field(default_factory=dict)
    slot_to_id: Dict[int, str] = field(default_factory=dict)
    _next_slot: int = 0

    def register(self, record_id: str, slot: int | None = None) -> int:
        if record_id in self.id_to_slot:
            return self.id_to_slot[record_id]
        
        if slot is None:
            assigned_slot = self._next_slot
        else:
            assigned_slot = slot

        self.id_to_slot[record_id] = assigned_slot
        self.slot_to_id[assigned_slot] = record_id
        self._next_slot = max(self._next_slot, assigned_slot + 1)
        return assigned_slot

    def get_slot(self, record_id: str) -> int:
        return self.id_to_slot[record_id]

    def get_id(self, slot: int) -> str:
        return self.slot_to_id[slot]

    def remove_by_id(self, record_id: str) -> int | None:
        slot = self.id_to_slot.pop(record_id, None)
        if slot is not None:
            self.slot_to_id.pop(slot, None)
        return slot

    def to_dict(self) -> Dict[str, Any]:
        return {
            "next_slot": self._next_slot,
            "entries": [{"id": rec_id, "slot": slot} for rec_id, slot in self.id_to_slot.items()]
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> IDMapper:
        mapper = cls()
        for entry in data.get("entries", []):
            mapper.register(entry["id"], entry["slot"])
        mapper._next_slot = max(mapper._next_slot, int(data.get("next_slot", 0)))
        return mapper

    def save(self, path: str | Path) -> Path:
        out_path = Path(path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")
        return out_path

    @classmethod
    def load(cls, path: str | Path) -> IDMapper:
        in_path = Path(path)
        data = json.loads(in_path.read_text(encoding="utf-8"))
        return cls.from_dict(data)

class MetadataEncoder:
    # Encoder untuk metadata ke vektor numerik dengan panjang tetap untuk operasi homomorfik dengan skema CKKS
    def __init__(self, feature_keys: List[str], defaults: dict[str, float] | None = None) -> None:
        self.feature_keys = feature_keys
        self.defaults = defaults or {}

    def encode(self, metadata: dict[str, Any]) -> List[float]:
        vec: list[float] = []
        for key in self.feature_keys:
            raw_val = metadata.get(key, self.defaults.get(key, 0))
            if isinstance(raw_val, bool):
                val: float | int = int(raw_val)
            elif isinstance(raw_val, (int, float)):
                val = raw_val
            else:
                raise TypeError(f"Metadata field '{key}' must be a numeric or boolean, got {type(raw_val).__name__}.")

            vec.append(float(val))
        return vec

    def decode(self, values: List[float]) -> dict[str, float]:
        return {
            key: values[idx] if idx < len(values) else self.defaults.get(key, 0)
            for idx, key in enumerate(self.feature_keys)
        }

class TenSEALCryptoEngine:
    # Engine kriptografi TenSEAL untuk key persistence, enkripsi/dekripsi, metadata vektor, dan pemetaan ID
    def __init__(self, context: ts.Context | None = None) -> None:
        self.context = ts.context | None = context
        self.id_mapper = IDMapper()

    @staticmethod
    def generate_ckks_context(
        poly_modulus_degree: int = 8192,
        coeff_mod_bit_sizes: List[int] | None = None,
        global_scale: float = 2**40,
        generate_galois_keys: bool = True,
        generate_relin_keys: bool = True
    ) -> ts.Context:
        if coeff_mod_bit_sizes is None:
            coeff_mod_bit_sizes = [60, 40, 40, 60]  # Default untuk poly_modulus_degree=8192

        context = ts.context(
            ts.SCHEME_TYPE.CKKS,
            poly_modulus_degree=poly_modulus_degree,
            coeff_mod_bit_sizes=coeff_mod_bit_sizes
        )
        context.global_scale = global_scale

        if generate_galois_keys:
            context.generate_galois_keys()
        if generate_relin_keys:
            context.generate_relin_keys()

        return context

    def keygen(
        self,
        poly_modulus_degree: int = 8192,
        coeff_mod_bit_sizes: List[int] | None = None,
        global_scale: float = 2**40,
    ) -> ts.Context:
        self.context = self.generate_ckks_context(
            poly_modulus_degree=poly_modulus_degree,
            coeff_mod_bit_sizes=coeff_mod_bit_sizes,
            global_scale=global_scale
        )
        return self.context

    def save_context(self, path: str | Path, *, save_secret_key: bool = True) -> Path:
        if self.context is None:
            raise ValueError("Context belum diinisialisasi. Panggil keygen() terlebih dahulu.")
        out_path = Path(path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        raw_bytes = self.context.serialize(save_secret_key=save_secret_key)
        out_path.write_bytes(raw_bytes)
        return out_path

    def load_context(self, path: str | Path) -> ts.Context:
        raw_bytes = Path(path).read_bytes()
        self.context = ts.context_from(raw_bytes)
        return self.context

    def _require_context(self) -> ts.Context:
        if self.context is None:
            raise ValueError("Context belum diinisialisasi. Panggil keygen() atau load_context() terlebih dahulu.")
        return self.context

    def encrypt_vector(
        self,
        vector: List[float],
    ) -> ts.CKKSVector:
        context = self._require_context()
        return ts.ckks_vector(context, [float(v) for v in vector])

    def decrypt_vector(
        self,
        encrypted_vector: ts.CKKSVector,
        secret_key: bytes | None = None
    ) -> List[float]:
        if secret_key is not None:
            return encrypted_vector.decrypt(secret_key)
        return encrypted_vector.decrypt()

    def serialize_vector(self, encrypted_vector: ts.CKKSVector) -> bytes:
        return encrypted_vector.serialize()

    def deserialize_vector(
        self,
        payload: bytes,
    ) -> ts.CKKSVector:
        context = self._require_context()
        return ts.ckks_vector_from(context, payload)

    def encode_b64(self, payload: bytes) -> str:
        return base64.b64encode(payload).decode("ascii")

    def decode_b64(self, encoded: str) -> bytes:
        return base64.b64decode(encoded.encode("ascii"))

    def encrypt_metadata_record(
        self,
        record_id: str,
        metadata: dict[str, Any],
        encoder: MetadataEncoder,
    ) -> dict[str, Any]:
        slot = self.id_mapper.register(record_id)
        plain_vector = encoder.encode(metadata)
        encrypted_vector = self.encrypt_vector(plain_vector)
        return {
            "record_id": record_id,
            "slot": slot,
            "features": encoder.feature_keys,
            "ciphertext_b64": self.encode_b64(self.serialize_vector(encrypted_vector))
        }

    def decrypt_metadata_record(
        self,
        record_payload: dict[str, Any],
        encoder: MetadataEncoder,
    ) -> dict[str, Any]:
        encrypted_vector = self.deserialize_vector(self.decode_b64(record_payload["ciphertext_b64"]))
        decrypted_vector = self.decrypt_vector(encrypted_vector)
        resolved_id = record_payload.get("record_id")

        if resolved_id is None and "slot" in record_payload:
            resolved_id = self.id_mapper.get_id(record_payload["slot"])

        return {
            "record_id": resolved_id,
            "slot": record_payload.get("slot"),
            "metadata": encoder.decode(decrypted_vector),
        }