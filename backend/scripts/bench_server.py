from __future__ import annotations

import argparse
import base64
import json
import platform
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import tenseal as ts  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import app.db as db_module  # noqa: E402
from app.config import CKKS_PROFILES, CKKSProfileName  # noqa: E402
from app.server.evaluate import EVAL_METRICS, summarize_samples_ms  # noqa: E402
from app.server.main import app  # noqa: E402
from scripts.seed import seed_catalog  # noqa: E402


def run_profile_benchmark(
    profile_enum: CKKSProfileName,
    *,
    warmup: int = 5,
    iterations: int = 30,
) -> dict[str, Any]:
    prof = CKKS_PROFILES[profile_enum]
    coeff_bits = list(prof.coeff_mod_bit_sizes)

    with tempfile.TemporaryDirectory() as tmp_dir:
        db_module.DB_PATH = Path(tmp_dir) / f"bench_{prof.name.value}.db"
        db_module.init_db()
        seed_catalog()

        t_kg0 = time.perf_counter_ns()
        ctx = ts.context(
            ts.SCHEME_TYPE.CKKS,
            poly_modulus_degree=prof.poly_modulus_degree,
            coeff_mod_bit_sizes=coeff_bits,
        )
        ctx.global_scale = prof.global_scale
        ctx.generate_relin_keys()
        t_kg1 = time.perf_counter_ns()
        keygen_ms = (t_kg1 - t_kg0) / 1_000_000.0

        pub_ctx_bytes = ctx.serialize(
            save_public_key=True,
            save_secret_key=False,
            save_galois_keys=False,
            save_relin_keys=True,
        )
        sec_ctx_bytes = ctx.serialize(
            save_public_key=True,
            save_secret_key=True,
            save_galois_keys=False,
            save_relin_keys=True,
        )
        pub_ctx_b64 = base64.b64encode(pub_ctx_bytes).decode("ascii")

        zero_bytes = ts.ckks_vector(ctx, [0.0]).serialize()
        zero_b64 = base64.b64encode(zero_bytes).decode("ascii")

        with TestClient(app) as client:
            user_id = f"bench_{prof.name.value.lower()}"
            act_resp = client.post(
                "/activate",
                json={
                    "user_id": user_id,
                    "profile": prof.name.value,
                    "poly_modulus_degree": prof.poly_modulus_degree,
                    "coeff_mod_bit_sizes": coeff_bits,
                    "global_scale": prof.global_scale,
                    "public_context_b64": pub_ctx_b64,
                    "balance_ct": zero_b64,
                },
            )
            act_resp.raise_for_status()

            e2e_topup_ms: list[float] = []
            e2e_transact_ms: list[float] = []
            last_tx_resp: dict[str, Any] = {}
            meta_bytes = b""
            meta_b64 = ""

            total_runs = warmup + iterations
            for i in range(total_runs):
                if i == warmup:
                    EVAL_METRICS.reset()

                # End-to-End Topup
                t0 = time.perf_counter_ns()
                amt_b64 = base64.b64encode(ts.ckks_vector(ctx, [25_000.0]).serialize()).decode("ascii")
                r_top = client.post("/topup", json={"user_id": user_id, "amount_ct": amt_b64})
                r_top.raise_for_status()
                _ = ts.ckks_vector_from(
                    ctx, base64.b64decode(r_top.json()["balance_ct"].encode("ascii"))
                ).decrypt()[0]
                t1 = time.perf_counter_ns()

                # End-to-End Transact
                t2 = time.perf_counter_ns()
                q_b64 = base64.b64encode(ts.ckks_vector(ctx, [2.0]).serialize()).decode("ascii")
                meta_bytes = ts.ckks_vector(ctx, [1.0, 2.0, 1.0]).serialize()
                meta_b64 = base64.b64encode(meta_bytes).decode("ascii")
                r_tx = client.post(
                    "/transact",
                    json={
                        "user_id": user_id,
                        "product_id": "PRD-001",
                        "discount_code": "ACUAN10K500",
                        "quantity_ct": q_b64,
                        "meta_ct": meta_b64,
                    },
                )
                r_tx.raise_for_status()
                last_tx_resp = r_tx.json()
                _ = ts.ckks_vector_from(
                    ctx, base64.b64decode(last_tx_resp["total_ct"].encode("ascii"))
                ).decrypt()[0]
                _ = ts.ckks_vector_from(
                    ctx, base64.b64decode(last_tx_resp["balance_ct"].encode("ascii"))
                ).decrypt()[0]
                t3 = time.perf_counter_ns()

                if i >= warmup:
                    e2e_topup_ms.append((t1 - t0) / 1_000_000.0)
                    e2e_transact_ms.append((t3 - t2) / 1_000_000.0)

            server_eval = client.get("/metrics/eval").json()

        bill_b64 = last_tx_resp["total_ct"]
        bal_b64 = last_tx_resp["balance_ct"]
        bill_bytes = base64.b64decode(bill_b64.encode("ascii"))
        bal_bytes = base64.b64decode(bal_b64.encode("ascii"))

        return {
            "profile": prof.name.value,
            "parameters": {
                "poly_modulus_degree": prof.poly_modulus_degree,
                "coeff_mod_bit_sizes": coeff_bits,
                "global_scale": prof.global_scale,
            },
            "warmup_runs": warmup,
            "measured_runs": iterations,
            "single_keygen_ms": round(keygen_ms, 3),
            "server_eval": server_eval,
            "end_to_end": {
                "topup_ms": summarize_samples_ms(e2e_topup_ms),
                "transact_ms": summarize_samples_ms(e2e_transact_ms),
                # Sampel mentah per run (setelah pemanasan), untuk lampiran laporan.
                "topup_samples_ms": [round(value, 3) for value in e2e_topup_ms],
                "transact_samples_ms": [round(value, 3) for value in e2e_transact_ms],
            },
            "artifact_sizes": {
                "public_context": {
                    "binary_bytes": len(pub_ctx_bytes),
                    "base64_bytes": len(pub_ctx_b64),
                },
                "secret_context_local_only": {
                    "binary_bytes": len(sec_ctx_bytes),
                },
                "fresh_scalar_ct": {
                    "binary_bytes": len(zero_bytes),
                    "base64_bytes": len(zero_b64),
                },
                "evaluated_total_ct": {
                    "binary_bytes": len(bill_bytes),
                    "base64_bytes": len(bill_b64),
                },
                "evaluated_balance_ct": {
                    "binary_bytes": len(bal_bytes),
                    "base64_bytes": len(bal_b64),
                },
                "meta_3slot_ct": {
                    "binary_bytes": len(meta_bytes),
                    "base64_bytes": len(meta_b64),
                },
            },
        }


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark CKKS Store Server across profiles A and B.")
    parser.add_argument("--warmup", type=int, default=5)
    parser.add_argument("--iterations", type=int, default=30)
    parser.add_argument("--profiles", nargs="+", choices=["A", "B"], default=["A", "B"])
    parser.add_argument("--json-out", type=Path, default=None)
    args = parser.parse_args()

    report: dict[str, Any] = {
        "environment": {
            "os": platform.platform(),
            "python": sys.version.split()[0],
            "processor": platform.processor(),
            "tenseal": ts.__version__,
        },
        "profiles": {},
    }

    for prof_str in args.profiles:
        print(f"Running benchmark for Profile {prof_str} (warmup={args.warmup}, n={args.iterations})...")
        report["profiles"][prof_str] = run_profile_benchmark(
            CKKSProfileName(prof_str),
            warmup=args.warmup,
            iterations=args.iterations,
        )

    formatted = json.dumps(report, indent=2)
    print(formatted)
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(formatted, encoding="utf-8")
        print(f"Saved JSON benchmark report to {args.json_out}")


if __name__ == "__main__":
    main()
