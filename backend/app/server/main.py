"""Store server (secret key tidak publik).
Placeholder sementara (agar http://localhost:8000/docs bisa render)

Layanan:
- Activate: POST /activate
- CheckBalance: GET /balance/{user_id}
- Topup: POST /topup
- Transact: POST /transact
- GetTransact: GET /transactions/{user_id}
"""

from fastapi import FastAPI

app = FastAPI(title="CKKS Store Server", version="0.1.0")

@app.post("/activate", status_code=201, tags=["store"])
def activate(payload: dict):
    """Register `user_id`, store params/pk/rk, store encrypted zero balance."""
    # TODO: validasi payload -> insert user, user_crypto, balance (1 transaksi)
    return None

@app.get("/balance/{user_id}", tags=["store"])
def check_balance(user_id: str):
    """Return `user_id`, `balance_ct`."""
    # TODO: 404 kalau user unknown, else return ciphertext user (Base64)
    return None

@app.post("/topup", tags=["store"])
def topup(payload: dict):
    """Menambahkan ciphertext nominal pengisian ke ciphertext saldo."""
    # TODO: load balance + params, homomorphic add, save new ciphertext
    return None

@app.post("/transact", tags=["store"])
def transact(payload: dict):
    """Hitung tagihan pada ciphertexts, kurangi saldo, catat history transaksi."""
    # TODO: evaluate.py (Algoritma 1) -> atomic UPDATE balances + INSERT transactions
    return None

@app.get("/transactions/{user_id}", tags=["store"])
def get_transact(user_id: str):
    """Return daftar history transaksi (`transaction_id`, `metadata_ct`, `total_bill_ct`)."""
    # TODO: 404 if user unknown; else select transactions ordered by user_seq
    return None
