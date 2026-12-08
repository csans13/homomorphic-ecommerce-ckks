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

| ID | Skenario dan Hasil yang Diharapkan | Test | Status |
|---|---|---|---|
| U01 | Aktifkan akun dengan enkripsi nol, lalu panggil CheckBalance. (Hasil dekripsi mendekati nol sesuai toleransi yang ditetapkan.) | `test_server_p3.py::test_e2e_client_service_and_store_server_gui_flow` (langkah 1–2), `test_reference_transaction_and_eval_metrics` (saldo awal), E2E `Aktivasi, topup desimal, transaksi diskon, dan riwayat` (aktivasi + halaman Saldo) | Lulus |
| U02 | Tutup dan jalankan ulang klien serta server. Impor kunci dan parameter lama (sehingga saldo serta riwayat tetap dapat didekripsi tanpa pembangkitan kunci baru). | `test_server_p3.py::test_u02_restart_client_and_server_preserve_balance_and_history`, `test_client_keys_p2.py::test_u02_export_then_import_restores_the_same_secret_key`, `::test_u02_import_rejects_non_secret_context`, E2E `Ekspor lalu impor secret bundle memulihkan saldo dan riwayat` (GUI export/import; restart diuji backend) | Lulus |
| U03 | Gunakan sedikitnya dua akun dengan kunci berbeda. Transaksi tiap akun tetap terpisah (sehingga kunci akun kedua tidak memulihkan nilai benar ciphertext akun pertama). | `test_server_p3.py::test_u03_multi_user_isolation`, `test_client_keys_p2.py::test_u03_each_user_has_distinct_keys`, E2E `Muat akun yang dipilih tetap memakai kunci dan saldo akun tersebut` | Lulus |
| U04 | Lakukan topup dengan nominal bulat dan desimal. (Bandingkan saldo hasil dekripsi dengan penjumlahan acuan.) | `test_server_p3.py::test_u04_repeated_topup_integer_and_decimal`, E2E `Aktivasi, topup desimal, transaksi diskon, dan riwayat` | Lulus |
| U05 | Uji diskon persentase, potongan tetap, dan kombinasinya. (Periksa tagihan, saldo akhir, serta seluruh riwayat melalui GetTransact.) | `test_server_p3.py::test_u05_discount_percent_fixed_and_combined_with_history`, `test_reference_transaction_and_eval_metrics`, E2E `Aktivasi, topup desimal, transaksi diskon, dan riwayat` (tagihan dan riwayat) | Lulus |
| U06 | Jalankan transaksi dengan tagihan di atas saldo. Server tetap mengurangi saldo (sehingga klien mendeteksi saldo negatif setelah dekripsi). | `test_server_p3.py::test_u06_insufficient_balance_deducts_into_negative`, E2E `Transaksi melebihi saldo menghasilkan saldo negatif` | Lulus |
| U07 | Uji perkalian beruntun sampai melewati kapasitas tanpa bootstrapping. (Catat level dan skala tiap tahap, serta penolakan pustaka atau galat hasil yang melampaui toleransi.) | `test_server_p3.py::test_u07_multiplication_depth_limit_without_bootstrapping` | Lulus |
| U08 | Uji JSON atau tipe data yang salah, Base64 tidak valid, dan objek biner yang gagal dimuat. (Server mengembalikan HTTP 400 tanpa mengubah data. Uji perubahan ciphertext yang masih dapat dimuat secara terpisah.) | `test_server_p3.py::test_u08_invalid_payloads_and_corrupt_ciphertexts_preserve_db`, `test_u08_malleable_valid_ciphertext_perturbation_separate` (secret key ditolak: `SECRET_KEY_FORBIDDEN`) | Lulus |
| U09 | Gunakan relinearization key dari pasangan kunci lain pada evaluasi terisolasi. (Catat penolakan pustaka atau hasil dekripsi yang tidak sesuai acuan.) | `test_server_p3.py::test_u09_foreign_relinearization_key_breaks_decryption` | Lulus |
| U10 | Panggil CheckBalance, Topup, atau Transact untuk ID yang belum diaktifkan. (Server mengembalikan HTTP 400 atau 404 sesuai dokumentasi.) | `test_server_p3.py::test_u10_unactivated_account_returns_404` | Lulus |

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
