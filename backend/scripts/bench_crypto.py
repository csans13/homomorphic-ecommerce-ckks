import argparse
import importlib.util
import json
import math
import statistics
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

HAS_TENSEAL = importlib.util.find_spec("tenseal") is not None
if HAS_TENSEAL:
    from app.crypto import CKKSConfig, CKKSCryptoEngine

@dataclass
class BenchResult:
    operation: str
    iterations: int
    mean_ms: float
    median_ms: float
    p95_ms: float
    min_ms: float
    max_ms: float
    ops_per_sec: float

def measure_op(fn: Callable[[], None], iterations: int, warmup: int = 3) -> BenchResult:
    if iterations < 1:
        raise ValueError("iterasi harus lebih besar dari nol")
    if warmup < 0:
        raise ValueError("warmup tidak boleh negatif")

    for _ in range(warmup):
        fn()

    durations_ms: list[float] = []
    for _ in range(iterations):
        start = time.perf_counter()
        fn()
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        durations_ms.append(elapsed_ms)

    durations_ms.sort()
    mean_ms = statistics.mean(durations_ms)
    median_ms = statistics.median(durations_ms)
    p95_idx = max(0, math.ceil(0.95 * len(durations_ms)) - 1)
    p95_ms = durations_ms[p95_idx]
    min_ms = durations_ms[0]
    max_ms = durations_ms[-1]
    ops_per_sec = 1000.0 / mean_ms if mean_ms > 0 else 0.0

    op_name = getattr(fn, "__name__", None)
    if not op_name and hasattr(fn, "func"):
        op_name = getattr(fn.func, "__name__", "op")

    return BenchResult(
        operation=op_name or "op",
        iterations=iterations,
        mean_ms=round(mean_ms, 4),
        median_ms=round(median_ms, 4),
        p95_ms=round(p95_ms, 4),
        min_ms=round(min_ms, 4),
        max_ms=round(max_ms, 4),
        ops_per_sec=round(ops_per_sec, 2),
    )

def validate_benchmark_inputs(
    num_items: int, iterations: int, poly_modulus_degree: int
) -> None:
    if num_items < 1:
        raise ValueError("num_items harus lebih besar dari nol")
    if iterations < 1:
        raise ValueError("iterations harus lebih besar dari nol")
    if poly_modulus_degree not in (8192, 16384):
        raise ValueError("poly_modulus_degree harus 8192 atau 16384")

