# Homomorphic E-commerce

Aplikasi toko online sederhana yang memakai skema CKKS (TenSEAL). Saldo, nominal topup, kuantitas, dan total tagihan dikirim dan disimpan sebagai ciphertext; kunci rahasia hanya ada di sisi client.

## Proses

| Proses | Port | Peran |
|---|---|---|
| Client crypto service | 8001 | Keygen, enkripsi, dekripsi (menyimpan secret key) |
| Store server | 8000 | REST API, evaluasi ciphertext, penyimpanan SQLite |
| Frontend (Vue) | 5173 | GUI web |

## Dependency

- Python 3.14+
- uv <!--(atau pip)-->
- Node.js 22+ dan npm

## Cara Menjalankan

### 1. Backend

```bash
cd backend
cp .env.example .env
uv sync
```

Jalankan dua proses di terminal terpisah:

```bash
# Terminal 1: client crypto service (memegang secret key)
uv run uvicorn app.client.main:app --port 8001

# Terminal 2: store server
uv run uvicorn app.server.main:app --port 8000
```

<!-- Tanpa `uv`:

```bash
python -m venv .venv
.venv/bin/pip install fastapi uvicorn tenseal python-dotenv
.venv/bin/uvicorn app.client.main:app --port 8001
.venv/bin/uvicorn app.server.main:app --port 8000
``` -->

Database SQLite dan data katalog dibuat otomatis saat server pertama kali dijalankan (`backend/data/app.db`). Untuk mengisi ulang katalog secara manual:

```bash
uv run python scripts/seed.py
```

### 2. Frontend

```bash
cd frontend
npm install
npm run dev
```

Buka `http://localhost:5173`.

## Cara pakai

1. **Activate**: isi User ID, pilih profil CKKS (A atau B), lalu klik *Generate keys & activate*. Proses ini akan generate kunci di client service dan mengenkripsi saldo awal 0.
2. **Balance**: lihat saldo hasil dekripsi beserta potongan Base64 ciphertext-nya.
3. **Topup**: isi nominal (nominal dienkripsi di client, sebelum dikirim ke server).
4. **Transact**: pilih produk, kode diskon, dan kuantitas. Server menghitung tagihan pada ciphertext, lalu mengembalikan total dan saldo baru untuk didekripsi di client.
5. **History**: riwayat transaksi beserta ciphertext metadata dan total tagihan.

Setiap halaman menampilkan pratinjau ciphertext (Base64) di samping hasil dekripsi, serta panel Raw JSON untuk melihat isi permintaan dan respons.

### Manajemen kunci (per user)

Client service menyimpan 1 konteks rahasia per `user_id` di `data/ckks_keys/users/`, jadi 2 akun (misalnya untuk U03) punya pasangan kunci berbeda dan tidak saling menimpa.

- Export secret bundle pada halaman Activate men-download konteks lengkap (termasuk secret key) sebagai JSON. Simpan offline; jangan pernah dikirim ke server toko.
- "Import secret bundle" memulihkan file hasil export ke slot `user_id` yang sedang diisi.
- Endpoint terkait: `POST /keys/export`, `POST /keys/import`, `GET /keys/list`; endpoint `generate`, `public`, `encrypt`, dan `decrypt` menerima `user_id` opsional. Tanpa `user_id`, client service memakai slot lama di `data/ckks_keys/secret_context.tenseal`.

## Konfigurasi

Variabel di `backend/.env`:

| Variabel | Default | Keterangan |
|---|---|---|
| `DB_PATH` | `data/app.db` | Lokasi database SQLite |
| `CKKS_PROFILE` | `A` | Profil CKKS awal (`A` atau `B`) |
| `CKKS_CURRENCY_DECIMALS` | `2` | Jumlah desimal saat dekripsi |
| `CKKS_KEY_STORE_PATH` | `data/ckks_keys` | Lokasi penyimpanan kunci client |
| `CORS_ORIGINS` | `http://localhost:5173` | Origin frontend yang diizinkan |

URL backend untuk frontend dapat diubah lewat `VITE_SERVER_URL` dan `VITE_CLIENT_URL` (default: `http://localhost:8000` dan `http://localhost:8001`).

## Dokumentasi API (Bonus)
Server: https://csans13.github.io/homomorphic-ecommerce-ckks  
Client crypto service: https://csans13.github.io/homomorphic-ecommerce-ckks/client.html

Server (Local): `http://localhost:8000/docs`  
Client crypto service (Local): `http://localhost:8001/docs`

OpenAPI contract ada di [`docs/api/openapi.yaml`](docs/api/openapi.yaml) (server) dan [`docs/api/client.openapi.yaml`](docs/api/client.openapi.yaml) (client service). Keduanya dihasilkan dari aplikasi FastAPI. Update:

```bash
cd backend && uv run python scripts/export_openapi.py
```

Halaman hosting [`docs/index.html`](docs/index.html) dan [`docs/client.html`](docs/client.html) memuat Swagger UI dari CDN.

Halaman `docs/` di-deploy oleh [`deploy-pages.yml`](.github/workflows/deploy-pages.yml) setiap ada push ke `main` yang mengubah folder `docs/`.

## Pengujian

```bash
cd backend && uv run pytest
cd frontend && npm run type-check && npm run test:unit
```

Uji profil B (N=16384, dua perkalian ciphertext) ada di `backend/tests/test_profile_b.py` dan ikut berjalan pada `uv run pytest`.

Penjelasan pengujian U01–U10 (test, command, verifikasi) ada di [`docs/pengujian.md`](docs/pengujian.md).

## Benchmark

```bash
cd backend

# Evaluasi server end-to-end, profil A dan B (5 pemanasan, 30 sampel, median + P95)
uv run python scripts/bench_server.py --profiles A B --warmup 5 --iterations 30 \
  --json-out ../benchmarks/raw/server_eval.json

# Operasi client (keygen, enkripsi, evaluasi, dekripsi) untuk tiap N
uv run python scripts/bench_crypto.py --items 10 --iterations 25 --poly-modulus-degree 8192 \
  --json-out ../benchmarks/raw/crypto_N8192.json
uv run python scripts/bench_crypto.py --items 10 --iterations 25 --poly-modulus-degree 16384 \
  --json-out ../benchmarks/raw/crypto_N16384.json
```

Data mentah hasil pengukuran ada di `benchmarks/raw/`:

| Berkas | Isi |
|---|---|
| `server_eval_2026-12-05.json` | profil A & B: latency topup/transact (median, P95, sampel per run), metrik evaluasi per operasi, ukuran artifact |
| `crypto_N8192_2026-12-05.json` | keygen, enkripsi, evaluasi, dekripsi, serialisasi pada N=8192 |
| `crypto_N16384_2026-12-05.json` | idem untuk N=16384 |

Lingkungan pengukuran tercatat di field `environment` pada JSON (Linux x86_64, Python 3.14.4, TenSEAL 0.3.18).