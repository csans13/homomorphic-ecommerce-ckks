# Pengujian U01–U10

Pemetaan tiap skenario uji ke test yang menjalankannya, command untuk mengulang, dan langkah verifikasi manual di GUI.

## Jalankan seluruh test

```bash
cd backend
uv run pytest -q # 24 test (server, client service, profil B, skenario U01–U10)
```

Test GUI (Playwright) perlu 3 proses (server :8000, client service :8001,
Vite :5173):

```bash
cd frontend
npx playwright install chromium # sekali saja
npm run test:e2e
```

## Keterangan U01–U10

| ID | Skenario (spesifikasi) | Test | Status |
|---|---|---|---|
| U01 | Aktivasi dengan enkripsi nol, lalu `CheckBalance`; hasil dekripsi ≈ 0 sesuai toleransi | `test_server_p3.py::test_e2e_client_service_and_store_server_gui_flow` (langkah 1–2), `test_reference_transaction_and_eval_metrics` (saldo awal) | Lulus |
| U02 | Persistensi kunci: restart client dan server, impor kunci lama, saldo + riwayat tetap terdekripsi tanpa keygen baru | `test_server_p3.py::test_u02_restart_client_and_server_preserve_balance_and_history`, `test_client_keys_p2.py::test_u02_export_then_import_restores_the_same_secret_key`, `::test_u02_import_rejects_non_secret_context` | Lulus |
| U03 | Isolasi dua akun berkunci berbeda; kunci akun lain tidak memulihkan ciphertext | `test_server_p3.py::test_u03_multi_user_isolation`, `test_client_keys_p2.py::test_u03_each_user_has_distinct_keys` | Lulus |
| U04 | Topup berulang nominal bulat dan desimal; saldo = penjumlahan acuan | `test_server_p3.py::test_u04_repeated_topup_integer_and_decimal` | Lulus |
| U05 | Diskon persentase, potongan tetap, dan kombinasi; cek tagihan, saldo akhir, dan `GetTransact` | `test_server_p3.py::test_u05_discount_percent_fixed_and_combined_with_history`, `test_reference_transaction_and_eval_metrics`, `test_e2e_client_service_and_store_server_gui_flow` (riwayat) | Lulus |
| U06 | Tagihan melebihi saldo; server tetap mengurangi, klien mendeteksi saldo negatif | `test_server_p3.py::test_u06_insufficient_balance_deducts_into_negative` | Lulus |
| U07 | Batas kedalaman perkalian tanpa bootstrapping; catat level + skala tiap tahap dan penolakan pustaka | `test_server_p3.py::test_u07_multiplication_depth_limit_without_bootstrapping` | Lulus |
| U08 | JSON/tipe/Base64/objek biner tidak valid ditolak 400 tanpa mengubah DB; uji perubahan ciphertext yang masih dapat dimuat | `test_server_p3.py::test_u08_invalid_payloads_and_corrupt_ciphertexts_preserve_db`, `test_u08_malleable_valid_ciphertext_perturbation_separate` (secret key ditolak: `SECRET_KEY_FORBIDDEN`) | Lulus |
| U09 | Relinearization key dari pasangan kunci lain pada evaluasi terisolasi; hasil dekripsi tidak sesuai acuan | `test_server_p3.py::test_u09_foreign_relinearization_key_breaks_decryption` | Lulus |
| U10 | Akun belum aktivasi: `CheckBalance`, `Topup`, `Transact`, `GetTransact` → 404 | `test_server_p3.py::test_u10_unactivated_account_returns_404` | Lulus |

Test pendukung di luar U01–U10: `test_profile_b.py` (profil B end-to-end),
`test_config.py` (parsing profil), `test_legacy_user_crypto_auto_migration` (migrasi DB lama),
`test_cors_and_catalog_match_seed` (CORS + katalog sama dengan `scripts/seed.py`),
`test_legacy_single_slot_still_works_without_user_id` (kompatibilitas client service).

## Verifikasi manual di GUI (U01, U02, U04, U05, U06)

Jalankan tiga proses (server :8000, client service :8001, Vite :5173), lalu buka `http://localhost:5173`. Buka panel **Network** di DevTools untuk melihat isi request/response.

| ID | Langkah di GUI | Yang harus terlihat |
|---|---|---|
| U01 | Halaman **Aktivasi**, isi User ID, klik **Buat key & aktivasi**, lalu buka **Saldo** | Kartu artifact publik (profil, N, public context), daftar key slot, dan saldo awal **0.00** hasil dekripsi. Response `GET /balance/{user_id}` hanya berisi ciphertext. |
| U02 | Klik **Ekspor secret bundle**, hentikan lalu jalankan ulang client service dan server, impor file tadi | JSON berisi `secret_context_b64`; setelah impor, **Saldo** dan **Riwayat** lama tetap dapat didekripsi tanpa keygen baru. |
| U04 | Halaman **Topup**, lakukan beberapa topup: `100000`, `25000`, `1234.56` | Saldo setelah tiap topup sama dengan penjumlahan acuan (126234.56), ciphertext saldo baru, dan timing evaluasi. Request `POST /topup` hanya berisi `amount_ct` (Base64). |
| U05 | Halaman **Transaksi**, beli `PRD-001` qty `2` dengan kode `HEMAT10`, `POTONG500`, lalu `KOMBO15K1000` | Tagihan 22500, 24500, 20250; saldo akhir 32750; ketiga baris muncul di **Riwayat** dan metadata-nya dapat didekripsi. |
| U06 | Halaman **Transaksi** dengan saldo kecil (mis. topup `10000`) lalu beli `PRD-001` qty `2` | Tagihan 25000 tetap diproses; saldo hasil dekripsi menjadi **-15000**. |

**Note:** secret bundle berisi secret key. Jangan simpan atau upload. Cukup tunjukkan bahwa file berhasil diexport dan diimport kembali.

## Benchmark

Data mentah dan cara mengulang pengukuran ada di bagian **Benchmark** pada `README.md`, serta di `benchmarks/raw/`.