def run_tenseal_benchmark(
    num_items: int, iterations: int, poly_modulus_degree: int
) -> dict[str, Any]:
    if not HAS_TENSEAL:
        raise RuntimeError("Install tenseal untuk menjalankan benchmark CKKS.")
    validate_benchmark_inputs(num_items, iterations, poly_modulus_degree)

    # sampel harga item transaksi (e.g., IDR amounts: Rp 45.000, Rp 120.000, etc.)
    item_prices = [float(45000 + (i % 10) * 15500) for i in range(num_items)]
    discount_rate = 0.85  # 15% promo discount multiplier
    tax_rate = 1.11  # 11% PPN multiplier

    ctx_holder: dict[str, Any] = {}

    def keygen_and_context():
        engine = CKKSCryptoEngine(CKKSConfig(polynomial_degree=poly_modulus_degree))
        engine.generate_keys()
        ctx_holder["engine"] = engine

    res_keygen = measure_op(
        keygen_and_context, iterations=max(5, iterations // 5), warmup=1
    )
    engine = ctx_holder["engine"]

    def encrypt_cart_items():
        ctx_holder["enc_items"] = [
            engine.encrypt_vector([price]) for price in item_prices
        ]

    res_encrypt = measure_op(encrypt_cart_items, iterations=iterations)
    enc_items = ctx_holder["enc_items"]

    def homomorphic_cart_subtotal():
        total = enc_items[0]
        for enc_item in enc_items[1:]:
            total = total + enc_item
        ctx_holder["enc_subtotal"] = total

    res_sum = measure_op(homomorphic_cart_subtotal, iterations=iterations)
    enc_subtotal = ctx_holder["enc_subtotal"]

    def apply_discount_and_tax():
        discounted = enc_subtotal * discount_rate
        ctx_holder["enc_final"] = discounted * tax_rate

    res_mult = measure_op(apply_discount_and_tax, iterations=iterations)
    enc_final = ctx_holder["enc_final"]

    def decrypt_final_total():
        ctx_holder["plain_total"] = engine.decrypt_vector(enc_final)[0]

    res_decrypt = measure_op(decrypt_final_total, iterations=iterations)

    def serialize_ciphertext():
        ctx_holder["payload"] = enc_final.serialize()

    res_serialize = measure_op(serialize_ciphertext, iterations=iterations)

    return {
        "backend": "tenseal-ckks",
        "poly_modulus_degree": poly_modulus_degree,
        "num_items_in_cart": num_items,
        "ciphertext_bytes": len(ctx_holder["payload"]),
        "sample_decrypted_total": round(ctx_holder["plain_total"], 2),
        "benchmarks": [
            asdict(res_keygen),
            asdict(res_encrypt),
            asdict(res_sum),
            asdict(res_mult),
            asdict(res_decrypt),
            asdict(res_serialize),
        ],
    }

def run_simulated_benchmark(
    num_items: int, iterations: int, poly_modulus_degree: int
) -> dict[str, Any]:
    # benchmark fallback jika tenseal tidak diinstal.
    validate_benchmark_inputs(num_items, iterations, poly_modulus_degree)

    scale_factor = poly_modulus_degree / 8192.0
    item_scale = max(1, num_items)

    def keygen_and_context():
        time.sleep(0.004 * scale_factor)

    def encrypt_cart_items():
        time.sleep(0.0008 * scale_factor * item_scale)

    def homomorphic_cart_subtotal():
        time.sleep(0.00015 * scale_factor * item_scale)

    def apply_discount_and_tax():
        time.sleep(0.0005 * scale_factor)

    def decrypt_final_total():
        time.sleep(0.0006 * scale_factor)

    def serialize_ciphertext():
        time.sleep(0.0003 * scale_factor)

    return {
        "backend": "simulated-fallback (install `tenseal` for real CKKS)",
        "poly_modulus_degree": poly_modulus_degree,
        "num_items_in_cart": num_items,
        "ciphertext_bytes": int(85000 * scale_factor),
        "sample_decrypted_total": None,
        "benchmarks": [
            asdict(measure_op(keygen_and_context, iterations=iterations)),
            asdict(measure_op(encrypt_cart_items, iterations=iterations)),
            asdict(measure_op(homomorphic_cart_subtotal, iterations=iterations)),
            asdict(measure_op(apply_discount_and_tax, iterations=iterations)),
            asdict(measure_op(decrypt_final_total, iterations=iterations)),
            asdict(measure_op(serialize_ciphertext, iterations=iterations)),
        ],
    }

def print_table(report: dict[str, Any]) -> None:
    print(f"\nBackend          : {report['backend']}")
    print(f"Poly Mod Degree  : {report['poly_modulus_degree']}")
    print(f"Cart Items       : {report['num_items_in_cart']}")
    print(f"Ciphertext Size  : {report['ciphertext_bytes']:,} bytes")
    if report["sample_decrypted_total"] is not None:
        print(f"Sample Total     : {report['sample_decrypted_total']:,.2f}")
    print("-" * 82)
    print(
        f"{'Operation':<28} {'Mean (ms)':>10} {'Med (ms)':>10} {'P95 (ms)':>10} {'Ops/s':>10}"
    )
    print("-" * 82)
    for row in report["benchmarks"]:
        print(
            f"{row['operation']:<28} "
            f"{row['mean_ms']:>10.4f} "
            f"{row['median_ms']:>10.4f} "
            f"{row['p95_ms']:>10.4f} "
            f"{row['ops_per_sec']:>10.2f}"
        )
    print("-" * 82)


def positive_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("harus berupa integer") from exc
    if parsed < 1:
        raise argparse.ArgumentTypeError("harus lebih besar dari nol")
    return parsed

def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Benchmark enkripsi homomorfik CKKS untuk transaksi toko online."
    )
    parser.add_argument(
        "--items", type=positive_int, default=10, help="Jumlah item dalam keranjang"
    )
    parser.add_argument(
        "--iterations",
        type=positive_int,
        default=25,
        help="Benchmark repetisi untuk setiap operasi",
    )
    parser.add_argument(
        "--poly-modulus-degree",
        type=int,
        default=8192,
        choices=[8192, 16384],
        help="derajat modulus polinomial CKKS",
    )
    parser.add_argument(
        "--json-out", type=str, default=None, help="path opsional untuk menyimpan laporan JSON"
    )
    args = parser.parse_args(argv)

    if HAS_TENSEAL:
        report = run_tenseal_benchmark(
            num_items=args.items,
            iterations=args.iterations,
            poly_modulus_degree=args.poly_modulus_degree,
        )
    else:
        report = run_simulated_benchmark(
            num_items=args.items,
            iterations=args.iterations,
            poly_modulus_degree=args.poly_modulus_degree,
        )

    print_table(report)

    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2)
        print(f"Simpan laporan JSON ke {args.json_out}")

if __name__ == "__main__":
    main()