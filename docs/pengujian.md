# Pengujian U01–U10

Pemetaan tiap skenario uji ke test yang menjalankannya, command untuk mengulang, dan langkah verifikasi manual di GUI.

## Jalankan seluruh test

```bash
cd backend
uv run pytest -q # 18 test (server, client service, profil B, migrasi DB)
```

Test GUI (Playwright) perlu 3 proses (server :8000, client service :8001,
Vite :5173):

```bash
cd frontend
npx playwright install chromium # sekali saja
npm run test:e2e
```

## Keterangan U01–U10

| ID | Skenario | Test | Status |
|---|---|---|---|
| U01 | Activate: keygen di client, saldo awal 0 terenkripsi | `test_server_p3.py::test_e2e_client_service_and_store_server_gui_flow` (langkah 1–2) | Lulus |
| U02 | Manajemen key: export lalu import secret bundle | `test_client_keys_p2.py::test_u02_export_then_import_restores_the_same_secret_key`, `::test_u02_import_rejects_non_secret_context` | Lulus |
| U03 | Dua akun dengan pasangan key berbeda tetap terisolasi | `test_client_keys_p2.py::test_u03_each_user_has_distinct_keys`, `test_server_p3.py::test_u03_multi_user_isolation` | Lulus |
| U04 | CheckBalance: saldo hanya dikirim sebagai ciphertext | `test_e2e_client_service_and_store_server_gui_flow` (langkah 3) | Lulus |
| U05 | Topup: nominal dienkripsi di client | `test_e2e_client_service_and_store_server_gui_flow` (langkah 4), `test_reference_transaction_and_eval_metrics` | Lulus |
| U06 | Transact: `t = (p × q × (1 − d)) − k` pada ciphertext | `test_e2e_client_service_and_store_server_gui_flow` (langkah 5–6), `test_reference_transaction_and_eval_metrics` (total ≈ 22000), `test_profile_b.py::test_profile_b_reference_transaction` | Lulus |
| U07 | GetTransact: riwayat berisi ciphertext, dapat didekripsi client | `test_e2e_client_service_and_store_server_gui_flow` (langkah 7), termasuk reset riwayat saat aktivasi ulang | Lulus |
| U08 | Payload tidak valid / ciphertext rusak ditolak tanpa mengubah DB | `test_u08_invalid_payloads_and_corrupt_ciphertexts_preserve_db`, `test_u08_malleable_valid_ciphertext_perturbation_separate` (secret key ditolak: `SECRET_KEY_FORBIDDEN`) | Lulus |
| U09 | Dua profil parameter (A: N=8192, B: N=16384) | `test_profile_b.py::test_profile_b_reference_transaction`, `test_config.py`, data `benchmarks/raw/server_eval_2026-12-05.json` | Lulus |
| U10 | Akun belum aktivasi ditolak 404 | `test_u10_unactivated_account_returns_404` | Lulus |

## Verifikasi manual di GUI (U01, U02, U04, U05)

Jalankan tiga proses (server :8000, client service :8001, Vite :5173), lalu buka `http://localhost:5173`. Buka panel **Network** di DevTools untuk melihat isi request/response.

| ID | Langkah di GUI | Yang harus terlihat |
|---|---|---|
| U01 | Halaman "Aktivasi", isi User ID, klik "Buat key & aktivasi" | Kartu artifact publik (profil, N, public context), daftar key slot, dan saldo awal 0.00. |
| U02 | Pada kartu artifact, klik "Export secret bundle" lalu import file yang sama | JSON yang di-download berisi `secret_context_b64`. Setelah diimport, muncul status "berhasil diimport". |
| U04 | Halaman "Saldo", klik "Muat ulang dari server" | Nilai hasil dekripsi (0.00) dan `balance_ct` Base64. Response `GET /balance/{user_id}` hanya berisi ciphertext. |
| U05 | Halaman "Topup", isi nominal `100000`, klik "Enkripsi & topup" | Saldo setelah topup 100000.00, ciphertext saldo baru, dan timing evaluasi server. Request `POST /topup` hanya berisi `amount_ct` (Base64). |

**Note:** secret bundle berisi secret key. Jangan simpan atau upload. Cukup tunjukkan bahwa file berhasil diexport dan diimport kembali.

## Benchmark

Data mentah dan cara mengulang pengukuran ada di bagian **Benchmark** pada `README.md`, serta di `benchmarks/raw/`.
